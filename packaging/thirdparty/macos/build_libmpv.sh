#!/usr/bin/env bash
# LGPL libmpv and the FFmpeg libraries it uses, for macOS arm64, macOS 12 and later
# (plan 5.5, P1-1a). Sources come from packaging/thirdparty/pins.toml.
#
#   bash packaging/thirdparty/macos/build_libmpv.sh [work dir] [out dir]
#
# Needs Xcode command line tools, git, and a python3 with meson, ninja, pkgconf and jinja2
# (pip install -r packaging/thirdparty/requirements-build.txt); set PYTHON to pick it.
# The out dir gets lib/*.dylib (install names @rpath/..., each with an @loader_path rpath,
# ad-hoc signed) and build-info.txt. Only our own prefix is searched for dependencies, so
# Homebrew libraries on the machine never leak into the build. ONLY="mpv ..." rebuilds just
# those steps on top of an earlier run (local iteration).
set -euo pipefail

source "$(cd "$(dirname "$0")" && pwd)/common.sh"

for name in freetype fribidi harfbuzz libass ffmpeg libplacebo mpv; do fetch "$name"; done

meson_build freetype -Dbrotli=disabled -Dbzip2=disabled -Dharfbuzz=disabled -Dpng=disabled \
  -Dzlib=system -Dtests=disabled

meson_build fribidi -Ddocs=false -Dbin=false -Dtests=false

meson_build harfbuzz -Dfreetype=enabled -Dglib=disabled -Dgobject=disabled -Dcairo=disabled \
  -Dicu=disabled -Dcoretext=disabled -Dtests=disabled -Ddocs=disabled -Dintrospection=disabled \
  -Dutilities=disabled -Dchafa=disabled -Draster=disabled -Dvector=disabled -Dgpu=disabled \
  -Dsubset=disabled

meson_build libass -Dfontconfig=disabled -Dcoretext=enabled -Ddirectwrite=disabled \
  -Drequire-system-font-provider=true

want ffmpeg && echo "== build ffmpeg" && rm -rf "$BUILD/ffmpeg" && mkdir -p "$BUILD/ffmpeg" && (
  cd "$BUILD/ffmpeg"
  # LGPL: no --enable-gpl / --enable-nonfree. Nothing is autodetected; what libmpv needs is
  # enabled by name.
  "$SRC/ffmpeg/configure" --prefix="$PREFIX" --install-name-dir='@rpath' \
    --arch=aarch64 --target-os=darwin --cc=clang \
    --extra-cflags="$MINFLAGS" --extra-ldflags="$MINFLAGS" \
    --enable-shared --disable-static --disable-programs --disable-doc --disable-debug \
    --disable-autodetect --enable-videotoolbox --enable-audiotoolbox --enable-zlib \
    --enable-pthreads --disable-network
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
  -Dmanpage-build=disabled -Dhtml-build=disabled -Dpdf-build=disabled \
  -Dcocoa=enabled -Dswift-build=enabled -Dgl-cocoa=enabled -Dvideotoolbox-gl=enabled \
  -Dmacos-cocoa-cb=disabled -Dmacos-media-player=disabled -Dmacos-touchbar=disabled \
  -Dcoreaudio=enabled

echo "== collect"
# libmpv and what it loads from our prefix, each under its install name. A partial run
# (ONLY=...) over a prefix without libmpv must not wipe an earlier output.
[ -e "$PREFIX/lib/libmpv.2.dylib" ] || { echo "error: $PREFIX/lib/libmpv.2.dylib missing; build mpv first" >&2; exit 1; }
rm -rf "$OUT/lib" && mkdir -p "$OUT/lib"
todo=(libmpv.2.dylib)
while [ ${#todo[@]} -gt 0 ]; do
  name="${todo[0]}"; todo=("${todo[@]:1}")
  [ -e "$OUT/lib/$name" ] && continue
  cp "$PREFIX/lib/$name" "$OUT/lib/$name"
  chmod u+w "$OUT/lib/$name"
  for dep in $(otool -L "$OUT/lib/$name" | tail -n +2 | awk '{print $1}'); do
    case "$dep" in
      "$PREFIX"/lib/*|@rpath/*) [ "$(basename "$dep")" = "$name" ] || todo+=("$(basename "$dep")") ;;
    esac
  done
done
for f in "$OUT"/lib/*.dylib; do
  base="$(basename "$f")"
  install_name_tool -id "@rpath/$base" "$f" 2>/dev/null
  otool -L "$f" | tail -n +2 | awk '{print $1}' | while read -r dep; do
    case "$dep" in
      "$PREFIX"/*|@rpath/*) install_name_tool -change "$dep" "@rpath/$(basename "$dep")" "$f" 2>/dev/null ;;
    esac
  done
  otool -l "$f" | grep -q "path @loader_path " || install_name_tool -add_rpath @loader_path "$f" 2>/dev/null
  codesign --force -s - "$f" 2>/dev/null
done

{
  echo "built $(date -u +%Y-%m-%dT%H:%M:%SZ) on $(sw_vers -productName) $(sw_vers -productVersion) $(uname -m)"
  echo "MACOSX_DEPLOYMENT_TARGET=$MACOSX_DEPLOYMENT_TARGET"
  for name in freetype fribidi harfbuzz libass ffmpeg libplacebo mpv; do
    echo "$name $(pin "$name" tag) $(pin "$name" commit)"
  done
} > "$OUT/build-info.txt"
"$PY" "$THIRDPARTY/check_native.py" "$OUT/lib"
