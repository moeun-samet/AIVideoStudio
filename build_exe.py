import os
import sys
import shutil
import subprocess
from pathlib import Path

def build():
    root = Path(__file__).resolve().parent
    main_script = root / "main.py"
    dist_dir = root / "dist"
    assets_dir = root / "assets"

    print("=======================================================")
    print("  AI Video Studio - Optimized Standalone PyInstaller")
    print("=======================================================")

    # Exclude unused giant ML libraries that may be installed globally
    excludes = [
        "torch", "torchvision", "torchaudio",
        "scipy", "sklearn", "matplotlib",
        "onnxruntime", "tensorflow", "numba",
        "pandas", "IPython", "jupyter", "notebook",
        "funasr", "modelscope"
    ]

    ico_path = assets_dir / "icons" / "app.ico"
    cmd = [
        sys.executable, "-m", "PyInstaller",
        "--noconsole",
        "--onefile",
        "--clean",
        "--noconfirm",
        "--name=AIVideoStudio",
        "--collect-all=customtkinter",
        "--collect-all=cv2",
        "--collect-all=edge_tts",
        "--collect-all=aiohttp",
        "--collect-all=certifi",
        "--collect-all=numpy",
        "--collect-all=PIL",
        "--collect-all=requests",
        "--collect-submodules=google.genai",
        "--collect-data=google.genai",
        "--copy-metadata=google.genai",
        "--collect-submodules=src.ui.components",
        "--hidden-import=PIL._tkinter_finder",
        "--hidden-import=tkinter.colorchooser",
        "--hidden-import=winsound",
        "--hidden-import=imageio_ffmpeg",
        f"--add-data={assets_dir}{os.pathsep}assets",
    ]
    if ico_path.exists():
        cmd.append(f"--icon={ico_path}")

    for ex in excludes:
        cmd.append(f"--exclude-module={ex}")

    cmd.append(str(main_script))

    print(f"Running optimized build command...\n")
    ret = subprocess.run(cmd, cwd=str(root))
    if ret.returncode == 0:
        exe_in_dist = dist_dir / "AIVideoStudio.exe"
        exe_in_root = root / "AIVideoStudio.exe"

        if exe_in_dist.exists():
            shutil.copy2(exe_in_dist, exe_in_root)
            size_mb = os.path.getsize(exe_in_root) / (1024 * 1024)
            print("\n=======================================================")
            print("DEPLOYMENT COMPLETED SUCCESSFULLY!")
            print(f"Executable Size: {size_mb:.1f} MB")
            print(f"Location: {exe_in_root}")
            print("=======================================================")
            return True

    print("\nBUILD FAILED. Please review the output above.")
    return False

if __name__ == "__main__":
    success = build()
    sys.exit(0 if success else 1)
