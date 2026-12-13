#!/usr/bin/env bash
# LGPL libmpv and the FFmpeg libraries it uses, for Windows x64 (plan 5.5, P1-1b). Same pins
# as macOS (packaging/thirdparty/pins.toml), built natively in MSYS2 UCRT64 with MinGW-w64 gcc
# (the fallback named in risk R2; the result is the same DLL set a cross-build would make).
#
#   bash packaging/thirdparty/windows/build_libmpv.sh [work dir] [out dir]
#
# The out dir gets bin/libmpv-2.dll and the DLLs it loads from our prefix, and build-info.txt.
# A DLL found in the MSYS2 tree instead of our prefix stops the build: everything we ship is
# built here from the pins. ONLY="mpv ..." rebuilds just those steps (local iteration).
set -euo pipefail

source "$(cd "$(dirname "$0")" && pwd)/common.sh"

NAMES="zlib freetype fribidi harfbuzz libass ffmpeg libplacebo mpv"
for name in $NAMES; do fetch "$name"; done

build_zlib

meson_build freetype -Dbrotli=disabled -Dbzip2=disabled -Dharfbuzz=disabled -Dpng=disabled \
  -Dzlib=system -Dtests=disabled

meson_build fribidi -Ddocs=false -Dbin=false -Dtests=false

meson_build harfbuzz -Dfreetype=enabled -Dglib=disabled -Dgobject=disabled -Dcairo=disabled \
  -Dicu=disabled -Dcoretext=disabled -Dgdi=disabled -Ddirectwrite=disabled -Duniscribe=disabled \
  -Dtests=disabled -Ddocs=disabled -Dintrospection=disabled -Dutilities=disabled -Dchafa=disabled \
  -Draster=disabled -Dvector=disabled -Dgpu=disabled -Dsubset=disabled

meson_build libass -Dfontconfig=disabled -Dcoretext=disabled -Ddirectwrite=enabled \
  -Drequire-system-font-provider=true

want ffmpeg && echo "== build ffmpeg" && rm -rf "$BUILD/ffmpeg" && mkdir -p "$BUILD/ffmpeg" && (
  cd "$BUILD/ffmpeg"
  # LGPL: no --enable-gpl / --enable-nonfree. Nothing is autodetected; what libmpv needs is
  # enabled by name (D3D11VA and DXVA2 decoding, zlib, Windows threads).
  "$SRC/ffmpeg/configure" --prefix="$PREFIX" --target-os=mingw32 --arch=x86_64 \
    --extra-ldflags="$LDFLAGS" \
    --enable-shared --disable-static --disable-programs --disable-doc --disable-debug \
    --disable-autodetect --enable-d3d11va --enable-dxva2 --enable-zlib --enable-w32threads \
    --disable-network
  make -j "$JOBS"
  make install
)

meson_build libplacebo -Dvulkan=disabled -Dopengl=enabled -Dd3d11=disabled -Dglslang=disabled \
  -Dshaderc=disabled -Dlcms=disabled -Dlibdovi=disabled -Dunwind=disabled -Dxxhash=disabled \
  -Ddemos=false -Dtests=false

meson_build mpv -Dlibmpv=true -Dcplayer=false -Dgpl=false -Dtests=false \
  -Dlua=disabled -Djavascript=disabled -Dlibarchive=disabled -Dlibbluray=disabled \
  -Ddvdnav=disabled -Dcdda=disabled -Duchardet=disabled -Drubberband=disabled -Dlcms2=disabled \
  -Dvapoursynth=disabled -Dzimg=disabled -Djpeg=disabled -Dsdl2-audio=disabled -Dsdl2-video=disabled \
  -Dmanpage-build=disabled -Dhtml-build=disabled -Dpdf-build=disabled -Diconv=disabled \
  -Dgl=enabled -Dgl-win32=enabled -Dd3d11=disabled -Dvulkan=disabled -Dd3d-hwaccel=enabled \
  -Dwasapi=enabled

echo "== collect"
# libmpv-2.dll and what it loads from our prefix. System DLLs stay out; a DLL from the MSYS2
# tree would be a library we did not build from the pins, so it stops the build.
[ -e "$PREFIX/bin/libmpv-2.dll" ] || { echo "error: $PREFIX/bin/libmpv-2.dll missing; build mpv first" >&2; exit 1; }
rm -rf "$OUT/bin" && mkdir -p "$OUT/bin"
MSYS_BIN="$(cygpath -u "$MINGW_PREFIX")/bin"
todo=(libmpv-2.dll)
while [ ${#todo[@]} -gt 0 ]; do
  name="${todo[0]}"; todo=("${todo[@]:1}")
  [ -e "$OUT/bin/$name" ] && continue
  cp "$PREFIX/bin/$name" "$OUT/bin/$name"
  for dep in $(objdump -p "$OUT/bin/$name" | sed -n 's/^\s*DLL Name: //p' | tr -d '\r'); do
    if [ -e "$PREFIX/bin/$dep" ]; then
      todo+=("$dep")
    elif [ -e "$MSYS_BIN/$dep" ]; then
      echo "error: $name loads $dep from MSYS2 ($MSYS_BIN), not from our build" >&2
      exit 1
    fi
  done
done

{
  echo "built $(date -u +%Y-%m-%dT%H:%M:%SZ) on $(uname -s) $(uname -m) with $(gcc --version | head -1)"
  for name in $NAMES; do
    echo "$name $(pin "$name" tag) $(pin "$name" commit)"
  done
} > "$OUT/build-info.txt"
ls -la "$OUT/bin"
