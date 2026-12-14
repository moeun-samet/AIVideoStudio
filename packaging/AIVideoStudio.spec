# -*- mode: python ; coding: utf-8 -*-
"""
Cross-platform PyInstaller spec (onedir). Build from the project root:

    pyinstaller --noconfirm --clean --distpath dist --workpath build/pyinstaller packaging/AIVideoStudio.spec

Windows -> dist/AIVideoStudio/AIVideoStudio.exe
macOS   -> dist/AI Video Studio.app
All paths are relative to this file, so it builds on any machine.
"""
import os
import re
import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_all, collect_data_files, collect_submodules, copy_metadata

ROOT = Path(SPECPATH).resolve().parent
IS_WIN = sys.platform == "win32"
IS_MAC = sys.platform == "darwin"

meta = {}
exec((ROOT / "src" / "__version__.py").read_text(encoding="utf-8"), meta)
VERSION = meta["__version__"]
APP_NAME = meta["APP_NAME"]
APP_ID = meta["APP_ID"]
BUNDLE_ID = meta["BUNDLE_ID"]
PUBLISHER = meta["PUBLISHER"]
COPYRIGHT_HOLDER = meta["COPYRIGHT_HOLDER"]

# ---------------------------------------------------------------- data files
# Only assets/ (read-only resources). Never config.json, voice_profiles.json, data/, logs/.
SKIP_NAMES = {".DS_Store", "Thumbs.db", "desktop.ini"}
SKIP_DIRS = {".ref_cache", "__pycache__"}
datas = []
for dirpath, dirnames, filenames in os.walk(ROOT / "assets"):
    dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
    rel = Path(dirpath).relative_to(ROOT)
    for fn in filenames:
        if fn not in SKIP_NAMES:
            datas.append((str(Path(dirpath) / fn), str(rel)))

# Voice Clone engine source: copied into the user's data dir by the in-app installer
# (src/services/voxcpm_engine_installer.py). Data only; never imported by the app.
VOX = ROOT / "VoxCPM"
for dirpath, dirnames, filenames in os.walk(VOX / "src" / "voxcpm"):
    dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
    rel = Path("engines") / "voxcpm" / Path(dirpath).relative_to(VOX)
    for fn in filenames:
        if fn not in SKIP_NAMES and not fn.endswith((".pyc", ".pyo")):
            datas.append((str(Path(dirpath) / fn), str(rel)))
for fn in ("voxcpm_worker.py", "engine-requirements.txt", "LICENSE"):
    datas.append((str(VOX / fn), str(Path("engines") / "voxcpm")))

# Third-party notices and this app's LICENSE (packaging/make_notices.py writes build/licenses)
LICENSES = ROOT / "build" / "licenses"
if not (LICENSES / "notices.json").is_file():
    raise SystemExit(f"{LICENSES} missing: run `python packaging/make_notices.py --check` first")
for dirpath, _dirnames, filenames in os.walk(LICENSES):
    rel = Path("licenses") / Path(dirpath).relative_to(LICENSES)
    for fn in filenames:
        datas.append((str(Path(dirpath) / fn), str(rel)))
datas.append((str(ROOT / "LICENSE"), "."))

binaries = []
# Pinned, checksum-verified uv (packaging/fetch_uv.py) used to build the engine's Python env
UV_BIN = ROOT / "packaging" / "vendor" / "uv" / ("uv.exe" if IS_WIN else "uv")
if not UV_BIN.is_file():
    raise SystemExit(f"{UV_BIN} missing: run `python packaging/fetch_uv.py` first")
binaries.append((str(UV_BIN), "tools"))

hiddenimports = ["PIL._tkinter_finder", "tkinter.colorchooser"]
if IS_WIN:
    hiddenimports.append("winsound")

for pkg in ("customtkinter", "edge_tts", "certifi"):
    d, b, h = collect_all(pkg)
    datas += d
    binaries += b
    hiddenimports += h

# FFmpeg program. Our own build (packaging/thirdparty, P1-1c) goes to tools/ when it exists
# (AIVS_FFMPEG_CLI or the default build output); the app prefers it. Otherwise the
# imageio-ffmpeg binary is bundled, as before. make_notices.py uses the same rule.
FFMPEG_CLI = Path(os.environ.get("AIVS_FFMPEG_CLI") or
                  ROOT / "build" / ("thirdparty-windows/out/tools/ffmpeg.exe" if IS_WIN
                                    else "thirdparty-macos/out/tools/ffmpeg"))
d, b, h = collect_all("imageio_ffmpeg")
ffmpeg_files = [(src, dst) for (src, dst) in d if re.search(r"[/\\]binaries[/\\]ffmpeg", src)]
datas += [x for x in d if x not in ffmpeg_files]
binaries += b
hiddenimports += h
if FFMPEG_CLI.is_file():
    binaries.append((str(FFMPEG_CLI), "tools"))
elif ffmpeg_files:
    # placed/signed as an executable (required for macOS notarization)
    binaries += ffmpeg_files
else:
    raise SystemExit("no FFmpeg program: build packaging/thirdparty or pip install imageio-ffmpeg")

# ---------------------------------------------------------------- the Qt editor (beta)
# Bundled when the build env has PySide6 (requirements-qt.txt): then our own LGPL libmpv must
# be bundled too (packaging/thirdparty; AIVS_LIBMPV_DIR or the default build output). The
# libraries stay separate files (onedir), so users can replace them (LGPL).
try:
    import PySide6  # noqa: F401
    HAS_QT = True
except ImportError:
    HAS_QT = False
if HAS_QT:
    default = ROOT / "build" / ("thirdparty-windows/out/bin" if IS_WIN else "thirdparty-macos/out/lib")
    LIBMPV_DIR = Path(os.environ.get("AIVS_LIBMPV_DIR") or default)
    lib_glob = "*.dll" if IS_WIN else "*.dylib"
    libmpv_name = "libmpv-2.dll" if IS_WIN else "libmpv.2.dylib"
    if (LIBMPV_DIR / libmpv_name).is_file():
        for lib in sorted(LIBMPV_DIR.glob(lib_glob)):
            binaries.append((str(lib), "."))
        hiddenimports += ["mpv"]
    hiddenimports += [
        "PySide6.QtCore", "PySide6.QtGui", "PySide6.QtWidgets",
        "PySide6.QtSvg", "PySide6.QtMultimedia", "PySide6.QtMultimediaWidgets",
    ]

datas += collect_data_files("google.genai")
datas += copy_metadata("google.genai")
hiddenimports += collect_submodules("google.genai")
hiddenimports += collect_submodules("src")

EXCLUDES = [
    # Heavy ML stacks belong to the optional VoxCPM engine, never to the main app
    "torch", "torchvision", "torchaudio", "voxcpm", "VoxCPM",
    "scipy", "sklearn", "matplotlib", "onnxruntime", "tensorflow", "numba",
    "pandas", "IPython", "jupyter", "notebook", "funasr", "modelscope",
    "pytest", "PyInstaller", "unittest", "pydoc", "doctest",
    # Unused PySide6 submodules that inflate dist size without being imported by src/ui_qt
    "PySide6.QtQml", "PySide6.QtQuick", "PySide6.QtQuickWidgets",
    "PySide6.QtPdf", "PySide6.QtPdfWidgets", "PySide6.QtSql", "PySide6.QtTest",
    "PySide6.QtDesigner", "PySide6.QtHelp", "PySide6.QtPrintSupport",
    "PySide6.QtPositioning", "PySide6.QtBluetooth", "PySide6.QtNfc",
    "PySide6.QtSensors", "PySide6.QtSerialPort", "PySide6.QtWebSockets",
    "PySide6.QtWebChannel", "PySide6.QtXml", "PySide6.QtCharts",
    "PySide6.QtDataVisualization", "PySide6.QtScxml", "PySide6.QtStateMachine",
    "PySide6.QtRemoteObjects",
]
if HAS_QT:
    # Qt Studio uses libmpv + FFmpeg + PIL instead of legacy OpenCV (~125 MB saved)
    EXCLUDES += ["cv2"]

a = Analysis(
    [str(ROOT / "main.py")],
    pathex=[str(ROOT)],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=EXCLUDES,
    # LGPL: edge-tts and python-mpv ship as plain .py files (not inside the PYZ archive) so
    # users can replace them with a modified version. packaging/make_notices.py --check
    # enforces this.
    module_collection_mode={"edge_tts": "py", "edge_playback": "py", "mpv": "py"},
    noarchive=False,
    optimize=1,
)
# Strip redundant/unused Qt QML/PDF/translation assets & heavy AVIF plugin to keep EXE/Setup compact
_BLOAT_RE = re.compile(
    r"(?:^|[/\\])(?:PySide6[/\\](?:qml|translations)|Qt6(?:Qml|Quick|Pdf)|Qt(?:Qml|Quick|Pdf)|_avif\.cp)",
    re.IGNORECASE,
)
a.binaries = [x for x in a.binaries if not _BLOAT_RE.search(x[0]) and not _BLOAT_RE.search(x[1])]
a.datas = [x for x in a.datas if not _BLOAT_RE.search(x[0]) and not _BLOAT_RE.search(x[1])]
if FFMPEG_CLI.is_file():
    # PyInstaller's own imageio-ffmpeg hook collects its binary too; ours replaces it
    imageio_bin = re.compile(r"imageio_ffmpeg[/\\]binaries[/\\]ffmpeg")
    a.binaries = [x for x in a.binaries if not imageio_bin.search(x[0])]
    a.datas = [x for x in a.datas if not imageio_bin.search(x[0])]
pyz = PYZ(a.pure)

# ---------------------------------------------------------------- Windows version resource
version_file = None
if IS_WIN:
    from PyInstaller.utils.win32.versioninfo import (
        FixedFileInfo, StringFileInfo, StringStruct, StringTable, VarFileInfo, VarStruct, VSVersionInfo,
    )
    nums = tuple((list(int(x) for x in re.findall(r"\d+", VERSION)) + [0, 0, 0, 0])[:4])
    vinfo = VSVersionInfo(
        ffi=FixedFileInfo(filevers=nums, prodvers=nums),
        kids=[
            StringFileInfo([StringTable("040904B0", [
                StringStruct("CompanyName", PUBLISHER),
                StringStruct("FileDescription", APP_NAME),
                StringStruct("FileVersion", VERSION),
                StringStruct("InternalName", APP_ID),
                StringStruct("OriginalFilename", f"{APP_ID}.exe"),
                StringStruct("ProductName", APP_NAME),
                StringStruct("ProductVersion", VERSION),
                StringStruct("LegalCopyright", f"Copyright (c) 2026 {COPYRIGHT_HOLDER}"),
            ])]),
            VarFileInfo([VarStruct("Translation", [1033, 1200])]),
        ],
    )
    version_file = str(Path(workpath) / "version_info.txt")
    Path(workpath).mkdir(parents=True, exist_ok=True)
    Path(version_file).write_text(str(vinfo), encoding="utf-8")

if IS_WIN:
    icon = str(ROOT / "assets" / "icons" / "app.ico")
elif IS_MAC:
    icns = ROOT / "packaging" / "icons" / "app.icns"
    icon = str(icns) if icns.exists() else None
else:
    icon = None

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name=APP_ID,
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,  # UPX raises AV false positives and breaks macOS code signing
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,  # signing happens in packaging/macos/sign_and_notarize.sh
    entitlements_file=None,
    icon=icon,
    version=version_file,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name=APP_ID,
)

if IS_MAC:
    usage_km_en = (
        "AI Video Studio ត្រូវការចូលប្រើឯកសារវីដេអូ និងសំឡេងដែលអ្នកជ្រើសរើស ដើម្បីបង្កើតសំឡេងអត្ថាធិប្បាយ និងរក្សាទុកវីដេអូ។ "
        "AI Video Studio needs access to the video and audio files you choose, to create narration and save your videos."
    )
    app = BUNDLE(
        coll,
        name=f"{APP_NAME}.app",
        icon=icon,
        bundle_identifier=BUNDLE_ID,
        version=VERSION,
        info_plist={
            "CFBundleName": APP_NAME,
            "CFBundleDisplayName": APP_NAME,
            "CFBundleShortVersionString": VERSION,
            "CFBundleVersion": VERSION,
            "NSHighResolutionCapable": True,
            "NSRequiresAquaSystemAppearance": False,
            "LSMinimumSystemVersion": "12.0",
            "LSApplicationCategoryType": "public.app-category.video",
            "NSHumanReadableCopyright": f"© 2026 {COPYRIGHT_HOLDER}",
            "NSDesktopFolderUsageDescription": usage_km_en,
            "NSDocumentsFolderUsageDescription": usage_km_en,
            "NSDownloadsFolderUsageDescription": usage_km_en,
            "NSRemovableVolumesUsageDescription": usage_km_en,
        },
    )
