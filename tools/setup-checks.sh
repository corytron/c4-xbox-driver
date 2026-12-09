#!/usr/bin/env bash
# Ported from corytron/c4-appletv-companion@4f065da tools/setup-checks.sh.
#
# Install the tools tools/check.sh needs into ~/.local/bin, without sudo
# (docs/cicd-gitops-design.md, section 3). The same script runs on the VM and
# in CI (ubuntu-latest already has shellcheck and pwsh; luacheck and busted
# come from luarocks in the Lua job, not from here).
#
# Usage: tools/setup-checks.sh [--lua-openssl]
#   --lua-openssl  install lua-openssl alone (the Lua jobs of ci.yml and
#                  release.yml, which install Lua 5.1, luarocks and libssl-dev
#                  first); without lua5.1 or luarocks it fails instead of
#                  skipping
#
# lua-openssl 0.8.5, the version the controller runs (docs/scaffold-design.md,
# section 1), for the specs of the crypto (tests/helpers/c4_crypto.lua
# and the modules over it), installed for the user with `luarocks --local
# --lua-version=5.1` into ~/.luarocks, where tools/parallel.py busted finds it
# (`luarocks --local --lua-version=5.1 path`). Its source rock is downloaded
# with curl into a fresh temporary directory and verified against the sha256
# below before luarocks builds it (luarocks itself pins no content); the same
# asset comes from luarocks' GitHub mirror when luarocks.org fails. It
# compiles against Lua 5.1's headers (liblua5.1-0-dev) and OpenSSL's: the
# system's when libssl-dev is installed (CI), else libssl-dev unpacked for the
# user without sudo, as proven on the VM on 2026-12-04: `apt-get download` of
# the libssl-dev matching the installed libssl3 (apt checks it against its
# signed index), `dpkg -x` into ~/.local/ssl-dev, and libssl.so / libcrypto.so
# there pointed at the system's .so.3. A lua5.1 that already loads
# lua-openssl 0.8.5 is left as it is, and without lua5.1 or luarocks on PATH
# (the tooling and secrets jobs of CI) the lane is skipped with a line saying
# so.
#
# Pinned versions. The Python tools (ruff, zizmor, shellcheck-py) are pinned in
# tools/requirements-checks.txt by version and by the sha256 of every file PyPI
# has for that version, and installed one at a time with `python3 -m pip
# install --require-hashes --no-deps --only-binary=:all: --user
# --break-system-packages`: pip refuses a file whose hash is not listed, any
# dependency and any source build. That check is pip's, so a machine without
# `python3 -m pip` fails with a clear line (there is no pipx or uv fallback).
# actionlint and gitleaks are release binaries downloaded with curl into a
# fresh temporary directory, verified against the sha256 below before anything
# is moved into ~/.local/bin, and never run from the download directory. When
# the release URL fails (github.com answered 504 for hours on 2026-11-08, the
# Hue project's #419), the same asset is fetched by its pinned id from the REST
# API instead; the sha256 check is the same either way, so the source does not
# matter. A tool already present at the pinned version is skipped, and so is
# the package shellcheck-py whenever any shellcheck is on PATH. Prints one line
# per tool, then every version. In GitHub Actions ($GITHUB_PATH set)
# ~/.local/bin is appended to the job's PATH.
#
# The installs run in four lanes at the same time (the Hue project's #456):
# the pip packages one after another (they share pip and ~/.local),
# actionlint, gitleaks, and lua-openssl. Each lane's output is kept apart and printed in the
# order of the tools above, then the script exits with the status of the first
# lane that failed. JOBS=1 (environment) runs the lanes one after another and
# stops at the first failure.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
REQUIREMENTS="$ROOT/tools/requirements-checks.txt"

# The version tools/requirements-checks.txt pins for a package; exits when the
# file pins none.
pinned_version() {
	local version
	version="$(awk -v name="$1" '$1 ~ "^" name "==" { sub(/^[^=]*==/, "", $1); print $1; exit }' "$REQUIREMENTS")"
	if [[ -z "$version" ]]; then
		echo "setup-checks.sh: $REQUIREMENTS pins no version of $1" >&2
		exit 1
	fi
	echo "$version"
}

RUFF_VERSION="$(pinned_version ruff)"
ZIZMOR_VERSION="$(pinned_version zizmor)"
SHELLCHECK_PY_VERSION="$(pinned_version shellcheck-py)"
# The package's version is the shellcheck it ships plus a build number (0.10.0.1
# ships 0.10.0); the command reports the shellcheck version.
SHELLCHECK_VERSION="${SHELLCHECK_PY_VERSION%.*}"

ACTIONLINT_VERSION=1.7.12
ACTIONLINT_ASSET="actionlint_${ACTIONLINT_VERSION}_linux_amd64.tar.gz"
ACTIONLINT_URL="https://github.com/rhysd/actionlint/releases/download/v${ACTIONLINT_VERSION}/${ACTIONLINT_ASSET}"
ACTIONLINT_SHA256=8aca8db96f1b94770f1b0d72b6dddcb1ebb8123cb3712530b08cc387b349a3d8
# The same asset through the REST API (its id: `gh api
# repos/rhysd/actionlint/releases/tags/v1.7.12`, whose digest matches the sha256).
ACTIONLINT_API_URL="https://api.github.com/repos/rhysd/actionlint/releases/assets/384924896"

GITLEAKS_VERSION=8.30.1
GITLEAKS_ASSET="gitleaks_${GITLEAKS_VERSION}_linux_x64.tar.gz"
GITLEAKS_URL="https://github.com/gitleaks/gitleaks/releases/download/v${GITLEAKS_VERSION}/${GITLEAKS_ASSET}"
GITLEAKS_SHA256=551f6fc83ea457d62a0d98237cbad105af8d557003051f41f3e7ca7b3f2470eb
GITLEAKS_API_URL="https://api.github.com/repos/gitleaks/gitleaks/releases/assets/378332058"

LUA_OPENSSL_VERSION=0.8.5
LUA_OPENSSL_ROCK="openssl-${LUA_OPENSSL_VERSION}-1.src.rock"
LUA_OPENSSL_URL="https://luarocks.org/${LUA_OPENSSL_ROCK}"
LUA_OPENSSL_MIRROR_URL="https://raw.githubusercontent.com/rocks-moonscript-org/moonrocks-mirror/master/${LUA_OPENSSL_ROCK}"
# The same file from both URLs on 2026-12-04, and the one the VM built from
# (~/.cache/luarocks); uploaded 2023-09-22.
LUA_OPENSSL_SHA256=2954d838e9ba07589d40cc46173d4692ad9215cf601669a3d4b0a314033591a2
# GCC 14 and later make these warnings errors, which lua-openssl 0.8.5 trips;
# C23 (GCC 15's default) breaks it too.
LUA_OPENSSL_CFLAGS="-O2 -fPIC -Wno-error=incompatible-pointer-types -Wno-error=int-conversion -Wno-error=implicit-function-declaration -std=gnu99"
SSL_DEV="$HOME/.local/ssl-dev"
MULTIARCH_LIB=/usr/lib/x86_64-linux-gnu

only_lua_openssl=no
while [[ $# -gt 0 ]]; do
	case "$1" in
		--lua-openssl)
			only_lua_openssl=yes
			shift
			;;
		-h | --help)
			echo "usage: tools/setup-checks.sh [--lua-openssl]"
			exit 0
			;;
		*)
			echo "setup-checks.sh: unknown argument: $1" >&2
			echo "usage: tools/setup-checks.sh [--lua-openssl]" >&2
			exit 2
			;;
	esac
done

BIN="$HOME/.local/bin"
mkdir -p "$BIN"
export PATH="$BIN:$PATH"

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

# The version a tool reports, or nothing when it is not on PATH.
version_of() {
	command -v "$1" >/dev/null 2>&1 || return 0
	case "$1" in
		ruff | zizmor) "$1" --version 2>/dev/null | awk 'NR == 1 { print $2 }' ;;
		shellcheck) shellcheck --version 2>/dev/null | awk '/^version:/ { print $2 }' ;;
		actionlint) actionlint --version 2>/dev/null | awk 'NR == 1 { print $1 }' ;;
		gitleaks) gitleaks version 2>/dev/null | awk 'NR == 1 { sub(/^v/, "", $1); print $1 }' ;;
		luacheck) luacheck --version 2>/dev/null | awk 'NR == 1 { print $2 }' ;;
		busted) busted --version 2>/dev/null | awk 'NR == 1 { print $1 }' ;;
		pwsh) pwsh --version 2>/dev/null | awk 'NR == 1 { print $2 }' ;;
	esac
}

# Install one package of tools/requirements-checks.txt for the user, in pip's
# hash-checking mode. Only that package's lines (`name==version \` and its
# `--hash` lines) go to pip, so nothing else in the file is installed with it.
pip_install() {
	local package="$1" requirement="$WORK/requirements-$1.txt"
	awk -v name="$package" '
		$1 ~ "^" name "==" { found = 1 }
		found { print; if ($0 !~ /\\$/) exit }
	' "$REQUIREMENTS" >"$requirement"
	if ! grep -q -- '--hash=sha256:' "$requirement"; then
		echo "setup-checks.sh: $REQUIREMENTS lists no sha256 hashes for $package; not installed" >&2
		exit 1
	fi
	if ! python3 -m pip --version >/dev/null 2>&1; then
		echo "setup-checks.sh: cannot install $package: python3 -m pip is not available (install python3-pip); the hash-checked install needs pip" >&2
		exit 1
	fi
	python3 -m pip install --require-hashes --no-deps --only-binary=:all: \
		--user --break-system-packages --quiet --disable-pip-version-check --no-warn-script-location \
		--requirement "$requirement"
}

# install_pip_tool <command> <package> <package version> <version the command reports>
install_pip_tool() {
	local cmd="$1" package="$2" package_version="$3" want="$4" have
	have="$(version_of "$cmd")"
	if [[ "$have" == "$want" ]]; then
		echo "$cmd $want: already installed ($(command -v "$cmd"))"
		return
	fi
	pip_install "$package"
	have="$(version_of "$cmd")"
	if [[ "$have" != "$want" ]]; then
		echo "setup-checks.sh: installed $package==$package_version but $cmd reports '${have:-nothing}' (wanted $want)" >&2
		exit 1
	fi
	echo "$cmd $want: installed ($(command -v "$cmd"), sha256 verified by pip)"
}

# install_release_binary <command> <version> <url> <asset name> <sha256> <api url>
# The archive holds the binary at its top level under the command's name. The
# API URL serves the same asset (Accept: application/octet-stream) and is tried
# only when the release URL fails; it is unauthenticated, one request per tool.
install_release_binary() {
	local cmd="$1" want="$2" url="$3" asset="$4" sha256="$5" api_url="$6" have actual dir
	have="$(version_of "$cmd")"
	if [[ "$have" == "$want" ]]; then
		echo "$cmd $want: already installed ($(command -v "$cmd"))"
		return
	fi
	if [[ "$(uname -s)" != Linux || "$(uname -m)" != x86_64 ]]; then
		echo "setup-checks.sh: $cmd $want is pinned for Linux x86_64 only; this is $(uname -s) $(uname -m)" >&2
		exit 1
	fi
	dir="$WORK/$cmd"
	mkdir -p "$dir/extract"
	if ! curl --fail --silent --show-error --location --retry 3 --proto '=https' --tlsv1.2 \
		--output "$dir/$asset" "$url"; then
		echo "setup-checks.sh: $url failed; trying the same asset through the GitHub API" >&2
		curl --fail --silent --show-error --location --retry 3 --proto '=https' --tlsv1.2 \
			--header 'Accept: application/octet-stream' --output "$dir/$asset" "$api_url"
	fi
	actual="$(sha256sum "$dir/$asset" | awk '{ print $1 }')"
	if [[ "$actual" != "$sha256" ]]; then
		echo "setup-checks.sh: sha256 mismatch for $asset: expected $sha256, got $actual; not installed" >&2
		exit 1
	fi
	tar -xzf "$dir/$asset" -C "$dir/extract" "$cmd"
	install -m 0755 "$dir/extract/$cmd" "$BIN/$cmd"
	have="$(version_of "$cmd")"
	if [[ "$have" != "$want" ]]; then
		echo "setup-checks.sh: installed $asset but $cmd reports '${have:-nothing}' (wanted $want)" >&2
		exit 1
	fi
	echo "$cmd $want: installed ($BIN/$cmd, sha256 verified)"
}

lane_pip() {
	install_pip_tool ruff ruff "$RUFF_VERSION" "$RUFF_VERSION"
	install_pip_tool zizmor zizmor "$ZIZMOR_VERSION" "$ZIZMOR_VERSION"
	if command -v shellcheck >/dev/null 2>&1; then
		echo "shellcheck $(version_of shellcheck): already on PATH ($(command -v shellcheck)); shellcheck-py not installed"
	else
		install_pip_tool shellcheck shellcheck-py "$SHELLCHECK_PY_VERSION" "$SHELLCHECK_VERSION"
	fi
}

lane_actionlint() {
	install_release_binary actionlint "$ACTIONLINT_VERSION" "$ACTIONLINT_URL" "$ACTIONLINT_ASSET" "$ACTIONLINT_SHA256" \
		"$ACTIONLINT_API_URL"
}

lane_gitleaks() {
	install_release_binary gitleaks "$GITLEAKS_VERSION" "$GITLEAKS_URL" "$GITLEAKS_ASSET" "$GITLEAKS_SHA256" \
		"$GITLEAKS_API_URL"
}

# The lua-openssl lua5.1 loads with the Lua paths `luarocks --local
# --lua-version=5.1 path` prints (what tools/parallel.py gives busted): its
# version and file, tab-separated, or nothing. The paths are read from the
# export lines, never evaluated.
lua_openssl_probe() {
	command -v lua5.1 >/dev/null 2>&1 && command -v luarocks >/dev/null 2>&1 || return 0
	local line lua_path="" lua_cpath=""
	while IFS= read -r line; do
		case "$line" in
			"export LUA_PATH='"*"'") lua_path="${line#"export LUA_PATH='"}" lua_path="${lua_path%"'"}" ;;
			"export LUA_CPATH='"*"'") lua_cpath="${line#"export LUA_CPATH='"}" lua_cpath="${lua_cpath%"'"}" ;;
		esac
	done < <(luarocks --local --lua-version=5.1 path 2>/dev/null || true)
	LUA_PATH="${lua_path:-;;}" LUA_CPATH="${lua_cpath:-;;}" lua5.1 -e '
		local ok, openssl = pcall(require, "openssl")
		if not ok or type(openssl) ~= "table" then return end
		for pattern in package.cpath:gmatch("[^;]+") do
			local file = pattern:gsub("%?", "openssl")
			local handle = io.open(file)
			if handle then
				handle:close()
				io.write((openssl.version()), "\t", file)
				return
			end
		end
		io.write((openssl.version()), "\t?")
	' 2>/dev/null || true
}

# OpenSSL's headers and libraries for the build, unpacked for the user: the
# libssl-dev of the installed libssl3 (else apt's candidate) into
# ~/.local/ssl-dev, unless it is there already, with its libssl.so and
# libcrypto.so pointed at the system's .so.3 (the package's own links are
# relative, so they lead nowhere outside /usr).
ssl_dev_unpack() {
	local tool runtime dir="$WORK/ssl-dev" lib
	if [[ ! -f "$SSL_DEV/usr/include/openssl/evp.h" ]]; then
		for tool in apt-get dpkg dpkg-query; do
			if ! command -v "$tool" >/dev/null 2>&1; then
				echo "setup-checks.sh: lua-openssl needs OpenSSL's headers: install libssl-dev, or provide $tool to unpack it without sudo" >&2
				exit 1
			fi
		done
		# The version of the installed runtime library (libssl3t64 from Ubuntu 24.04, libssl3 before).
		# shellcheck disable=SC2016 # dpkg-query's format, not a shell expansion
		runtime="$(dpkg-query -W -f='${db:Status-Abbrev} ${Version}\n' libssl3t64 libssl3 2>/dev/null |
			awk '$1 == "ii" { print $2; exit }')"
		mkdir -p "$dir"
		if ! (cd "$dir" && apt-get download "libssl-dev${runtime:+=$runtime}" >/dev/null 2>&1); then
			if [[ -z "$runtime" ]] || ! (cd "$dir" && apt-get download libssl-dev >/dev/null); then
				echo "setup-checks.sh: apt-get download libssl-dev failed: refresh the package lists (apt-get update) and run again" >&2
				exit 1
			fi
		fi
		dpkg -x "$dir"/libssl-dev_*.deb "$SSL_DEV"
	fi
	for lib in libssl libcrypto; do
		if [[ ! -e "$MULTIARCH_LIB/$lib.so.3" ]]; then
			echo "setup-checks.sh: $MULTIARCH_LIB/$lib.so.3 is missing: lua-openssl links against OpenSSL 3" >&2
			exit 1
		fi
		ln -sfn "$MULTIARCH_LIB/$lib.so.3" "$SSL_DEV/usr/lib/x86_64-linux-gnu/$lib.so"
	done
}

lane_lua_openssl() {
	local probe lua_incdir prefix incdir libdir headers dir rock actual
	if ! command -v lua5.1 >/dev/null 2>&1 || ! command -v luarocks >/dev/null 2>&1; then
		if [[ "$only_lua_openssl" == yes ]]; then
			echo "setup-checks.sh: lua-openssl needs lua5.1 and luarocks on PATH (with liblua5.1-0-dev): install them first" >&2
			exit 1
		fi
		echo "lua-openssl $LUA_OPENSSL_VERSION: skipped (lua5.1 or luarocks is not on PATH; the specs need both)"
		return
	fi
	probe="$(lua_openssl_probe)"
	if [[ "${probe%%$'\t'*}" == "$LUA_OPENSSL_VERSION" ]]; then
		echo "lua-openssl $LUA_OPENSSL_VERSION: already installed (${probe#*$'\t'})"
		return
	fi
	if [[ "$(uname -s)" != Linux || "$(uname -m)" != x86_64 ]]; then
		echo "setup-checks.sh: lua-openssl $LUA_OPENSSL_VERSION is set up for Linux x86_64 only; this is $(uname -s) $(uname -m)" >&2
		exit 1
	fi
	lua_incdir="$(luarocks --lua-version=5.1 config variables.LUA_INCDIR 2>/dev/null || true)"
	if [[ ! -f "$lua_incdir/lua.h" ]]; then
		echo "setup-checks.sh: lua-openssl builds against Lua 5.1's headers, and there is no lua.h in '$lua_incdir': install liblua5.1-0-dev" >&2
		exit 1
	fi
	if [[ -f /usr/include/openssl/evp.h && -e "$MULTIARCH_LIB/libssl.so" && -e "$MULTIARCH_LIB/libcrypto.so" ]]; then
		prefix=/usr incdir=/usr/include libdir="$MULTIARCH_LIB" headers="the system's libssl-dev"
	else
		ssl_dev_unpack
		prefix="$SSL_DEV/usr" incdir="$SSL_DEV/usr/include" libdir="$SSL_DEV/usr/lib/x86_64-linux-gnu"
		headers="libssl-dev unpacked into $SSL_DEV"
	fi
	# luarocks wants the source rock under its own name.
	dir="$WORK/lua-openssl"
	rock="$dir/$LUA_OPENSSL_ROCK"
	mkdir -p "$dir"
	if ! curl --fail --silent --show-error --location --retry 3 --proto '=https' --tlsv1.2 \
		--output "$rock" "$LUA_OPENSSL_URL"; then
		echo "setup-checks.sh: $LUA_OPENSSL_URL failed; trying luarocks' GitHub mirror" >&2
		curl --fail --silent --show-error --location --retry 3 --proto '=https' --tlsv1.2 \
			--output "$rock" "$LUA_OPENSSL_MIRROR_URL"
	fi
	actual="$(sha256sum "$rock" | awk '{ print $1 }')"
	if [[ "$actual" != "$LUA_OPENSSL_SHA256" ]]; then
		echo "setup-checks.sh: sha256 mismatch for $LUA_OPENSSL_ROCK: expected $LUA_OPENSSL_SHA256, got $actual; not installed" >&2
		exit 1
	fi
	if ! luarocks --local --lua-version=5.1 install --deps-mode=none "$rock" \
		OPENSSL_DIR="$prefix" OPENSSL_INCDIR="$incdir" OPENSSL_LIBDIR="$libdir" \
		CFLAGS="$LUA_OPENSSL_CFLAGS -I$incdir/x86_64-linux-gnu" LIBFLAG="-shared -L$libdir" >"$dir/build.log" 2>&1; then
		cat "$dir/build.log" >&2
		echo "setup-checks.sh: luarocks could not build lua-openssl $LUA_OPENSSL_VERSION (its output is above)" >&2
		exit 1
	fi
	probe="$(lua_openssl_probe)"
	if [[ "${probe%%$'\t'*}" != "$LUA_OPENSSL_VERSION" ]]; then
		echo "setup-checks.sh: installed lua-openssl $LUA_OPENSSL_VERSION but lua5.1 loads '${probe%%$'\t'*}' (wanted $LUA_OPENSSL_VERSION): another one comes first on its paths" >&2
		exit 1
	fi
	echo "lua-openssl $LUA_OPENSSL_VERSION: installed (${probe#*$'\t'}, source rock sha256 verified, OpenSSL headers from $headers)"
}

if [[ -n "${JOBS:-}" && ! "${JOBS}" =~ ^[1-9][0-9]*$ ]]; then
	echo "setup-checks.sh: JOBS must be a whole number from 1 (JOBS=1 installs serially), not '$JOBS'" >&2
	exit 2
fi
# Each lane in the background (a background job ignores Ctrl-C unless told
# otherwise; these stop with the script), its output into $WORK/<lane>.out
# and .err. With JOBS=1 each lane is waited for before the next starts.
lanes=(lane_pip lane_actionlint lane_gitleaks lane_lua_openssl)
if [[ "$only_lua_openssl" == yes ]]; then
	lanes=(lane_lua_openssl)
fi
pids=()
statuses=()
for index in "${!lanes[@]}"; do
	(
		trap - INT
		"${lanes[$index]}"
	) >"$WORK/${lanes[$index]}.out" 2>"$WORK/${lanes[$index]}.err" &
	pids[index]=$!
	if [[ "${JOBS:-}" == 1 ]]; then
		statuses[index]=0
		wait "${pids[$index]}" || statuses[index]=$?
		if [[ "${statuses[$index]}" -ne 0 ]]; then
			break
		fi
	fi
done
first_failure=0
for index in "${!pids[@]}"; do
	if [[ -z "${statuses[$index]:-}" ]]; then
		statuses[index]=0
		wait "${pids[$index]}" || statuses[index]=$?
	fi
	cat "$WORK/${lanes[$index]}.out"
	cat "$WORK/${lanes[$index]}.err" >&2
	if [[ "${statuses[$index]}" -ne 0 && "$first_failure" -eq 0 ]]; then
		first_failure="${statuses[$index]}"
	fi
done
if [[ "$first_failure" -ne 0 ]]; then
	exit "$first_failure"
fi

if [[ -n "${GITHUB_PATH:-}" ]]; then
	echo "$BIN" >> "$GITHUB_PATH"
	echo "GitHub Actions: $BIN appended to GITHUB_PATH"
fi

# Every tool's version line at the same time, printed in this order.
echo "versions:"
version_tools=(ruff zizmor shellcheck actionlint gitleaks luacheck busted pwsh lua-openssl)
if [[ "$only_lua_openssl" == yes ]]; then
	version_tools=(lua-openssl)
fi
for tool in "${version_tools[@]}"; do
	(
		trap - INT
		if [[ "$tool" == lua-openssl ]]; then
			probe="$(lua_openssl_probe)"
			if [[ -n "$probe" ]]; then
				echo "  $tool ${probe%%$'\t'*} (${probe#*$'\t'})"
			else
				echo "  $tool (not installed)"
			fi
		elif command -v "$tool" >/dev/null 2>&1; then
			echo "  $tool $(version_of "$tool") ($(command -v "$tool"))"
		else
			echo "  $tool (not installed)"
		fi
	) >"$WORK/version-$tool" &
	if [[ "${JOBS:-}" == 1 ]]; then
		wait "$!"
	fi
done
wait
for tool in "${version_tools[@]}"; do
	cat "$WORK/version-$tool"
done
