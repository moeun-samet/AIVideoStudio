"""P1-1d: the third-party source bundle and the notices link check (T-L6).

The bundle is built from local git repositories standing in for the pins, so the test needs
no network; release CI builds the real one.
"""
import hashlib
import importlib.util
import subprocess
import tarfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


def _load(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / "packaging" / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


sb = _load("make_source_bundle")
links = _load("check_notice_links")


def git(*args, cwd):
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args],
                          cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


def fake_upstream(tmp_path, name, files, tag=None):
    repo = tmp_path / "upstream" / name
    repo.mkdir(parents=True)
    git("init", "-q", cwd=repo)
    git("config", "uploadpack.allowReachableSHA1InWant", "true", cwd=repo)
    for rel, text in files.items():
        (repo / rel).parent.mkdir(parents=True, exist_ok=True)
        (repo / rel).write_text(text)
    git("add", "-A", cwd=repo)
    git("commit", "-q", "-m", "x", cwd=repo)
    if tag:
        git("tag", tag, cwd=repo)
    (repo / "untracked.o").write_text("build output")          # never bundled
    return {"url": repo.as_uri(), "commit": git("rev-parse", "HEAD", cwd=repo), "license": "LGPL-2.1-or-later",
            **({"tag": tag} if tag else {})}


@pytest.fixture
def pins(tmp_path):
    return {"liba": fake_upstream(tmp_path, "liba", {"COPYING": "LGPL", "src/a.c": "int a;"}, tag="v1.0"),
            "libb": fake_upstream(tmp_path, "libb", {"b.c": "int b;"})}


def members(path):
    with tarfile.open(path) as t:
        return {m.name: m for m in t.getmembers()}


def test_bundle_has_every_pin_at_its_commit_and_the_build_scripts(tmp_path, pins):
    script = tmp_path / "thirdparty-script.sh"
    script.write_text("echo build")
    sb_build = [sb.THIRDPARTY / "pins.toml", sb.THIRDPARTY / "check_native.py"]
    out = sb.make_bundle("9.9.9", tmp_path / "out", tmp_path / "work", pins=pins, build=sb_build)
    assert out.name == "third-party-sources-9.9.9.tar.xz"
    m = members(out)
    top = "third-party-sources-9.9.9"
    commit_b = pins["libb"]["commit"][:12]
    assert {f"{top}/liba-v1.0/COPYING", f"{top}/liba-v1.0/src/a.c", f"{top}/libb-{commit_b}/b.c",
            f"{top}/build/pins.toml", f"{top}/build/check_native.py", f"{top}/README.txt"} == set(m)
    with tarfile.open(out) as t:
        readme = t.extractfile(f"{top}/README.txt").read().decode()
    assert pins["liba"]["commit"] in readme and "build_ffmpeg_cli.sh" in readme
    assert all(x.mtime == sb.MTIME and x.uid == 0 for x in m.values())


def test_bundle_bytes_are_reproducible(tmp_path, pins):
    a = sb.make_bundle("1", tmp_path / "a", tmp_path / "wa", pins=pins, build=[])
    b = sb.make_bundle("1", tmp_path / "b", tmp_path / "wb", pins=pins, build=[])
    assert hashlib.sha256(a.read_bytes()).digest() == hashlib.sha256(b.read_bytes()).digest()


def test_a_commit_that_does_not_match_its_pin_stops_the_bundle(tmp_path, pins):
    pins["liba"]["commit"] = pins["libb"]["commit"]               # not in liba's repo
    with pytest.raises(subprocess.CalledProcessError):
        sb.make_bundle("1", tmp_path / "o", tmp_path / "w", pins=pins, build=[])
    pins = {"liba": fake_upstream(tmp_path / "x", "liba", {"a": "1"}, tag="v2")}
    pins["liba"]["tag"] = "v3"                                     # not the pinned commit's tag
    with pytest.raises(SystemExit, match="tag v3"):
        sb.make_bundle("1", tmp_path / "o2", tmp_path / "w2", pins=pins, build=[])


def test_build_folder_is_packaging_thirdparty():
    files = sb.build_files()
    assert sb.THIRDPARTY / "pins.toml" in files and sb.THIRDPARTY / "check_native.py" in files
    assert all(sb.THIRDPARTY in p.parents for p in files)


# ------------------------------------------------------------------ T-L6 link check
NOTICES = {"components": [
    {"name": "A", "source_url": "https://a.example/src.tar.gz", "homepage": "https://a.example/"},
    {"name": "B", "source_url": "https://a.example/src.tar.gz", "homepage": ""},
    {"name": "C", "source_url": "https://github.com/o/r/releases/download/v1/third-party-sources-1.tar.xz"},
    {"name": "D", "source_url": "see the folder", "homepage": "mailto:x@example.invalid"},
]}


def test_links_are_collected_once_per_url_and_skips_apply():
    got = links.links(NOTICES, skip=["https://github.com/o/r/releases/download/"])
    assert got == {"https://a.example/src.tar.gz": ["A", "B"], "https://a.example/": ["A"]}


def test_a_link_counts_as_broken_only_after_three_failures():
    calls = {}

    def status(url):
        calls[url] = calls.get(url, 0) + 1
        if "flaky" in url:
            return 200 if calls[url] == 3 else 503
        if "error" in url:
            raise OSError("reset")
        return 404 if "gone" in url else 200

    broken = links.check(["https://ok/", "https://flaky/", "https://gone/", "https://error/"], status=status,
                         sleep=lambda s: None)
    assert broken == {"https://gone/": "HTTP 404", "https://error/": "OSError: reset"}
    assert calls["https://flaky/"] == 3 and calls["https://ok/"] == 1
