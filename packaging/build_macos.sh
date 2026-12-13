#!/usr/bin/env bash
# Build "dist/AI Video Studio.app" in a clean virtualenv, then smoke-test it.
#
#   bash packaging/build_macos.sh
#
# Env:
#   PYTHON=/path/to/python3.12   interpreter for the build venv (default: python.org 3.12,
#                                 else `uv python find --system 3.12`, else python3.12 on PATH)
#   BUILD_VENV=.venv-build       where the clean build venv is created
#   SKIP_VENV=1                  reuse BUILD_VENV as-is (faster local rebuilds)
#   SKIP_DMG=1                   stop after the signed .app
#   NO_QT=1                      leave the Qt editor (PySide6 + libmpv) out
#   AIVS_LIBMPV_DIR=...          use this libmpv build instead of build/thirdparty-macos
#   AIVS_FFMPEG_CLI=...          use this FFmpeg program instead of build/thirdparty-macos
#
# On Apple Silicon the app bundles the Qt editor (beta) with our own LGPL libmpv, built from
# packaging/thirdparty when build/thirdparty-macos/out has none yet (about 10 minutes, once).
# Intel builds leave the editor out: the beta's libmpv is arm64 only (plan 5.5).
# Apple Silicon builds also ship our own FFmpeg program (tools/ffmpeg, GPL, P1-1c), built the
# same way; Intel builds keep the imageio-ffmpeg binary.
#   MAC_CODESIGN_IDENTITY, APPLE_* see packaging/macos/sign_and_notarize.sh
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
BUILD_VENV="${BUILD_VENV:-.venv-build}"

if [[ "$(uname -s)" != "Darwin" ]]; then
  echo "This script builds the macOS app; run it on macOS." >&2
  exit 1
fi

# ------------------------------------------------------------------ interpreter
if [[ -z "${PYTHON:-}" ]]; then
  if [[ -x /Library/Frameworks/Python.framework/Versions/3.12/bin/python3.12 ]]; then
    PYTHON=/Library/Frameworks/Python.framework/Versions/3.12/bin/python3.12
  elif command -v uv >/dev/null 2>&1 && uv python find --system 3.12 >/dev/null 2>&1; then
    PYTHON="$(uv python find --system 3.12)"
  else
    PYTHON="$(command -v python3.12 || true)"
  fi
fi
# Accept bare command names (PYTHON=python3) as well as paths
if [[ -n "$PYTHON" && "$PYTHON" != */* ]]; then
  PYTHON="$(command -v "$PYTHON" || true)"
fi
if [[ -z "$PYTHON" || ! -x "$PYTHON" ]]; then
  echo "No Python 3.12 found. Install python.org Python 3.12 (universal2) or set PYTHON=..." >&2
  exit 1
fi
PY_REAL="$("$PYTHON" -c 'import sys; print(sys.base_prefix)')"
echo "==> Build interpreter: $PYTHON ($("$PYTHON" -V 2>&1), prefix $PY_REAL)"
case "$PY_REAL" in
  /Library/Frameworks/Python.framework/*) ;;
  */uv/python/*|*/opt/homebrew/*|*/usr/local/Cellar/*)
    echo "WARNING: this is not a python.org build (uv/Homebrew). The app will work on this"
    echo "         Mac's architecture only, and bundles that Python's own Tcl/Tk."
    echo "         Release builds should use python.org 3.12 universal2 (CI does)." ;;
esac

QT=1
if [[ "${NO_QT:-0}" == "1" || "$(uname -m)" != "arm64" ]]; then
  QT=0
  echo "==> Qt editor: left out ($([[ "${NO_QT:-0}" == "1" ]] && echo NO_QT=1 || echo "not arm64"))"
fi
REQS=(-r requirements.txt -r requirements-build.txt)
# pytest-qt for the Qt tests; it only loads when a Qt binding is installed
[[ "$QT" == "1" ]] && REQS+=(-r requirements-qt.txt pytest-qt==4.5.0)

# ------------------------------------------------------------------ clean venv
if [[ "${SKIP_VENV:-0}" != "1" ]]; then
  echo "==> Creating clean build venv: $BUILD_VENV"
  rm -rf "$BUILD_VENV"
  if command -v uv >/dev/null 2>&1; then
    uv venv --quiet --python "$PYTHON" "$BUILD_VENV"
    uv pip install --quiet --python "$BUILD_VENV/bin/python" "${REQS[@]}"
  else
    "$PYTHON" -m venv "$BUILD_VENV"
    "$BUILD_VENV/bin/python" -m pip install --quiet --upgrade pip
    "$BUILD_VENV/bin/python" -m pip install --quiet "${REQS[@]}"
  fi
fi
VPY="$BUILD_VENV/bin/python"

# ------------------------------------------------------------------ native (packaging/thirdparty)
native_build() {          # native_build <script>: build into build/thirdparty-macos
  NATIVE_VENV="$ROOT/build/native-tools-venv"
  if [[ ! -x "$NATIVE_VENV/bin/python" ]]; then
    "$PYTHON" -m venv "$NATIVE_VENV"
    "$NATIVE_VENV/bin/python" -m pip install --quiet -r packaging/thirdparty/requirements-build.txt
  fi
  PYTHON="$NATIVE_VENV/bin/python" bash "packaging/thirdparty/macos/$1" "$ROOT/build/thirdparty-macos"
}
if [[ "$QT" == "1" ]]; then
  export AIVS_LIBMPV_DIR="${AIVS_LIBMPV_DIR:-$ROOT/build/thirdparty-macos/out/lib}"
  if [[ ! -f "$AIVS_LIBMPV_DIR/libmpv.2.dylib" ]]; then
    echo "==> Building libmpv (packaging/thirdparty)"
    native_build build_libmpv.sh
    AIVS_LIBMPV_DIR="$ROOT/build/thirdparty-macos/out/lib"
  fi
  echo "==> libmpv licence gate: $AIVS_LIBMPV_DIR"
  "$VPY" packaging/thirdparty/check_native.py "$AIVS_LIBMPV_DIR"
fi
if [[ "$(uname -m)" == "arm64" ]]; then
  export AIVS_FFMPEG_CLI="${AIVS_FFMPEG_CLI:-$ROOT/build/thirdparty-macos/out/tools/ffmpeg}"
  if [[ ! -x "$AIVS_FFMPEG_CLI" ]]; then
    echo "==> Building the FFmpeg program (packaging/thirdparty)"
    native_build build_ffmpeg_cli.sh
    AIVS_FFMPEG_CLI="$ROOT/build/thirdparty-macos/out/tools/ffmpeg"
  fi
  echo "==> FFmpeg program gate: $AIVS_FFMPEG_CLI"
  "$VPY" packaging/thirdparty/check_native.py --cli "$AIVS_FFMPEG_CLI"
fi

echo "==> Unit tests"
"$VPY" -m pytest -q tests

echo "==> Icons"
"$VPY" packaging/make_icons.py

echo "==> uv (Voice Clone engine installer)"
"$VPY" packaging/fetch_uv.py

rm -rf build/pyinstaller build/licenses dist          # keeps build/thirdparty-macos (libmpv)
echo "==> Third-party notices + licence check"
"$VPY" packaging/make_notices.py --check

echo "==> PyInstaller"
"$VPY" -m PyInstaller --noconfirm --clean --log-level WARN \
  --distpath dist --workpath build/pyinstaller packaging/AIVideoStudio.spec

APP="dist/AI Video Studio.app"
BIN="$APP/Contents/MacOS/AIVideoStudio"
[[ -x "$BIN" ]] || { echo "Build failed: $BIN not found" >&2; exit 1; }

echo "==> Secrets check"
LEAKS="$(find dist \( -name config.json -o -name voice_profiles.json -o -name projects.json -o -name '.env*' \) -print)"
if [[ -n "$LEAKS" ]]; then
  echo "ERROR: user data/secrets found in bundle:" >&2
  echo "$LEAKS" >&2
  exit 1
fi

echo "==> Smoke test (frozen)"
"$BIN" --smoke-test --smoke-out "$ROOT/build/smoke_test.json" > /dev/null || { cat build/smoke_test.json; echo "Smoke test FAILED" >&2; exit 1; }
"$VPY" - <<'PY'
import json
r = json.load(open("build/smoke_test.json"))
print(f"    ok={r['ok']} version={r['version']} frozen={r['frozen']} modules={r['modules']['checked']} "
      f"ui_font={r['ui_font']!r} encoder={r['encoder']['codec']}")
print(f"    ffmpeg={r['ffmpeg']['path']} own_build={r['ffmpeg'].get('own_build')} "
      f"khmer_pixels={r['ffmpeg'].get('khmer_pixels')}")
lm = r.get("libmpv")
print(f"    qt_editor={r.get('qt_editor')} libmpv=" + (lm if isinstance(lm, str) else
      f"{lm.get('mpv_version')} ffmpeg {lm.get('ffmpeg_version')} {lm.get('ffmpeg_licence')}"))
PY

# Sign the app (ad-hoc unless MAC_CODESIGN_IDENTITY is set; notarizes when Apple creds exist),
# re-run the smoke test on the signed app, then build the DMG (SKIP_DMG=1 to stop here).
bash packaging/macos/sign_and_notarize.sh "$APP"
"$BIN" --smoke-test --smoke-out "$ROOT/build/smoke_test_signed.json" > /dev/null || { cat build/smoke_test_signed.json; echo "Smoke test FAILED after signing" >&2; exit 1; }
echo "==> Smoke test after signing: ok"

SIZE="$(du -sh "$APP" | cut -f1)"
echo "==> App: $APP ($SIZE)"

if [[ "${SKIP_DMG:-0}" != "1" ]]; then
  bash packaging/macos/make_dmg.sh "$APP"
fi
