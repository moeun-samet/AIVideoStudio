"""
AI Video Studio - Windows 11 GUI Setup Wizard (.exe)
Installs AIVideoStudio.exe, Khmer Fonts, VoxCPM Voice Clone, FFmpeg,
Windows 11 Installed Apps registration, and Desktop / Start Menu shortcuts.
"""
import os
import sys
import time
import shutil
import subprocess
import threading
import winreg
from pathlib import Path
import tkinter as tk
from tkinter import filedialog
import customtkinter as ctk
from PIL import Image

ctk.set_appearance_mode("Dark")
ctk.set_default_color_theme("dark-blue")


def _resource_path(rel_path: str) -> Path:
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))
    return base / rel_path


def _source_root() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def _find_python312() -> str:
    candidates = [
        r"C:\Program Files\Python312\python.exe",
        os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs", "Python", "Python312", "python.exe"),
    ]
    for c in candidates:
        if c and os.path.isfile(c):
            return c
    try:
        res = subprocess.run(
            ["py", "-3.12", "-c", "import sys; print(sys.executable)"],
            capture_output=True, text=True, creationflags=subprocess.CREATE_NO_WINDOW
        )
        p = res.stdout.strip()
        if res.returncode == 0 and p and os.path.isfile(p):
            return p
    except Exception:
        pass
    py = shutil.which("python")
    if py and "WindowsApps" not in py:
        return py
    return ""


def _create_shortcut(lnk_path: Path, target_path: Path, work_dir: Path, icon_path: Path, desc: str):
    ps_cmd = (
        f'$ws = New-Object -ComObject WScript.Shell; '
        f'$sc = $ws.CreateShortcut("{lnk_path}"); '
        f'$sc.TargetPath = "{target_path}"; '
        f'$sc.WorkingDirectory = "{work_dir}"; '
        f'$sc.Description = "{desc}"; '
        + (f'$sc.IconLocation = "{icon_path},0"; ' if icon_path.exists() else "")
        + '$sc.Save()'
    )
    subprocess.run(
        ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", ps_cmd],
        creationflags=subprocess.CREATE_NO_WINDOW,
        check=True,
    )


class SetupWizard(ctk.CTk):
    def __init__(self):
        super().__init__()
        self.title("AI Video Studio - Windows 11 Setup")
        self.geometry("560x480")
        self.resizable(False, False)
        self.configure(fg_color="#0e0e11")

        ico = _resource_path("assets/icons/app.ico")
        if ico.exists():
            try:
                self.iconbitmap(str(ico))
            except Exception:
                pass

        self.src_root = _source_root()
        self.install_dir = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "Programs" / "AIVideoStudio"
        self.installed_exe = self.install_dir / "AIVideoStudio.exe"
        self.is_installing = False
        self.install_done = False

        self._build_ui()

    def _build_ui(self):
        # Header
        hdr = ctk.CTkFrame(self, fg_color="#16161e", corner_radius=0, height=96)
        hdr.pack(fill="x")
        hdr.pack_propagate(False)

        logo_p = _resource_path("assets/icons/app_logo.png")
        if logo_p.exists():
            img = ctk.CTkImage(Image.open(logo_p), size=(56, 56))
            ctk.CTkLabel(hdr, image=img, text="").pack(side="left", padx=(24, 14), pady=20)

        tbox = ctk.CTkFrame(hdr, fg_color="transparent")
        tbox.pack(side="left", pady=20)
        ctk.CTkLabel(
            tbox, text="AI Video Studio Setup",
            font=ctk.CTkFont(family="Segoe UI", size=20, weight="bold"),
            text_color="#f8fafc"
        ).pack(anchor="w")
        ctk.CTkLabel(
            tbox, text="v1.0.0 • Windows 11 Desktop Installer (Khmer Narration & Voice Clone)",
            font=ctk.CTkFont(family="Segoe UI", size=11),
            text_color="#94a3b8"
        ).pack(anchor="w")

        # Body
        body = ctk.CTkFrame(self, fg_color="transparent")
        body.pack(fill="both", expand=True, padx=24, pady=18)

        # Install Path Card (Editable + Browse button)
        path_card = ctk.CTkFrame(body, fg_color="#1a1a22", border_width=1, border_color="#2a2a36", corner_radius=8)
        path_card.pack(fill="x", pady=(0, 12))
        ctk.CTkLabel(
            path_card, text="ទីតាំងដំឡើង (Install Location):",
            font=ctk.CTkFont(family="Khmer OS Battambang", size=11, weight="bold"),
            text_color="#e2e8f0"
        ).pack(anchor="w", padx=12, pady=(8, 4))

        path_row = ctk.CTkFrame(path_card, fg_color="transparent")
        path_row.pack(fill="x", padx=12, pady=(0, 10))
        path_row.grid_columnconfigure(0, weight=1)

        self.entry_install_dir = ctk.CTkEntry(
            path_row,
            fg_color="#111116",
            border_color="#2e2e3e",
            text_color="#38bdf8",
            font=ctk.CTkFont(family="Consolas", size=11),
            height=34
        )
        self.entry_install_dir.insert(0, str(self.install_dir))
        self.entry_install_dir.grid(row=0, column=0, sticky="ew", padx=(0, 8))

        self.btn_browse_dir = ctk.CTkButton(
            path_row,
            text="ជ្រើសរើស (Browse)",
            font=ctk.CTkFont(family="Khmer OS Battambang", size=11, weight="bold"),
            fg_color="#23232b",
            hover_color="#32323e",
            text_color="#e2e8f0",
            width=125,
            height=34,
            command=self._browse_install_dir
        )
        self.btn_browse_dir.grid(row=0, column=1)

        # Options Card
        opt_card = ctk.CTkFrame(body, fg_color="#1a1a22", border_width=1, border_color="#2a2a36", corner_radius=8)
        opt_card.pack(fill="x", pady=(0, 14))

        self.var_desktop = tk.BooleanVar(value=True)
        self.var_fonts = tk.BooleanVar(value=True)
        self.var_voxcpm = tk.BooleanVar(value=True)

        for var, txt in [
            (self.var_desktop, "បង្កើត Icon លើ Desktop និង Start Menu (Create Desktop Shortcut)"),
            (self.var_fonts, "ដំឡើងពុម្ពអក្សរខ្មែរ (Kantumruy Pro & Khmer OS Battambang)"),
            (self.var_voxcpm, "រៀបចំប្រព័ន្ធ Voice Clone (VoxCPM) និង FFmpeg"),
        ]:
            ctk.CTkCheckBox(
                opt_card, text=txt, variable=var,
                font=ctk.CTkFont(family="Khmer OS Battambang", size=11),
                text_color="#e2e8f0", fg_color="#2563eb", hover_color="#1d4ed8"
            ).pack(anchor="w", padx=12, pady=6)

        # Progress Area
        self.lbl_status = ctk.CTkLabel(
            body, text="រួចរាល់សម្រាប់ការដំឡើងលើ Windows 11។ សូមចុច 'ដំឡើងឥឡូវនេះ'។",
            font=ctk.CTkFont(family="Khmer OS Battambang", size=11),
            text_color="#94a3b8",
            wraplength=500,
            justify="left"
        )
        self.lbl_status.pack(anchor="w", pady=(2, 4))

        self.progress = ctk.CTkProgressBar(body, height=12, progress_color="#2563eb")
        self.progress.pack(fill="x", pady=(0, 14))
        self.progress.set(0)

        # Action Buttons
        btn_row = ctk.CTkFrame(body, fg_color="transparent")
        btn_row.pack(fill="x", side="bottom")

        self.btn_install = ctk.CTkButton(
            btn_row, text="ដំឡើងឥឡូវនេះ (Install)",
            font=ctk.CTkFont(family="Khmer OS Battambang", size=13, weight="bold"),
            fg_color="#2563eb", hover_color="#1d4ed8", text_color="#ffffff",
            height=42, corner_radius=8, command=self._on_install_click
        )
        self.btn_install.pack(side="left", fill="x", expand=True, padx=(0, 8))

        self.btn_close = ctk.CTkButton(
            btn_row, text="បិទ (Close)",
            font=ctk.CTkFont(family="Khmer OS Battambang", size=12),
            fg_color="#23232b", hover_color="#32323e", text_color="#e2e8f0",
            width=110, height=42, corner_radius=8, command=self.destroy
        )
        self.btn_close.pack(side="right")

    def _set_status(self, msg: str, pct: float, color: str = "#38bdf8"):
        self.after(0, lambda: (
            self.lbl_status.configure(text=msg, text_color=color),
            self.progress.set(pct)
        ))

    def _browse_install_dir(self):
        if self.is_installing:
            return
        chosen = filedialog.askdirectory(title="ជ្រើសរើសទីតាំងដំឡើង AI Video Studio")
        if chosen:
            p = Path(chosen)
            if p.name.lower() != "aivideostudio":
                p = p / "AIVideoStudio"
            self.entry_install_dir.delete(0, "end")
            self.entry_install_dir.insert(0, str(p))

    def _on_install_click(self):
        if self.install_done:
            if self.installed_exe.exists():
                subprocess.Popen([str(self.installed_exe)], cwd=str(self.install_dir))
            self.destroy()
            return
        if self.is_installing:
            return
        custom_path = self.entry_install_dir.get().strip()
        if custom_path:
            self.install_dir = Path(custom_path)
            self.installed_exe = self.install_dir / "AIVideoStudio.exe"
        self.is_installing = True
        self.entry_install_dir.configure(state="disabled")
        self.btn_browse_dir.configure(state="disabled")
        self.btn_install.configure(state="disabled", text="កំពុងដំឡើង...")
        threading.Thread(target=self._run_install, daemon=True).start()

    def _run_install(self):
        try:
            self._set_status("1/5 កំពុងរៀបចំទីតាំងដំឡើង និងឯកសារកម្មវិធី...", 0.15)
            # Close any running instance of AIVideoStudio.exe and wait for Windows to release file locks
            subprocess.run(
                ["taskkill", "/F", "/IM", "AIVideoStudio.exe"],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                creationflags=subprocess.CREATE_NO_WINDOW
            )
            time.sleep(1.0)
            self.install_dir.mkdir(parents=True, exist_ok=True)

            exe_src = self.src_root / "AIVideoStudio.exe"
            if not exe_src.exists():
                exe_src = _resource_path("AIVideoStudio.exe")
            if exe_src.exists() and exe_src.resolve() != self.installed_exe.resolve():
                for copy_try in range(4):
                    try:
                        shutil.copy2(exe_src, self.installed_exe)
                        break
                    except OSError:
                        if copy_try == 3:
                            raise
                        time.sleep(0.8)

            for fname in ("config.json", "voice_profiles.json"):
                sf = self.src_root / fname
                df = self.install_dir / fname
                if sf.exists() and not df.exists():
                    shutil.copy2(sf, df)

            for dname in ("assets",):
                sd = self.src_root / dname
                dd = self.install_dir / dname
                if sd.exists():
                    subprocess.run(
                        ["robocopy", str(sd), str(dd), "/E", "/MT:8", "/NFL", "/NDL", "/NJH", "/NJS", "/NC", "/NS", "/NP"],
                        creationflags=subprocess.CREATE_NO_WINDOW
                    )
                else:
                    # Copy bundled assets from PyInstaller _MEIPASS
                    emb_assets = _resource_path("assets")
                    if emb_assets.exists():
                        shutil.copytree(emb_assets, dd, dirs_exist_ok=True)

            for sub in ("output", "logs", "data"):
                (self.install_dir / sub).mkdir(parents=True, exist_ok=True)

            # 2. Khmer Fonts
            if self.var_fonts.get():
                self._set_status("2/5 កំពុងដំឡើងពុម្ពអក្សរខ្មែរ (Kantumruy Pro & Battambang)...", 0.35)
                win_fonts = Path(os.environ.get("LOCALAPPDATA", "")) / "Microsoft" / "Windows" / "Fonts"
                win_fonts.mkdir(parents=True, exist_ok=True)
                font_map = {
                    "KantumruyPro-Regular.ttf": "Kantumruy Pro (TrueType)",
                    "KhmerOSBattambang.ttf": "Khmer OS Battambang (TrueType)",
                }
                with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"SOFTWARE\Microsoft\Windows NT\CurrentVersion\Fonts", 0, winreg.KEY_SET_VALUE) as key:
                    for ffile, fname in font_map.items():
                        src_f = self.install_dir / "assets" / "fonts" / ffile
                        if src_f.exists():
                            dst_f = win_fonts / ffile
                            try:
                                if not dst_f.exists():
                                    shutil.copy2(src_f, dst_f)
                                winreg.SetValueEx(key, fname, 0, winreg.REG_SZ, str(dst_f))
                            except OSError:
                                # Font is already installed and locked by Windows GDI; safe to skip copy
                                pass

            # 3. VoxCPM & FFmpeg
            if self.var_voxcpm.get():
                self._set_status("3/5 កំពុងរៀបចំប្រព័ន្ធ Voice Clone (VoxCPM) និង FFmpeg...", 0.60)
                src_vox = self.src_root / "VoxCPM"
                dst_vox = self.install_dir / "VoxCPM"
                if src_vox.exists() and src_vox.resolve() != dst_vox.resolve():
                    subprocess.run(
                        ["robocopy", str(src_vox), str(dst_vox), "/E", "/MT:8", "/NFL", "/NDL", "/NJH", "/NJS", "/NC", "/NS", "/NP"],
                        creationflags=subprocess.CREATE_NO_WINDOW
                    )
                py312 = _find_python312()
                vox_venv = dst_vox / ".venv"
                if py312 and vox_venv.exists():
                    py_home = str(Path(py312).parent)
                    ver = subprocess.check_output(
                        [py312, "-c", "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}')"],
                        text=True, creationflags=subprocess.CREATE_NO_WINDOW
                    ).strip()
                    (vox_venv / "pyvenv.cfg").write_text(
                        f"home = {py_home}\ninclude-system-site-packages = false\nversion = {ver}\n"
                        f"executable = {py312}\ncommand = {py312} -m venv {vox_venv}\n",
                        encoding="utf-8"
                    )

            # 4. Register in Windows 11 Installed Apps
            self._set_status("4/5 កំពុងចុះបញ្ជីកម្មវិធីក្នុង Windows 11 Installed Apps...", 0.80)
            ico_installed = self.install_dir / "assets" / "icons" / "app.ico"
            uninst_cmd = (
                f'powershell -NoProfile -ExecutionPolicy Bypass -Command "'
                f'Remove-Item -Force -ErrorAction SilentlyContinue \'$env:USERPROFILE\\Desktop\\AI Video Studio.lnk\'; '
                f'Remove-Item -Force -ErrorAction SilentlyContinue \'$env:APPDATA\\Microsoft\\Windows\\Start Menu\\Programs\\AI Video Studio.lnk\'; '
                f'Remove-Item -Recurse -Force -ErrorAction SilentlyContinue \'HKCU:\\SOFTWARE\\Microsoft\\Windows\\CurrentVersion\\Uninstall\\AIVideoStudio\'; '
                f'Start-Process cmd -ArgumentList \'/c timeout /t 2 >nul & rmdir /s /q \"\"\"{self.install_dir}\"\"\"\' -WindowStyle Hidden"'
            )
            with winreg.CreateKey(winreg.HKEY_CURRENT_USER, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\AIVideoStudio") as ukey:
                winreg.SetValueEx(ukey, "DisplayName", 0, winreg.REG_SZ, "AI Video Studio")
                winreg.SetValueEx(ukey, "DisplayVersion", 0, winreg.REG_SZ, "1.0.0")
                winreg.SetValueEx(ukey, "Publisher", 0, winreg.REG_SZ, "AI Video Studio")
                winreg.SetValueEx(ukey, "InstallLocation", 0, winreg.REG_SZ, str(self.install_dir))
                winreg.SetValueEx(ukey, "DisplayIcon", 0, winreg.REG_SZ, str(ico_installed))
                winreg.SetValueEx(ukey, "UninstallString", 0, winreg.REG_SZ, uninst_cmd)
                winreg.SetValueEx(ukey, "NoModify", 0, winreg.REG_DWORD, 1)
                winreg.SetValueEx(ukey, "NoRepair", 0, winreg.REG_DWORD, 1)

            # 5. Desktop & Start Menu Shortcuts
            if self.var_desktop.get():
                self._set_status("5/5 កំពុងបង្កើត Icon AI Video Studio លើ Desktop...", 0.92)
                launch_target = self.installed_exe if self.installed_exe.exists() else (self.src_root / "AIVideoStudio.exe")
                desktop = Path(os.environ.get("USERPROFILE", str(Path.home()))) / "Desktop"
                programs = Path(os.environ.get("APPDATA", "")) / "Microsoft" / "Windows" / "Start Menu" / "Programs"
                for folder in (desktop, programs):
                    if folder.exists():
                        try:
                            _create_shortcut(
                                folder / "AI Video Studio.lnk",
                                launch_target,
                                self.install_dir,
                                ico_installed,
                                "AI Video Studio - Khmer Narration & Voice Cloning"
                            )
                        except Exception:
                            pass

            self.install_done = True
            self.is_installing = False
            self._set_status("ដំឡើងជោគជ័យ ១០០%! កម្មវិធីនៅជាប់លើ Desktop របស់អ្នកហើយ។", 1.0, "#34d399")
            self.after(0, lambda: self.btn_install.configure(
                state="normal", text="បើកកម្មវិធីឥឡូវនេះ (Finish & Launch)",
                fg_color="#10b981", hover_color="#059669"
            ))
        except Exception as exc:
            self.is_installing = False
            self._set_status(f"កំហុសក្នុងការដំឡើង: {exc}", 0.0, "#f43f5e")
            self.after(0, lambda: self.btn_install.configure(state="normal", text="ព្យាយាមម្ដងទៀត (Retry)"))


if __name__ == "__main__":
    app = SetupWizard()
    app.mainloop()
