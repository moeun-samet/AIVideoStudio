#!/usr/bin/env bash
# Our FFmpeg command-line program for macOS arm64, macOS 12 and later (plan 5.5, P1-1c).
# Export, proxies and probing run it as a separate process. It is GPL (libx264), so it is never
# linked into the app; the libraries libmpv uses are the LGPL build of the same FFmpeg pin.
#
#   bash packaging/thirdparty/macos/build_ffmpeg_cli.sh [work dir] [out dir]
#
# Same tools as build_libmpv.sh. Everything it needs (x264, libass, HarfBuzz, FriBidi,
# FreeType) is built static into its own prefix, so the program only links system libraries
# and frameworks. The out dir gets tools/ffmpeg (ad-hoc signed) and ffmpeg-build-info.txt.
set -euo pipefail

source "$(cd "$(dirname "$0")" && pwd)/common.sh"

# a prefix and build dir of its own: static libraries, next to the shared ones of libmpv
PREFIX="$WORK/cli-prefix"
BUILD="$WORK/cli-build"
export PKG_CONFIG_LIBDIR="$PREFIX/lib/pkgconfig"
LIBTYPE=static
mkdir -p "$PREFIX" "$BUILD"

NAMES="freetype fribidi harfbuzz libass x264 ffmpeg"
for name in $NAMES; do fetch "$name"; done

meson_build freetype -Dbrotli=disabled -Dbzip2=disabled -Dharfbuzz=disabled -Dpng=disabled \
  -Dzlib=system -Dtests=disabled

meson_build fribidi -Ddocs=false -Dbin=false -Dtests=false

meson_build harfbuzz -Dfreetype=enabled -Dglib=disabled -Dgobject=disabled -Dcairo=disabled \
  -Dicu=disabled -Dcoretext=disabled -Dtests=disabled -Ddocs=disabled -Dintrospection=disabled \
  -Dutilities=disabled -Dchafa=disabled -Draster=disabled -Dvector=disabled -Dgpu=disabled \
  -Dsubset=disabled

meson_build libass -Dfontconfig=disabled -Dcoretext=enabled -Ddirectwrite=disabled \
  -Drequire-system-font-provider=true

want x264 && echo "== build x264" && rm -rf "$BUILD/x264" && mkdir -p "$BUILD/x264" && (
  cd "$BUILD/x264"
  "$SRC/x264/configure" --prefix="$PREFIX" --host=aarch64-apple-darwin --enable-static \
    --enable-pic --disable-cli --disable-opencl --disable-lavf --disable-swscale \
    --disable-ffms --disable-gpac --disable-lsmash --extra-cflags="$MINFLAGS" --extra-ldflags="$MINFLAGS"
  make -j "$JOBS"
  make install-lib-static
)

want ffmpeg && echo "== build ffmpeg (program)" && rm -rf "$BUILD/ffmpeg" && mkdir -p "$BUILD/ffmpeg" && (
  cd "$BUILD/ffmpeg"
  # GPL for libx264. Nothing is autodetected: what export, proxies and probing use is named.
  "$SRC/ffmpeg/configure" --prefix="$PREFIX" \
    --arch=aarch64 --target-os=darwin --cc=clang \
    --extra-cflags="$MINFLAGS" --extra-ldflags="$MINFLAGS" \
    --pkg-config-flags=--static \
    --enable-static --disable-shared --disable-ffplay --disable-ffprobe --disable-doc --disable-debug \
    --disable-autodetect --enable-gpl --enable-libx264 --enable-libass --enable-libfreetype \
    --enable-libharfbuzz --enable-libfribidi --enable-videotoolbox --enable-audiotoolbox \
    --enable-zlib --enable-pthreads --disable-network
  make -j "$JOBS"
)

echo "== collect"
mkdir -p "$OUT/tools"
cp "$BUILD/ffmpeg/ffmpeg" "$OUT/tools/ffmpeg"
strip -x "$OUT/tools/ffmpeg"
codesign --force -s - "$OUT/tools/ffmpeg"
{
  echo "built $(date -u +%Y-%m-%dT%H:%M:%SZ) on $(sw_vers -productName) $(sw_vers -productVersion) $(uname -m)"
  echo "MACOSX_DEPLOYMENT_TARGET=$MACOSX_DEPLOYMENT_TARGET"
  for name in $NAMES; do
    echo "$name $(pin "$name" tag) $(pin "$name" commit)"
  done
} > "$OUT/ffmpeg-build-info.txt"
"$PY" "$THIRDPARTY/check_native.py" --cli "$OUT/tools/ffmpeg"
