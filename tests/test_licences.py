"""
0a-10: licence compliance (plan section 6, tests T-L1..T-L4).

T-L1  the notices generator is deterministic (same inputs -> same bytes) and lists every component
T-L2  the licence gate fails on unknown licences, disallowed GPL, missing texts or files
T-L3  the build bundles the notices and LICENSE (spec) and the app can read them (About screen)
T-L4  LGPL Python packages (edge-tts) must be collected as .py source; the gate enforces it
"""
import email.message
import importlib.util
import re
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SPEC_FILE = ROOT / "packaging" / "AIVideoStudio.spec"


def _load_make_notices():
    spec = importlib.util.spec_from_file_location("make_notices", ROOT / "packaging" / "make_notices.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules["make_notices"] = mod
    spec.loader.exec_module(mod)
    return mod


mn = _load_make_notices()

FAKE_PROBES = {
    "python": lambda: {"version": "3.12.99"},
    "openssl": lambda: {"version": "3.5.99"},
    "pyinstaller": lambda: {"version": "6.99.0"},
    "ffmpeg": lambda: mn.parse_ffmpeg_version(
        "ffmpeg version 9.0 Copyright (c) 2000-2026 the FFmpeg developers\n"
        "configuration: --enable-gpl --enable-libx264\n"),
}
FAKE_PROBES["ffmpeg_own"] = lambda: {**FAKE_PROBES["ffmpeg"](), "source_url": mn.probe_pin("ffmpeg")["source_url"]}
FAKE_PROBES["winpthreads"] = lambda: {"version": "13.0.0.r1.g0-1"}
# which FFmpeg program the build bundles, fixed so results do not depend on a local build
IMAGEIO = {"ffmpeg_cli": lambda: False, "imageio_ffmpeg": lambda: True}
OWN_CLI = {"ffmpeg_cli": lambda: True, "imageio_ffmpeg": lambda: False}


def _meta(**fields):
    m = email.message.Message()
    for key, value in fields.items():
        values = value if isinstance(value, list) else [value]
        for v in values:
            m[key.replace("_", "-")] = v
    return m


def _comp(name="pkg", license="MIT", kind="python-package", texts=(("LICENSE", "text"),), **kw):
    return mn.Component(name=name, version="1.0", license=license, kind=kind, texts=list(texts), **kw)


# ---------------------------------------------------------------- classification
@pytest.mark.parametrize("expr, cls", [
    ("MIT", "permissive"),
    ("Apache-2.0 AND MIT", "permissive"),
    ("MPL-2.0", "weak"),
    ("LGPL-3.0-only AND MIT", "lgpl"),
    ("GPL-3.0-only OR MIT", "permissive"),          # OR: the most permissive choice
    ("(MIT OR GPL-2.0-only) AND LGPL-2.1-only", "lgpl"),
    ("MIT AND GPL-2.0-or-later", "strong"),         # AND: the most restrictive part
    ("GPL-2.0-or-later WITH Bootloader-exception", "strong"),
    ("GPL-2.0+", "strong"),
    ("GPL-2.0-only WITH Made-up-exception", "unknown"),
    ("Proprietary", "unknown"),
    ("MIT AND", "unknown"),
    ("(MIT", "unknown"),
    ("", "unknown"),
])
def test_licence_class(expr, cls):
    assert mn.licence_class(expr) == cls


def test_classify_prefers_licence_expression():
    meta = _meta(License_Expression="Apache-2.0 OR BSD-3-Clause", License="whatever",
                 Classifier="License :: OSI Approved :: MIT License")
    assert mn.classify_metadata(meta)[0] == "Apache-2.0 OR BSD-3-Clause"


def test_classify_maps_legacy_names_and_classifiers():
    assert mn.classify_metadata(_meta(License="Apache 2.0"))[0] == "Apache-2.0"
    assert mn.classify_metadata(_meta(License="Mozilla Public License 2.0 (MPL 2.0)"))[0] == "MPL-2.0"
    pasted = "MIT License\n\nCopyright (c) someone\n\nPermission is hereby granted..."
    meta = _meta(License=pasted, Classifier="License :: OSI Approved :: MIT License")
    assert mn.classify_metadata(meta)[0] == "MIT"


def test_classify_leaves_vague_bsd_unknown():
    meta = _meta(License="BSD", Classifier="License :: OSI Approved :: BSD License")
    assert mn.classify_metadata(meta)[0] is None


# ---------------------------------------------------------------- T-L2 gate
def test_gate_rejects_unknown_licence():
    problems = mn.check_policy([_comp(license="UNKNOWN")], set())
    assert any("unknown licence" in p for p in problems)


def test_gate_rejects_gpl_unless_allowed():
    assert any("strong copyleft" in p for p in mn.check_policy([_comp(license="GPL-3.0-only")], set()))
    allowed = _comp(name="FFmpeg", license="GPL-2.0-or-later", kind="program", allow_gpl=True)
    assert mn.check_policy([allowed], set()) == []


def test_gate_rejects_missing_licence_text():
    assert any("no licence text" in p for p in mn.check_policy([_comp(texts=())], set()))


def test_gate_accepts_permissive_and_mpl():
    assert mn.check_policy([_comp(license="MIT"), _comp(name="certifi", license="MPL-2.0")], set()) == []


def test_gate_reports_missing_manifest_file(tmp_path):
    manifest = {"component": [{"name": "Font", "version": "1", "license": "OFL-1.1", "kind": "font",
                               "license_files": ["no/such/file.txt"]}]}
    problems = []
    comps = mn.manifest_components(manifest, tmp_path, {}, problems)
    assert any("licence file missing" in p for p in problems)
    assert any("no licence text" in p for p in mn.check_policy(comps, set()))


def test_gate_reports_failed_probe(tmp_path):
    manifest = {"component": [{"name": "Thing", "probe": "boom", "license": "MIT", "kind": "runtime"}]}
    problems = []

    def boom():
        raise RuntimeError("not installed")

    comps = mn.manifest_components(manifest, tmp_path, {"boom": boom}, problems)
    assert comps[0].version == "unknown"
    assert any("probe 'boom' failed" in p for p in problems)


def test_ffmpeg_version_parsing():
    gpl = mn.parse_ffmpeg_version("ffmpeg version 9.0 Copyright\nconfiguration: --enable-gpl --enable-libx264\n")
    assert gpl["license"] == "GPL-2.0-or-later"
    assert gpl["source_url"] == "https://ffmpeg.org/releases/ffmpeg-9.0.tar.xz"
    assert "--enable-libx264" in gpl["build_configuration"]
    v3 = mn.parse_ffmpeg_version("ffmpeg version n7.1.1-static x\nconfiguration: --enable-gpl --enable-version3\n")
    assert v3["license"] == "GPL-3.0-or-later" and v3["source_url"].endswith("ffmpeg-7.1.1.tar.xz")
    assert mn.parse_ffmpeg_version("ffmpeg version 7.0\nconfiguration: --disable-doc\n")["license"] == "LGPL-2.1-or-later"
    nonfree = mn.parse_ffmpeg_version("ffmpeg version N-1-gabc\nconfiguration: --enable-gpl --enable-nonfree\n")
    assert mn.licence_class(nonfree["license"]) == "unknown"  # never redistributable: gate fails
    assert nonfree["source_url"] == "https://ffmpeg.org/download.html"


# ---------------------------------------------------------------- T-L4 LGPL as .py source
def test_spec_collects_edge_tts_as_py_source():
    import importlib.metadata as md
    py_modules = mn.spec_py_modules(SPEC_FILE)
    assert "edge_tts" in py_modules
    edge = md.distribution("edge-tts")
    assert set(mn._dist_top_level(edge)) <= py_modules


def test_gate_rejects_lgpl_package_not_collected_as_py():
    lgpl = _comp(name="edge-tts", license="LGPL-3.0-only AND MIT", top_level=["edge_tts"])
    problems = mn.check_policy([lgpl], set())
    assert any("must be collected as .py source" in p for p in problems)
    assert mn.check_policy([lgpl], {"edge_tts"}) == []


def test_gate_fails_on_spec_without_py_collection(tmp_path):
    text = SPEC_FILE.read_text(encoding="utf-8")
    stripped = "\n".join(l for l in text.splitlines() if "module_collection_mode" not in l)
    spec = tmp_path / "AIVideoStudio.spec"
    spec.write_text(stripped, encoding="utf-8")
    report = mn.collect(spec=spec, probes=FAKE_PROBES)
    assert any(p.startswith("edge-tts") and ".py source" in p for p in report.problems)


# ---------------------------------------------------------------- the real dependency set
@pytest.fixture(scope="module")
def report():
    return mn.collect(probes=FAKE_PROBES, conditions=IMAGEIO)


def test_current_dependencies_pass_the_gate(report):
    assert report.problems == []


def test_manifest_components_present(report):
    names = {c.name for c in report.components}
    for expected in ("Python", "OpenSSL", "FFmpeg (program)", "PyInstaller bootloader", "uv",
                     "Kantumruy Pro (font)", "Battambang (font, file KhmerOSBattambang.ttf)",
                     "VoxCPM (Voice Clone engine source)", "edge-tts", "PySide6_Essentials", "python-mpv", "certifi"):
        assert expected in names, expected
    assert not {"Tcl/Tk", "customtkinter", "opencv-python", "pillow", "Pillow"} & names


# ---------------------------------------------------------------- T-L1 deterministic output
def test_generator_is_deterministic(tmp_path, report):
    a, b = tmp_path / "a", tmp_path / "b"
    mn.write_outputs(report, a)
    mn.write_outputs(mn.collect(probes=FAKE_PROBES, conditions=IMAGEIO), b)
    files_a = sorted(p.relative_to(a) for p in a.rglob("*") if p.is_file())
    files_b = sorted(p.relative_to(b) for p in b.rglob("*") if p.is_file())
    assert files_a == files_b
    for rel in files_a:
        assert (a / rel).read_bytes() == (b / rel).read_bytes(), rel


def test_notices_content(tmp_path, report):
    out = tmp_path / "licenses"
    (out / "texts" / "stale.txt").parent.mkdir(parents=True)
    (out / "texts" / "stale.txt").write_text("old")
    mn.write_outputs(report, out)
    assert not (out / "texts" / "stale.txt").exists()  # regenerated from scratch

    data = json.loads((out / "notices.json").read_text(encoding="utf-8"))
    assert data["app"]["copyright"] == "Copyright (c) 2026 Ron Raksmey. All rights reserved."
    assert len(data["components"]) == len(report.components)
    for c in data["components"]:
        assert (out / c["text_file"]).is_file(), c["name"]
        assert c["license"] and c["license"] != "UNKNOWN"

    notices = (out / "THIRD_PARTY_NOTICES.txt").read_text(encoding="utf-8")
    for c in report.components:
        assert c.name in notices
    assert "https://ffmpeg.org/releases/ffmpeg-9.0.tar.xz" in notices
    assert "Known gap" in notices
    assert "Copyright 2022 The Kantumruy Project Authors" in notices
    assert "Copyright 2019 The Battambang Khmer Project Authors" in notices
    assert (out / "LICENSE.txt").read_text(encoding="utf-8") == (ROOT / "LICENSE").read_text(encoding="utf-8")


# ---------------------------------------------------------------- T-L3 bundle + About screen
def test_spec_bundles_notices_and_licence():
    text = SPEC_FILE.read_text(encoding="utf-8")
    assert 'ROOT / "build" / "licenses"' in text and 'Path("licenses")' in text
    assert 'datas.append((str(ROOT / "LICENSE"), "."))' in text
    assert "COPYRIGHT_HOLDER" in text


def test_licence_file_and_holder():
    from src.__version__ import COPYRIGHT_HOLDER
    assert COPYRIGHT_HOLDER == "Ron Raksmey"
    assert (ROOT / "LICENSE").read_text(encoding="utf-8").startswith(
        "Copyright (c) 2026 Ron Raksmey. All rights reserved.")


def test_app_reads_generated_notices(tmp_path, report):
    from src.core import licences
    out = tmp_path / "licenses"
    mn.write_outputs(report, out)
    data = licences.load_notices(out)
    assert data and len(data["components"]) == len(report.components)
    edge = next(c for c in data["components"] if c["name"] == "edge-tts")
    assert "GNU LESSER GENERAL PUBLIC LICENSE" in licences.read_component_text(edge, out)


def test_app_handles_missing_or_hostile_notices(tmp_path):
    from src.core import licences
    assert licences.load_notices(tmp_path) is None
    (tmp_path / "notices.json").write_text("{not json", encoding="utf-8")
    assert licences.load_notices(tmp_path) is None
    (tmp_path / "secret.txt").write_text("x", encoding="utf-8")
    inner = tmp_path / "licenses"
    inner.mkdir()
    assert licences.read_component_text({"text_file": "../secret.txt"}, inner) == ""
    assert licences.read_component_text({}, inner) == ""


# ---------------------------------------------------------------- the Qt editor (P1-1a, T-L5/T-L6)
NATIVE = ("libmpv", "FFmpeg libraries (used by libmpv)", "libplacebo", "FriBidi", "libass", "HarfBuzz", "FreeType")


def test_pin_versions_and_exact_sources():
    assert [mn.pin_version(t) for t in ("n9.1", "v0.42.0", "VER-2-15-0", "0.17.5", "v7.387.0")] == [
        "9.1", "0.42.0", "2.15.0", "0.17.5", "7.387.0"]
    assert mn.pin_source_url("https://github.com/mpv-player/mpv.git", "abc") == \
        "https://github.com/mpv-player/mpv/archive/abc.tar.gz"
    assert mn.pin_source_url("https://code.videolan.org/videolan/libplacebo.git", "abc") == \
        "https://code.videolan.org/videolan/libplacebo/-/archive/abc/libplacebo-abc.tar.gz"
    got = mn.probe_pin("ffmpeg")
    assert got["version"] == "9.1" and got["source_url"].endswith(".tar.gz") and len(got["source_url"]) > 60


def test_native_libraries_are_listed_only_when_bundled():
    without = mn.collect(probes=FAKE_PROBES, conditions={"libmpv": lambda: False, **IMAGEIO})
    assert not {c.name for c in without.components} & set(NATIVE)
    with_ = mn.collect(probes=FAKE_PROBES, conditions={"libmpv": lambda: True, **IMAGEIO})
    by = {c.name: c for c in with_.components}
    assert set(NATIVE) <= set(by) and with_.problems == without.problems == []
    mpv = by["libmpv"]
    assert (mpv.version, mpv.license, mpv.kind) == ("0.42.0", "LGPL-2.1-or-later", "native-library")
    assert "b0841e8c4d156b8403dc1876c4cbd9011eb583f3" in mpv.source_url and "re-sign" in mpv.notes
    assert by["FFmpeg libraries (used by libmpv)"].version == "9.1"
    for name in NATIVE:
        assert by[name].texts, name


def test_lgpl_binaries_need_a_replaceability_review():
    native = _comp(name="libx", license="LGPL-2.1-or-later", kind="native-library")
    assert any("replaceable-library review" in p for p in mn.check_policy([native], set()))
    native.replaceable = "shared library"
    assert mn.check_policy([native], set()) == []
    qt = _comp(name="PySide6-Essentials", license="LGPL-3.0-only", top_level=["PySide6"], replaceable="shared libraries")
    assert mn.check_policy([qt], set()) == []


def test_qt_packages_use_their_lgpl_option():
    import importlib.metadata as md
    try:
        md.distribution("PySide6-Essentials")
    except md.PackageNotFoundError:
        pytest.skip("PySide6 not installed")
    report = mn.collect(probes=FAKE_PROBES, conditions={"libmpv": lambda: True})
    by = {c.name: c for c in report.components}
    assert by["PySide6_Essentials"].license == by["shiboken6"].license == "LGPL-3.0-only"
    assert by["PySide6_Essentials"].replaceable and "GNU LESSER GENERAL PUBLIC LICENSE" in by["PySide6_Essentials"].texts[0][1]
    assert by["python-mpv"].license == "LGPL-2.1-or-later" and "mpv" in mn.spec_py_modules(SPEC_FILE)


class _FakeDist:
    def __init__(self, name, requires=()):
        self.metadata = _meta(Name=name, Version="1.0", License_Expression="MIT")
        self.version = "1.0"
        self.requires = list(requires)
        self.files = []

    def read_text(self, name):
        return "MIT licence text" if name == "LICENSE" else None


def _collect_with(tmp_path, installed, manifest):
    reqs = tmp_path / "requirements.txt"
    reqs.write_text("basepkg\n", encoding="utf-8")
    man = tmp_path / "manifest.toml"
    man.write_text(manifest, encoding="utf-8")

    def get_dist(name):
        if name not in installed:
            raise mn.md.PackageNotFoundError(name)
        return _FakeDist(name, installed[name])
    return mn.collect(manifest_path=man, requirements=reqs, probes=FAKE_PROBES, get_dist=get_dist)


def test_a_stale_override_is_reported(tmp_path):
    override = '[[override]]\npackage = "dep"\nlicense = "MIT"\nreason = "test"\n'
    report = _collect_with(tmp_path, {"basepkg": ()}, override)
    assert "override for 'dep' matches no bundled package" in report.problems
    report = _collect_with(tmp_path, {"basepkg": ("dep",), "dep": ()}, override)
    assert not [p for p in report.problems if "override" in p]


def test_our_ffmpeg_program_lists_its_static_parts():
    report = mn.collect(probes=FAKE_PROBES, conditions={"libmpv": lambda: False, **OWN_CLI})
    assert report.problems == []
    by = {c.name: c for c in report.components}
    ff = by["FFmpeg (program)"]
    assert mn.probe_pin("ffmpeg")["source_url"] == ff.source_url and "74e4393595cf" in ff.source_url
    assert "imageio" not in ff.notes and "third-party-sources" in ff.notes and ff.allow_gpl
    x264 = by["x264"]
    assert (x264.license, x264.version) == ("GPL-2.0-or-later", "0.165 (stable, b35605ac)")
    assert "b35605ace3ddf7c1a5d67a2eb553f034aef41d55" in x264.source_url
    # linked into the program even when the build has no libmpv
    assert {"libass", "HarfBuzz", "FriBidi", "FreeType"} <= set(by)
    assert "libmpv" not in by
    imageio = mn.collect(probes=FAKE_PROBES, conditions={"libmpv": lambda: False, **IMAGEIO})
    names = [c.name for c in imageio.components]
    assert names.count("FFmpeg (program)") == 1 and "x264" not in names
    assert "imageio" in {c.name: c for c in imageio.components}["FFmpeg (program)"].notes


def test_own_cli_is_found_where_the_spec_takes_it(monkeypatch, tmp_path):
    monkeypatch.setenv("AIVS_FFMPEG_CLI", str(tmp_path / "ffmpeg"))
    assert mn.own_ffmpeg_cli() is None
    (tmp_path / "ffmpeg").write_bytes(b"\0")
    assert mn.own_ffmpeg_cli() == tmp_path / "ffmpeg"
    spec = SPEC_FILE.read_text(encoding="utf-8")
    assert 'os.environ.get("AIVS_FFMPEG_CLI")' in spec and '"tools"' in spec


WINDOWS_ONLY = {"zlib", "nv-codec-headers", "AMF headers", "libvpl", "MinGW-w64 winpthreads"}


def test_windows_build_parts_are_listed_only_on_windows():
    for platform in ("darwin", "linux"):
        report = mn.collect(probes=FAKE_PROBES, conditions={"libmpv": lambda: True, **OWN_CLI}, platform=platform)
        assert not WINDOWS_ONLY & {c.name for c in report.components}, platform
    win = mn.collect(probes=FAKE_PROBES, conditions={"libmpv": lambda: True, **OWN_CLI}, platform="win32")
    assert win.problems == []
    by = {c.name: c for c in win.components}
    assert WINDOWS_ONLY <= set(by)
    assert (by["zlib"].version, by["zlib"].license) == ("1.3.1", "Zlib")
    assert by["nv-codec-headers"].version == "12.1.14.0" and by["AMF headers"].version == "1.5.3"
    assert "57ee0cfb0e1a08d9041f77435653794c1b012be0" in by["AMF headers"].source_url
    for name in WINDOWS_ONLY:
        assert by[name].texts and "Permission" in by[name].texts[0][1], name
    # the hardware encoder headers belong to the program; zlib also to libmpv
    player_only = mn.collect(probes=FAKE_PROBES, conditions={"libmpv": lambda: True, **IMAGEIO}, platform="win32")
    assert WINDOWS_ONLY & {c.name for c in player_only.components} == {"zlib", "MinGW-w64 winpthreads"}
    assert by["MinGW-w64 winpthreads"].license == "MIT AND BSD-3-Clause"


def test_winpthreads_version_comes_from_the_build_info(tmp_path):
    lib, cli = tmp_path / "build-info.txt", tmp_path / "ffmpeg-build-info.txt"
    lib.write_text("built today with gcc\nwinpthreads 13.0.0.r1.g0-1\nmpv v0.42.0 abc\n", encoding="utf-8")
    cli.write_text("built today with gcc\nwinpthreads 13.0.0.r1.g0-1\n", encoding="utf-8")
    assert mn.probe_winpthreads([lib, cli]) == {"version": "13.0.0.r1.g0-1"}
    cli.write_text("winpthreads 13.0.0.r2.g0-1\n", encoding="utf-8")       # two toolchains: unclear
    with pytest.raises(ValueError):
        mn.probe_winpthreads([lib, cli])
    with pytest.raises(ValueError):
        mn.probe_winpthreads([])


def test_the_app_needs_and_ships_no_tk_opencv_or_pillow():
    needed = (ROOT / "requirements.txt").read_text(encoding="utf-8").lower()
    spec = SPEC_FILE.read_text(encoding="utf-8")
    for package, module in (("customtkinter", "customtkinter"), ("opencv", "cv2"), ("pillow", "PIL")):
        assert not re.search(rf"^{package}", needed, re.M) and f'"{module}"' in spec
        pattern = re.compile(rf"^\s*(import|from) {module}\b", re.M)
        assert not [p.name for p in (ROOT / "src").rglob("*.py") if pattern.search(p.read_text(encoding="utf-8"))]
    assert '"tkinter"' in spec
