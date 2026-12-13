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
mkdir -p "$PREFIX" "$SRC" "$BUILD"
# The C/C++ runtimes go into each DLL, so the build ships no MinGW runtime DLLs. MSYS2's gcc
# uses the POSIX thread model, so that runtime calls winpthreads: a folder with only its
# static archives comes first in the library search path, and no DLL needs
# libwinpthread-1.dll. (A path gcc understands: meson and configure call it directly.)
RUNTIME="$WORK/static-runtime"
mkdir -p "$RUNTIME"
for lib in libwinpthread.a libpthread.a; do
  cp "$(cygpath -u "$MINGW_PREFIX")/lib/$lib" "$RUNTIME/$lib"
done
export CFLAGS="-O2" CXXFLAGS="-O2" LDFLAGS="-L$(cygpath -m "$RUNTIME") -static-libgcc -static-libstdc++"

# toolchain lines for build-info: the runtime parts linked into every binary
toolchain_info() {
  echo "built $(date -u +%Y-%m-%dT%H:%M:%SZ) on $(uname -s) $(uname -m) with $(gcc --version | head -1)"
  echo "winpthreads $(pacman -Q mingw-w64-ucrt-x86_64-winpthreads | cut -d' ' -f2)"
}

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
