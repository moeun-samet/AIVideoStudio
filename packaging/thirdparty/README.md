# Native third-party builds

The editor's player uses libmpv. We build libmpv and the FFmpeg libraries it loads ourselves, as LGPL builds, from pinned sources (plan 5.5, decisions D6/D7).

| File | Purpose |
|---|---|
| `pins.toml` | Every source: git URL, tag, the commit the tag must resolve to, licence as built |
| `patches/<name>/*.patch` | Our changes to a source, each with a description; published with the sources |
| `macos/build_libmpv.sh` | macOS arm64 build, macOS 12 and later |
| `check_native.py` | Licence gate and load test (T-L5) |
| `requirements-build.txt` | meson, ninja, pkgconf, jinja2 for the build (not shipped) |

## macOS

Needs Xcode (clang and Swift) and git.

```bash
python3.12 -m venv .venv-native
.venv-native/bin/pip install -r packaging/thirdparty/requirements-build.txt
PYTHON=.venv-native/bin/python bash packaging/thirdparty/macos/build_libmpv.sh build/thirdparty-macos
```

A clean build takes about 10 minutes. The output is `build/thirdparty-macos/out/`:

- `lib/`: `libmpv.2.dylib` and the 12 libraries it loads, about 28 MB. Install names are `@rpath/...`, each library has an `@loader_path` rpath, and each is ad-hoc signed.
- `build-info.txt`: the tags and commits that were built.

The script ends by running `check_native.py`, which fails the build unless:

- `avcodec_license()` starts with `LGPL`, and FFmpeg was not configured with `--enable-gpl`, `--enable-nonfree` or `--enable-version3`;
- `mpv-configuration` contains `-Dgpl=false`;
- libmpv plays `av://lavfi:testsrc=d=1` to the end with `vo=null` and `ao=null`;
- every library links only to `@rpath`, `/usr/lib` or `/System`, targets macOS 12.0, and links Swift libraries newer than macOS 12 only weakly.

Only the build prefix is searched for dependencies (`PKG_CONFIG_LIBDIR`, FFmpeg `--disable-autodetect`), so Homebrew libraries never leak in. To rebuild single steps on top of an earlier run, use for example `ONLY="mpv"`.

`packaging/build_macos.sh` builds it the same way when `build/thirdparty-macos/out` has none, checks it with the gate, and bundles it on Apple Silicon. The dylibs go to `Contents/Frameworks`, python-mpv goes to `Contents/Resources/mpv.py` as source, and the notices list every library with its exact-source archive. The frozen smoke test plays through the bundled copy.

When run from source, the app finds the build in `build/thirdparty-macos/out/lib`, or in `AIVS_LIBMPV_DIR` when that is set (`src/utils/libmpv.py`). CI builds it on the macOS job, cached until the pins, scripts or patches change. It runs the gate there, and the tests and the smoke test then use the build.

### What is built

- **FFmpeg**: shared libraries only, with VideoToolbox, AudioToolbox and zlib. No programs and no network.
- **mpv**: `-Dlibmpv=true -Dcplayer=false -Dgpl=false`, with Cocoa, Swift, OpenGL (the render API the Qt player uses) and CoreAudio. Lua, JavaScript and optional media sources are off.
- **libplacebo**: OpenGL only.
- **libass**: CoreText font provider, with HarfBuzz, FriBidi and FreeType.

### Patches

- `mpv/0001-view-without-vulkan.patch`: mpv 0.42's macOS view refers to a Vulkan-only class. Cocoa + OpenGL builds without Vulkan need this patch to compile. Because the tree is patched, mpv reports its version as `v0.42.0-dirty`.

## Windows

Planned in P1-1b (MinGW-w64 cross build with GPL packages removed).
