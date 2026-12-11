"""
Download the pinned `uv` binary for this platform into packaging/vendor/uv/ and verify its
SHA-256. The app bundles it to install the optional Voice Clone engine on users' machines.

    python packaging/fetch_uv.py            # current platform
    python packaging/fetch_uv.py --print    # just print the target path
"""
import argparse
import hashlib
import io
import platform
import shutil
import stat
import sys
import tarfile
import urllib.request
import zipfile
from pathlib import Path

UV_VERSION = "0.13.9"
# Official checksums from https://github.com/astral-sh/uv/releases/tag/0.13.9 (<asset>.sha256)
ASSETS = {
    ("darwin", "arm64"): ("uv-aarch64-apple-darwin.tar.gz",
                          "5aeca67f2283f75235de40d0bd9c0a5bbc5fce23b6d48b3bf9fa1b2db08382ca"),
    ("darwin", "x86_64"): ("uv-x86_64-apple-darwin.tar.gz",
                           "617a3211261b0fc739562f0071aa34e9739797c510208ede8e2977c30903d041"),
    ("win32", "AMD64"): ("uv-x86_64-pc-windows-msvc.zip",
                         "edd61f7f5728a56cc62455386661860bdfc7bab65872f39b0c25bdcc1d8e1beb"),
}
ROOT = Path(__file__).resolve().parent.parent
VENDOR = ROOT / "packaging" / "vendor" / "uv"


def target_path() -> Path:
    return VENDOR / ("uv.exe" if sys.platform == "win32" else "uv")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--print", action="store_true")
    args = ap.parse_args()
    dest = target_path()
    if args.print:
        print(dest)
        return 0

    key = (sys.platform, platform.machine())
    if key not in ASSETS:
        print(f"[uv] no pinned uv build for {key}", file=sys.stderr)
        return 1
    asset, sha = ASSETS[key]
    stamp = VENDOR / f".{asset}.ok"
    if dest.is_file() and stamp.is_file() and stamp.read_text().strip() == sha:
        print(f"[uv] {dest.relative_to(ROOT)} already verified (uv {UV_VERSION})")
        return 0

    url = f"https://github.com/astral-sh/uv/releases/download/{UV_VERSION}/{asset}"
    print(f"[uv] downloading {url}")
    with urllib.request.urlopen(url, timeout=120) as r:
        data = r.read()
    got = hashlib.sha256(data).hexdigest()
    if got != sha:
        print(f"[uv] SHA-256 mismatch for {asset}: expected {sha}, got {got}", file=sys.stderr)
        return 1

    name = "uv.exe" if sys.platform == "win32" else "uv"
    if asset.endswith(".zip"):
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            member = next(m for m in z.namelist() if m.rsplit("/", 1)[-1] == name)
            payload = z.read(member)
    else:
        with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as t:
            member = next(m for m in t.getmembers() if m.name.rsplit("/", 1)[-1] == name)
            payload = t.extractfile(member).read()

    if VENDOR.exists():
        shutil.rmtree(VENDOR)
    VENDOR.mkdir(parents=True)
    dest.write_bytes(payload)
    dest.chmod(dest.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    stamp.write_text(sha)
    print(f"[uv] verified uv {UV_VERSION} -> {dest.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
