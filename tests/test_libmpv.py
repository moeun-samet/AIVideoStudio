"""P1-1a / T-L5: the native licence gate's rules, the pins, the app's libmpv loader, and, when
an own libmpv build is present (build/thirdparty-macos/out/lib or AIVS_LIBMPV_DIR, as on the
macOS CI job), the gate and a headless playback through python-mpv."""
import importlib.util
import sys
from pathlib import Path

import pytest

from src.utils import libmpv
from tests.conftest import ROOT

THIRDPARTY = ROOT / "packaging" / "thirdparty"


def load(name):
    spec = importlib.util.spec_from_file_location(name, THIRDPARTY / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


check = load("check_native")
pins = load("pins")

OTOOL_L = """/x/libmpv.2.dylib:
\t@rpath/libmpv.2.dylib (compatibility version 2.0.0, current version 2.6.0)
\t@rpath/libavcodec.63.dylib (compatibility version 63.0.0, current version 63.0.0)
\t/usr/lib/libSystem.B.dylib (compatibility version 1.0.0, current version 1351.0.0)
\t/System/Library/Frameworks/OpenGL.framework/Versions/A/OpenGL (compatibility version 1.0.0)
"""
OTOOL_l = """Load command 9
      cmd LC_BUILD_VERSION
  cmdsize 32
 platform 1
    minos 12.0
      sdk 27.2
Load command 20
          cmd LC_LOAD_DYLIB
      cmdsize 64
         name /usr/lib/swift/libswiftCore.dylib (offset 24)
Load command 21
          cmd LC_LOAD_WEAK_DYLIB
      cmdsize 64
         name /usr/lib/swift/libswiftSpatial.dylib (offset 24)
"""


def test_gate_rules():
    assert check.gpl_disabled("-Dbuildtype=release -Dlibmpv=true -Dgpl=false -Dtests=false")
    assert check.gpl_disabled("gpl=false")
    assert not check.gpl_disabled("-Dgpl=true -Dlibmpv=true")
    assert not check.gpl_disabled("-Dnogpl=false")
    assert check.ffmpeg_problems("LGPL version 2.1 or later", "--enable-shared --disable-gpl") == []
    assert check.ffmpeg_problems("GPL version 2 or later", "--enable-gpl") == [
        "avcodec licence is 'GPL version 2 or later', not LGPL", "FFmpeg configured with --enable-gpl"]
    assert check.ffmpeg_problems("LGPL version 3 or later", "--enable-version3")
    assert check.link_problems("libmpv.2.dylib", OTOOL_L, OTOOL_l) == []
    brew = OTOOL_L + "\t/opt/homebrew/opt/libass/lib/libass.9.dylib (compatibility version 10.0.0)\n"
    assert check.link_problems("libmpv.2.dylib", brew, OTOOL_l) == [
        "libmpv.2.dylib links to /opt/homebrew/opt/libass/lib/libass.9.dylib"]
    strong = OTOOL_l.replace("LC_LOAD_WEAK_DYLIB", "LC_LOAD_DYLIB")
    assert check.link_problems("libmpv.2.dylib", OTOOL_L, strong) == [
        "libmpv.2.dylib needs /usr/lib/swift/libswiftSpatial.dylib, which macOS 12 does not have (link it weak)"]
    assert check.link_problems("x", OTOOL_L, OTOOL_l.replace("minos 12.0", "minos 13.3")) == [
        "x targets macOS 13.3, not 12.0"]
    assert check.link_problems("x", OTOOL_L, OTOOL_l.replace("minos 12.0", "minos 11.0")) == []


def test_pins_are_complete_and_patches_exist():
    data = pins.load()
    assert list(data) == ["ffmpeg", "mpv", "libplacebo", "libass", "harfbuzz", "fribidi", "freetype", "x264",
                          "zlib", "nv-codec-headers", "amf", "libvpl"]
    for name, pin in data.items():
        assert pin["url"].startswith("https://") and (pin.get("tag") or pin.get("version")), name
        assert len(pin["commit"]) == 40 and int(pin["commit"], 16) >= 0, name
        allowed = ("GPL-2.0-or-later",) if name == "x264" else ("LGPL-2.1-or-later", "ISC", "MIT", "FTL", "Zlib")
        assert pin["license"] in allowed, name      # GPL only for the separate FFmpeg program
    for patch in (THIRDPARTY / "patches").rglob("*.patch"):
        assert patch.parent.name in data and "\n---\n" in patch.read_text()      # described
    script = "\n".join(line for line in (THIRDPARTY / "macos" / "build_libmpv.sh").read_text().splitlines()
                       if not line.lstrip().startswith("#"))
    assert "-Dgpl=false" in script and "--enable-gpl" not in script and "--enable-nonfree" not in script
    assert "x264" not in script                     # libmpv's FFmpeg never sees the GPL encoder
    cli = "\n".join(line for line in (THIRDPARTY / "macos" / "build_ffmpeg_cli.sh").read_text().splitlines()
                    if not line.lstrip().startswith("#"))
    assert "--enable-gpl" in cli and "--enable-nonfree" not in cli and "--enable-libass" in cli


def test_loader_looks_in_the_right_places(monkeypatch, tmp_path):
    from src.core import paths
    monkeypatch.setenv(libmpv.ENV_DIR, str(tmp_path / "env"))
    dirs = libmpv.candidate_dirs()
    assert dirs[0] == tmp_path / "env"
    if sys.platform == "darwin":
        assert dirs[1] == ROOT / "build" / "thirdparty-macos" / "out" / "lib"
    monkeypatch.setattr(paths, "IS_FROZEN", True)
    monkeypatch.setattr(paths, "BUNDLE_DIR", tmp_path / "App.app" / "Contents" / "Resources")
    assert libmpv.candidate_dirs()[1:] == [tmp_path / "App.app" / "Contents" / "Resources",
                                           tmp_path / "App.app" / "Contents" / "Frameworks"]
    (tmp_path / "App.app" / "Contents" / "Frameworks").mkdir(parents=True)
    lib = tmp_path / "App.app" / "Contents" / "Frameworks" / libmpv.library_name()
    lib.write_bytes(b"\0")
    assert libmpv.find_libmpv() == str(lib)


def test_missing_or_broken_libmpv_raises(monkeypatch, tmp_path):
    monkeypatch.setattr(libmpv, "_module", None)
    monkeypatch.setattr(libmpv, "candidate_dirs", lambda: [tmp_path])
    monkeypatch.setattr(sys, "platform", "darwin")
    with pytest.raises(libmpv.LibmpvMissing, match="not found"):
        libmpv.import_mpv()
    (tmp_path / libmpv.library_name()).write_bytes(b"not a library")
    monkeypatch.delitem(sys.modules, "mpv", raising=False)
    has_binding = importlib.util.find_spec("mpv") is not None
    with pytest.raises(libmpv.LibmpvMissing,
                       match="could not be loaded" if has_binding else "python-mpv is not installed"):
        libmpv.import_mpv()
    import ctypes.util
    assert ctypes.util.find_library.__module__ == "ctypes.util"               # restored


own_build = pytest.mark.skipif(
    libmpv.find_libmpv() is None or sys.platform.startswith("linux"),
    reason="no own libmpv build (packaging/thirdparty/*/build_libmpv.*)")


@own_build
def test_own_build_passes_the_gate():
    lib_dir = str(Path(libmpv.find_libmpv()).parent)
    report = {}
    problems = check.check_ffmpeg(lib_dir, report)
    if sys.platform == "darwin":
        problems += check.check_macos_links(lib_dir, report)
    problems += check.check_mpv(lib_dir, report)
    assert problems == [] and report["ffmpeg_license"].startswith("LGPL")
    assert report["play_loaded"] and report["play_end_reason"] == 0
    assert report["mpv_ffmpeg_version"] == pins.load()["ffmpeg"]["tag"]


@own_build
def test_python_mpv_plays_through_the_loader():
    info = libmpv.self_check()
    assert info["problems"] == [] and info["gpl"] is False
    assert info["ffmpeg_licence"].startswith("LGPL") and info["end_reason"] == "0"
    assert info["mpv_version"].startswith("mpv v" + pins.load()["mpv"]["tag"].lstrip("v"))


def test_release_builds_bundle_libmpv_with_the_qt_editor():
    spec = (ROOT / "packaging" / "AIVideoStudio.spec").read_text(encoding="utf-8")
    assert '"mpv": "py"' in spec and "AIVS_LIBMPV_DIR" in spec and "raise SystemExit" in spec
    build = (ROOT / "packaging" / "build_macos.sh").read_text(encoding="utf-8")
    assert "requirements-qt.txt" in build and "build_libmpv.sh" in build and "check_native.py" in build
    assert "rm -rf build dist" not in build                    # the libmpv build survives rebuilds
    release = (ROOT / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8")
    assert "Frameworks/libmpv.2.dylib" in release and "Resources/mpv.py" in release


def tiny_pe(imports, delay=(), pe32_plus=True):
    """A minimal PE file whose import and delay-import tables name these DLLs."""
    import struct
    opt_size = 240 if pe32_plus else 224
    sec_raw, sec_va = 0x400, 0x1000
    body = bytearray(0x200)
    names_at = 0x100
    name_rva = {}
    for n in list(imports) + list(delay):
        name_rva[n] = sec_va + names_at
        body[names_at:names_at + len(n) + 1] = n.encode() + b"\0"
        names_at += len(n) + 1
    o = 0
    for n in imports:
        struct.pack_into("<IIIII", body, o, 0, 0, 0, name_rva[n], 0)
        o += 20
    o += 20                                                   # terminator
    delay_at = o
    for n in delay:
        struct.pack_into("<II", body, o, 1, name_rva[n])
        o += 32
    out = bytearray(sec_raw) + body
    out[0:2] = b"MZ"
    struct.pack_into("<I", out, 0x3C, 0x40)
    out[0x40:0x44] = b"PE\0\0"
    struct.pack_into("<HHIIIHH", out, 0x44, 0x8664, 1, 0, 0, 0, opt_size, 0x2022)
    opt = 0x58
    struct.pack_into("<H", out, opt, 0x20B if pe32_plus else 0x10B)
    dirs = opt + (112 if pe32_plus else 96)
    struct.pack_into("<II", out, dirs + 8, sec_va, 20 * (len(imports) + 1))
    if delay:
        struct.pack_into("<II", out, dirs + 8 * 13, sec_va + delay_at, 32 * (len(delay) + 1))
    sec = opt + opt_size
    out[sec:sec + 8] = b".idata\0\0"
    struct.pack_into("<IIII", out, sec + 8, len(body), sec_va, len(body), sec_raw)
    return bytes(out)


def test_pe_imports_reads_imports_and_delay_imports():
    data = tiny_pe(["avcodec-62.dll", "KERNEL32.dll"], delay=["d3d11.dll"])
    assert check.pe_imports(data) == ["avcodec-62.dll", "KERNEL32.dll", "d3d11.dll"]
    assert check.pe_imports(tiny_pe(["a.dll"], pe32_plus=False)) == ["a.dll"]
    with pytest.raises(ValueError):
        check.pe_imports(b"\x7fELF" + b"\0" * 100)


def test_windows_dlls_may_import_ours_and_system_dlls_only(tmp_path):
    system = tmp_path / "System32"
    system.mkdir()
    (system / "KERNEL32.dll").write_bytes(b"")
    imports = ["avcodec-62.dll", "KERNEL32.dll", "api-ms-win-crt-runtime-l1-1-0.dll", "libwinpthread-1.dll"]
    assert check.windows_link_problems("libmpv-2.dll", imports, {"avcodec-62.dll"}, str(system)) == [
        "libmpv-2.dll imports libwinpthread-1.dll, which is neither ours nor a Windows system DLL"]
