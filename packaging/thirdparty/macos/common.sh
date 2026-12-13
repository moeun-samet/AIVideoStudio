# macOS settings for the native builds (build_libmpv.sh, build_ffmpeg_cli.sh); sourced, not run.
# Expects $1/$2 of the calling script: work dir and out dir. The helpers are ../common.sh.

HERE="$(cd "$(dirname "$0")" && pwd)"
THIRDPARTY="$(dirname "$HERE")"
WORK="$(mkdir -p "${1:-build/thirdparty-macos}" && cd "${1:-build/thirdparty-macos}" && pwd)"
OUT="$(mkdir -p "${2:-$WORK/out}" && cd "${2:-$WORK/out}" && pwd)"
PY="${PYTHON:-python3}"
PY_BIN="$(dirname "$("$PY" -c 'import sys; print(sys.executable)')")"
export PATH="$PY_BIN:$PATH"                       # meson, ninja and pkg-config from that python

export MACOSX_DEPLOYMENT_TARGET=12.0
ARCH=arm64
PREFIX="$WORK/prefix"
SRC="$WORK/src"
BUILD="$WORK/build"
JOBS="$(sysctl -n hw.ncpu)"
MINFLAGS="-mmacosx-version-min=$MACOSX_DEPLOYMENT_TARGET -arch $ARCH"
export PKG_CONFIG_LIBDIR="$PREFIX/lib/pkgconfig"
unset PKG_CONFIG_PATH
export CFLAGS="$MINFLAGS" CXXFLAGS="$MINFLAGS" LDFLAGS="$MINFLAGS"
mkdir -p "$PREFIX" "$SRC" "$BUILD"

source "$THIRDPARTY/common.sh"
