#!/bin/bash
# Build ApolloSubtitles.app — a macOS bundle that opens the dashboard on
# double-click and also serves as the `apollosubtitles` CLI.
#
#   ./packaging/build_app.sh
#
# Env overrides:
#   PYTHON=/opt/homebrew/bin/python3.14   interpreter used for the build
#   BUILD_VENV=/tmp/sa-build              where to put the build venv
#   BUNDLE_AUTOSUBS=0                     build without the embedded AutoSubs CLI (~136 MB smaller)
#   SIGN_IDENTITY="Developer ID Application: ..."  sign with a real identity for notarization
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

PY="${PYTHON:-python3.14}"
VENV="${BUILD_VENV:-$ROOT/.build-venv}"

echo ">> interpreter: $PY"
"$PY" -c 'import sys; assert sys.version_info >= (3, 10), sys.version; print(">> python", sys.version.split()[0])'

if [ ! -d "$VENV" ]; then
  "$PY" -m venv "$VENV"
fi
"$VENV/bin/python" -m pip install --upgrade pip >/dev/null
"$VENV/bin/python" -m pip install -r "$ROOT/packaging/requirements-build.txt"

# Build the typed workspace frontend into the Python package's static assets.
if command -v npm >/dev/null 2>&1; then
  if [ ! -d "$ROOT/node_modules" ] && [ -f "$ROOT/package-lock.json" ]; then
    echo ">> installing workspace frontend dependencies"
    (cd "$ROOT" && npm ci)
  fi
  echo ">> building workspace frontend"
  (cd "$ROOT" && npm run build:workspace)
elif [ ! -f "$ROOT/apollosubtitles/ui/static/workspace/index.html" ]; then
  echo "error: npm is required to build the workspace frontend (or commit prebuilt assets)" >&2
  exit 1
fi

rm -rf "$ROOT/build" "$ROOT/dist"
"$VENV/bin/pyinstaller" "$ROOT/packaging/ApolloSubtitles.spec" \
  --distpath "$ROOT/dist" --workpath "$ROOT/build" --noconfirm

APP="$ROOT/dist/ApolloSubtitles.app"
# NB: macOS filesystems are case-insensitive, so this wrapper must NOT be
# named "apollosubtitles" — that would overwrite "ApolloSubtitles" (the real binary).
WRAP="$APP/Contents/MacOS/apollosubtitles-cli"
cat > "$WRAP" <<'SH'
#!/bin/bash
exec "$(cd "$(dirname "$0")" && pwd)/ApolloSubtitles" "$@"
SH
chmod +x "$WRAP"

if [ "${BUNDLE_AUTOSUBS:-1}" != "0" ]; then
  "$ROOT/packaging/fetch_autosubs.sh"
  SRC="$ROOT/.cache/autosubs/AutoSubs.app/Contents/MacOS"
  RES="$APP/Contents/Resources"
  BIN="$RES/bin"
  mkdir -p "$BIN"
  # Embed just the CLI (+ ffmpeg sidecar), not the whole AutoSubs GUI app.
  cp -f "$SRC/autosubs" "$BIN/autosubs"; chmod +x "$BIN/autosubs"
  if [ -f "$SRC/ffmpeg" ]; then
    cp -f "$SRC/ffmpeg" "$BIN/ffmpeg"; chmod +x "$BIN/ffmpeg"
  fi
  # Redistribution requires the MIT notices for the bundled components.
  cp -f "$ROOT/packaging/AutoSubs-LICENSE" "$RES/AutoSubs-LICENSE.txt"
  cp -f "$ROOT/LICENSE" "$RES/LICENSE.txt"
  cp -f "$ROOT/NOTICE" "$RES/NOTICE.txt"
  echo ">> bundled AutoSubs CLI ($(du -sh "$BIN" | cut -f1)); models download on first use"
  echo "   NOTE: MMS forced-alignment weights are CC BY-NC 4.0 (non-commercial) and are not bundled."
fi

# Adding the CLI wrapper (and any bundled files) invalidates the signature
# PyInstaller wrote. Re-sign the whole bundle; with SIGN_IDENTITY this is the
# Developer ID / hardened-runtime signature Gatekeeper and notarization need.
if [ -n "${SIGN_IDENTITY:-}" ]; then
  command -v codesign >/dev/null 2>&1 || {
    echo "error: codesign not found; install Xcode command line tools" >&2
    exit 1
  }
  echo ">> signing with: $SIGN_IDENTITY"
  if [ -d "$APP/Contents/Resources/bin" ]; then
    for bin in "$APP"/Contents/Resources/bin/*; do
      [ -f "$bin" ] || continue
      codesign --force --options runtime --timestamp \
        --sign "$SIGN_IDENTITY" "$bin"
    done
  fi
  codesign --force --deep --options runtime --timestamp \
    --entitlements "$ROOT/packaging/entitlements.plist" \
    --sign "$SIGN_IDENTITY" "$APP"
  codesign --verify --deep --strict --verbose=2 "$APP"
  echo ">> signed and verified: $APP"
elif command -v codesign >/dev/null 2>&1; then
  codesign --force --deep --sign - "$APP" \
    && echo ">> re-signed (ad-hoc) so the bundle is not reported as damaged" \
    || echo ">> WARN: ad-hoc codesign failed; macOS may report the app as damaged"
else
  echo ">> WARN: codesign not found; install Xcode command line tools to re-sign"
fi

echo ">> built: $APP"
echo ">> GUI:  open \"$APP\""
echo ">> CLI:  \"$WRAP\" --version"
echo ">> or:   ln -sf \"$WRAP\" /usr/local/bin/apollosubtitles"
