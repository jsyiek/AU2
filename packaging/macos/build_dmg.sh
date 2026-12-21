#!/bin/bash
# Wraps the PyInstaller build (dist/au2) in an AU2.app and packages it as a drag-to-Applications .dmg.
#
# Usage: packaging/macos/build_dmg.sh <version> <arch> <pyinstaller dist dir> <output dir>
#
# AU2 is a terminal application, so AU2.app is a tiny AppleScript applet that opens the bundled
# au2 executable in Terminal (via `open -a Terminal`, which needs no automation permission prompt).
set -euo pipefail

VERSION="$1"
ARCH="$2"
DIST_DIR="$3"
OUT_DIR="$4"

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
WORK_DIR="$(mktemp -d)"
STAGING="$WORK_DIR/staging"
APP="$STAGING/AU2.app"
mkdir -p "$STAGING" "$OUT_DIR"

osacompile -o "$APP" <<'APPLESCRIPT'
on run
    set launcher to POSIX path of (path to me) & "Contents/Resources/au2.command"
    do shell script "open -a Terminal " & quoted form of launcher
end run
APPLESCRIPT

# the actual application, plus a .command script that Terminal runs
cp -R "$DIST_DIR/au2" "$APP/Contents/Resources/au2"
cat > "$APP/Contents/Resources/au2.command" <<'COMMAND'
#!/bin/bash
clear
"$(dirname "$0")/au2/au2"
COMMAND
chmod +x "$APP/Contents/Resources/au2.command"

if [ -f "$SCRIPT_DIR/../au2.icns" ]; then
    cp "$SCRIPT_DIR/../au2.icns" "$APP/Contents/Resources/applet.icns"
fi

PLIST="$APP/Contents/Info.plist"
plutil -replace CFBundleIdentifier -string "io.github.jsyiek.au2" "$PLIST"
plutil -replace CFBundleName -string "AU2" "$PLIST"
plutil -replace CFBundleDisplayName -string "AU2" "$PLIST"
plutil -replace CFBundleShortVersionString -string "$VERSION" "$PLIST"
plutil -replace CFBundleVersion -string "$VERSION" "$PLIST"
plutil -replace NSHumanReadableCopyright -string "Licensed under the GNU GPL v3" "$PLIST"

# Adding files to the applet invalidates the signature osacompile gave it, so re-sign (ad hoc).
# Replace "-" with a Developer ID identity (and notarise) to avoid Gatekeeper warnings.
codesign --force --deep --sign - "$APP"
codesign --verify --deep --strict "$APP"

cp "$SCRIPT_DIR/../../LICENSE" "$STAGING/LICENSE.txt"
ln -s /Applications "$STAGING/Applications"

DMG="$OUT_DIR/AU2-$VERSION-macos-$ARCH.dmg"
hdiutil create -volname "AU2 $VERSION" -srcfolder "$STAGING" -ov -format UDZO "$DMG"
rm -rf "$WORK_DIR"
echo "Built $DMG"
