"""
Generate platform icons from assets/icons/app_logo.png.

    python packaging/make_icons.py            # build packaging/icons/app.icns (macOS)
    python packaging/make_icons.py --ico      # also rebuild assets/icons/app.ico (16-256 px)

app.ico is only rewritten with --ico or when it lacks a required size, so a
hand-tuned .ico in the repo is never replaced silently.
"""
import argparse
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
SRC_PNG = ROOT / "assets" / "icons" / "app_logo.png"
ICO_PATH = ROOT / "assets" / "icons" / "app.ico"
OUT_DIR = ROOT / "packaging" / "icons"
ICNS_PATH = OUT_DIR / "app.icns"
ICO_SIZES = [16, 32, 48, 64, 128, 256]
# iconutil expects these names; (file name, pixel size)
ICONSET = [
    ("icon_16x16.png", 16), ("icon_16x16@2x.png", 32),
    ("icon_32x32.png", 32), ("icon_32x32@2x.png", 64),
    ("icon_128x128.png", 128), ("icon_128x128@2x.png", 256),
    ("icon_256x256.png", 256), ("icon_256x256@2x.png", 512),
    ("icon_512x512.png", 512), ("icon_512x512@2x.png", 1024),
]


def _square_rgba(img: Image.Image) -> Image.Image:
    img = img.convert("RGBA")
    if img.width != img.height:
        side = max(img.size)
        canvas = Image.new("RGBA", (side, side), (0, 0, 0, 0))
        canvas.paste(img, ((side - img.width) // 2, (side - img.height) // 2))
        img = canvas
    return img


def build_icns(src: Image.Image) -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    iconutil = shutil.which("iconutil")
    if iconutil:
        with tempfile.TemporaryDirectory() as tmp:
            iconset = Path(tmp) / "app.iconset"
            iconset.mkdir()
            for name, px in ICONSET:
                src.resize((px, px), Image.LANCZOS).save(iconset / name)
            subprocess.run([iconutil, "-c", "icns", str(iconset), "-o", str(ICNS_PATH)], check=True)
    else:
        src.resize((1024, 1024), Image.LANCZOS).save(ICNS_PATH, format="ICNS")
    print(f"[icons] wrote {ICNS_PATH.relative_to(ROOT)} ({'iconutil' if iconutil else 'Pillow'})")


def ico_sizes(path: Path) -> set:
    try:
        with Image.open(path) as im:
            return {w for (w, h) in im.info.get("sizes", set())}
    except Exception:
        return set()


def build_ico(src: Image.Image) -> None:
    src.save(ICO_PATH, format="ICO", sizes=[(s, s) for s in ICO_SIZES])
    print(f"[icons] wrote {ICO_PATH.relative_to(ROOT)} sizes={ICO_SIZES}")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--ico", action="store_true", help="rebuild assets/icons/app.ico")
    ap.add_argument("--no-icns", action="store_true", help="skip the macOS .icns")
    args = ap.parse_args()

    if not SRC_PNG.is_file():
        print(f"[icons] ERROR: {SRC_PNG} not found", file=sys.stderr)
        return 1
    src = _square_rgba(Image.open(SRC_PNG))
    if src.width < 1024:
        print(f"[icons] WARNING: {SRC_PNG.name} is {src.width}px; macOS wants 1024px. "
              f"Large Finder/Dock icons will be upscaled and look soft. Replace it with a 1024px PNG.")

    if not args.no_icns:
        build_icns(src)

    missing = set(ICO_SIZES) - ico_sizes(ICO_PATH)
    if args.ico or missing:
        if missing and not args.ico:
            print(f"[icons] app.ico missing sizes {sorted(missing)}; rebuilding")
        build_ico(src)
    else:
        print(f"[icons] {ICO_PATH.relative_to(ROOT)} already has sizes {ICO_SIZES}; kept")
    return 0


if __name__ == "__main__":
    sys.exit(main())
