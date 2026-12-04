#!/usr/bin/env bash
# Build build/xbox_series_x.c4z with Control4's dp3 packager.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
DP3="${DP3:-$HOME/c4-tools/drivers-driverpackager/dp3/driverpackager.py}"
driver=xbox_series_x
stage="$(mktemp -d)"; trap 'rm -rf "$stage"' EXIT
cp -r "$ROOT/src/$driver/." "$stage/"
version="$(git -C "$ROOT" rev-list --count HEAD 2>/dev/null || echo 1)"
{
	echo "<Driver type=\"c4z\" name=\"$driver\" squishLua=\"false\">"
	echo "<Items>"
	for entry in "$stage"/*; do
		name="${entry##*/}"
		if [[ -d "$entry" ]]; then echo "	<Item type=\"dir\" name=\"$name\" recurse=\"true\"/>"
		else echo "	<Item type=\"file\" name=\"$name\"/>"; fi
	done
	echo "</Items>"
	echo "</Driver>"
} > "$stage/$driver.c4zproj"
mkdir -p "$ROOT/build"; rm -f "$ROOT/build/$driver.c4z"
python3 "$DP3" --driver-version "$version" --update-modified "$stage" "$ROOT/build" "$driver.c4zproj" >/dev/null
unzip -l "$ROOT/build/$driver.c4z" | grep -q "$driver.c4zproj" && { echo "c4zproj leaked into package" >&2; exit 1; } || true
sha256sum "$ROOT/build/$driver.c4z"
