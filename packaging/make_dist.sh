#!/bin/bash
# Build ApolloSubtitles.app and package it for a GitHub release:
#   dist/ApolloSubtitles-<ver>.dmg              drag-to-Applications installer
#   dist/ApolloSubtitles-<ver>-macos-<arch>.zip the .app on its own
#
#   ./packaging/make_dist.sh
#
# Signing and notarization are opt-in via env, and are enabled in the release
# workflow when GitHub secrets are configured:
#   SIGN_IDENTITY="Developer ID Application: Name (TEAMID)"
#   NOTARIZE=1
# Notarization credentials (either Apple ID or App Store Connect API key):
#   APPLE_ID, APPLE_APP_SPECIFIC_PASSWORD, APPLE_TEAM_ID
#   APPLE_API_KEY_PATH, APPLE_API_KEY_ID, APPLE_API_ISSUER_ID
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

VER="$(grep -m1 '^version = ' pyproject.toml | cut -d'"' -f2)"
ARCH="$(uname -m)"

if [ "${NOTARIZE:-0}" = "1" ] && [ -z "${SIGN_IDENTITY:-}" ]; then
  echo "error: NOTARIZE=1 requires SIGN_IDENTITY" >&2
  exit 1
fi

./packaging/build_app.sh

APP="$ROOT/dist/ApolloSubtitles.app"
TMPDIR="$(mktemp -d)"
trap 'rm -rf "$TMPDIR"' EXIT

notary_args() {
  if [ -n "${APPLE_API_KEY_PATH:-}" ]; then
    : "${APPLE_API_KEY_ID:?APPLE_API_KEY_ID is required with APPLE_API_KEY_PATH}"
    : "${APPLE_API_ISSUER_ID:?APPLE_API_ISSUER_ID is required with APPLE_API_KEY_PATH}"
    NOTARY_ARGS=(--key "$APPLE_API_KEY_PATH" \
                 --key-id "$APPLE_API_KEY_ID" \
                 --issuer "$APPLE_API_ISSUER_ID")
  else
    : "${APPLE_ID:?APPLE_ID or APPLE_API_KEY_PATH is required for notarization}"
    : "${APPLE_APP_SPECIFIC_PASSWORD:?APPLE_APP_SPECIFIC_PASSWORD is required for notarization}"
    : "${APPLE_TEAM_ID:?APPLE_TEAM_ID is required for notarization}"
    NOTARY_ARGS=(--apple-id "$APPLE_ID" \
                 --password "$APPLE_APP_SPECIFIC_PASSWORD" \
                 --team-id "$APPLE_TEAM_ID")
  fi
}

notarize_and_staple() {
  local target="$1" kind="$2" submit="$target" out="$TMPDIR/notary.log"
  if [ "$kind" = "app" ]; then
    submit="$TMPDIR/ApolloSubtitles-notarize.zip"
    ditto -c -k --sequesterRsrc --keepParent "$target" "$submit"
  fi
  echo ">> notarizing $(basename "$target") (this can take a few minutes)"
  if ! xcrun notarytool submit "$submit" --wait "${NOTARY_ARGS[@]}" >"$out" 2>&1; then
    cat "$out"
    return 1
  fi
  cat "$out"
  if ! grep -q "status: Accepted" "$out"; then
    echo "error: notarization rejected $(basename "$target")" >&2
    return 1
  fi
  xcrun stapler staple "$target"
  xcrun stapler validate "$target"
}

if [ "${NOTARIZE:-0}" = "1" ]; then
  notary_args
  # Staple the app before packaging so the .app and .zip work offline too.
  notarize_and_staple "$APP" app
fi

# DMG staging folder: the app plus an Applications shortcut to drag onto.
STAGE="$ROOT/build/dmg"
rm -rf "$STAGE"
mkdir -p "$STAGE"
cp -R "$APP" "$STAGE/"
ln -s /Applications "$STAGE/Applications"

DMG="$ROOT/dist/ApolloSubtitles-$VER.dmg"
rm -f "$DMG"
hdiutil create -volname "ApolloSubtitles" -srcfolder "$STAGE" -ov -format UDZO "$DMG" >/dev/null

if [ -n "${SIGN_IDENTITY:-}" ]; then
  codesign --force --timestamp --sign "$SIGN_IDENTITY" "$DMG"
fi

if [ "${NOTARIZE:-0}" = "1" ]; then
  notarize_and_staple "$DMG" dmg
fi

ZIP="$ROOT/dist/ApolloSubtitles-$VER-macos-$ARCH.zip"
rm -f "$ZIP"
ditto -c -k --sequesterRsrc --keepParent "$APP" "$ZIP"

echo ">> dmg: $DMG"
echo ">> zip: $ZIP"
