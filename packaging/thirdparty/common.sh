# Helpers shared by the native builds on every OS; sourced by <os>/common.sh, not run.
# Expects THIRDPARTY, PY, PREFIX, SRC, BUILD and JOBS to be set.

pin() { "$PY" "$THIRDPARTY/pins.py" "$1" "$2"; }
want() { [ -z "${ONLY:-}" ] || [[ " $ONLY " == *" $1 "* ]]; }

fetch() {
  local name="$1" url tag commit subs dir="$SRC/$1"
  local subdir
  url="$(pin "$name" url)"; tag="$(pin "$name" tag)"; commit="$(pin "$name" commit)"; subs="$(pin "$name" submodules)"
  subdir="$(pin "$name" subdir)"
  if [ -d "$dir/.git" ] && [ "$(git -C "$dir" rev-parse HEAD)" = "$commit" ]; then
    git -C "$dir" reset -q --hard
    apply_patches "$name"
    return
  fi
  rm -rf "$dir"
  echo "== fetch $name ${tag:-$commit}"
  if [ -n "$subdir" ]; then
    # only this folder of a large repository (blobless, sparse)
    git clone -q --depth 1 --filter=blob:none --sparse --branch "$tag" "$url" "$dir"
    git -C "$dir" sparse-checkout set "$subdir"
  elif [ -z "$tag" ]; then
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

