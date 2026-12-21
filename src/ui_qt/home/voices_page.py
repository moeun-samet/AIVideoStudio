"""The Home window's voice page (P6a-3; the CTk Clone tab): the cloned voices, with play, use in
new projects, rename and delete, and a box to hear one say a sentence."""
import os
import tempfile
from typing import Any, Callable, Dict, List, Optional

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (QComboBox, QFrame, QHBoxLayout, QInputDialog, QLineEdit, QScrollArea, QVBoxLayout,
                               QWidget)

from src.core.logger import app_logger
from src.services import clone_voices as cv
from src.services import voxcpm_engine_installer as vox_inst
from src.ui_qt import engine_install
from src.ui_qt import widgets as W
from src.ui_qt.bridge import call_async
from src.ui_qt.dialogs.add_voice import AddVoiceDialog
from src.ui_qt.dialogs.confirm import ask_yes_no
from src.ui_qt.prefs import EditorPrefs
from src.ui_qt.theme import tokens

C = tokens.color
MARGIN = 24
TITLE = "សំឡេង Clone (Voices)"
SEARCH_HINT = "ស្វែងរកតាមឈ្មោះ"
ADD_TEXT = "+ បន្ថែមសំឡេង (Add)"
DEFAULT_BADGE = "ប្រើក្នុងគម្រោងថ្មី"
USE_TEXT = "ប្រើក្នុងគម្រោងថ្មី"
RENAME_TEXT = "ប្តូរឈ្មោះ (Rename)"
EMPTY_TITLE = "មិនទាន់មានសំឡេង Clone"
EMPTY_TEXT = "បន្ថែមសំឡេងគំរូ ៥ ទៅ ២០ វិនាទី ដើម្បីឱ្យវីដេអូរបស់អ្នកនិយាយដោយសំឡេងនោះ។"
NO_MATCH = "រកមិនឃើញសំឡេងដែលត្រូវនឹងការស្វែងរក"
NO_ENGINE = "មិនទាន់ដំឡើង VoxCPM Engine ទេ។ អ្នកអាចបន្ថែមសំឡេងបាន ប៉ុន្តែត្រូវដំឡើងវាដើម្បីបង្កើតសំឡេង Clone។"
ENGINE_BUTTON = "ទៅដំឡើង (Settings)"
DELETE_TITLE = "លុបសំឡេង Clone"
DELETE_TEXT = ("តើបងពិតជាចង់លុបសំឡេង Clone «{name}» មែនទេ?\n"
               "គម្រោងដែលប្រើសំឡេងនេះ មិនអាចបង្កើតឃ្លាថ្មីដោយសំឡេងនេះទៀតទេ។")
MISSING_SAMPLE = "រកមិនឃើញឯកសារសំឡេងគំរូដើមទេ។"
TEST_TEXT = "សួស្ដីអ្នកទាំងអស់គ្នា នេះជាការសាកល្បងសំឡេង Clone របស់ខ្ញុំ។"
TEST_BUTTON, TESTING = "បង្កើត && ស្តាប់", "កំពុងបង្កើត..."
TEST_HINT = "លើកដំបូងអាចយូរ ព្រោះត្រូវផ្ទុកម៉ូដែលជាមុន។"
TEST_DONE = "បានបង្កើតសំឡេង «{name}»។"
TEST_FAILED = "បង្កើតសំឡេងមិនបាន៖ {error}"


def _synthesize(voice: Dict[str, Any], text: str, progress: Callable[[str], None]) -> str:
    from src.services.vocpm_service import VoCPMTTSService
    fd, out = tempfile.mkstemp(prefix="aivs_voice_test_", suffix=".wav")
    os.close(fd)
    return VoCPMTTSService().synthesize(text, out, voice="custom", speed=1.0, reference_audio=voice["ref_path"],
                                        prompt_text=voice["prompt_text"], progress_cb=progress)


class VoiceRow(QFrame):
    playRequested = Signal(str)
    useRequested = Signal(str)
    renameRequested = Signal(str)
    deleteRequested = Signal(str)

    def __init__(self, profile: Dict[str, Any], is_default: bool, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.profile, self.playing = profile, False
        pid = str(profile.get("id"))
        self.setObjectName("VoiceRow")
        self.setFixedHeight(64)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(12, 0, 12, 0)
        lay.setSpacing(12)
        self.play_btn = W.icon_button("play", "ស្តាប់សំឡេងដើម", 32, 14)
        self.play_btn.clicked.connect(lambda: self.playRequested.emit(pid))
        lay.addWidget(self.play_btn)
        col = QVBoxLayout()
        col.setSpacing(1)
        col.addStretch(1)
        self.name = W.elided_label(str(profile.get("name") or pid), tokens.TYPE_SIZE["list"], 600)
        gender = "ស្រី" if cv.gender_code(str(profile.get("gender") or "")) == "female" else "ប្រុស"
        meta = " · ".join(x for x in (gender, str(profile.get("duration") or ""),
                                      str(profile.get("date_added") or "")) if x)
        self.meta = W.elided_label(meta, tokens.TYPE_SIZE["meta"], 400, "text.secondary")
        col.addWidget(self.name)
        col.addWidget(self.meta)
        col.addStretch(1)
        lay.addLayout(col, 1)
        self.badge = W.StatusPill(DEFAULT_BADGE, "ready")
        self.badge.setVisible(is_default)
        lay.addWidget(self.badge)
        self.use_btn = W.secondary_button(USE_TEXT, height=30)
        self.use_btn.setVisible(not is_default)
        self.use_btn.clicked.connect(lambda: self.useRequested.emit(pid))
        lay.addWidget(self.use_btn)
        self.rename_btn = W.ghost_button(RENAME_TEXT, height=30)
        self.rename_btn.clicked.connect(lambda: self.renameRequested.emit(pid))
        lay.addWidget(self.rename_btn)
        self.delete_btn = W.icon_button("delete", DELETE_TITLE, 30, 15)
        self.delete_btn.clicked.connect(lambda: self.deleteRequested.emit(pid))
        lay.addWidget(self.delete_btn)
        self.retheme()

    def set_playing(self, on: bool) -> None:
        self.playing = on
        self.play_btn.setProperty("_theme_icon", ("pause" if on else "play", "text.icon", 14, "tool.disabled"))
        W.retheme_tree(self)
        self.retheme()

    def retheme(self) -> None:
        border = C("accent") if self.playing else C("border.default")
        self.setStyleSheet(f"#VoiceRow {{ background: {C('bg.surface')}; border: 1px solid {border};"
                           f" border-radius: {tokens.RADIUS['card']}px; }}")


class VoicesPage(QWidget):
    message = Signal(str, str)
    engineRequested = Signal()                   # open Settings where the engine is installed
    _progress = Signal(str)                      # from the synthesis thread

    def __init__(self, manager=None, config_manager=None, prefs: Callable[[], EditorPrefs] = EditorPrefs,
                 player=None, confirm: Callable[[QWidget, str, str], bool] = ask_yes_no,
                 ask_name: Optional[Callable[[str], str]] = None, synthesize: Callable = _synthesize,
                 has_engine: Callable[[], bool] = lambda: vox_inst.resolve_engine() is not None,
                 run_async: Callable = call_async, parent: Optional[QWidget] = None):
        super().__init__(parent)
        if manager is None:
            from src.core.voice_manager import voice_manager as manager
        if config_manager is None:
            from src.core.config import config_manager
        if player is None:
            from src.ui_qt.player.sample import SamplePlayer
            player = SamplePlayer(self)
        self.manager, self.config, self._prefs = manager, config_manager, prefs
        self.player, self._confirm, self._synthesize, self._has_engine = player, confirm, synthesize, has_engine
        self._ask_name, self._run = ask_name or self._name_dialog, run_async
        self.player.finished.connect(self._sound_ended)
        self.rows: Dict[str, VoiceRow] = {}
        self.playing_id, self.query, self.testing = "", "", False
        self._test_file = ""
        self.dialog: Optional[AddVoiceDialog] = None
        self.setObjectName("VoicesPage")

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        title = W.label(TITLE, tokens.TYPE_SIZE["success_title"], 700)
        title.setObjectName("PageTitle")
        self.count = W.label("", tokens.TYPE_SIZE["meta"], 400, "text.secondary")
        self.search = QLineEdit()
        self.search.setPlaceholderText(SEARCH_HINT)
        self.search.setAccessibleName(SEARCH_HINT)
        self.search.setClearButtonEnabled(True)
        self.search.setFixedSize(220, 34)
        self._search_timer = QTimer(self)
        self._search_timer.setSingleShot(True)
        self._search_timer.setInterval(150)
        self._search_timer.timeout.connect(self._search_now)
        self.search.textChanged.connect(lambda _t: self._search_timer.start())
        self.add_btn = W.primary_button(ADD_TEXT, height=34)
        self.add_btn.clicked.connect(self.add_voice)
        lay.addLayout(W.hbox(title, self.count, None, self.search, self.add_btn, margins=(MARGIN, 20, MARGIN, 12)))

        self.banner = QFrame()
        self.banner.setObjectName("EngineBanner")
        text = W.label(NO_ENGINE, tokens.TYPE_SIZE["body"], 400, "status.stale.fg")
        text.setWordWrap(True)
        self.engine_btn = W.secondary_button(ENGINE_BUTTON, height=30)
        self.engine_btn.clicked.connect(self.engineRequested)
        row = QHBoxLayout(self.banner)
        row.setContentsMargins(14, 10, 14, 10)
        row.setSpacing(12)
        row.addWidget(text, 1)
        row.addWidget(self.engine_btn)
        self._banner_box = QWidget()
        box = QVBoxLayout(self._banner_box)
        box.setContentsMargins(MARGIN, 0, MARGIN, 12)
        box.addWidget(self.banner)
        lay.addWidget(self._banner_box)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        self.scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }")
        lay.addWidget(self.scroll, 1)
        self.empty_title = ""

        self.dock = QFrame()
        self.dock.setObjectName("VoiceTest")
        dock = QVBoxLayout(self.dock)
        dock.setContentsMargins(MARGIN, 12, MARGIN, 16)
        dock.setSpacing(8)
        self.test_status = W.elided_label(TEST_HINT, tokens.TYPE_SIZE["meta"], 400, "text.secondary")
        head = W.hbox(W.label("សាកល្បងសំឡេង (Test)", tokens.TYPE_SIZE["body"], 600), self.test_status, spacing=12)
        head.setStretch(1, 1)
        dock.addLayout(head)
        self.test_voice = QComboBox()
        self.test_voice.setFixedSize(200, 34)
        self.test_text = QLineEdit(TEST_TEXT)
        self.test_text.setFixedHeight(34)
        self.test_text.returnPressed.connect(self.test)
        self.test_btn = W.primary_button(TEST_BUTTON, height=34)
        self.test_btn.clicked.connect(self.test)
        line = W.hbox(self.test_voice, self.test_text, self.test_btn)
        line.setStretch(1, 1)
        dock.addLayout(line)
        lay.addWidget(self.dock)

        self._progress.connect(self.test_status.set_full_text, Qt.ConnectionType.QueuedConnection)
        engine_install.shared().finished.connect(lambda *_: self._show_engine())
        self.retheme()

    # data -------------------------------------------------------------
    def refresh(self) -> None:
        """Read the voices again (another window or process may have changed them)."""
        self._show()
        self._show_engine()

    def profile(self, voice_id: str) -> Optional[Dict[str, Any]]:
        return next((p for p in self.manager.get_all() if str(p.get("id")) == voice_id), None)

    def default_id(self) -> str:
        """The clone a new project starts with: the voice last used in the editor, else the
        default in Settings."""
        used = (self._prefs().get("user_defaults") or {}).get("default_voice")
        if used:
            return str(used.get("voice_id") or "") if cv.is_clone(used) else ""
        found = cv.default_clone(self.config.config, self.manager.get_all())
        return str(found.get("id")) if found else ""

    def _search_now(self) -> None:
        if self.search.text() != self.query:
            self.query = self.search.text()
            self._show()

    def _show(self) -> None:
        profiles: List[Dict[str, Any]] = self.manager.get_all()
        shown = self.manager.get_all(query=self.query)
        self.count.setText(f"{len(profiles)} សំឡេង")
        default = self.default_id()
        pos = self.scroll.verticalScrollBar().value()
        self.rows = {}
        body = QWidget()
        body.setObjectName("VoicesBody")
        body.setStyleSheet("#VoicesBody { background: transparent; }")
        self.scroll.setWidget(body)              # before the rows: each is styled once
        lay = QVBoxLayout(body)
        lay.setContentsMargins(MARGIN, 0, MARGIN, 12)
        lay.setSpacing(8)
        self.empty_title = "" if shown else (NO_MATCH if profiles else EMPTY_TITLE)
        if not shown:
            lay.addStretch(1)
            for text, px, weight, color in ((self.empty_title, tokens.TYPE_SIZE["list"], 600, "text.primary"),
                                            ("" if profiles else EMPTY_TEXT, tokens.TYPE_SIZE["body"], 400,
                                             "text.secondary")):
                lb = W.label(text, px, weight, color)
                lb.setAlignment(Qt.AlignmentFlag.AlignCenter)
                lay.addWidget(lb)
        for p in shown:
            pid = str(p.get("id"))
            row = VoiceRow(p, pid == default, body)
            if pid == self.playing_id:
                row.set_playing(True)
            row.playRequested.connect(self.toggle_play)
            row.useRequested.connect(self.use)
            row.renameRequested.connect(self.rename)
            row.deleteRequested.connect(self.delete)
            lay.addWidget(row)
            self.rows[pid] = row
        lay.addStretch(1)
        body.show()
        self.scroll.verticalScrollBar().setValue(pos)

        chosen = self.test_voice.currentData()
        self.test_voice.clear()
        for p in profiles:
            self.test_voice.addItem(str(p.get("name") or p.get("id")), str(p.get("id")))
        i = self.test_voice.findData(chosen or default)
        if profiles:
            self.test_voice.setCurrentIndex(max(0, i))
        self.dock.setVisible(bool(profiles))

    def _show_engine(self) -> None:
        ready = self._has_engine()
        self._banner_box.setVisible(not ready)
        self.test_btn.setEnabled(ready and not self.testing)

    # actions ----------------------------------------------------------
    def add_voice(self, path: str = "") -> AddVoiceDialog:
        dlg = self.dialog = AddVoiceDialog(self)
        dlg.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        dlg.submitted.connect(self._save_voice)
        if path:
            dlg.set_file(path)
        dlg.open()
        return dlg

    def _save_voice(self, name: str, path: str, gender: str, prompt: str) -> None:
        dlg = self.dialog

        def failed(exc: Exception) -> None:
            app_logger.warning(f"Add voice: {exc}")
            dlg.show_error(f"បន្ថែមសំឡេងមិនបាន៖ {exc}")

        def done(profile: Dict[str, Any]) -> None:
            dlg.set_saving(False)
            dlg.accept()
            self.refresh()
            self.test_voice.setCurrentIndex(self.test_voice.findData(str(profile["id"])))
            self.message.emit("info", f"បានបន្ថែមសំឡេង «{profile['name']}»។")
        self._run(lambda: cv.add_clone(name, path, gender, prompt, manager=self.manager), done, failed)

    def use(self, voice_id: str) -> None:
        """New projects start with this voice, in the Qt editor and in Classic Studio."""
        p = self.profile(voice_id)
        if p is None:
            return self.refresh()
        self.manager.set_default(voice_id)
        self.config.save({"default_voice": "cloned", "cloned_voice_path": p.get("file_path"),
                          "cloned_voice_name": p.get("name"), "cloned_voice_prompt": p.get("prompt_text", "")})
        prefs = self._prefs()
        if prefs.get("user_defaults"):           # the editor's last used values win over config.json
            prefs.set("user_defaults", {**prefs.get("user_defaults"), "default_voice": cv.voice_for(p)})
            prefs.save()
        self._show()
        self.message.emit("info", f"គម្រោងថ្មីនឹងប្រើសំឡេង «{p.get('name')}»។")

    def _name_dialog(self, current: str) -> str:
        text, ok = QInputDialog.getText(self, RENAME_TEXT, "ឈ្មោះសំឡេង៖", text=current)
        return text.strip() if ok else ""

    def rename(self, voice_id: str) -> None:
        p = self.profile(voice_id)
        name = self._ask_name(str(p.get("name") or "")) if p else ""
        if name and name != p.get("name"):
            self.manager.rename_voice(voice_id, name)
        self._show()

    def delete(self, voice_id: str) -> None:
        p = self.profile(voice_id)
        if p is not None and not self._confirm(self, DELETE_TITLE, DELETE_TEXT.format(name=p.get("name"))):
            return
        if self.playing_id == voice_id:
            self.stop()
        self.manager.delete_voice(voice_id)
        self._show()

    # sound ------------------------------------------------------------
    def toggle_play(self, voice_id: str) -> None:
        if self.playing_id == voice_id:
            return self.stop()
        path = str((self.profile(voice_id) or {}).get("file_path") or "")
        if not os.path.isfile(path):
            self.message.emit("error", MISSING_SAMPLE)
            return
        self._play(path, voice_id)

    def _play(self, path: str, voice_id: str = "") -> None:
        self.stop()
        try:
            self.player.play(path)
        except Exception as exc:                 # no audio backend, unreadable file
            self.message.emit("error", f"ចាក់សំឡេងមិនបាន៖ {exc}")
            return
        self._mark(voice_id)

    def _mark(self, voice_id: str) -> None:
        self.playing_id = voice_id
        for pid, row in self.rows.items():
            if row.playing != (pid == voice_id):
                row.set_playing(pid == voice_id)

    def _sound_ended(self) -> None:
        self._mark("")

    def stop(self) -> None:
        self.player.stop()
        self._mark("")

    def test(self) -> None:
        p, text = self.profile(str(self.test_voice.currentData() or "")), self.test_text.text().strip()
        if self.testing or p is None or not text or not self._has_engine():
            return
        voice = cv.voice_for(p)
        if not os.path.isfile(voice["ref_path"]):
            self.message.emit("error", MISSING_SAMPLE)
            return
        self.stop()
        self._set_testing(True, TESTING)

        def done(path: str) -> None:
            self._drop_test_file()
            self._test_file = path
            self._set_testing(False, TEST_DONE.format(name=p.get("name")))
            if self.isVisible():                 # not after leaving the page
                self._play(path)

        def failed(exc: Exception) -> None:
            self._set_testing(False, TEST_FAILED.format(error=exc))
            self.message.emit("error", TEST_FAILED.format(error=exc))
        self._run(lambda: self._synthesize(voice, text, self._progress.emit), done, failed)

    def _set_testing(self, on: bool, status: str) -> None:
        self.testing = on
        self.test_btn.setText(TESTING if on else TEST_BUTTON)
        self.test_btn.setEnabled(not on)
        self.test_status.set_full_text(status)

    def _drop_test_file(self) -> None:
        if self._test_file:
            try:
                os.remove(self._test_file)
            except OSError:
                pass
            self._test_file = ""

    # window -----------------------------------------------------------
    def hideEvent(self, e) -> None:
        super().hideEvent(e)
        self.stop()

    def close_page(self) -> None:
        self.player.shutdown()
        self._drop_test_file()

    def retheme(self) -> None:
        self.setStyleSheet(f"#PageTitle {{ font-size: {tokens.TYPE_SIZE['success_title']}px; }}")
        self.banner.setStyleSheet(f"#EngineBanner {{ background: {C('status.stale.bg')};"
                                  f" border: 1px solid {C('status.stale.border')};"
                                  f" border-radius: {tokens.RADIUS['card']}px; }}")
        self.dock.setStyleSheet(f"#VoiceTest {{ background: {C('bg.panel')}; border: none;"
                                f" border-top: 1px solid {C('border.default')}; }}")
