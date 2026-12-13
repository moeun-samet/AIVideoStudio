"""
The editor's main window (plan 4.2): top bar, then a vertical splitter (work area /
timeline). The work area is the fixed rail plus a horizontal splitter (left panel /
preview / inspector). Splitter sizes and the selected rail panel are kept in
editor_prefs.json.
"""
import os
import tempfile
from typing import Any, Dict, Optional

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QAction, QGuiApplication
from PySide6.QtWidgets import (QFileDialog, QHBoxLayout, QMainWindow, QMessageBox, QSplitter,
                               QStackedWidget, QVBoxLayout, QWidget)

from src.__version__ import APP_NAME
from src.core import timecode, timeline
from src.ui_qt import indexing
from src.ui_qt import player as player_pkg
from src.ui_qt.bridge import call_async
from src.ui_qt.document import NEW_TITLE, VIDEO_EXTENSIONS, EditorDocument
from src.ui_qt.indexing import IndexController
from src.ui_qt.media_assets import MediaAssets
from src.ui_qt.inspector.project import ProjectInspector
from src.ui_qt.panels.ai import AiPanel
from src.ui_qt.panels.base import PlaceholderPanel
from src.ui_qt.panels.edit_video import EditVideoPanel
from src.ui_qt.panels.export import ExportPanel
from src.ui_qt.panels.media import MediaPanel
from src.ui_qt.panels.rail import TABS, RailBar
from src.ui_qt.panels.script import ScriptPanel
from src.ui_qt.panels.voice import VoicePanel
from src.ui_qt.player import edl as preview_edl
from src.ui_qt.prefs import EditorPrefs
from src.ui_qt.shortcuts import ShortcutManager
from src.ui_qt.dialogs.about import AboutDialog
from src.ui_qt.dialogs.shortcuts_overlay import ABOUT_LINK, ShortcutsOverlay
from src.ui_qt.preview_panel import PreviewPanel
from src.ui_qt.theme import tokens
from src.ui_qt.timeline.panel import TimelinePanel
from src.ui_qt.topbar import TopBar

C = tokens.color
L = tokens.LAYOUT

EDITOR_LABEL = "Editor (Beta)"
DEFAULT_H_SIZES = [L["left.w"], 1440 - L["rail.w"] - L["left.w"] - L["inspector.w"], L["inspector.w"]]
DEFAULT_V_SIZES = [900 - L["topbar.h"] - L["timeline.h"], L["timeline.h"]]
LATER_TEXT = "ផ្ទាំងនេះនឹងមានក្នុងកំណែ Editor បន្ទាប់។ សូមប្រើ Studio សម្រាប់ពេលនេះ។"
EXPORT_LATER = "ការនាំចេញពី Editor ថ្មីនឹងមកដល់ក្នុងកំណែបន្ទាប់។ សូមប្រើ Studio ដើម្បីនាំចេញ។"
VIDEO_FILTER = "វីដេអូ (" + " ".join(f"*{e}" for e in VIDEO_EXTENSIONS) + ")"


def window_title(project_title: str) -> str:
    name = project_title.strip() if project_title else ""
    return f"{name} - {APP_NAME} {EDITOR_LABEL}" if name else f"{APP_NAME} {EDITOR_LABEL}"


def _sizes(value, count: int, default):
    if isinstance(value, list) and len(value) == count and all(isinstance(v, int) and v >= 0 for v in value):
        return value
    return list(default)


class EditorWindow(QMainWindow):
    _processProgress = Signal(str)

    def __init__(self, session, config=None, prefs: Optional[EditorPrefs] = None,
                 document: Optional[EditorDocument] = None, indexer: Optional[IndexController] = None,
                 player=None, player_view=None, parent=None):
        super().__init__(parent)
        self.session = session
        if config is None:
            from src.core.config import config_manager
            config = config_manager.config
        self.config = config
        self.prefs = prefs if prefs is not None else EditorPrefs()
        self.doc = document or EditorDocument(session, config, parent=self)
        self.assets = MediaAssets(self.project_dir)
        self.indexer = indexer or IndexController(self.doc, enabled=indexing.AUTO_INDEX, parent=self)
        self.resize(1440, 900)
        self.setMinimumSize(1100, 700)

        central = QWidget()
        central.setObjectName("EditorRoot")
        central.setStyleSheet(f"#EditorRoot {{ background: {C('bg.app')}; }}")
        root = QVBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        self.topbar = TopBar()
        root.addWidget(self.topbar)

        self.v_split = QSplitter(Qt.Orientation.Vertical)
        self.v_split.setObjectName("VSplit")
        self.v_split.setHandleWidth(1)
        self.v_split.setChildrenCollapsible(False)

        work = QWidget()
        work_lay = QHBoxLayout(work)
        work_lay.setContentsMargins(0, 0, 0, 0)
        work_lay.setSpacing(0)
        self.rail = RailBar()
        work_lay.addWidget(self.rail)
        self.h_split = QSplitter(Qt.Orientation.Horizontal)
        self.h_split.setObjectName("HSplit")
        self.h_split.setHandleWidth(1)
        self.h_split.setChildrenCollapsible(False)

        self.left = QStackedWidget()
        self.left.setObjectName("LeftPanel")
        self.left.setStyleSheet(f"#LeftPanel {{ background: {C('bg.panel')}; }}")
        self.left.setMinimumWidth(L["min.left.w"])
        self.media_panel = MediaPanel()
        self.script_panel = ScriptPanel()
        self.ai_panel = AiPanel()
        self.voice_panel = VoicePanel()
        self.edit_video_panel = EditVideoPanel()
        self.subtitle_panel = self.edit_video_panel.subtitle_panel
        self.export_panel = ExportPanel()
        self.panels = {
            "media": self.media_panel,
            "script": self.script_panel,
            "ai": self.ai_panel,
            "voice": self.voice_panel,
            "edit": self.edit_video_panel,
            "export": self.export_panel,
        }
        for key, _icon, _text, _name, title in TABS:
            if key not in self.panels:
                self.panels[key] = PlaceholderPanel(title, LATER_TEXT)
        for key, *_ in TABS:
            self.left.addWidget(self.panels[key])
        self.h_split.addWidget(self.left)

        self.preview = PreviewPanel()
        self.preview.setMinimumWidth(L["min.preview.w"])
        self.h_split.addWidget(self.preview)

        self.inspector_stack = QStackedWidget()
        self.inspector_stack.setObjectName("Inspector")
        self.inspector_stack.setStyleSheet(f"#Inspector {{ background: {C('bg.panel')}; }}")
        self.inspector_stack.setMinimumWidth(L["min.inspector.w"])
        self.project_inspector = ProjectInspector()
        self.inspector_stack.addWidget(self.project_inspector)
        self.h_split.addWidget(self.inspector_stack)
        for i, stretch in enumerate((0, 1, 0)):
            self.h_split.setStretchFactor(i, stretch)
        work_lay.addWidget(self.h_split, 1)
        self.v_split.addWidget(work)

        self.timeline = TimelinePanel()
        self.timeline.lanes.assets = self.assets
        self.timeline.setMinimumHeight(L["min.timeline.h"])
        self.v_split.addWidget(self.timeline)
        self.v_split.setStretchFactor(0, 1)
        self.v_split.setStretchFactor(1, 0)
        root.addWidget(self.v_split, 1)
        self.setCentralWidget(central)
        self.setStyleSheet(f"QSplitter::handle {{ background: {C('border.default')}; }}"
                           f"QSplitter::handle:hover {{ background: {C('accent')}; }}")

        self.h_split.setSizes(_sizes(self.prefs.get("h_split"), 3, DEFAULT_H_SIZES))
        self.v_split.setSizes(_sizes(self.prefs.get("v_split"), 2, DEFAULT_V_SIZES))
        self._prefs_timer = QTimer(self)
        self._prefs_timer.setSingleShot(True)
        self._prefs_timer.setInterval(500)
        self._prefs_timer.timeout.connect(self.save_prefs)
        self.h_split.splitterMoved.connect(lambda *_: self._prefs_timer.start())
        self.v_split.splitterMoved.connect(lambda *_: self._prefs_timer.start())

        # wiring
        self.rail.selected.connect(self.show_panel)
        rail_key = self.prefs.get("rail", "media")
        if rail_key in self.panels:
            self.rail.select(rail_key, emit=False)
            self.show_panel(rail_key, save=False)
        self.topbar.titleEdited.connect(self._rename)
        self.topbar.undoRequested.connect(self.doc.undo)
        self.topbar.redoRequested.connect(self.doc.redo)
        self.topbar.aspectChosen.connect(self._set_aspect)
        self.topbar.projectsRequested.connect(self.close)
        self.topbar.exportRequested.connect(self._export)
        self.media_panel.importRequested.connect(self.browse_import)
        self.script_panel.segmentSelected.connect(lambda _sid, us: self.seek(us))
        self.script_panel.segmentTextChanged.connect(self._edit_segment_text)
        self.script_panel.addSegmentRequested.connect(self._add_segment)
        self.script_panel.deleteSegmentRequested.connect(self._delete_segment)
        self.script_panel.previewSegmentRequested.connect(self._preview_segment)
        self.ai_panel.goalChanged.connect(self._set_goal)
        self.ai_panel.toneChanged.connect(self._set_tone)
        self.ai_panel.generateRequested.connect(self._generate_script)
        self.voice_panel.voiceChanged.connect(self._set_voice)
        self.voice_panel.speedChanged.connect(self._set_speed)
        self.voice_panel.toneChanged.connect(self._set_tone)
        self.voice_panel.goalChanged.connect(self._set_goal)
        self.voice_panel.previewRequested.connect(self._preview_voice)
        self.voice_panel.generateRequested.connect(
            lambda: self._generate_script(self.ai_panel.current_goal(), self.ai_panel.current_tone())
        )
        self.project_inspector.goalChanged.connect(self._set_goal)
        self.edit_video_panel.overlayAdded.connect(self._add_video_overlay)
        self.edit_video_panel.overlayDeleted.connect(self._delete_video_overlay)
        self.edit_video_panel.videoEditsChanged.connect(self._set_video_edits)
        self.edit_video_panel.timelineAction.connect(self._on_timeline_tool)
        self.edit_video_panel.subtitleStyleChanged.connect(self._set_subtitle_style)
        self.edit_video_panel.exportSrtRequested.connect(self._export_srt)
        self.export_panel.aspectChanged.connect(self._set_aspect)
        self.export_panel.origAudioChanged.connect(self._set_orig_audio)
        self.export_panel.exportRequested.connect(self._export)
        self.timeline.toolbar.toolTriggered.connect(self._on_timeline_tool)
        self._audio_preview = None
        self._processProgress.connect(self._on_process_progress, Qt.ConnectionType.QueuedConnection)
        self.preview.importRequested.connect(self.browse_import)
        self.preview.filesDropped.connect(self.doc.import_paths)
        self.preview.videoItemDropped.connect(self._on_video_item_dropped)
        self.preview.overlayMoved.connect(self._move_video_overlay)
        self.preview.overlayDeleted.connect(self._delete_video_overlay)
        self.timeline.lanes.seekRequested.connect(self._seeked)
        self.timeline.lanes.scrubEnded.connect(self._scrub_ended)
        self._init_player(player, player_view)
        self.overlay = ShortcutsOverlay(self)
        self.topbar.shortcutsRequested.connect(self.overlay.toggle)
        self.overlay.aboutRequested.connect(self.show_about)
        self.about_dialog = None
        self._build_menu()
        self.shortcuts = ShortcutManager(self, blocked=self.overlay.isVisible)
        self._bind_shortcuts()
        self.doc.changed.connect(lambda _e: self.refresh())
        self.doc.saveStateChanged.connect(self.topbar.set_save_state)
        self.doc.message.connect(self._message)
        self.indexer.progressChanged.connect(self.media_panel.update_row)
        self.refresh()
        self.indexer.schedule()             # an opened project may still need its derived files

    # model -> widgets -----------------------------------------------------
    def refresh(self) -> None:
        p = self.doc.project
        self.setWindowTitle(window_title(p.title))
        self.topbar.set_title(p.title or NEW_TITLE)
        s = self.doc.stack
        self.topbar.set_undo_state(s.can_undo, s.can_redo, s.undo_label, s.redo_label)
        canvas = p.settings.get("canvas") or {}
        self.topbar.aspect.set_value(canvas.get("aspect", "original"))
        self.topbar.export.setEnabled(self.doc.has_media)
        self.media_panel.update_project(p, self.assets, self.indexer.state)
        self.script_panel.update_project(p)
        self.ai_panel.update_project(p)
        self.voice_panel.update_project(p)
        self.edit_video_panel.update_project(p)
        self.export_panel.update_project(p)
        length = timeline.timeline_length(p)
        self.preview.set_has_media(self.doc.has_media, (canvas.get("w", 1920), canvas.get("h", 1080)), length)
        self.preview.set_overlays(list(p.ui.get("video_overlays") or []))
        v_edits = p.ui.get("video_edits") or {}
        if self.player_view is not None and hasattr(self.player_view, "set_video_edits"):
            self.player_view.set_video_edits(v_edits)
        if self.player is not None and hasattr(self.player, "set_playback_rate"):
            self.player.set_playback_rate(float(v_edits.get("speed", 1.0) or 1.0))
        self.timeline.set_project(p)
        self.project_inspector.update_project(p, overflow=self.timeline.lanes.model.overflow_count)
        self.preview.transport.set_time(self.timeline.lanes.playhead_us, length)
        self.preview.transport.set_enabled(self.doc.has_media, can_play=self.player is not None)
        self._update_player_source()

    def project_dir(self):
        return self.session.store.project_dir(self.doc.project.id)

    def _bind_shortcuts(self) -> None:
        sc = self.shortcuts
        sc.on("undo", lambda _k: self.doc.undo())
        sc.on("redo", lambda _k: self.doc.redo())
        sc.on("save", lambda _k: self.doc.save())
        sc.on("export", lambda _k: self.topbar.export.isEnabled() and self._export())
        sc.on("shortcuts", lambda _k: self.overlay.toggle())
        sc.on("snap", lambda _k: self.timeline.toolbar.snap.toggle())
        sc.on("zoom", lambda k: self.timeline.lanes.zoom_by(-2 if k == "-" else 2))
        sc.on("fit", lambda _k: self.timeline.lanes.fit())
        sc.on("play_pause", lambda _k: self.play_pause())
        sc.on("frame_step", lambda k: self.step_frames(-1 if k == "Left" else 1))
        sc.on("second_step", lambda k: self.step_us(-1_000_000 if k == "Shift+Left" else 1_000_000))

    def _build_menu(self) -> None:
        """macOS: a native Help menu (About also goes to the app menu). Elsewhere a menu bar
        would push the design's layout down, so About is reached from the shortcuts overlay."""
        self.help_menu = None
        if QGuiApplication.platformName() != "cocoa":
            return
        bar = self.menuBar()
        bar.setNativeMenuBar(True)
        self.help_menu = bar.addMenu("Help")
        about = QAction(ABOUT_LINK.replace("&", "&&"), self)
        about.setMenuRole(QAction.MenuRole.AboutRole)
        about.triggered.connect(self.show_about)
        self.help_menu.addAction(about)
        keys = QAction("ផ្លូវកាត់ក្តារចុច (Shortcuts)", self)
        keys.triggered.connect(self.overlay.open)
        self.help_menu.addAction(keys)

    def show_about(self) -> AboutDialog:
        if self.about_dialog is None:
            self.about_dialog = AboutDialog(self)
        self.about_dialog.open()
        return self.about_dialog

    # player and playhead (P1-5) -----------------------------------------------
    def _init_player(self, player, view) -> None:
        """The preview player: given (tests), or libmpv when it loads and the platform has
        OpenGL. Without one the frame stays black and the banner says why."""
        problem = ""
        if player is None:
            player, view, problem = player_pkg.create(self)
        self.player, self.player_view = player, view
        if view is not None:
            self.preview.set_player_view(view)
            view.failed.connect(lambda _reason: self.preview.show_problem(player_pkg.GL_FAILED_TEXT))
        self.preview.show_problem(problem)
        if player is not None:
            player.positionChanged.connect(self._player_moved)
            player.playingChanged.connect(self.preview.transport.set_playing)
        self.preview.transport.playRequested.connect(self.play_pause)
        self.preview.transport.stepRequested.connect(self.step_frames)

    def _update_player_source(self) -> None:
        if self.player is None:
            return
        url = None
        if self.doc.has_media:
            try:
                project_dir = self.project_dir()
            except Exception:
                project_dir = None
            url = preview_edl.edl_url(self.doc.project, project_dir)
        self.player.set_source(url)

    def play_pause(self) -> None:
        if self.player is not None and self.doc.has_media:
            self.player.play_pause()

    def _player_moved(self, us: int) -> None:
        """Playback moves the playhead, except while the user drags it."""
        lanes = self.timeline.lanes
        if lanes.scrubbing:
            return
        lanes.set_playhead(us, ensure_visible=True)
        self.preview.transport.set_time(lanes.playhead_us, lanes.model.length_us)

    def seek(self, us: int) -> None:
        lanes = self.timeline.lanes
        lanes.set_playhead(us, ensure_visible=True)
        self.preview.transport.set_time(lanes.playhead_us, lanes.model.length_us)
        if self.player is not None:
            self.player.seek(lanes.playhead_us, exact=True)

    def _seeked(self, us: int) -> None:
        """A click or drag on the timeline: keyframe seeks while dragging, exact on release."""
        self.preview.transport.set_time(us, self.timeline.lanes.model.length_us)
        if self.player is not None:
            self.player.seek(us, exact=not self.timeline.lanes.scrubbing)

    def _scrub_ended(self, us: int) -> None:
        if self.player is not None:
            self.player.seek(us, exact=True)

    def step_us(self, delta_us: int) -> None:
        if not self.timeline.lanes.empty:
            self.seek(self.timeline.lanes.playhead_us + delta_us)

    def step_frames(self, n: int) -> None:
        lanes = self.timeline.lanes
        if lanes.empty:
            return
        num, den = lanes.model.fps
        frame = timecode.us_to_frame(lanes.playhead_us, num, den) + n
        self.seek(timecode.frame_to_us(max(0, frame), num, den))

    # actions ---------------------------------------------------------------
    def show_panel(self, key: str, save: bool = True) -> None:
        self.left.setCurrentWidget(self.panels[key])
        if save:
            self.prefs.set("rail", key)
            self._prefs_timer.start()

    def _rename(self, text: str) -> None:
        text = text.strip()
        if text and text != self.doc.project.title:
            self.doc.do(timeline.set_title, text, label="ប្តូរឈ្មោះ (Rename)")
        else:
            self.refresh()

    def _set_aspect(self, aspect: str) -> None:
        self.doc.do(timeline.set_aspect, aspect, label=f"Aspect {aspect}")

    def _set_goal(self, goal: str) -> None:
        self.doc.do(
            timeline.set_generation_settings,
            goal=goal,
            label="កែគោលបំណងវីដេអូ (Goal)",
            coalesce_key="generation.goal",
        )

    def _set_tone(self, tone: str) -> None:
        from src.utils.script_utils import get_tone_preset
        preset = get_tone_preset(tone)
        self.doc.do(
            timeline.set_generation_settings,
            tone=tone,
            label="ប្តូរទម្រង់សំឡេង (Tone)",
            coalesce_key="generation.tone",
        )
        self.doc.do(
            timeline.set_default_voice,
            pitch=str(preset.get("pitch") or "+0Hz"),
            label="ប្តូរទម្រង់សំឡេង (Pitch)",
            coalesce_key="settings.pitch",
        )

    def _set_voice(self, voice: Dict[str, Any]) -> None:
        self.doc.do(
            timeline.set_default_voice,
            voice=voice,
            label="ប្តូរសំឡេង (Voice)",
            coalesce_key="settings.voice",
        )

    def _set_speed(self, speed: float) -> None:
        self.doc.do(
            timeline.set_default_voice,
            speed=speed,
            label="កែល្បឿនសំឡេង (Speed)",
            coalesce_key="settings.speed",
        )

    def _generate_script(self, goal: str, tone: str) -> None:
        p = self.doc.project
        goal_clean = (goal or str((p.generation or {}).get("goal") or "")).strip()
        if not goal_clean:
            QMessageBox.information(
                self,
                "គោលបំណងនៃវីដេអូ (Video Goal)",
                "សូមបញ្ចូល «គោលបំណងនៃវីដេអូ» ជាមុនសិន ដើម្បីឱ្យ AI សរសេរស្គ្រីបបានត្រឹមត្រូវ និងមិនងាយខុស!",
            )
            self.project_inspector.goal_edit.setFocus()
            return
        primary = timeline.primary_media(p)
        video_path = primary.path if (primary and primary.path and os.path.isfile(primary.path)) else ""
        duration_sec = max(10.0, timeline.timeline_length(p) / 1_000_000.0) if p.media else 30.0
        topic = goal_clean

        self.ai_panel.set_busy(True, "AI កំពុងវិភាគវីដេអូ និងសរសេរស្គ្រីបខ្មែរ...")
        self.voice_panel.generate_btn.setEnabled(False)
        self.preview.start_processing("AI កំពុងវិភាគវីដេអូ និងសរសេរស្គ្រីបខ្មែរ...", theme="ai")
        cfg = self.config if isinstance(self.config, dict) else {}

        def work():
            gemini_key = str(cfg.get("gemini_api_key") or "").strip()
            groq_key = str(cfg.get("groq_api_key") or "").strip()
            v_info = p.settings.get("default_voice") or {}
            vid = str(v_info.get("voice_id") or "piseth")
            gender = "male" if vid == "piseth" else ("female" if vid == "sreymom" else "neutral")
            last_err: Optional[Exception] = None

            if video_path and gemini_key:
                try:
                    from src.services.gemini_service import GeminiVideoAnalyzer
                    analyzer = GeminiVideoAnalyzer(api_key=gemini_key)
                    data = analyzer.analyze_and_generate(
                        video_path=video_path,
                        user_goal=topic,
                        tone=tone,
                        voice_gender=gender,
                        progress_cb=self._processProgress.emit,
                    )
                    items = data.get("segments", []) if isinstance(data, dict) else (data or [])
                    if items:
                        return items
                except Exception as exc:
                    last_err = exc

            if groq_key:
                from src.services.groq_service import GroqScriptGenerator
                gen = GroqScriptGenerator(api_key=groq_key)
                data = gen.generate_script(
                    user_goal=topic,
                    video_duration_sec=duration_sec,
                    tone=tone,
                    voice_gender=gender,
                    progress_cb=self._processProgress.emit,
                )
                items = data.get("segments", []) if isinstance(data, dict) else (data or [])
                if items:
                    return items

            if last_err is not None:
                raise last_err
            raise RuntimeError("សូមបញ្ចូល Groq ឬ Gemini API Key ក្នុងការកំណត់ជាមុនសិន។")

        def on_done(items):
            self.preview.stop_processing()
            self.voice_panel.generate_btn.setEnabled(True)
            self.ai_panel.set_busy(False, f"បង្កើតស្គ្រីបជោគជ័យ៖ {len(items)} ឃ្លា។")
            self.doc.do(
                timeline.apply_generated_script,
                items,
                goal=goal_clean,
                tone=tone,
                label="បង្កើតស្គ្រីប AI (Generate Script)",
            )

        def on_error(exc: Exception):
            self.preview.stop_processing()
            self.voice_panel.generate_btn.setEnabled(True)
            self.ai_panel.set_busy(False, f"បង្កើតស្គ្រីបមិនបាន៖ {exc}")
            self._message("error", str(exc))

        call_async(work, on_done, on_error)

    def _on_process_progress(self, msg: str) -> None:
        if msg:
            self.preview.update_processing(msg)
            self.ai_panel.status_label.setText(msg)
            self.export_panel.status_label.setText(msg)

    # timeline editing tools (Select / Split / Delete / Ripple) ----------------
    def _on_timeline_tool(self, tool: str) -> None:
        p = self.doc.project
        t_us = self.timeline.lanes.playhead_us
        if tool == "select":
            self.timeline.toolbar.set_status("ជ្រើសរើស · ចុចលើ Timeline ដើម្បីរំកិល Playhead")
            return
        if tool == "split":
            ok = self.doc.do(timeline.split_video, t_us, label="បំបែកវីដេអូ (Split)")
            if ok:
                self.timeline.toolbar.set_status(f"បានបំបែកវីដេអូត្រង់ {timecode.format_cc(t_us)}")
            return
        if tool == "gap":
            ok = self.doc.do(timeline.insert_gap, t_us, 1_000_000, label="បន្ថែមចន្លោះខ្មៅ (Insert 1s Gap)")
            if ok:
                self.timeline.toolbar.set_status("បានបន្ថែមចន្លោះខ្មៅ 1 វិនាទី")
            return
        if tool in ("delete", "ripple"):
            clip = timeline.clip_at(p, t_us)
            if clip is None:
                self._message("error", "គ្មានឃ្លីបវីដេអូនៅត្រង់ទីតាំង Playhead ទេ។")
                return
            is_ripple = tool == "ripple"
            lbl = "លុប និងបង្រួមចន្លោះ (Ripple Delete)" if is_ripple else "លុបឃ្លីបវីដេអូ (Delete)"
            ok = self.doc.do(timeline.delete_video_clip, clip.id, ripple=is_ripple, label=lbl)
            if ok:
                self.timeline.toolbar.set_status("បានលុបឃ្លីបវីដេអូរួចរាល់")

    # interactive video editing (drag-to-video overlays & color/transform) -----
    def _on_video_item_dropped(self, payload: Dict[str, Any], nx: float, ny: float) -> None:
        kind = payload.get("kind")
        if kind == "filter":
            self._set_video_edits({"filter": str(payload.get("filter") or "none")})
            self.timeline.toolbar.set_status(f"បានប្រើពណ៌៖ {payload.get('title') or payload.get('filter')}")
        elif kind == "overlay":
            item = dict(payload)
            item["x"] = nx
            item["y"] = ny
            self._add_video_overlay(item)

    def _add_video_overlay(self, payload: Dict[str, Any]) -> None:
        self.doc.do(
            timeline.add_video_overlay,
            text=str(payload.get("text") or "អក្សរថ្មី"),
            style=str(payload.get("style") or "headline"),
            color=str(payload.get("color") or "#FFFFFF"),
            bg=str(payload.get("bg") or "rgba(15,15,22,0.72)"),
            font_size=int(payload.get("font_size", 28)),
            x=float(payload.get("x", 0.5)),
            y=float(payload.get("y", 0.22)),
            label="ដាក់អក្សរលើវីដេអូ (Add Overlay)",
        )

    def _move_video_overlay(self, overlay_id: str, nx: float, ny: float) -> None:
        self.doc.do(
            timeline.update_video_overlay,
            overlay_id,
            x=nx,
            y=ny,
            label="ផ្លាស់ទីអក្សរលើវីដេអូ (Move Overlay)",
            coalesce_key=f"overlay.pos.{overlay_id}",
        )

    def _delete_video_overlay(self, overlay_id: str) -> None:
        self.doc.do(timeline.delete_video_overlay, overlay_id, label="លុបអក្សរលើវីដេអូ (Delete Overlay)")

    def _set_video_edits(self, updates: Dict[str, Any]) -> None:
        self.doc.do(
            timeline.set_video_edits,
            label="កែពណ៌/ទម្រង់វីដេអូ (Edit Video)",
            coalesce_key="video.edits",
            **updates,
        )

    # script / subtitle / audio edits -----------------------------------------
    def _add_segment(self) -> None:
        t_us = self.timeline.lanes.playhead_us
        self.doc.do(
            timeline.add_segment,
            text="",
            start_us=t_us,
            dur_us=3_000_000,
            label="បន្ថែមឃ្លាស្គ្រីប (Add Segment)",
        )

    def _edit_segment_text(self, seg_id: str, text: str) -> None:
        self.doc.do(
            timeline.update_segment_text,
            seg_id,
            text,
            label="កែអត្ថបទស្គ្រីប (Edit Script)",
            coalesce_key=f"segment.text.{seg_id}",
        )

    def _delete_segment(self, seg_id: str) -> None:
        self.doc.do(timeline.delete_segment, seg_id, label="លុបឃ្លាស្គ្រីប (Delete Segment)")

    def _preview_segment(self, seg_id: str) -> None:
        try:
            seg = self.doc.project.segment_by_id(seg_id)
        except timeline.TimelineError:
            return
        text = (seg.text or "").strip()
        if not text:
            self._message("error", "ឃ្លានេះមិនទាន់មានអត្ថបទទេ។")
            return
        v = self.doc.project.settings.get("default_voice") or {"engine": "edge", "voice_id": "piseth"}
        speed = float(self.doc.project.settings.get("default_speed", 1.0) or 1.0)
        pitch = str(self.doc.project.settings.get("default_pitch") or "+0Hz")
        self._preview_voice(v, speed, pitch, custom_text=text)

    def _set_subtitle_style(self, updates: Dict[str, Any]) -> None:
        self.doc.do(
            timeline.set_subtitle_style,
            label="កែទម្រង់អក្សររត់ (Subtitle Style)",
            coalesce_key="subtitle.style",
            **updates,
        )

    def _set_orig_audio(self, muted: bool, gain: float) -> None:
        self.doc.do(
            timeline.set_orig_audio,
            muted=muted,
            gain=gain,
            label="កែសំឡេងដើម (Original Audio)",
            coalesce_key="orig_audio",
        )

    def _export_srt(self) -> None:
        p = self.doc.project
        if not p.segments:
            self._message("error", "មិនទាន់មានស្គ្រីបសម្រាប់នាំចេញ .SRT ទេ។")
            return
        from src.core.constants import DEFAULT_OUTPUT_DIR
        from src.services.subtitle_renderer import legacy_srt

        safe_title = "".join(c for c in (p.title or "subtitles") if c.isalnum() or c in " _-").strip() or "subtitles"
        os.makedirs(DEFAULT_OUTPUT_DIR, exist_ok=True)
        out_srt, _ = QFileDialog.getSaveFileName(
            self, "នាំចេញឯកសារ .SRT", os.path.join(str(DEFAULT_OUTPUT_DIR), f"{safe_title}.srt"), "SubRip (*.srt)"
        )
        if not out_srt:
            return
        vc_by_seg = {vc.segment: vc for vc in p.timeline.voice.clips}
        sc_by_seg = {sc.segment: sc for sc in p.timeline.sub.clips}
        segs = []
        for seg in p.segments:
            vc = vc_by_seg.get(seg.id)
            sc = sc_by_seg.get(seg.id)
            s_us = vc.start_us if vc else (sc.start_us if sc else 0)
            e_us = sc.end_us if sc else (s_us + 3_000_000)
            segs.append({"start": s_us / 1_000_000.0, "end": max(s_us + 500_000, e_us) / 1_000_000.0, "text": seg.text})
        legacy_srt(segs, out_srt)
        QMessageBox.information(self, "នាំចេញ .SRT", f"បានរក្សាទុកឯកសារ .SRT រួចរាល់!\n{out_srt}")

    def _preview_voice(self, voice: Dict[str, Any], speed: float, pitch: str, custom_text: str = "") -> None:
        engine = str(voice.get("engine") or "edge")
        vid = str(voice.get("voice_id") or "piseth")
        label = str(voice.get("label") or ("ពិសិដ្ឋ" if vid == "piseth" else "ស្រីមុំ"))
        sample_text = custom_text or (
            "សួស្ដីបងប្អូនទាំងអស់គ្នា នេះជាសំឡេងគំរូសម្រាប់ការអត្ថាធិប្បាយវីដេអូខ្មែរ។"
            if vid != "sreymom"
            else "សួស្ដីមិត្តៗទាំងអស់គ្នា នាងខ្ញុំស្រីមុំរួចរាល់ក្នុងការអត្ថាធិប្បាយហើយចាស។"
        )
        self.voice_panel.set_preview_busy(True, f"កំពុងបង្កើតសំឡេងគំរូ {label}...")
        self.preview.start_processing(f"កំពុងផលិតសំឡេងគំរូ Neural ({label})...", theme="voice")

        def work():
            from src.core.voice_manager import voice_manager
            from src.services.vocpm_service import VoCPMTTSService

            tts = VoCPMTTSService()
            out_path = os.path.join(tempfile.gettempdir(), f"aivs_qt_preview_{vid}.wav")
            info: Dict[str, Any] = {}
            if engine == "clone":
                prof = next((p for p in voice_manager.get_all() if str(p.get("id")) == vid), None)
                if not prof:
                    raise RuntimeError("រកមិនឃើញសំឡេង Clone នេះទេ។")
                tts.synthesize(
                    sample_text,
                    out_path,
                    voice="clone",
                    speed=speed,
                    reference_audio=prof.get("ref_audio_path") or prof.get("audio_path"),
                    prompt_text=prof.get("prompt_text") or "",
                    result_info=info,
                )
            else:
                tts.synthesize(
                    sample_text,
                    out_path,
                    voice=vid,
                    speed=speed,
                    pitch=pitch,
                    result_info=info,
                )
            return out_path, bool(info.get("authentic", True))

        def on_done(res):
            self.preview.stop_processing()
            out_path, authentic = res
            tag = "Neural ដើម" if authentic else "Fallback"
            self.voice_panel.set_preview_busy(False, f"កំពុងចាក់សំឡេងគំរូ {label} ({tag})...")
            try:
                from src.utils.audio_preview import AudioPreviewPlayer
                if self._audio_preview is None:
                    self._audio_preview = AudioPreviewPlayer()
                self._audio_preview.play(out_path)
            except Exception as exc:
                self.voice_panel.set_preview_busy(False, f"ចាក់សំឡេងមិនបាន៖ {exc}")

        def on_error(exc: Exception):
            self.preview.stop_processing()
            self.voice_panel.set_preview_busy(False, f"បង្កើតសំឡេងគំរូមិនបាន៖ {exc}")
            self._message("error", str(exc))

        call_async(work, on_done, on_error)

    def browse_import(self) -> None:
        start = os.path.expanduser("~")
        paths, _ = QFileDialog.getOpenFileNames(self, "ជ្រើសរើសវីដេអូ", start, VIDEO_FILTER)
        if paths:
            self.doc.import_paths(paths)

    def _export(self, quality: Optional[str] = None) -> None:
        p = self.doc.project
        primary = timeline.primary_media(p)
        if primary is None or not primary.path or not os.path.isfile(primary.path):
            QMessageBox.warning(self, "នាំចេញ (Export)", "សូមនាំចូលវីដេអូជាមុនសិន។")
            return
        if not p.segments:
            QMessageBox.information(
                self,
                "នាំចេញ (Export)",
                "មិនទាន់មានស្គ្រីបអត្ថាធិប្បាយទេ។ សូមចូលផ្ទាំង AI ដើម្បីបង្កើតស្គ្រីបជាមុនសិន។",
            )
            return

        from src.core.constants import ASSETS_DIR, DEFAULT_OUTPUT_DIR
        safe_title = "".join(c for c in (p.title or "AIVideo_Export") if c.isalnum() or c in " _-").strip() or "AIVideo_Export"
        os.makedirs(DEFAULT_OUTPUT_DIR, exist_ok=True)
        default_out = os.path.join(str(DEFAULT_OUTPUT_DIR), f"{safe_title}.mp4")
        out_path, _ = QFileDialog.getSaveFileName(self, "នាំចេញវីដេអូ (Export MP4)", default_out, "MP4 Video (*.mp4)")
        if not out_path:
            return

        # Build v1-compatible segment rows from the timeline
        vc_by_seg = {vc.segment: vc for vc in p.timeline.voice.clips}
        sc_by_seg = {sc.segment: sc for sc in p.timeline.sub.clips}
        total_us = max(1_000_000, timeline.timeline_length(p))
        rows = []
        for idx, seg in enumerate(p.segments):
            vc = vc_by_seg.get(seg.id)
            sc = sc_by_seg.get(seg.id)
            start_us = vc.start_us if vc else (sc.start_us if sc else 0)
            end_us = sc.end_us if sc else min(total_us, start_us + 4_000_000)
            rows.append({
                "start": timecode.format_cc(start_us),
                "end": timecode.format_cc(max(start_us + 500_000, end_us)),
                "text": seg.text,
            })

        v_info = p.settings.get("default_voice") or {}
        vid = str(v_info.get("voice_id") or "piseth")
        vlabel = str(v_info.get("label") or ("ពិសិដ្ឋ" if vid == "piseth" else "ស្រីមុំ"))
        speed = float(p.settings.get("default_speed", 1.0) or 1.0)
        pitch = str(p.settings.get("default_pitch") or "+0Hz")
        gen = p.generation or {}
        goal = str(gen.get("goal") or "")
        tone = str(gen.get("tone") or "")
        cfg = dict(self.config) if isinstance(self.config, dict) else {}

        # Sync subtitle, audio, aspect & quality settings from the Editor panels
        st = p.subtitle_styles or {}
        cfg["studio_burn_subtitles"] = bool(st.get("enabled", True))
        cfg["studio_sub_color"] = str(st.get("color", "yellow"))
        cfg["studio_sub_font_size"] = int(st.get("font_size", 38))
        cfg["studio_sub_position"] = str(st.get("position", "bottom"))
        cfg["studio_sub_box"] = bool(st.get("box", False))
        cfg["studio_karaoke_highlight"] = bool(st.get("karaoke", True))
        orig_track = p.timeline.track("orig_audio")
        cfg["studio_keep_original_audio"] = not orig_track.muted
        cfg["bg_audio_volume"] = float(orig_track.gain)
        cfg["studio_aspect_ratio"] = str((p.settings.get("canvas") or {}).get("aspect", "original"))
        cfg["studio_video_quality"] = str(quality or self.export_panel.current_quality() or "original")

        self.topbar.export.setEnabled(False)
        self.export_panel.export_btn.setEnabled(False)
        self.ai_panel.status_label.setText("កំពុងផលិតសំឡេង និងនាំចេញវីដេអូ MP4...")
        self.preview.start_processing("កំពុងផលិតសំឡេង Neural និងនាំចេញវីដេអូ MP4...", theme="export")

        def work():
            from src.core.voice_manager import voice_manager
            from src.services.studio_export import StudioCallbacks, StudioExport, StudioExportRequest
            from src.services.tts_engine import TtsEngine
            from src.utils.ffmpeg_utils import get_ffmpeg_binary

            narration_tmp = os.path.join(tempfile.gettempdir(), f"aivs_qt_master_{p.id}.wav")
            req = StudioExportRequest(
                project_id=p.id,
                title=p.title or safe_title,
                video_path=primary.path,
                segments=rows,
                script_text="\n".join(r["text"] for r in rows),
                output_video=out_path,
                narration_path=narration_tmp,
                goal=goal,
                tone=tone,
                voice_label=vlabel,
                voice_id="clone" if v_info.get("engine") == "clone" else vid,
                speed=speed,
                pitch=pitch,
                config=cfg,
                profiles=voice_manager.get_all(),
                fonts_dir=str(ASSETS_DIR / "fonts"),
                ffmpeg=get_ffmpeg_binary(),
            )
            cbs = StudioCallbacks(
                notify=self._processProgress.emit,
                progress=lambda pct, msg: self._processProgress.emit(f"[{int(pct)}%] {msg}" if msg else f"កំពុងដំណើរការ {int(pct)}%..."),
            )
            return StudioExport(store=self.session.store, engine=TtsEngine()).run(req, cbs)

        def on_done(res):
            self.preview.stop_processing()
            self.topbar.export.setEnabled(self.doc.has_media)
            self.export_panel.export_btn.setEnabled(self.doc.has_media)
            self.ai_panel.status_label.setText(f"នាំចេញជោគជ័យ៖ {os.path.basename(res.output)}")
            self.export_panel.status_label.setText(f"នាំចេញជោគជ័យ៖ {os.path.basename(res.output)}")
            QMessageBox.information(
                self,
                "នាំចេញជោគជ័យ (Export Complete)",
                f"បាននាំចេញវីដេអូរួចរាល់!\n{res.output}",
            )

        def on_error(exc: Exception):
            self.preview.stop_processing()
            self.topbar.export.setEnabled(self.doc.has_media)
            self.export_panel.export_btn.setEnabled(self.doc.has_media)
            self.ai_panel.status_label.setText(f"នាំចេញមិនបាន៖ {exc}")
            self.export_panel.status_label.setText(f"នាំចេញមិនបាន៖ {exc}")
            self._message("error", f"នាំចេញមិនបាន៖ {exc}")

        call_async(work, on_done, on_error)

    def _message(self, kind: str, text: str) -> None:
        if kind == "error":
            QMessageBox.warning(self, APP_NAME, text)

    # prefs and closing -------------------------------------------------------
    def save_prefs(self) -> None:
        self.prefs.set("h_split", self.h_split.sizes())
        self.prefs.set("v_split", self.v_split.sizes())
        self.prefs.save()

    def closeEvent(self, event) -> None:
        self.shortcuts.remove()
        self.indexer.cancel_all()
        if self.player is not None:
            view = self.player_view
            self.player.shutdown(before_terminate=view.release if view is not None else lambda: None)
        self.doc.flush()
        self.save_prefs()
        self.session.close()
        super().closeEvent(event)
