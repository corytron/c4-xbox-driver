#!/usr/bin/env bash
# Ported from corytron/c4-appletv-companion@4f065da tools/build.sh, with the Documentation tab
# rendered from docs/driver-manual.md (below) and src/common optional.
#
# Build one build/<driver>.c4z per src/<driver>/driver.xml (today
# xbox_series_x alone, build/xbox_series_x.c4z) with Control4's dp3 packager. That directory list is the one list of
# the packages (docs/prerelease-design.md, section 2): build/manifest.json
# names them, and the Release workflow and tools/deploy.py read it from there.
# A second driver is a second src/<driver>/driver.xml, with no change here.
#
# Usage: tools/build.sh [--dev]
#   --dev   developer build: ships common/devloop.lua (the self-reloading dev
#           loop, see docs/dev-loop.md) with the dev key baked in as
#           common/devkey.lua, and allows the Lua command window in Composer
#           (dp3 --allowexecute). Release builds contain none of it. A build
#           for the house or a hardware test is served for its one download
#           with tools/serve_install.py, never from build/.
#
# The dev key (docs/dev-loop.md, "Security") is the file tools/devserver.py
# uses: ~/.config/c4-xbox-driver/devkey, or $C4_XBOX_DEVKEY_FILE;
# created on first use. It is written into the stage of a dev build only and
# removed from it once packed; the dev packages are written 0600, since
# whoever holds one holds the key. The key is never printed or put on a
# command line.
#
# Each driver is staged into build/stage/<driver>/ with its own tracked files:
# this driver keeps its shared code in src/xbox_series_x/common/ and its own in
# xbox/, so `require("common.num")` and `require("xbox.sg")` resolve inside the
# .c4z the same way they do in the tests. A src/common/ beside the drivers, if
# one is ever added, is copied in as common/ as well (the layout of the Apple TV
# driver, where several drivers share it). Only the files git tracks under src/ are staged, as the
# working tree has them (the Hue project's security review of 2026-11-13,
# finding I-8): an untracked file, an agent's scratch module or a *.orig, never
# reaches a package, and the build names each one it left out. The driver.xml
# <version> is set to the git commit count so every build from a newer commit
# is seen by Composer as an update.
#
# Every package carries common/build_version.lua (that count) and
# common/build_kind.lua, which says "dev" in a --dev build and "release"
# otherwise: a dev build's devices show Driver Version "<count>-dev", so it is
# never taken for the release with the same count (I-4). The staged
# Documentation tab, rendered from docs/driver-manual.md (tools/manual.py) with
# the changelog filled in at its bottom, passes tools/check_doc_tabs.py
# (I-7) before it is packed.
#
# What a release package never carries (docs/dev-loop.md, "Security"), by name,
# wherever it stands in a driver's stage and in any case: the dev loop
# (common/devloop.lua), the dev key (common/devkey.lua) and a driver's
# development commands (devcmds.lua). A new development-only module takes one
# of these names (xbox/devcmds_<what>.lua, say) and so stays out of every
# release with no change here. Development-only properties and actions stand
# in driver.xml between a <!-- DEV-ONLY BEGIN ... --> line and a
# <!-- DEV-ONLY END --> line, which a release build strips (from any staged
# .xml file that has one); a DEV-ONLY BEGIN or END marker left in any staged
# .lua or .xml file fails the build.
#
# A package carries regular files only: the packager would pack the file a
# symbolic link points at, wherever that is. The build refuses a link anywhere
# under src/, among its other inputs (LICENSE, NOTICE, CHANGELOG.md, the
# codename files, build/ itself) and in each stage before it is packed. Once
# packed, every package is opened again and compared with its stage
# (check_package below). Both come from the Modern Forms project's build.
#
# The drivers are staged and packed at the same time, each in its own stage
# and its own dp3 run (the Hue project's #456); each driver's lines are
# printed in the order above once it is packed, so the output and the packages
# are those of a serial build. JOBS (environment) caps how many drivers build
# at once (default: nproc); JOBS=1 builds one after the other.
#
# The Documentation tab (www/documentation.html) is not edited by hand: it is
# docs/driver-manual.md, the dealer manual, rendered by tools/manual.py with the
# changelog marker at its bottom, and tracked under src/<driver>/www/ (the Release
# workflow compares the package with the commit); a tracked file that differs from
# what the manual renders to fails the build; without docs/driver-manual.md
# the tracked file is used if it has the marker (a file with two or more fails), else the
# tab is a placeholder page and the build says so (a build never ships without one).
#
# Environment: DP3, the packager's dp3/driverpackager.py (default: under
# ~/c4-tools/drivers-driverpackager); C4_XBOX_RELEASE_TAG, the tag the Release
# workflow builds (below); C4_XBOX_DEVKEY_FILE, read by tools/devserver.py;
# JOBS.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
DP3="${DP3:-$HOME/c4-tools/drivers-driverpackager/dp3/driverpackager.py}"
DRIVERS=()
for xml in "$ROOT"/src/*/driver.xml; do
	[[ -f "$xml" ]] || continue
	DRIVERS+=("$(basename "$(dirname "$xml")")")
done
if [[ ${#DRIVERS[@]} -eq 0 ]]; then
	echo "build.sh: no src/*/driver.xml" >&2
	exit 1
fi

# The names above, as find's test: -iname devloop* -o -iname devkey* -o ...
DEV_ONLY_NAMES=('devloop*' 'devkey*' 'devcmds*')
dev_only_find=()
for pattern in "${DEV_ONLY_NAMES[@]}"; do
	[[ ${#dev_only_find[@]} -eq 0 ]] || dev_only_find+=(-o)
	dev_only_find+=(-iname "$pattern")
done
# A marker that was meant to strip something: only driver.xml's blocks are.
DEV_ONLY_MARKER='DEV-ONLY (BEGIN|END)'

extra_args=()
dev_build=no
for arg in "$@"; do
	case "$arg" in
		--dev) extra_args+=(--allowexecute); dev_build=yes ;;
		*) echo "unknown argument: $arg" >&2; exit 2 ;;
	esac
done

if [[ -n "${JOBS:-}" ]]; then
	if [[ ! "$JOBS" =~ ^[1-9][0-9]*$ ]]; then
		echo "build.sh: JOBS must be a whole number from 1 (JOBS=1 builds serially), not '$JOBS'" >&2
		exit 2
	fi
	max_jobs="$JOBS"
else
	max_jobs="$(nproc 2>/dev/null || getconf _NPROCESSORS_ONLN 2>/dev/null || echo 1)"
fi

# No symbolic link among what the build reads into a package.
mapfile -t links < <(find "$ROOT/src" -type l -printf 'src/%P\n' | sort)
for input in build LICENSE NOTICE CHANGELOG.md .github/codenames.json .github/codename-notes.json; do
	if [[ -L "$ROOT/$input" ]]; then
		links+=("$input")
	fi
done
if [[ ${#links[@]} -gt 0 ]]; then
	echo "build.sh: a package carries regular files only, and these are symbolic links: ${links[*]}" \
		"(replace each with the file itself)" >&2
	exit 1
fi

# A key in the source tree could be committed or packed into a release:
# the dev key only ever exists in the stage of a dev build.
mapfile -t keys < <(find "$ROOT/src" -iname 'devkey*' -printf 'src/%P\n' | sort)
if [[ ${#keys[@]} -gt 0 ]]; then
	echo "${keys[*]} must not exist: the dev key is written into the stage of a dev build only" \
		"(docs/dev-loop.md, Security); delete it" >&2
	exit 1
fi

if [[ ! -f "$DP3" ]]; then
	echo "dp3 packager not found at $DP3 (set DP3=...)" >&2
	exit 1
fi

# Apache 2.0 §4: the license and notice travel with every package.
for required in LICENSE NOTICE; do
	if [[ ! -f "$ROOT/$required" ]]; then
		echo "build.sh: $required is missing: every package carries LICENSE and NOTICE (Apache License 2.0, section 4)" >&2
		exit 1
	fi
done

dev_key=""
if [[ "$dev_build" == yes ]]; then
	if [[ ! -f "$ROOT/tools/devserver.py" ]]; then
		echo "tools/devserver.py is missing: a dev build takes the dev key from it (docs/dev-loop.md)" >&2
		exit 1
	fi
	# devserver.py creates the key file if missing (0600) and checks it; it
	# prints the path on stdout and the fingerprint on stderr.
	key_file="$(python3 "$ROOT/tools/devserver.py" --ensure-key)" || exit 1
	IFS= read -r dev_key < "$key_file" || true
	if [[ ! "$dev_key" =~ ^[0-9a-f]{64}$ ]]; then
		echo "the dev key in $key_file is not 64 lowercase hex characters" >&2
		exit 1
	fi
fi

version="$(git -C "$ROOT" rev-list --count HEAD)"
if [[ -n "$(git -C "$ROOT" status --porcelain -- src)" ]]; then
	echo "warning: src/ has uncommitted changes; version $version may repeat" >&2
fi
# What the stage leaves out (I-8): files under src/ git does not track. Named,
# so a new module that was never added is not missed on the controller.
while IFS= read -r -d '' untracked; do
	echo "warning: $untracked is not tracked by git: it is left out of every package (git add it to ship it)" >&2
done < <(git -C "$ROOT" ls-files -z --others --exclude-standard -- src)

# The changelog at the bottom of every Documentation tab (docs/changelog-design.md
# §3): rendered once from CHANGELOG.md, as this release when HEAD carries a
# v* tag, as a development build in a --dev build, else as it stands. A
# release's heading takes the codename .github/codenames.json gives its X.Y,
# and tools/changelog.py refuses a version the file does not name.
# The Release workflow names its tag in C4_XBOX_RELEASE_TAG: a commit can carry
# both a prerelease tag and a stable one, and describe would pick either.
release_tag="${C4_XBOX_RELEASE_TAG:-$(git -C "$ROOT" describe --tags --exact-match --match 'v*' HEAD 2>/dev/null || true)}"
changelog_args=()
if [[ "$dev_build" == yes ]]; then
	changelog_args=(--dev-build "$version")
elif [[ -n "$release_tag" ]]; then
	changelog_args=(--release "${release_tag#v}" --build "$version" --date "$(date -u +%F)")
fi
changelog_html="$ROOT/build/changelog.html"
manual_md="$ROOT/docs/driver-manual.md"
mkdir -p "$ROOT/build"
stage_root="$ROOT/build/stage"
logs="$(mktemp -d)"
cleanup() {
	rm -rf "$logs"
	if [[ "$dev_build" == yes ]]; then
		# Even a build that fails half-way leaves no key in the stage.
		rm -f "$stage_root"/*/common/devkey.lua
	fi
}
trap cleanup EXIT
# The check and the rendering at the same time. As in a serial build, a
# failed check stops the build first, with its messages and its status, then
# a failed rendering.
python3 -I "$ROOT/tools/changelog.py" check --file "$ROOT/CHANGELOG.md" >/dev/null 2>"$logs/changelog-check.err" &
changelog_check=$!
html_status=0
python3 -I "$ROOT/tools/changelog.py" html --file "$ROOT/CHANGELOG.md" "${changelog_args[@]}" \
	>"$changelog_html" 2>"$logs/changelog-html.err" || html_status=$?
check_status=0
wait "$changelog_check" || check_status=$?
cat "$logs/changelog-check.err" >&2
if [[ $check_status -ne 0 ]]; then
	exit "$check_status"
fi
cat "$logs/changelog-html.err" >&2
if [[ $html_status -ne 0 ]]; then
	exit "$html_status"
fi

rm -rf "$stage_root"
mkdir -p "$stage_root"

# Copy the files git tracks in src/<from>/ into <to>/, as the working tree has
# them (I-8). A tracked file deleted from the working tree is not shipped.
stage_tracked() {
	local from="$ROOT/src/$1" to="$2" path files=()
	while IFS= read -r -d '' path; do
		if [[ -e "$from/$path" || -L "$from/$path" ]]; then
			files+=("$path")
		fi
	done < <(git -C "$from" ls-files -z --cached -- .)
	if [[ ${#files[@]} -eq 0 ]]; then
		echo "git tracks no file under src/$1" >&2
		exit 1
	fi
	mkdir -p "$to"
	(cd "$from" && cp --parents -p -- "${files[@]}" "$to/")
}

# check_package release|dev <package> <stage> <version>: opens a packed .c4z
# again and compares it with its stage. The package must hold exactly the
# stage's files (the generated .c4zproj aside), each once, none a link, none
# outside the package, each with the stage's bytes: driver.xml as XML, with
# the <version> and <modified> dp3 stamps, and in a dev package driver.lua with
# dp3's two --allowexecute lines appended. Its common/build_kind.lua must say
# the kind of build it is (I-4). A release package must also hold no
# development-only file (by the names above), no DEV-ONLY BEGIN or END marker
# in a .lua or .xml file, and nothing that opens the Lua command window: an
# AllowExecute(true) call in any of its spellings (C4:AllowExecute(true),
# C4.AllowExecute(C4, true), pcall(C4.AllowExecute, C4, true)) or
# gIsDevelopmentVersionOfDriver, which dp3 --allowexecute appends with it. The
# call that locks the window, pcall(C4.AllowExecute, C4, false), passes. Every
# module a packaged .lua loads with a literal require("x.y") must be in the
# package as x/y.lua or x/y/init.lua, or the driver fails at its first require
# on the controller: a new module that was never added to git is left out of
# the stage (stage_tracked) and would otherwise ship a package that cannot
# load (but for openssl, which the controller provides itself). A release
# build is excused only the development-only names it strips itself. Every icon driver.xml names must be in the package: the Composer
# pair (image_source="c4z") under www/, and every Navigator Icon of a
# display_icons group (its own or a state's) a controller://driver/<this
# package's file name>/<path> address whose www/<path> is a PNG file of the
# package, with the Icon's width and height those of the PNG's IHDR chunk
# (the AWOL project's Navigator icons: a wrong name, a missing file or a
# wrong size is silent in Navigator). It reads the
# package's contents, not the manifest's dev flag, and prints what is wrong,
# never a file's contents.
check_package() {
	python3 -I - "$@" <<'PY'
import os
import re
import stat
import struct
import sys
import xml.etree.ElementTree as ET
import zipfile

kind, package, stage, version = sys.argv[1:5]
DEV_ONLY = re.compile(r"(?i)^(?:devloop|devkey|devcmds)")
MARKER = re.compile(rb"DEV-ONLY (?:BEGIN|END)")
OPENS_WINDOW = re.compile(
    rb"AllowExecute\s*\(\s*(?:C4\s*,\s*)?true|AllowExecute\s*,\s*C4\s*,\s*true|gIsDevelopmentVersionOfDriver"
)
BUILD_KIND = "common/build_kind.lua"
BLOCK_COMMENT = re.compile(rb"--\[(=*)\[.*?\]\1\]", re.DOTALL)
LINE_COMMENT = re.compile(rb"--[^\n]*")
REQUIRE = re.compile(rb"""\brequire\s*\(?\s*(["'])([A-Za-z0-9_.]+)\1""")
# Modules the controller's Lua provides itself, so that no file of the package stands for them: lua-openssl
# (OS 3.4.1 and later; docs/scaffold-design.md, section 1).
CONTROLLER_MODULES = {"openssl"}


def canonical(data, stamp=None):
    root = ET.fromstring(data)
    for tag, value in (stamp or {}).items():
        element = root.find(tag)
        if element is not None:
            element.text = value
    return ET.canonicalize(ET.tostring(root, encoding="unicode"))


problems = []
staged = {}
for folder, dirs, files in os.walk(stage):
    for name in dirs + files:
        path = os.path.join(folder, name)
        rel = os.path.relpath(path, stage).replace(os.sep, "/")
        if os.path.islink(path):
            problems.append("%s is a symbolic link in the stage" % rel)
        elif name in files and not rel.endswith(".c4zproj"):
            staged[rel] = path
packed = {}
with zipfile.ZipFile(package) as z:
    names = [info.filename for info in z.infolist()]
    for name in sorted({name for name in names if names.count(name) > 1}):
        problems.append("%s is in the package more than once" % name)
    for info in z.infolist():
        name = info.filename
        parts = name.split("/")
        if name.startswith("/") or "\\" in name or ".." in parts or "" in parts:
            problems.append("%r is no path inside the package" % name)
        elif stat.S_ISLNK(info.external_attr >> 16):
            problems.append("%s is a symbolic link in the package" % name)
        else:
            if kind == "release" and any(DEV_ONLY.match(part) for part in parts):
                problems.append("%s is a development-only file" % name)
            packed[name] = z.read(info)
for name in sorted(set(packed) - set(staged)):
    problems.append("%s is in the package but not in the stage" % name)
for name in sorted(set(staged) - set(packed)):
    problems.append("%s is in the stage but not in the package" % name)
if packed.get(BUILD_KIND) != ('return "%s"\n' % kind).encode():
    problems.append('%s does not say "%s"' % (BUILD_KIND, kind))
for name in sorted(set(packed) & set(staged)):
    data = packed[name]
    with open(staged[name], "rb") as f:
        source = f.read()
    if name == "driver.xml":
        try:
            stamp = {tag: ET.fromstring(data).findtext(tag) for tag in ("version", "modified")}
            same = canonical(source, stamp) == canonical(data)
        except ET.ParseError as error:
            problems.append("driver.xml does not parse: %s" % error)
            continue
        if stamp["version"] != version:
            problems.append("driver.xml has the version %r, not %s" % (stamp["version"], version))
        if not same:
            problems.append("driver.xml differs from the stage beyond its <version> and <modified>")
    elif kind == "dev" and name == "driver.lua":
        if not data.startswith(source):
            problems.append("driver.lua is not the staged driver.lua with dp3's lines appended")
    elif data != source:
        problems.append("%s differs from the stage" % name)
    if kind == "release" and name.endswith((".lua", ".xml")):
        if OPENS_WINDOW.search(data):
            problems.append("%s opens the Lua command window (AllowExecute(true) or gIsDevelopmentVersionOfDriver)" % name)
        if MARKER.search(data) or (name.endswith(".lua") and b"DEV-ONLY" in data):
            # The Release workflow refuses the bare word in a .lua file, comments included: so does this.
            problems.append("%s carries a DEV-ONLY marker" % name)
# The require closure: a literal require("x.y") of a packaged .lua names a file of the package. Comments are
# not code (a block comment, then each line's --), and a require whose argument is not a literal (the driver's
# pcall(require, name) of the optional dev loop) names nothing here.
for name in sorted(packed):
    if not name.endswith(".lua"):
        continue
    code = LINE_COMMENT.sub(b"", BLOCK_COMMENT.sub(b"", packed[name]))
    for module in sorted({m.group(2).decode() for m in REQUIRE.finditer(code)}):
        if module in CONTROLLER_MODULES:
            continue
        path = module.replace(".", "/")
        if path + ".lua" in packed or path + "/init.lua" in packed:
            continue
        if kind == "release" and any(DEV_ONLY.match(part) for part in path.split("/")):
            continue
        problems.append("%s requires %s, which is not in the package as %s.lua" % (name, module, path))
# Every icon driver.xml takes from the package (image_source="c4z") must be
# in it under www/ (Fundamentals 19_driver_icon_management).
if "driver.xml" in packed:
    try:
        root = ET.fromstring(packed["driver.xml"])
    except ET.ParseError:
        root = None
    icons = []
    if root is not None:
        for tag in ("small", "large"):
            element = root.find(tag)
            if element is not None and element.get("image_source") == "c4z" and element.text:
                icons.append(element.text.strip())
        for proxy in root.iter("proxy"):
            if proxy.get("image_source") == "c4z":
                icons += [proxy.get(a) for a in ("small_image", "large_image") if proxy.get(a)]
    for path in sorted(set(icons)):
        if "www/" + path not in packed:
            problems.append("driver.xml names the icon %s, which is not www/%s in the package" % (path, path))
    # The Navigator icons: each Icon of a display_icons group (UI Button proxy capabilities,
    # docs-driverworks-proxyprotocol 104_ui_button_proxy_capabilities) names this package's own file name,
    # exactly (the match is case-sensitive, as the AWOL project found), and a PNG of the package under www/
    # whose IHDR (PNG specification 11.2.2: the first chunk, width and height big-endian) is the Icon's size.
    own = os.path.basename(package)
    own = own[: -len(".c4z")] if own.endswith(".c4z") else own
    for group in root.iter("display_icons") if root is not None else ():
        for icon in group.iter("Icon"):
            address = (icon.text or "").strip()
            match = re.fullmatch(r"controller://driver/([^/]+)/(.+)", address)
            if not match:
                problems.append(
                    "driver.xml's display_icons names %r, not controller://driver/%s/<a file under www/>" % (address, own)
                )
                continue
            name, rel = match.groups()
            if name != own:
                problems.append(
                    "driver.xml's display_icons names %s: the driver %s, not this package's own file name %s"
                    % (address, name, own)
                )
            parts = rel.split("/")
            if "\\" in rel or ".." in parts or "" in parts or "?" in rel or "#" in rel:
                problems.append("driver.xml's display_icons names %s, whose %r is no path under www/" % (address, rel))
                continue
            data = packed.get("www/" + rel)
            if data is None:
                problems.append("driver.xml's display_icons names %s, which is not www/%s in the package" % (address, rel))
                continue
            if len(data) < 24 or data[:8] != b"\x89PNG\r\n\x1a\n" or data[12:16] != b"IHDR":
                problems.append("www/%s, which driver.xml's display_icons names, is not a PNG file" % rel)
                continue
            width, height = struct.unpack(">II", data[16:24])
            declared = (icon.get("width"), icon.get("height"))
            if declared != (str(width), str(height)):
                problems.append(
                    "driver.xml's display_icons gives www/%s the width %s and height %s, but the PNG is %dx%d"
                    % (rel, declared[0], declared[1], width, height)
                )
if problems:
    sys.exit("%s:\n  %s" % (os.path.basename(package), "\n  ".join(problems)))
PY
}

# Stage and pack one driver; run in the background, its output into its own log.
build_driver() {
	local driver="$1" stage doc manifest name entry item
	local -a found
	stage="$stage_root/$driver"
	stage_tracked "$driver" "$stage"
	if [[ -d "$ROOT/src/common" ]]; then
		stage_tracked common "$stage/common"
	fi
	if [[ "$dev_build" == yes ]]; then
		# What common/devloop.lua checks every bundle and command against.
		# printf is a builtin, so the key is on no command line.
		(umask 077 && printf 'return "%s"\n' "$dev_key" > "$stage/common/devkey.lua")
	else
		# Release builds: no dev loop, no dev key, no development commands,
		# none of the DEV-ONLY properties and actions.
		find "$stage" -depth \( "${dev_only_find[@]}" \) -exec rm -rf -- {} +
		while IFS= read -r -d '' item; do
			awk '/<!-- DEV-ONLY BEGIN/ { skip = 1 } !skip { print } /<!-- DEV-ONLY END -->/ { skip = 0 }' \
				"$item" > "$item.release" && mv "$item.release" "$item"
		done < <(find "$stage" -name '*.xml' \( -path "$stage/driver.xml" -o -exec grep -q '<!-- DEV-ONLY BEGIN' {} \; \) -print0)
		mapfile -t found < <(find "$stage" \( "${dev_only_find[@]}" \) -printf '%P\n' | sort)
		if [[ ${#found[@]} -eq 0 ]]; then
			mapfile -t found < <(grep -rlE --include='*.lua' --include='*.xml' -e "$DEV_ONLY_MARKER" "$stage" | sort)
			if [[ ${#found[@]} -gt 0 ]]; then
				found=("a DEV-ONLY marker in ${found[0]#"$stage"/}")
			fi
		fi
		if [[ ${#found[@]} -gt 0 ]]; then
			echo "release build still carries development items in $driver (${found[0]})" >&2
			exit 1
		fi
	fi
	# The Documentation tab: rendered from the dealer manual, which carries the
	# marker at its bottom.
	doc="$stage/www/documentation.html"
	if [[ -f "$manual_md" ]]; then
		# The rendered manual is tracked, so that the Release workflow's publish job can
		# compare the packaged tab with the commit (beyond its changelog); a tracked file
		# that is not what the manual renders to fails the build.
		rendered="$(python3 -I "$ROOT/tools/manual.py" --file "$manual_md")" || exit 1
		if [[ ! -f "$doc" ]] || [[ "$rendered" != "$(cat "$doc")" ]]; then
			echo "error: src/$driver/www/documentation.html is not docs/driver-manual.md rendered; run:" >&2
			echo "  python3 tools/manual.py --file docs/driver-manual.md > src/$driver/www/documentation.html" >&2
			exit 1
		fi
	elif [[ ! -f "$doc" ]] || [[ "$(grep -c '^<!-- CHANGELOG -->$' "$doc")" == 0 ]]; then
		echo "warning: docs/driver-manual.md is missing: the Documentation tab of $driver is a placeholder" >&2
		mkdir -p "$stage/www"
		printf '%s\n' '<html><body style="font-family:sans-serif">' \
			'<h2>Documentation</h2>' \
			'<p>The manual of this driver is not part of this build.</p>' \
			'<!-- CHANGELOG -->' '</body></html>' > "$doc"
	fi
	# The changelog replaces the marker line in the staged manual only; the
	# manual keeps the marker. A manual without it fails the build.
	if [[ ! -f "$doc" ]] || [[ "$(grep -c '^<!-- CHANGELOG -->$' "$doc")" != 1 ]]; then
		echo "$doc: needs exactly one <!-- CHANGELOG --> line (docs/changelog-design.md)" >&2
		exit 1
	fi
	python3 -I - "$doc" "$changelog_html" <<'PY'
import sys
doc, fragment = sys.argv[1], sys.argv[2]
with open(doc, encoding="utf-8") as f:
    text = f.read()
with open(fragment, encoding="utf-8") as f:
    html = f.read().rstrip("\n")
with open(doc, "w", encoding="utf-8") as f:
    f.write(text.replace("<!-- CHANGELOG -->", html, 1))
PY
	# The tab as it ships, changelog included: nothing in it runs or fetches (I-7).
	if ! JOBS=1 python3 -I "$ROOT/tools/check_doc_tabs.py" "$stage"/www/*.html >"$stage.doc-tabs" 2>&1; then
		cat "$stage.doc-tabs" >&2
		exit 1
	fi
	rm -f "$stage.doc-tabs"
	# Apache 2.0 §4: the license and notice travel with every package.
	cp "$ROOT/LICENSE" "$ROOT/NOTICE" "$stage/"
	# The drivers' own copy of the version: Director's answer can be empty at a
	# device's first init, which the Hue project measured (its docs/status.md,
	# 2026-10-24).
	printf 'return "%s"\n' "$version" > "$stage/common/build_version.lua"
	# What kind of build this is (I-4): a dev build's Driver Version reads
	# "<version>-dev". The <version> itself stays the number Composer compares.
	if [[ "$dev_build" == yes ]]; then
		printf 'return "dev"\n' > "$stage/common/build_kind.lua"
	else
		printf 'return "release"\n' > "$stage/common/build_kind.lua"
	fi

	# What is packed is the stage, regular files only.
	mapfile -t found < <(find "$stage" -type l -printf '%P\n' | sort)
	if [[ ${#found[@]} -gt 0 ]]; then
		echo "build.sh: ${found[0]} in the stage of $driver is a symbolic link; a package carries regular files only" >&2
		exit 1
	fi

	# dp3 only stamps <version>/<modified> when building from a manifest, so
	# generate one listing everything staged (directories recursively).
	manifest="$stage/$driver.c4zproj"
	{
		echo "<Driver type=\"c4z\" name=\"$driver\" squishLua=\"false\">"
		echo "<Items>"
		for entry in "$stage"/*; do
			name="${entry##*/}"
			[[ "$name" == "$driver.c4zproj" ]] && continue
			if [[ -d "$entry" ]]; then
				echo "	<Item type=\"dir\" name=\"$name\" recurse=\"true\"/>"
			else
				echo "	<Item type=\"file\" name=\"$name\"/>"
			fi
		done
		echo "</Items>"
		echo "</Driver>"
	} > "$manifest"

	rm -f "$ROOT/build/$driver.c4z"
	python3 "$DP3" --driver-version "$version" --update-modified "${extra_args[@]}" \
		"$stage" "$ROOT/build" "$driver.c4zproj" >/dev/null

	if [[ ! -f "$ROOT/build/$driver.c4z" ]]; then
		echo "dp3 did not produce build/$driver.c4z" >&2
		exit 1
	fi
	if [[ "$dev_build" == yes ]]; then
		# The package carries the key: as secret as the key file.
		chmod 600 "$ROOT/build/$driver.c4z"
		check_package dev "$ROOT/build/$driver.c4z" "$stage" "$version"
		rm -f "$stage/common/devkey.lua"
		echo "built build/$driver.c4z (version $version, DEV build, carries the dev key)"
	else
		check_package release "$ROOT/build/$driver.c4z" "$stage" "$version"
		echo "built build/$driver.c4z (version $version)"
	fi
}

# One background build a driver, at most max_jobs at once. Each writes its
# output to $logs/<driver>.log and, when it ends, its exit status to
# $logs/<driver>.rc; the logs are printed in the order of DRIVERS. A
# background job ignores Ctrl-C unless told otherwise; these stop with the
# build. Once a driver has failed no other one starts (with JOBS=1 the build
# stops at the first failure, as a serial build did); the build then exits
# with the status of the first failed driver, after printing the output of
# every driver that ran.
pids=()
running() {
	local count=0 index
	for index in "${!pids[@]}"; do
		[[ -e "$logs/${DRIVERS[$index]}.rc" ]] || count=$((count + 1))
	done
	echo "$count"
}
any_failed() {
	local rc_file rc
	for rc_file in "$logs"/*.rc; do
		[[ -e "$rc_file" ]] || continue
		read -r rc <"$rc_file"
		[[ "$rc" == 0 ]] || return 0
	done
	return 1
}
for index in "${!DRIVERS[@]}"; do
	while [[ "$(running)" -ge "$max_jobs" ]]; do
		wait -n 2>/dev/null || true
	done
	if any_failed; then
		break
	fi
	driver="${DRIVERS[$index]}"
	(
		trap - INT
		trap 'echo "$?" >"$logs/$driver.rc.tmp" && mv "$logs/$driver.rc.tmp" "$logs/$driver.rc"' EXIT
		build_driver "$driver"
	) >"$logs/$driver.log" 2>&1 &
	pids[index]=$!
done
first_failure=0
for index in "${!pids[@]}"; do
	driver="${DRIVERS[$index]}"
	wait "${pids[$index]}" 2>/dev/null || true
	cat "$logs/$driver.log"
	rc=1
	if [[ -e "$logs/$driver.rc" ]]; then
		read -r rc <"$logs/$driver.rc"
	fi
	if [[ "$rc" != 0 && "$first_failure" == 0 ]]; then
		first_failure="$rc"
	fi
done
if [[ "$first_failure" != 0 ]]; then
	exit "$first_failure"
fi

# build/manifest.json: what this build is, for the release assets and for
# tools/deploy.py (docs/cicd-gitops-design.md, section 5.2). The tag is the
# exact release tag on HEAD, or null for a build between releases.
tag="$release_tag"
commit="$(git -C "$ROOT" rev-parse HEAD)"
dev_json=false
[[ "$dev_build" == yes ]] && dev_json=true
{
	echo "{"
	echo "  \"schema\": 1,"
	if [[ -n "$tag" ]]; then
		echo "  \"tag\": \"$tag\","
		echo "  \"version\": \"${tag#v}\","
	else
		echo "  \"tag\": null,"
		echo "  \"version\": null,"
	fi
	echo "  \"build\": $version,"
	echo "  \"commit\": \"$commit\","
	echo "  \"built_at\": \"$(date -u +%Y-%m-%dT%H:%M:%SZ)\","
	echo "  \"dev\": $dev_json,"
	echo "  \"packages\": {"
	last="${DRIVERS[${#DRIVERS[@]}-1]}"
	for driver in "${DRIVERS[@]}"; do
		sum="$(sha256sum "$ROOT/build/$driver.c4z" | cut -d' ' -f1)"
		bytes="$(stat -c %s "$ROOT/build/$driver.c4z")"
		sep=","
		[[ "$driver" == "$last" ]] && sep=""
		echo "    \"$driver.c4z\": {\"sha256\": \"$sum\", \"bytes\": $bytes}$sep"
	done
	echo "  }"
	echo "}"
} > "$ROOT/build/manifest.json"
python3 -I -c 'import json, sys; json.load(open(sys.argv[1]))' "$ROOT/build/manifest.json"
echo "wrote build/manifest.json (build $version${tag:+, $tag})"
