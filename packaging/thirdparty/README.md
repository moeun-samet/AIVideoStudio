# Native third-party builds

The editor's player uses libmpv. We build libmpv and the FFmpeg libraries it loads ourselves, as LGPL builds, from pinned sources (plan 5.5, decisions D6/D7). From the same FFmpeg pin we also build the FFmpeg program that export, proxies and probing run (P1-1c). It is GPL (it includes x264) and runs only as a separate process.

| File | Purpose |
|---|---|
| `pins.toml` | Every source: git URL, tag, the commit the tag must resolve to, licence as built. x264 has no release tags, so it is fetched by commit |
| `patches/<name>/*.patch` | Our changes to a source, each with a description; published with the sources |
| `macos/build_libmpv.sh` | macOS arm64 libmpv build, macOS 12 and later |
| `macos/build_ffmpeg_cli.sh` | macOS arm64 FFmpeg program (`tools/ffmpeg`) |
| `macos/common.sh` | macOS settings (deployment target, compilers) for both macOS scripts |
| `windows/build_libmpv.sh` | Windows x64 libmpv build, in MSYS2 UCRT64 |
| `windows/build_ffmpeg_cli.sh` | Windows x64 FFmpeg program (`tools/ffmpeg.exe`) |
| `windows/common.sh` | Windows settings and the zlib build for both Windows scripts |
| `common.sh` | Fetching, patching and meson helpers shared by all scripts |
| `check_native.py` | Licence gate and load test (T-L5); `--cli` checks the FFmpeg program |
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
- `mpv/0002-d3d-hwaccel-without-d3d11-output.patch`: the D3D11 video filter, built for D3D hardware decoding, uses `d3d11_helpers.c`. mpv only compiles that file when a D3D11, ANGLE or Vulkan output is on. Our Windows build has OpenGL output only, so the patch compiles the file whenever hardware decoding is on. It changes only `meson.build`; the D3D11 output itself would need shaderc and SPIRV-Cross.
- `libass/0001-iconv-option.patch`: libass links iconv whenever it finds one. In MSYS2 that would be the toolchain's `libiconv-2.dll`, which is not built from our pins. The patch adds an `iconv` option, and the Windows builds set it to `disabled`. Our subtitles are UTF-8, so libass does not need to convert them. The default is `auto`, so the macOS build is unchanged.
- `libvpl/0001-mingw-has-wcscpy-s.patch`: libvpl's dispatcher defines `wcscpy_s` and `wcscat_s` as macros whenever `_MSC_VER < 1400`. GCC does not define `_MSC_VER`, so the test is true there too, and the macros break MinGW-w64's own `wcscpy_s`. The patch defines them for old MSVC only. Only the Windows FFmpeg program uses libvpl, so the libmpv cache keys leave this folder out.

## Windows

Built natively in an MSYS2 UCRT64 shell. Only the compilers and build tools come from MSYS2: every library is built from `pins.toml`. The C and C++ runtimes and the toolchain's winpthreads are linked statically into each DLL and into the FFmpeg program, so the build ships no MinGW runtime DLLs. The winpthreads version is recorded in the build-info files, and the notices take it from there. The shell needs these packages:

```bash
pacman -S --needed git make diffutils mingw-w64-ucrt-x86_64-{gcc,meson,ninja,pkgconf,nasm,python,cmake}
PYTHON=python bash packaging/thirdparty/windows/build_libmpv.sh build/thirdparty-windows
PYTHON=python bash packaging/thirdparty/windows/build_ffmpeg_cli.sh build/thirdparty-windows
```

The output is `build/thirdparty-windows/out/`:

- `bin/`: `libmpv-2.dll` and the DLLs it loads (FFmpeg, libplacebo, libass, HarfBuzz, FriBidi, FreeType). The collect step follows the imports and stops if a DLL would come from the MSYS2 tree instead of our build.
- `tools/ffmpeg.exe`: the FFmpeg program, linked statically. It imports Windows system DLLs only.
- `build-info.txt` and `ffmpeg-build-info.txt`: the tags and commits that were built.

What differs from macOS:

- **FFmpeg (libraries)**: D3D11VA and DXVA2 decoding, zlib, Win32 threads.
- **mpv**: OpenGL through WGL (`-Dgl-win32=enabled`), D3D hardware decoding interop and WASAPI audio. Direct3D 11 output, Vulkan and iconv are off.
- **libass**: DirectWrite font provider, without iconv.
- **zlib** is built from its pin, linked statically, because Windows has none.
- **The FFmpeg program** also has the hardware encoders the app probes: NVENC (from `nv-codec-headers`), AMF (from AMD's public headers only, fetched sparsely with `subdir`), Quick Sync (through `libvpl`, linked statically), and Media Foundation. The encoders themselves are in the GPU drivers, which are loaded at run time when present.

`check_native.py` runs the same LGPL and playback checks on Windows. It also reads each DLL's import table (`pe_imports`) and fails if a DLL needs something that is neither in the build nor in `System32`. `--cli` checks that `ffmpeg.exe` imports system DLLs only.

CI builds both in the Windows job. Each has its own cache, saved as soon as its build passes. The gates run there, and the tests and the smoke test then use the builds. `packaging/build_windows.ps1` does not build them, because it runs outside MSYS2. It gates them and bundles them: the DLLs go to `_internal`, and the program goes to `_internal/tools/ffmpeg.exe`. If libmpv is missing it stops, unless `NO_QT=1` is set. If the program is missing, it falls back to the imageio-ffmpeg binary. The release workflow builds both before running the script, and it checks the installed app for them.

## The FFmpeg program (P1-1c)

```bash
PYTHON=.venv-native/bin/python bash packaging/thirdparty/macos/build_ffmpeg_cli.sh build/thirdparty-macos
```

This takes about 5 minutes after the libmpv build, because the sources are already fetched. It builds x264, libass, HarfBuzz, FriBidi and FreeType as static libraries into a separate prefix (`cli-prefix`), then `ffmpeg` with `--enable-gpl --enable-libx264 --enable-libass`, VideoToolbox and AudioToolbox. Nothing is autodetected, and there is no ffplay, ffprobe or network. The output is `out/tools/ffmpeg`, about 26 MB (imageio-ffmpeg's binary is 52 MB). It links only system libraries and frameworks.

`check_native.py --cli out/tools/ffmpeg` fails unless:

- `-version` shows the pinned tag, with `--enable-gpl`, `--enable-libx264` and `--enable-libass`, and without `--enable-nonfree`, which would make it undistributable;
- the encoders (libx264, aac, pcm_s16le, plus h264_videotoolbox on macOS or NVENC/QSV/AMF on Windows) and the filters that export and the mix use are present;
- it renders a Khmer ASS line with the bundled Hanuman font (`src/utils/khmer_render_check.py`; the frozen smoke test runs the same check);
- on macOS it links only `/usr/lib` and `/System` and targets macOS 12.

`build_macos.sh` builds it on Apple Silicon when missing, gates it, and the spec bundles it as `Contents/Frameworks/tools/ffmpeg` in place of the imageio-ffmpeg binary. The app prefers it (`get_ffmpeg_binary`). During development, set `AIVS_FFMPEG` to use it from source; tests build their media with `AIVS_TEST_FFMPEG`. Both CI jobs set both, so the whole suite runs on our build. The Windows build is described above.

## Source bundle and link check (P1-1d)

```bash
python packaging/make_source_bundle.py --version 1.2.0 --out dist
```

This writes `third-party-sources-<version>.tar.xz`, about 47 MB. It holds every pin at its commit (submodules included, unpatched), this folder as `build/` (pins, patches, scripts, gate), and a README on how to rebuild. The release workflow builds it on every run (PRs too) and publishes it next to the installers, with its checksum. The archive is reproducible: the same pins give the same bytes.

`python packaging/check_notice_links.py build/licenses/notices.json` checks that every source and homepage link in the notices answers HTTP 200, trying each link three times (T-L6). The release workflow runs it after each platform's build.
