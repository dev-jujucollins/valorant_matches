#!/bin/bash
# Build a local, ad-hoc signed AppKit companion using this checkout's vct.
set -euo pipefail
cd "$(dirname "$0")/.."
cli="$(uv run --locked python -c 'from pathlib import Path; import sys; print(Path(sys.executable).parent / "vct")')"
test -x "$cli"
bundle="$PWD/dist/VCT.app"
contents="$bundle/Contents"
mkdir -p "$contents/MacOS" "$PWD/build/swift-modules"
swiftc -O -swift-version 5 -module-cache-path "$PWD/build/swift-modules" \
    -framework AppKit macos/main.swift -o "$contents/MacOS/VCT"
plist="$contents/Info.plist"
plutil -create xml1 "$plist"
plutil -insert CFBundleName -string VCT "$plist"
plutil -insert CFBundleDisplayName -string "VCT Matches" "$plist"
plutil -insert CFBundleExecutable -string VCT "$plist"
plutil -insert CFBundleIdentifier -string dev.jujucollins.valorant-matches.menu "$plist"
plutil -insert CFBundlePackageType -string APPL "$plist"
plutil -insert CFBundleShortVersionString -string "2.0.0" "$plist"
plutil -insert CFBundleVersion -string 2 "$plist"
plutil -insert LSUIElement -bool true "$plist"
plutil -insert VCTExecutable -string "$cli" "$plist"
plutil -lint "$plist"
codesign --force --sign - "$bundle"
codesign --verify --strict "$bundle"
VALORANT_MATCHES_HOME="$PWD/build/cli-smoke" "$contents/MacOS/VCT" --check-cli
echo "Built $bundle"
