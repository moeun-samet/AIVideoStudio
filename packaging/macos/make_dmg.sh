#!/usr/bin/env bash
# Package "dist/AI Video Studio.app" into dist/AIVideoStudio-<version>-<arch>.dmg
# (drag-to-Applications layout), then sign/notarize it via sign_and_notarize.sh.
#
#   bash packaging/macos/make_dmg.sh ["dist/AI Video Studio.app"]
#
# Uses create-dmg (brew install create-dmg) when present, else plain hdiutil.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
APP="${1:-$ROOT/dist/AI Video Studio.app}"
[[ -d "$APP" ]] || { echo "App not found: $APP" >&2; exit 1; }

VERSION="$(/usr/libexec/PlistBuddy -c 'Print :CFBundleShortVersionString' "$APP/Contents/Info.plist")"
ARCHS="$(lipo -archs "$APP/Contents/MacOS/AIVideoStudio")"
case "$ARCHS" in
  *x86_64*arm64*|*arm64*x86_64*) ARCH="universal" ;;
  *arm64*) ARCH="arm64" ;;
  *) ARCH="x86_64" ;;
esac
VOLNAME="AI Video Studio"
DMG="$ROOT/dist/AIVideoStudio-$VERSION-$ARCH.dmg"
rm -f "$DMG"

echo "==> Building $(basename "$DMG")"
if command -v create-dmg >/dev/null 2>&1; then
  create-dmg \
    --volname "$VOLNAME" \
    --volicon "$APP/Contents/Resources/app.icns" \
    --window-size 560 340 \
    --icon-size 112 \
    --icon "$(basename "$APP")" 140 160 \
    --app-drop-link 420 160 \
    --hide-extension "$(basename "$APP")" \
    --no-internet-enable \
    "$DMG" "$APP"
else
  STAGE="$(mktemp -d)"
  trap 'rm -rf "$STAGE"' EXIT
  ditto "$APP" "$STAGE/$(basename "$APP")"
  ln -s /Applications "$STAGE/Applications"
  hdiutil create -quiet -volname "$VOLNAME" -srcfolder "$STAGE" -ov -fs HFS+ -format UDZO "$DMG"
fi
hdiutil verify -quiet "$DMG"

bash "$ROOT/packaging/macos/sign_and_notarize.sh" "$DMG"

SIZE="$(du -h "$DMG" | cut -f1)"
SHA="$(shasum -a 256 "$DMG" | cut -d' ' -f1)"
echo "==> DMG: $DMG ($SIZE)"
echo "    sha256 $SHA"
