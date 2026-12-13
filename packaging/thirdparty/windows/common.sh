# Windows settings for the native builds; sourced, not run. Runs in an MSYS2 UCRT64 shell
# (gcc, meson, ninja, pkgconf, nasm and python from MSYS2; see the workflow for the list).
# Expects $1/$2 of the calling script: work dir and out dir. The helpers are ../common.sh.

HERE="$(cd "$(dirname "$0")" && pwd)"
THIRDPARTY="$(dirname "$HERE")"
WORK="$(mkdir -p "${1:-build/thirdparty-windows}" && cd "${1:-build/thirdparty-windows}" && pwd)"
OUT="$(mkdir -p "${2:-$WORK/out}" && cd "${2:-$WORK/out}" && pwd)"
PY="${PYTHON:-python}"

if [ "${MSYSTEM:-}" != "UCRT64" ]; then
  echo "error: run this in an MSYS2 UCRT64 shell (MSYSTEM=$MSYSTEM)" >&2
  exit 1
fi
PREFIX="$WORK/prefix"
SRC="$WORK/src"
BUILD="$WORK/build"
JOBS="$(nproc)"
export PKG_CONFIG_LIBDIR="$PREFIX/lib/pkgconfig"
unset PKG_CONFIG_PATH
# The C/C++ runtimes go into each DLL, so the build ships no MinGW runtime DLLs.
export CFLAGS="-O2" CXXFLAGS="-O2" LDFLAGS="-static-libgcc -static-libstdc++"
mkdir -p "$PREFIX" "$SRC" "$BUILD"

source "$THIRDPARTY/common.sh"

# zlib, static, with a pkg-config file (its own Makefile.gcc writes none)
build_zlib() {
  want zlib || return 0
  echo "== build zlib"
  rm -rf "$BUILD/zlib" && cp -r "$SRC/zlib" "$BUILD/zlib"
  make -C "$BUILD/zlib" -f win32/Makefile.gcc -j "$JOBS" libz.a
  mkdir -p "$PREFIX/lib/pkgconfig" "$PREFIX/include"
  cp "$BUILD/zlib/libz.a" "$PREFIX/lib/"
  cp "$BUILD/zlib/zlib.h" "$BUILD/zlib/zconf.h" "$PREFIX/include/"
  local version; version="$(pin zlib tag)"; version="${version#v}"
  cat > "$PREFIX/lib/pkgconfig/zlib.pc" <<PC
prefix=$PREFIX
libdir=\${prefix}/lib
includedir=\${prefix}/include
Name: zlib
Description: zlib compression library
Version: $version
Libs: -L\${libdir} -lz
Cflags: -I\${includedir}
PC
}
