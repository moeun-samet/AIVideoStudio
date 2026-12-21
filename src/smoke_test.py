"""
Headless self-check for source and frozen builds: `main.py --smoke-test` / `AIVideoStudio --smoke-test`.
Imports every src module, resolves paths, creates the user dirs, runs `ffmpeg -version`
and checks bundled fonts. Never opens a window. Prints a JSON summary (and writes it to
LOGS_DIR/smoke_test.json, since windowed builds have no stdout; `--smoke-out FILE` writes
another copy to FILE). Returns 0 on success.
"""
import importlib
import importlib.util
import json
import pkgutil
import platform
import subprocess
import sys
import traceback
from typing import Any, Dict, List

# Modules that must import on every platform (explicit list, so a frozen build that dropped
# one fails loudly even if package walking is incomplete).
REQUIRED_MODULES = [
    "src.core.paths", "src.core.constants", "src.core.config", "src.core.logger",
    "src.core.voice_manager", "src.core.project_manager", "src.core.licences",
    "src.core.timecode", "src.core.timeline", "src.core.commands", "src.core.atomic",
    "src.core.project_store", "src.core.library",
    "src.core.takes",
    "src.core.media_info",
    "src.core.migrate_v1", "src.core.segment_status",
    "src.services.gemini_service", "src.services.groq_service",
    "src.services.vocpm_service", "src.services.voxcpm_engine_installer", "src.services.video_processor",
    "src.services.narration_layout", "src.services.subtitle_cues", "src.services.tts_engine",
    "src.services.tts_jobs", "src.services.narration_mixer", "src.services.subtitle_renderer",
    "src.services.ffmpeg_runner", "src.services.export_jobs", "src.services.studio_export",
    "src.utils.ffmpeg_utils", "src.utils.platform_utils", "src.utils.file_utils", "src.utils.script_utils",
    "src.utils.editor_launch",
    "src.ui.theme", "src.ui.icons", "src.ui.ui_utils", "src.ui.khmer_ime", "src.ui.liquid_glass",
    "src.ui.main_window",
    "src.ui.components.sidebar", "src.ui.components.studio_tab", "src.ui.components.clone_tab",
    "src.ui.components.library_tab", "src.ui.components.settings_tab", "src.ui.components.guide_tab",
    "src.ui.components.log_viewer",
]


OPTIONAL_QT_MULTIMEDIA = ("src.ui_qt.player.qt_player",)


def _all_src_modules() -> List[str]:
    names = set(REQUIRED_MODULES)
    try:
        import src
        for info in pkgutil.walk_packages(src.__path__, "src."):
            names.add(info.name)
    except Exception:
        pass
    names.discard("src.smoke_test")
    return sorted(names)


def run_smoke_test(out_path: str = "") -> int:
    report: Dict[str, Any] = {"ok": False, "errors": []}
    errors: List[str] = report["errors"]
    try:
        from src.core import paths
        try:
            from src.__version__ import __version__ as version
        except Exception:
            version = "dev"
        report.update({
            "version": version,
            "frozen": paths.IS_FROZEN,
            "portable": paths.IS_PORTABLE,
            "platform": f"{sys.platform} {platform.machine()}",
            "python": sys.version.split()[0],
        })
        paths.ensure_dirs()
        report["paths"] = {
            "bundle_dir": str(paths.BUNDLE_DIR),
            "assets_dir": str(paths.ASSETS_DIR),
            "data_dir": str(paths.DATA_DIR),
            "logs_dir": str(paths.LOGS_DIR),
            "cache_dir": str(paths.CACHE_DIR),
            "config_file": str(paths.CONFIG_FILE),
            "default_output_dir": str(paths.DEFAULT_OUTPUT_DIR),
        }
        for d in (paths.DATA_DIR, paths.LOGS_DIR, paths.CACHE_DIR, paths.USER_VOICES_DIR):
            if not d.is_dir():
                errors.append(f"dir not created: {d}")

        # Bundled resources
        fonts = {
            name: (paths.ASSETS_DIR / "fonts" / name).is_file()
            for name in ("KhmerOSBattambang.ttf", "KantumruyPro-Regular.ttf", "KantumruyPro-Bold.ttf",
                         "Inter-Regular.ttf", "Inter-SemiBold.ttf", "Inter-Bold.ttf",
                         "Hanuman-Regular.ttf", "Hanuman-Bold.ttf",
                         "JetBrainsMono-Regular.ttf", "JetBrainsMono-Medium.ttf")
        }
        report["fonts"] = fonts
        for name, ok in fonts.items():
            if not ok:
                errors.append(f"missing bundled font: {name}")
        for icon in ("app_logo.png", "app.ico"):
            if not (paths.ASSETS_DIR / "icons" / icon).is_file():
                errors.append(f"missing bundled icon: {icon}")

        # Import every module
        failed: Dict[str, str] = {}
        modules = _all_src_modules()
        # The Qt editor (beta) needs PySide6, which release builds do not bundle until P1-1a.
        from src.utils.editor_launch import qt_available
        qt = qt_available()
        report["qt_editor"] = "available" if qt else "skipped (PySide6 not installed)"
        if not qt:
            modules = [m for m in modules if not m.startswith("src.ui_qt")]
        # The QtMultimedia fallback player needs PySide6-Addons; release builds ship Essentials
        # and play through libmpv, so it is optional.
        if qt and importlib.util.find_spec("PySide6.QtMultimedia") is None:
            modules = [m for m in modules if m not in OPTIONAL_QT_MULTIMEDIA]
            report["qt_multimedia"] = "skipped (PySide6-Addons not installed)"
        for name in modules:
            try:
                importlib.import_module(name)
            except Exception as exc:
                failed[name] = f"{type(exc).__name__}: {exc}"
        report["modules"] = {"checked": len(modules), "failed": failed}
        if failed:
            errors.append(f"{len(failed)} module(s) failed to import")

        # Qt editor fonts register with Qt (offscreen; no window)
        if qt:
            import os
            os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
            from PySide6.QtGui import QGuiApplication
            from src.ui_qt.theme.fonts import register_fonts
            _qt_app = QGuiApplication.instance() or QGuiApplication([sys.argv[0]])
            font_report = register_fonts()
            report["qt_fonts"] = {k: v[:1] for k, v in font_report.families.items()}
            report["qt_platform"] = _qt_app.platformName()
            errors.extend(f"qt font: {e}" for e in font_report.errors)

        # Video player backend: libmpv if bundled, else PySide6.QtMultimedia (qt_player)
        from src.utils import libmpv
        if libmpv.find_libmpv() is None:
            if qt:
                try:
                    import PySide6.QtMultimedia  # noqa: F401
                    import PySide6.QtMultimediaWidgets  # noqa: F401
                    report["libmpv"] = "qt_multimedia_backend"
                except Exception as exc:
                    report["libmpv"] = f"missing ({exc})"
                    if paths.IS_FROZEN:
                        errors.append("no video player backend (neither libmpv nor QtMultimedia)")
            else:
                report["libmpv"] = "skipped (libmpv not found)"
        else:
            try:
                info = libmpv.self_check()
            except Exception as exc:
                info = {"problems": [f"{type(exc).__name__}: {exc}"]}
            report["libmpv"] = info
            errors.extend(f"libmpv: {p}" for p in info["problems"])

        # Fonts actually chosen for the UI
        from src.ui import theme
        report["ui_font"] = theme.FONT_FAMILY_UI
        report["mono_font"] = theme.FONT_FAMILY_MONO

        # FFmpeg
        from src.utils.ffmpeg_utils import get_ffmpeg_binary, detect_hardware_encoder
        from src.utils.platform_utils import no_window_flags
        ff = get_ffmpeg_binary()
        res = subprocess.run([ff, "-version"], capture_output=True, text=True, timeout=30,
                             creationflags=no_window_flags())
        first = (res.stdout or "").splitlines()[0] if res.stdout else ""
        report["ffmpeg"] = {"path": ff, "version": first}
        if res.returncode != 0 or not first.startswith("ffmpeg version"):
            errors.append(f"ffmpeg -version failed (rc={res.returncode})")
        # Subtitles burn in through libass: a Khmer line must render (plan 8.3)
        from src.utils.ffmpeg_utils import bundled_ffmpeg_cli, khmer_subtitle_check
        khmer = khmer_subtitle_check(ff, paths.ASSETS_DIR / "fonts")
        report["ffmpeg"].update({"own_build": ff == bundled_ffmpeg_cli(), "khmer_pixels": khmer["lit"]})
        if khmer["error"] or khmer["lit"] < 200:
            errors.append(f"ffmpeg did not render a Khmer subtitle line: {khmer['error'] or khmer['lit']}")
        enc = detect_hardware_encoder()
        report["encoder"] = {"codec": enc.get("codec"), "label": enc.get("label")}

        # Voice Clone add-on: the build must ship the engine source and the uv installer tool
        from src.services.voxcpm_engine_installer import bundled_engine_source, find_uv, resolve_engine
        src_dir, uv_bin, engine = bundled_engine_source(), find_uv(), resolve_engine()
        report["voice_engine"] = {
            "source": str(src_dir) if src_dir else None,
            "uv": uv_bin,
            "installed": engine.kind if engine else None,
        }
        if paths.IS_FROZEN and not src_dir:
            errors.append("bundled VoxCPM engine source missing")
        if paths.IS_FROZEN and not uv_bin:
            errors.append("bundled uv missing")
        if uv_bin:
            r = subprocess.run([uv_bin, "--version"], capture_output=True, text=True, timeout=30,
                               creationflags=no_window_flags())
            report["voice_engine"]["uv_version"] = (r.stdout or "").strip()
            if r.returncode != 0:
                errors.append("bundled uv does not run")

        # Third-party notices (About > Licences); a release build must ship them
        from src.core.licences import licences_dir, load_notices
        notices = load_notices()
        report["licences"] = {
            "dir": str(licences_dir()),
            "components": len(notices["components"]) if notices else 0,
        }
        if paths.IS_FROZEN and not notices:
            errors.append("bundled third-party notices missing")
        if paths.IS_FROZEN and not (paths.BUNDLE_DIR / "LICENSE").is_file():
            errors.append("bundled LICENSE missing")

        # TLS bundle (frozen builds point HTTPS at certifi)
        import certifi
        report["ca_bundle"] = certifi.where()
    except Exception as exc:
        errors.append(f"{type(exc).__name__}: {exc}")
        report["traceback"] = traceback.format_exc()

    report["ok"] = not errors
    text = json.dumps(report, indent=2, ensure_ascii=False)
    if sys.stdout is not None:
        try:
            print(text)
        except Exception:
            pass
    try:
        from src.core.paths import LOGS_DIR
        (LOGS_DIR / "smoke_test.json").write_text(text, encoding="utf-8")
    except Exception:
        pass
    if out_path:
        # Machine-readable copy for build scripts (stdout may also carry log lines)
        try:
            from pathlib import Path
            Path(out_path).parent.mkdir(parents=True, exist_ok=True)
            Path(out_path).write_text(text, encoding="utf-8")
        except Exception:
            pass
    return 0 if report["ok"] else 1
