"""What the Settings page does: saves config.json, checks API keys, installs the clone engine,
applies the theme and measures or clears stored data. The same panel and controller serve the
editor's Settings tab and the Home window (P6a-2)."""
import os
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from PySide6.QtCore import QObject, Signal

from src.core.project_store import ProjectStore
from src.services import api_keys
from src.ui_qt import engine_install
from src.ui_qt.bridge import call_async
from src.ui_qt.panels.settings import SettingsPanel
from src.ui_qt.prefs import EditorPrefs
from src.ui_qt.theme import qss, tokens

KEYS_SAVED = "បានរក្សាទុក API Keys ជោគជ័យ!"
SAVE_FAILED = "រក្សាទុកការកំណត់មិនបាន (config.json)។ សូមពិនិត្យទំហំថាស និងសិទ្ធិសរសេរ។"
KEY_EMPTY = "សូមបញ្ចូល Key ជាមុនសិន។"
KEY_CHECKING = "កំពុងសាកល្បង {name}..."
KEY_OK = "{name} API Key ត្រឹមត្រូវ និងដំណើរការល្អ។"
KEY_NAMES = {api_keys.GEMINI: "Gemini", api_keys.GROQ: "Groq"}
UNINSTALL_TITLE = "លុប VoxCPM Engine"
UNINSTALL_TEXT = "តើបងពិតជាចង់លុប VoxCPM Engine Add-on ចេញមែនទេ?"
UNINSTALLED = "បានលុប VoxCPM Engine ចេញរួចរាល់។"
UNINSTALL_FAILED = "លុប VoxCPM Engine មិនអស់ទេ។ សូមបិទកម្មវិធី ហើយសាកម្តងទៀត។"
CLEAR_TITLE = "សម្អាតគម្រោងចាស់ៗ (Clear Old Projects)"
CLEAR_TEXT = ("តើបងពិតជាចង់លុបគម្រោងចាស់ៗទាំងអស់ចេញពីកុំព្យូទ័រមែនទេ?\n"
              "(គម្រោងកំពុងបើក, API Keys, ពណ៌កម្មវិធី, សំឡេង Clone និងវីដេអូ Export មិនត្រូវបានលុបឡើយ។)")
CLEARING = "កំពុងសម្អាតទិន្នន័យ..."
CLEAR_FAILED = "សម្អាតមិនបាន៖ {error}"
FOLDER_BAD = "ថតនេះសរសេរមិនបាន៖ {path}"


def _uninstall() -> bool:
    from src.services.voxcpm_engine_installer import VoxCPMEngineInstaller
    return VoxCPMEngineInstaller().uninstall()


class SettingsController(QObject):
    message = Signal(str, str)                # kind ("error", "info"), text
    status = Signal(str)
    themeApplied = Signal()                   # the window restyles itself (tokens and sheet are set)
    engineChanged = Signal()
    cachesCleared = Signal()

    def __init__(self, panel: SettingsPanel, store: ProjectStore, confirm: Callable[[str, str], bool],
                 config: Optional[Dict[str, Any]] = None, prefs: Callable[[], EditorPrefs] = EditorPrefs,
                 active_project: Callable[[], Optional[str]] = lambda: None, manager=None,
                 install: Optional[engine_install.EngineInstall] = None,
                 uninstall: Callable[[], bool] = _uninstall, run_async: Callable = call_async, check_key: Callable = api_keys.check_key,
                 parent: Optional[QObject] = None):
        super().__init__(parent)
        if manager is None:
            from src.core.config import config_manager as manager
        self.panel, self.store, self.manager = panel, store, manager
        self.config = manager.config if config is None else config
        self._confirm, self._prefs, self._active = confirm, prefs, active_project
        self._run, self._check_key, self._uninstall = run_async, check_key, uninstall
        self.install = install or engine_install.shared()
        self._encoder_asked = False

        panel.keysSaved.connect(self.save_keys)
        panel.keyTestRequested.connect(self.test_key)
        panel.installVoxcpmRequested.connect(self.install.start)
        panel.cancelVoxcpmRequested.connect(self.install.cancel)
        panel.uninstallVoxcpmRequested.connect(self.uninstall_engine)
        panel.themeChanged.connect(lambda cfg: self.apply_theme(cfg))
        panel.themePreviewed.connect(lambda cfg: self.apply_theme(cfg, persist=False))
        panel.themeResetRequested.connect(self.reset_theme)
        panel.storageRefreshRequested.connect(lambda: self.refresh_storage())
        panel.storageClearRequested.connect(self.clear_storage)
        panel.autoCleanToggled.connect(lambda on: self.save({"auto_clean_temp": bool(on)}))
        panel.optionChanged.connect(lambda key, value: self.save({key: value}))
        panel.outputDirChosen.connect(self.set_output_dir)
        panel.generalShown.connect(self.show_encoder)
        self.install.progress.connect(self._install_progress)
        self.install.finished.connect(self._install_finished)
        self.install.failed.connect(self._install_failed)
        self.reload()

    # config -----------------------------------------------------------
    def reload(self) -> None:
        """Show the saved values (the page may have been hidden while they changed)."""
        self.panel.load_config(self.config)
        self.panel.set_output_dir(str(self.manager.get_output_dir()))
        self.panel.sync_theme_ui(tokens.current_theme_config())
        self.panel.set_installing(self.install.running, self.install.fraction, self.install.text)

    def save(self, values: Dict[str, Any]) -> bool:
        if self.config is not self.manager.config:
            self.config.update(values)
        if self.manager.save(values):
            return True
        self.message.emit("error", SAVE_FAILED)
        return False

    def save_keys(self, gemini: str, groq: str) -> None:
        ok = self.save({"gemini_api_key": gemini.strip(), "groq_api_key": groq.strip()})
        self.panel.show_keys_status(ok, KEYS_SAVED if ok else SAVE_FAILED)

    def test_key(self, provider: str, key: str) -> None:
        """Checks the key in the field, saved or not."""
        name, key = KEY_NAMES[provider], key.strip()
        if not key:
            self.panel.show_keys_status(False, KEY_EMPTY)
            return
        self.panel.set_key_testing(provider, True)
        self.panel.show_keys_status(True, KEY_CHECKING.format(name=name))

        def finish(ok: bool, text: str) -> None:
            self.panel.set_key_testing(provider, False)
            self.panel.show_keys_status(ok, text)
        self._run(lambda: self._check_key(provider, key),
                  lambda _r: finish(True, KEY_OK.format(name=name)),
                  lambda exc: finish(False, f"{name}: {exc}"))

    def set_output_dir(self, path: str) -> None:
        """An empty path goes back to the default folder."""
        from src.core.constants import DEFAULT_OUTPUT_DIR
        target = Path(path) if path else Path(DEFAULT_OUTPUT_DIR)
        try:
            target.mkdir(parents=True, exist_ok=True)
        except OSError:
            pass
        if not (target.is_dir() and os.access(target, os.W_OK)):
            self.message.emit("error", FOLDER_BAD.format(path=target))
            return
        self.save({"output_dir": str(target)})
        self.panel.set_output_dir(str(self.manager.get_output_dir()))

    def show_encoder(self) -> None:
        """Which encoder "auto" picks here; the probe runs FFmpeg once and is cached."""
        if self._encoder_asked:
            return
        self._encoder_asked = True
        from src.utils.ffmpeg_utils import detect_hardware_encoder
        self._run(detect_hardware_encoder, lambda enc: self.panel.set_encoder(str(enc.get("label") or "")),
                  lambda _e: None)

    # clone engine -----------------------------------------------------
    def _install_progress(self, fraction: float, text: str) -> None:
        self.panel.set_installing(True, fraction, text)

    def _install_finished(self, ok: bool, text: str) -> None:
        self.panel.set_installing(False, 1.0 if ok else 0.0, text)
        self.engineChanged.emit()

    def _install_failed(self, text: str) -> None:
        self.panel.set_installing(False, 0.0, text)
        self.message.emit("error", text)

    def uninstall_engine(self) -> None:
        if not self._confirm(UNINSTALL_TITLE, UNINSTALL_TEXT):
            return
        self.panel.set_uninstalling()

        def finish(text: str) -> None:
            self.panel.set_installing(False, 0.0, text)
            self.engineChanged.emit()
        self._run(self._uninstall, lambda ok: finish(UNINSTALLED if ok else UNINSTALL_FAILED),
                  lambda _e: finish(UNINSTALL_FAILED))

    # theme ------------------------------------------------------------
    def apply_theme(self, cfg: Optional[Dict[str, Any]], persist: bool = True) -> None:
        norm = tokens.apply_custom_theme(cfg)
        self._theme_changed(norm)
        if persist:
            self._save_theme(norm)

    def reset_theme(self) -> None:
        self._theme_changed(tokens.reset_custom_theme())
        self._save_theme(None)

    def _theme_changed(self, norm: Dict[str, Any]) -> None:
        qss.refresh_app_theme()
        self.themeApplied.emit()
        self.panel.sync_theme_ui(norm)

    def _save_theme(self, value: Optional[Dict[str, Any]]) -> None:
        prefs = self._prefs()
        prefs.set("ui_theme", value)
        prefs.save()

    # storage ----------------------------------------------------------
    def refresh_storage(self) -> None:
        from src.services.storage_cleaner import scan_storage
        active, root = self._active(), self.store.root
        self._run(lambda: scan_storage(active_project_id=active, projects_dir=root),
                  self.panel.update_storage_report, lambda _e: None)

    def clear_storage(self, categories: List[str]) -> None:
        cats = list(categories or [])
        if not cats or ("old_projects" in cats and not self._confirm(CLEAR_TITLE, CLEAR_TEXT)):
            return
        from src.services.storage_cleaner import clear_storage, scan_storage
        active, root, index = self._active(), self.store.root, self.store.index_file
        self.panel.storage_status.setText(CLEARING)

        def work():
            res = clear_storage(cats, active_project_id=active, projects_dir=root, projects_file=index)
            return res, scan_storage(active_project_id=active, projects_dir=root)

        def on_done(pair) -> None:
            res, report = pair
            extra = f" (គម្រោងចាស់ {res.removed_projects})" if res.removed_projects else ""
            text = f"បានសម្អាតជោគជ័យ៖ រំដោះទំហំបាន {res.freed_formatted} ({res.removed_files} ឯកសារ){extra}!"
            self.panel.update_storage_report(report, status_msg=text)
            self.status.emit(text)
            if "project_caches" in cats:
                self.cachesCleared.emit()

        def on_error(exc: Exception) -> None:
            self.panel.storage_status.setText(CLEAR_FAILED.format(error=exc))
            self.message.emit("error", CLEAR_FAILED.format(error=exc))
        self._run(work, on_done, on_error)
