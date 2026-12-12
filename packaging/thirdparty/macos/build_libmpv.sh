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

pin() { "$PY" "$THIRDPARTY/pins.py" "$1" "$2"; }
want() { [ -z "${ONLY:-}" ] || [[ " $ONLY " == *" $1 "* ]]; }

fetch() {
  local name="$1" url tag commit subs dir="$SRC/$1"
  url="$(pin "$name" url)"; tag="$(pin "$name" tag)"; commit="$(pin "$name" commit)"; subs="$(pin "$name" submodules)"
  if [ -d "$dir/.git" ] && [ "$(git -C "$dir" rev-parse HEAD)" = "$commit" ]; then
    git -C "$dir" reset -q --hard
    apply_patches "$name"
    return
  fi
  rm -rf "$dir"
  echo "== fetch $name $tag"
  if [ "$subs" = "true" ]; then
    git clone -q --depth 1 --branch "$tag" --recurse-submodules --shallow-submodules "$url" "$dir"
  else
    git clone -q --depth 1 --branch "$tag" "$url" "$dir"
  fi
  local got; got="$(git -C "$dir" rev-parse HEAD)"
  if [ "$got" != "$commit" ]; then
    echo "error: $name $tag is $got, pinned $commit" >&2
    exit 1
  fi
  apply_patches "$name"
}

# Our patches, published with the sources (packaging/thirdparty/patches/<name>/*.patch).
apply_patches() {
  local p
  for p in "$THIRDPARTY/patches/$1"/*.patch; do
    [ -e "$p" ] || continue
    echo "== patch $1 $(basename "$p")"
    git -C "$SRC/$1" apply "$p"
  done
}

meson_build() {
  local name="$1"; shift
  want "$name" || return 0
  echo "== build $name"
  rm -rf "$BUILD/$name"
  meson setup "$BUILD/$name" "$SRC/$name" --prefix="$PREFIX" --libdir=lib --buildtype=release \
    -Ddefault_library=shared -Db_ndebug=true "$@"
  ninja -C "$BUILD/$name" -j "$JOBS" install
}

for name in $("$PY" "$THIRDPARTY/pins.py" --names); do fetch "$name"; done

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
# libmpv and what it loads from our prefix, each under its install name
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
  for name in $("$PY" "$THIRDPARTY/pins.py" --names); do
    echo "$name $(pin "$name" tag) $(pin "$name" commit)"
  done
} > "$OUT/build-info.txt"
"$PY" "$THIRDPARTY/check_native.py" "$OUT/lib"
