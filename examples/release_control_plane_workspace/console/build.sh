#!/bin/bash
set -euo pipefail
umask 077
output="${1:-build}"
mkdir -p "$output"
output=$(cd "$output" && pwd -P)
cd "$(dirname "$0")"
source ./toolchain.sh
target="$output/Nebula Console.app"
if [[ -e "$target" || -L "$target" ]]; then
  echo "Choose a new output directory. The application already exists." >&2
  exit 1
fi
work=$(mktemp -d "$output/.console.XXXXXXXX")
trap 'rm -rf "$work"' EXIT
contents="$work/Nebula Console.app/Contents"
mkdir -p "$contents/MacOS" "$contents/Resources" "$work/AppIcon.iconset"
"${swift[@]}" -O "${sources[@]}" Sources/NebulaConsole.swift -o "$contents/MacOS/NebulaConsole"
"${swift[@]}" Sources/Activity.swift Sources/Theme.swift Icon.swift -o "$work/icon"
"$work/icon" "$work/AppIcon.iconset"
xcrun iconutil -c icns "$work/AppIcon.iconset" -o "$contents/Resources/AppIcon.icns"
plutil -lint Info.plist
cp Info.plist "$contents/"
cp "$sample" "$contents/Resources/Sample.json"
for scenario in systemd sqlite supervisor-start supervisor-manager supervisor-halt; do
  cp "$(dirname "$sample")/$scenario.json" "$contents/Resources/"
done
codesign --sign - --timestamp=none "$work/Nebula Console.app"
codesign --verify --strict "$work/Nebula Console.app"
mv "$work/Nebula Console.app" "$target"
printf '%s\n' "$target"
