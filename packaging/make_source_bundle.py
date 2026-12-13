"""
P1-1d: the complete source of the native code we ship, as one release asset.

    python packaging/make_source_bundle.py --version 1.2.0 [--out dist] [--work build/source-bundle]

Writes <out>/third-party-sources-<version>.tar.xz with:
- <name>-<tag or commit>/   every source in packaging/thirdparty/pins.toml at its pinned
                            commit (with submodules, which libplacebo needs), unpatched;
- build/                    packaging/thirdparty as it was for this release: pins, our patches
                            (applied by the build scripts), the build scripts and the licence gate;
- README.txt                what is inside and how to rebuild.

That is the complete corresponding source for the LGPL libraries (libmpv, FFmpeg libraries,
libplacebo, FriBidi) and for the GPL FFmpeg program with x264: the sources plus the scripts
used to control their compilation. Every commit is checked: the build stops when a tag or
commit does not match the pin. Archives are written deterministically (sorted names, fixed
owner and mtime), so the same pins give the same bytes. xz is used because Python's standard
library has it.
"""
import argparse
import io
import os
import shutil
import subprocess
import sys
import tarfile
import tomllib
from pathlib import Path
from typing import Dict, List, Optional

ROOT = Path(__file__).resolve().parent.parent
THIRDPARTY = ROOT / "packaging" / "thirdparty"
PINS = THIRDPARTY / "pins.toml"
MTIME = 1_700_000_000           # fixed, so archives are reproducible

README = """AI Video Studio {version}: third-party native sources
=====================================================

This archive is the complete source of the native third-party code shipped with
AI Video Studio {version}, together with the scripts used to build it.

{listing}

build/ holds packaging/thirdparty from the release: pins.toml (sources, commits and
licences as built), patches/ (our changes, applied by the build scripts), the build
scripts (macos/, windows/) and check_native.py (the licence gate each build passes).

To rebuild on macOS (arm64, Xcode and git needed), from a checkout of the application's
source at this release:

    python3.12 -m venv .venv-native
    .venv-native/bin/pip install -r packaging/thirdparty/requirements-build.txt
    PYTHON=.venv-native/bin/python bash packaging/thirdparty/macos/build_libmpv.sh build/thirdparty-macos
    PYTHON=.venv-native/bin/python bash packaging/thirdparty/macos/build_ffmpeg_cli.sh build/thirdparty-macos

The scripts fetch the same commits as the folders here. To use these folders instead,
copy each one to build/thirdparty-macos/src/<name> (for example src/ffmpeg) as a git
repository at its commit; the scripts then reuse them.

To replace a library in an installed app, see the notes in the app's Licences screen.
"""


def load_pins(path: Path = PINS) -> Dict[str, dict]:
    return tomllib.loads(path.read_text(encoding="utf-8"))


def folder_name(name: str, pin: dict) -> str:
    return f"{name}-{pin.get('tag') or pin['commit'][:12]}"


def _git(*args, cwd=None) -> str:
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


def fetch(name: str, pin: dict, work: Path) -> Path:
    """A checkout of exactly the pinned commit (and its submodules), reused when present."""
    d = work / name
    if (d / ".git").exists():
        try:
            if _git("rev-parse", "HEAD", cwd=d) == pin["commit"]:
                return d
        except subprocess.CalledProcessError:
            pass
        shutil.rmtree(d)
    d.mkdir(parents=True)
    _git("init", "-q", cwd=d)
    if pin.get("subdir"):                     # only this folder of a large repository
        _git("sparse-checkout", "set", pin["subdir"], cwd=d)
        _git("fetch", "-q", "--depth", "1", "--filter=blob:none", pin["url"], pin["commit"], cwd=d)
    else:
        _git("fetch", "-q", "--depth", "1", pin["url"], pin["commit"], cwd=d)
    _git("checkout", "-q", "FETCH_HEAD", cwd=d)
    got = _git("rev-parse", "HEAD", cwd=d)
    if got != pin["commit"]:
        raise SystemExit(f"{name}: fetched {got}, pinned {pin['commit']}")
    if pin.get("tag"):
        tag_commit = _git("ls-remote", pin["url"], f"refs/tags/{pin['tag']}^{{}}", f"refs/tags/{pin['tag']}")
        commits = [line.split()[0] for line in tag_commit.splitlines() if line.strip()]
        if pin["commit"] not in commits:
            raise SystemExit(f"{name}: tag {pin['tag']} is {commits}, pinned {pin['commit']}")
    if pin.get("submodules"):
        _git("submodule", "update", "-q", "--init", "--recursive", "--depth", "1", cwd=d)
    return d


def tracked_files(repo: Path) -> List[Path]:
    """Files git tracks, submodules included (no .git, nothing generated)."""
    out = _git("ls-files", "-z", "--recurse-submodules", cwd=repo)
    return sorted(repo / p for p in out.split("\0") if p)


def _add(tar: tarfile.TarFile, path: Path, arcname: str) -> None:
    info = tar.gettarinfo(str(path), arcname)
    info.uid = info.gid = 0
    info.uname = info.gname = ""
    info.mtime = MTIME
    if info.issym():
        tar.addfile(info)
    else:
        info.mode = 0o755 if os.access(path, os.X_OK) else 0o644
        with open(path, "rb") as f:
            tar.addfile(info, f)


def _add_text(tar: tarfile.TarFile, arcname: str, text: str) -> None:
    data = text.encode("utf-8")
    info = tarfile.TarInfo(arcname)
    info.size, info.mtime, info.mode = len(data), MTIME, 0o644
    tar.addfile(info, io.BytesIO(data))


def build_files() -> List[Path]:
    """packaging/thirdparty as shipped: everything git tracks there."""
    return [p for p in tracked_files(ROOT) if THIRDPARTY in p.parents]


def make_bundle(version: str, out_dir: Path, work: Path, pins: Optional[Dict[str, dict]] = None,
                build: Optional[List[Path]] = None) -> Path:
    pins = load_pins() if pins is None else pins
    build = build_files() if build is None else build
    top = f"third-party-sources-{version}"
    out_dir.mkdir(parents=True, exist_ok=True)
    target = out_dir / f"{top}.tar.xz"
    listing = "\n".join(f"  {folder_name(n, p) + '/':<34} {p['license']:<20} {p['url']} @ {p['commit']}"
                        for n, p in pins.items())
    with tarfile.open(target, "w:xz", format=tarfile.PAX_FORMAT) as tar:
        _add_text(tar, f"{top}/README.txt", README.format(version=version, listing=listing))
        # a pin with `subdir` ships only that folder and the repository's root files
        for path in sorted(build):
            _add(tar, path, f"{top}/build/{path.relative_to(THIRDPARTY).as_posix()}")
        for name, pin in pins.items():
            repo = fetch(name, pin, work)
            base = f"{top}/{folder_name(name, pin)}"
            only = repo / pin["subdir"] if pin.get("subdir") else None
            for path in tracked_files(repo):
                if only is not None and only not in path.parents and path.parent != repo:
                    continue                  # root files (licence, README) stay
                if path.is_file() or path.is_symlink():
                    _add(tar, path, f"{base}/{path.relative_to(repo).as_posix()}")
            print(f"  {name}: {pin['commit']}", flush=True)
    return target


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.strip().splitlines()[0])
    ap.add_argument("--version", required=True)
    ap.add_argument("--out", type=Path, default=ROOT / "dist")
    ap.add_argument("--work", type=Path, default=ROOT / "build" / "source-bundle")
    args = ap.parse_args(argv)
    target = make_bundle(args.version, args.out, args.work)
    print(f"{target} ({target.stat().st_size / 1e6:.1f} MB)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
