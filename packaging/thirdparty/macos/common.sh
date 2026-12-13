# Shared by the macOS native builds (build_libmpv.sh, build_ffmpeg_cli.sh); sourced, not run.
# Expects $1/$2 of the calling script: work dir and out dir.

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
  echo "== fetch $name ${tag:-$commit}"
  if [ -z "$tag" ]; then
    git init -q "$dir"
    git -C "$dir" fetch -q --depth 1 "$url" "$commit"
    git -C "$dir" checkout -q FETCH_HEAD
  elif [ "$subs" = "true" ]; then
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
    -Ddefault_library="${LIBTYPE:-shared}" -Db_ndebug=true "$@"
  ninja -C "$BUILD/$name" -j "$JOBS" install
}

