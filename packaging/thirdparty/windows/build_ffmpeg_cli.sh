#!/usr/bin/env bash
# Our FFmpeg program for Windows x64 (plan 5.5, P1-1c), in MSYS2 UCRT64. Like the macOS one:
# GPL (libx264), run only as a separate process. Everything is linked statically, so
# tools/ffmpeg.exe needs nothing but Windows system DLLs. The hardware encoders the app probes
# are in: NVENC (nv-codec-headers), AMF (AMF headers), QSV (libvpl), plus Media Foundation.
#
#   bash packaging/thirdparty/windows/build_ffmpeg_cli.sh [work dir] [out dir]
#
# The out dir gets tools/ffmpeg.exe and ffmpeg-build-info.txt.
set -euo pipefail

source "$(cd "$(dirname "$0")" && pwd)/common.sh"

PREFIX="$WORK/cli-prefix"
BUILD="$WORK/cli-build"
export PKG_CONFIG_LIBDIR="$PREFIX/lib/pkgconfig"
LIBTYPE=static
mkdir -p "$PREFIX" "$BUILD"

NAMES="zlib freetype fribidi harfbuzz libass x264 nv-codec-headers amf libvpl ffmpeg"
for name in $NAMES; do fetch "$name"; done

build_zlib

meson_build freetype -Dbrotli=disabled -Dbzip2=disabled -Dharfbuzz=disabled -Dpng=disabled \
  -Dzlib=system -Dtests=disabled

meson_build fribidi -Ddocs=false -Dbin=false -Dtests=false

meson_build harfbuzz -Dfreetype=enabled -Dglib=disabled -Dgobject=disabled -Dcairo=disabled \
  -Dicu=disabled -Dcoretext=disabled -Dgdi=disabled -Ddirectwrite=disabled \
  -Dtests=disabled -Ddocs=disabled -Dintrospection=disabled -Dutilities=disabled -Dchafa=disabled \
  -Draster=disabled -Dvector=disabled -Dgpu=disabled -Dsubset=disabled

meson_build libass -Dfontconfig=disabled -Dcoretext=disabled -Ddirectwrite=enabled -Diconv=disabled \
  -Drequire-system-font-provider=true

want x264 && echo "== build x264" && rm -rf "$BUILD/x264" && mkdir -p "$BUILD/x264" && (
  cd "$BUILD/x264"
  "$SRC/x264/configure" --host=x86_64-w64-mingw32 --prefix="$PREFIX" --enable-static --enable-pic --disable-cli \
    --disable-opencl --disable-lavf --disable-swscale --disable-ffms --disable-gpac --disable-lsmash
  make -j "$JOBS"
  make install-lib-static
)

want nv-codec-headers && echo "== install nv-codec-headers" && \
  make -C "$SRC/nv-codec-headers" PREFIX="$PREFIX" install

want amf && echo "== install AMF headers" && rm -rf "$PREFIX/include/AMF" && \
  mkdir -p "$PREFIX/include/AMF" && cp -r "$SRC/amf/amf/public/include/." "$PREFIX/include/AMF/"

want libvpl && echo "== build libvpl" && rm -rf "$BUILD/libvpl" && \
  cmake -G Ninja -S "$SRC/libvpl" -B "$BUILD/libvpl" -DCMAKE_BUILD_TYPE=Release \
    -DCMAKE_INSTALL_PREFIX="$PREFIX" -DBUILD_SHARED_LIBS=OFF -DBUILD_TESTS=OFF -DBUILD_EXAMPLES=OFF \
    -DBUILD_TOOLS=OFF -DINSTALL_EXAMPLES=OFF -DBUILD_EXPERIMENTAL=OFF && \
  ninja -C "$BUILD/libvpl" -j "$JOBS" install

# FFmpeg's configure failed: show why (its log is not printed otherwise), then fail
config_log_tail() {
  echo "== end of ffbuild/config.log"
  tail -n 80 ffbuild/config.log
  return 1
}

want ffmpeg && echo "== build ffmpeg (program)" && rm -rf "$BUILD/ffmpeg" && mkdir -p "$BUILD/ffmpeg" && (
  cd "$BUILD/ffmpeg"
  # libvpl is C++, but its vpl.pc leaves the C++ runtime out (CXX_LIB is never set), and
  # MSYS2's libstdc++ needs winpthreads; FFmpeg links as C, so both are named (static
  # copies: -static, and common.sh for winpthreads).
  # GPL for libx264. Nothing is autodetected: what export, proxies and probing use is named.
  "$SRC/ffmpeg/configure" --prefix="$PREFIX" --target-os=mingw32 --arch=x86_64 \
    --pkg-config-flags=--static --extra-ldflags="$LDFLAGS -static" --extra-libs="-lstdc++ -lpthread" \
    --enable-static --disable-shared --disable-ffplay --disable-ffprobe --disable-doc --disable-debug \
    --disable-autodetect --enable-gpl --enable-libx264 --enable-libass --enable-libfreetype \
    --enable-libharfbuzz --enable-libfribidi --enable-zlib --enable-w32threads \
    --enable-ffnvcodec --enable-nvenc --enable-amf --enable-libvpl --enable-mediafoundation \
    --enable-d3d11va --enable-dxva2 --disable-network || config_log_tail
  make -j "$JOBS"
)

echo "== collect"
mkdir -p "$OUT/tools"
cp "$BUILD/ffmpeg/ffmpeg.exe" "$OUT/tools/ffmpeg.exe"
strip "$OUT/tools/ffmpeg.exe"
MSYS_BIN="$(cygpath -u "$MINGW_PREFIX")/bin"
for dep in $(objdump -p "$OUT/tools/ffmpeg.exe" | sed -n 's/^\s*DLL Name: //p' | tr -d '\r'); do
  if [ -e "$MSYS_BIN/$dep" ]; then
    echo "error: ffmpeg.exe loads $dep from MSYS2; everything must be linked statically" >&2
    exit 1
  fi
done
{
  toolchain_info
  for name in $NAMES; do
    echo "$name $(pin "$name" tag) $(pin "$name" commit)"
  done
} > "$OUT/ffmpeg-build-info.txt"
ls -la "$OUT/tools"
