#!/usr/bin/env bash
# Sign (and, with credentials, notarize + staple) a macOS .app or .dmg.
#
#   bash packaging/macos/sign_and_notarize.sh "dist/AI Video Studio.app"
#   bash packaging/macos/sign_and_notarize.sh dist/AIVideoStudio-1.0.0-arm64.dmg
#
# Env (all optional; without MAC_CODESIGN_IDENTITY the target is ad-hoc signed):
#   MAC_CODESIGN_IDENTITY   e.g. "Developer ID Application: Name (TEAMID)"
#   Notarization, either:
#     APPLE_ID + APPLE_TEAM_ID + APPLE_APP_PASSWORD      (app-specific password)
#   or
#     APPLE_API_KEY_PATH + APPLE_API_KEY_ID + APPLE_API_ISSUER   (App Store Connect API key)
set -euo pipefail

TARGET="${1:?usage: sign_and_notarize.sh <path to .app or .dmg>}"
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ENTITLEMENTS="$HERE/entitlements.plist"
IDENTITY="${MAC_CODESIGN_IDENTITY:-}"
[[ -e "$TARGET" ]] || { echo "Not found: $TARGET" >&2; exit 1; }

have_notary_creds() {
  [[ -n "${APPLE_ID:-}" && -n "${APPLE_TEAM_ID:-}" && -n "${APPLE_APP_PASSWORD:-}" ]] ||
  [[ -n "${APPLE_API_KEY_PATH:-}" && -n "${APPLE_API_KEY_ID:-}" && -n "${APPLE_API_ISSUER:-}" ]]
}

notarize() {  # $1 = file to submit (.zip or .dmg)
  local args=()
  if [[ -n "${APPLE_API_KEY_PATH:-}" ]]; then
    args=(--key "$APPLE_API_KEY_PATH" --key-id "$APPLE_API_KEY_ID" --issuer "$APPLE_API_ISSUER")
  else
    args=(--apple-id "$APPLE_ID" --team-id "$APPLE_TEAM_ID" --password "$APPLE_APP_PASSWORD")
  fi
  echo "    notarytool submit $(basename "$1") (waits for Apple)..."
  local out
  out="$(xcrun notarytool submit "$1" "${args[@]}" --wait --output-format json)" || true
  echo "$out"
  if ! grep -q '"status" *: *"Accepted"' <<<"$out"; then
    local id
    id="$(sed -n 's/.*"id" *: *"\([^"]*\)".*/\1/p' <<<"$out" | head -1)"
    [[ -n "$id" ]] && xcrun notarytool log "$id" "${args[@]}" || true
    echo "Notarization FAILED for $1" >&2
    exit 1
  fi
}

# ------------------------------------------------------------------ ad-hoc
if [[ -z "$IDENTITY" ]]; then
  echo "==> Ad-hoc signing $(basename "$TARGET") (no MAC_CODESIGN_IDENTITY)"
  codesign --force --deep -s - "$TARGET"
  codesign --verify --deep --strict "$TARGET"
  cat <<'MSG'
    Ad-hoc signed: runs on this Mac. On other Macs Gatekeeper will block the first launch.
    Testers: right-click the app > Open > Open, or run:
        xattr -cr "/Applications/AI Video Studio.app"
MSG
  exit 0
fi

# ------------------------------------------------------------------ Developer ID
if [[ "$TARGET" == *.dmg ]]; then
  echo "==> Signing DMG with: $IDENTITY"
  codesign --force --timestamp -s "$IDENTITY" "$TARGET"
  if have_notary_creds; then
    notarize "$TARGET"
    xcrun stapler staple "$TARGET"
    spctl -a -t open --context context:primary-signature -vv "$TARGET"
  else
    echo "    No notarization credentials: DMG signed but not notarized."
  fi
  exit 0
fi

APP="$TARGET"
echo "==> Signing inner binaries of $(basename "$APP") with: $IDENTITY"
# Inside-out: every Mach-O (dylibs, .so, ffmpeg, Python) before the bundle itself.
count=0
while IFS= read -r -d '' f; do
  if file -b "$f" | grep -q "Mach-O"; then
    codesign --force --timestamp --options runtime --entitlements "$ENTITLEMENTS" -s "$IDENTITY" "$f"
    count=$((count + 1))
  fi
done < <(find "$APP/Contents" -type f ! -path "*/Contents/MacOS/*" -print0)
echo "    signed $count inner Mach-O files"

echo "==> Signing app bundle"
codesign --force --timestamp --options runtime --entitlements "$ENTITLEMENTS" -s "$IDENTITY" "$APP"
codesign --verify --deep --strict --verbose=2 "$APP"

if have_notary_creds; then
  echo "==> Notarizing app"
  ZIP="$(mktemp -d)/app.zip"
  ditto -c -k --keepParent "$APP" "$ZIP"
  notarize "$ZIP"
  xcrun stapler staple "$APP"
  spctl -a -t exec -vv "$APP"
else
  echo "    No notarization credentials (APPLE_ID/APPLE_TEAM_ID/APPLE_APP_PASSWORD or API key): signed only."
fi
