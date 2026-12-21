"""
The editor's main window (plan 4.2): top bar, then a vertical splitter (work area /
timeline). The work area is the fixed rail plus a horizontal splitter (left panel /
preview / inspector). Splitter sizes and the selected rail panel are kept in
editor_prefs.json.
"""
import os
from pathlib import Path
import sys
import tempfile
import threading
import time
from typing import Any, Dict, List, Optional

from PySide6.QtCore import QPoint, QRect, Qt, QTimer, Signal
from PySide6.QtGui import QAction, QGuiApplication, QIcon
from PySide6.QtWidgets import (QFileDialog, QHBoxLayout, QMainWindow, QMessageBox, QSplitter,
                               QStackedWidget, QVBoxLayout, QWidget)

from src.__version__ import APP_NAME
from src.core import segment_status as ss
from src.core import subtitle_style
from src.core import timecode, timeline
from src.core.logger import app_logger
from src.core.media_info import fingerprint as media_fingerprint
from src.core.project_store import Autosaver
from src.services import media_indexer as mi
from src.services import subtitle_renderer
from src.ui_qt import indexing
from src.ui_qt import player as player_pkg
from src.ui_qt.bridge import call_async
from src.ui_qt.document import NEW_TITLE, VIDEO_EXTENSIONS, EditorDocument
from src.ui_qt.indexing import IndexController
from src.ui_qt.media_assets import MediaAssets
from src.ui_qt.inspector.project import ProjectInspector
from src.ui_qt.inspector.multi import MultiInspector
from src.ui_qt.inspector.segment import SegmentInspector
from src.ui_qt.inspector.subtitle_style import SubtitleStyleInspector
from src.ui_qt.issues import IssuesPopover, issues_for
from src.ui_qt.inspector.video_clip import VideoClipInspector
from src.ui_qt.panels.ai import AiPanel
from src.ui_qt.panels.base import PlaceholderPanel
from src.ui_qt.panels.edit_video import EditVideoPanel
from src.ui_qt.panels.export import ExportPanel
from src.ui_qt.panels.media import MediaPanel
from src.ui_qt.panels.rail import TABS, RailBar
from src.ui_qt.panels.script import ScriptPanel
from src.ui_qt.panels.settings import SettingsPanel
from src.ui_qt.panels.subtitle import SubtitlePanel
from src.ui_qt.panels.voice import VoicePanel
from src.ui_qt.player import edl as preview_edl
from src.ui_qt.player import preview_graph
from src.ui_qt.narration_preview import NarrationPreview
from src.ui_qt.subtitle_preview import SubtitlePreview
from src.ui_qt.prefs import EditorPrefs
from src.ui_qt.shortcuts import ShortcutManager
from src.ui_qt.dialogs.about import AboutDialog
from src.ui_qt.dialogs.recovery import RecoveryDialog
from src.ui_qt.dialogs.relink import RelinkMediaDialog
from src.ui_qt import toasts
from src.ui_qt.dialogs.shortcuts_overlay import ABOUT_LINK, ShortcutsOverlay
from src.ui_qt import widgets as W
from src.ui_qt.preview_panel import PreviewPanel
from src.ui_qt.theme import qss, tokens
from src.ui_qt.timeline import scale
from src.ui_qt.timeline.panel import TimelinePanel
from src.ui_qt.topbar import TopBar
from src.ui_qt.wheel_guard import install_wheel_guard

C = tokens.color
L = tokens.LAYOUT

EDITOR_LABEL = "Studio"
DEFAULT_H_SIZES = [336, 1440 - L["rail.w"] - 336, 0]
DEFAULT_V_SIZES = [900 - L["topbar.h"] - (L["timeline.h"] + 28), L["timeline.h"] + 28]
LATER_TEXT = "ផ្ទាំងនេះនឹងមានក្នុងកំណែ Editor បន្ទាប់។ សូមប្រើ Studio សម្រាប់ពេលនេះ។"
EXPORT_LATER = "ការនាំចេញពី Editor ថ្មីនឹងមកដល់ក្នុងកំណែបន្ទាប់។ សូមប្រើ Studio ដើម្បីនាំចេញ។"
LEAVE_TITLE = "ត្រឡប់ទៅគម្រោង (Projects)"
LEAVE_TEXT = "ការងារកំពុងដំណើរការ។ ត្រឡប់ទៅគម្រោងនឹងបញ្ឈប់វា។ បន្តទេ?"
VIDEO_FILTER = "វីដេអូ (" + " ".join(f"*{e}" for e in VIDEO_EXTENSIONS) + ")"


def window_title(project_title: str) -> str:
    name = project_title.strip() if project_title else ""
    return f"{name} - {APP_NAME}" if name else APP_NAME


def _hex_to_colorref(hex_color: str) -> int:
    s = str(hex_color or "#1B1B1F").strip().lstrip("#")
    if len(s) != 6:
        s = "1B1B1F"
    r, g, b = int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16)
    return (b << 16) | (g << 8) | r


def _apply_window_branding(win: QMainWindow) -> None:
    """Set custom AI Video Studio logo icon + Windows 11 titlebar colour matching bg.surface."""
    from src.core.constants import ASSETS_DIR
    icon = QIcon()
    for fname in ("app.ico", "app_logo.png"):
        fpath = ASSETS_DIR / "icons" / fname
        if fpath.is_file():
            icon.addFile(str(fpath))
    if not icon.isNull():
        win.setWindowIcon(icon)
        app = QGuiApplication.instance()
        if app is not None:
            app.setWindowIcon(icon)
    if sys.platform == "win32" and QGuiApplication.platformName() not in ("offscreen", "minimal"):
        try:
            import ctypes
            try:
                ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("AIVideoStudio.Editor.1")
            except Exception:
                pass
            hwnd = int(win.winId())
            if hwnd:
                dwm = ctypes.windll.dwmapi
                val_dark = ctypes.c_int(0 if tokens.is_light_theme() else 1)
                dwm.DwmSetWindowAttribute(hwnd, 20, ctypes.byref(val_dark), ctypes.sizeof(val_dark))
                val_cap = ctypes.c_int(_hex_to_colorref(C("bg.surface")))
                dwm.DwmSetWindowAttribute(hwnd, 35, ctypes.byref(val_cap), ctypes.sizeof(val_cap))
                val_txt = ctypes.c_int(_hex_to_colorref(C("text.primary")))
                dwm.DwmSetWindowAttribute(hwnd, 36, ctypes.byref(val_txt), ctypes.sizeof(val_txt))
        except Exception:
            pass


def _prepare_export_fonts_dir(out_dir=None) -> str:
    """Build a cached fonts directory for FFmpeg/libass containing only static crisp fonts
    (excluding KantumruyPro-Regular.ttf whose Variable Font default master is Thin-100,
    which caused libass to render un-bolded Khmer words ultra-thin/distorted).
    ``out_dir`` overrides the cache location (tests)."""
    import shutil
    from src.core.constants import APP_CACHE_DIR, ASSETS_DIR
    src_dir = ASSETS_DIR / "fonts"
    out_dir = Path(out_dir) if out_dir else APP_CACHE_DIR / "export_fonts"
    try:
        out_dir.mkdir(parents=True, exist_ok=True)
        static_files = (
            "KantumruyPro-Bold.ttf",
            "Hanuman-Regular.ttf",
            "Hanuman-Bold.ttf",
            "Inter-Regular.ttf",
            "Inter-Bold.ttf",
            "KhmerOSBattambang.ttf",
        )
        for name in static_files:
            s = src_dir / name
            d = out_dir / name
            if s.is_file() and (not d.is_file() or d.stat().st_size != s.stat().st_size):
                shutil.copy2(s, d)
        # Ensure variable font is never left inside export_fonts
        var_f = out_dir / "KantumruyPro-Regular.ttf"
        if var_f.exists():
            try:
                var_f.unlink()
            except OSError:
                pass
        return str(out_dir)
    except Exception:
        return str(src_dir)


def _safe_filename(name: str, fallback: str = "AIVideo_Export") -> str:
    """Sanitize a Windows/macOS filename while keeping ALL Khmer letters, vowels & coeng intact."""
    import re
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', " ", str(name or ""))
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" .")
    return cleaned or fallback


def default_export_stem(project: timeline.Project, out_dir: Optional[str] = None, ext: str = ".mp4") -> str:
    """Derive default export filename stem from the original imported video's name with a tiny
    clean suffix (e.g. `dbfree.mp4` -> `dbfree_ai.mp4`, auto-numbering if already present).
    Falls back to the project title only when no source video path exists."""
    primary = timeline.primary_media(project)
    base_stem = ""
    if primary is not None and primary.path:
        raw_stem = os.path.splitext(os.path.basename(primary.path))[0]
        base_stem = _safe_filename(raw_stem, fallback="")
    if base_stem:
        stem = base_stem if base_stem.lower().endswith(("_ai", "-ai")) else f"{base_stem}_ai"
    else:
        stem = _safe_filename(project.title or "AIVideo_Export")
    if out_dir and ext:
        cand = stem
        idx = 2
        while os.path.exists(os.path.join(str(out_dir), f"{cand}{ext}")):
            cand = f"{stem}_{idx}"
            idx += 1
        return cand
    return stem


def _notify_windows_shell_file(path: str) -> None:
    """Tell Windows Explorer to immediately refresh the file icon & generate a video thumbnail."""
    if sys.platform != "win32" or not path:
        return
    try:
        import ctypes
        SHCNE_UPDATEITEM = 0x00002000
        SHCNE_UPDATEDIR = 0x00001000
        SHCNF_PATHW = 0x0005
        abs_p = os.path.abspath(path)
        shell32 = ctypes.windll.shell32
        shell32.SHChangeNotify(SHCNE_UPDATEITEM, SHCNF_PATHW, ctypes.c_wchar_p(abs_p), None)
        shell32.SHChangeNotify(SHCNE_UPDATEDIR, SHCNF_PATHW, ctypes.c_wchar_p(os.path.dirname(abs_p)), None)
    except Exception:
        pass


EXPORT_BLOCKED_TEXT = "រកមិនឃើញវីដេអូដើម។ សូមរកឯកសារវិញ (Relink) មុននឹងនាំចេញ។"
EXPORT_OPTIONS_LABEL = "ការកំណត់នាំចេញ (Export settings)"
CATEGORY_LABEL = "ប្តូរប្រភេទ (Category)"
VOICE_BOOST_LABEL = "កម្រិតសំឡេងអត្ថាធិប្បាយ (Voice level)"
ENCODER_CPU_LABEL = "CPU (libx264)"
ENCODER_AUTO_LABEL = "GPU ស្វ័យប្រវត្តិ (Auto)"
RELINK_FAILED_TEXT = "រកឯកសារវិញមិនបាន (Relink failed)"
CANCEL_VOICE_TEXT = "បោះបង់"
UNLINK_TIMING_LABEL = "ផ្តាច់ពេលអក្សររត់ (Unlink Timing)"
LINK_TIMING_LABEL = "ភ្ជាប់ពេលអក្សររត់ (Link Timing)"
UNLINK_TEXT_LABEL = "ផ្តាច់អក្សររត់ (Unlink Text)"
LINK_TEXT_LABEL = "ភ្ជាប់អក្សររត់ (Link Text)"
SUBTITLE_TEXT_LABEL = "កែអក្សររត់ (Edit Subtitle Text)"
IMPORT_SRT_TITLE = "នាំចូលឯកសារ .SRT"
IMPORT_SRT_LABEL = "នាំចូល .SRT (Import SRT)"
IMPORT_SRT_DONE = "បាននាំចូលអក្សររត់ .SRT · ឃ្លា"
IMPORT_SRT_FAILED = "មិនអាចអានឯកសារ .SRT បានទេ"
DRAG_SUBTITLE_LABEL = "ប្តូរទីតាំងអក្សររត់ (Move Subtitle)"
STYLE_LABEL = "កែទម្រង់អក្សររត់ (Subtitle Style)"
PRESET_LABEL = "រចនាបថអក្សររត់"
INSERT_SEGMENT_LABEL = "បន្ថែមឃ្លាស្គ្រីប (Add Segment)"
SPLIT_SEGMENT_LABEL = "បំបែកឃ្លា (Split Segment)"
MERGE_SEGMENTS_LABEL = "ភ្ជាប់ឃ្លា (Merge Segments)"

def _sizes(value, count: int, default):
    if isinstance(value, list) and len(value) == count and all(isinstance(v, int) and v >= 0 for v in value):
        return value
    return list(default)


class EditorWindow(QMainWindow):
    projectsRequested = Signal()                # top bar: back to Home (P6a-1)
    _processProgress = Signal(int, str)
    _exportStep = Signal(int, str)
    _genSegment = Signal(int, int, object)      # run, index, segment dict (P3-1)
    _genStage = Signal(int, str)                # run, "script"
    _promptPlanReady = Signal(object)
    _voxProgress = Signal(float, str)

    def __init__(self, session, config=None, prefs: Optional[EditorPrefs] = None,
                 document: Optional[EditorDocument] = None, indexer: Optional[IndexController] = None,
                 player=None, player_view=None, voice_jobs=None, narration_preview=None,
                 subtitle_preview=None, parent=None):
        super().__init__(parent)
        install_wheel_guard()
        self._closed = False
        self.session = session
        if config is None:
            from src.core.config import config_manager
            config = config_manager.config
        self.config = config
        self.prefs = prefs if prefs is not None else EditorPrefs()
        saved_theme = self.prefs.get("ui_theme")
        if isinstance(saved_theme, dict) and saved_theme:
            tokens.apply_custom_theme(saved_theme)
            qss.refresh_app_theme()
        self.doc = document or EditorDocument(session, config, parent=self)
        self.assets = MediaAssets(self.project_dir)
        self.indexer = indexer or IndexController(self.doc, enabled=indexing.AUTO_INDEX, parent=self)
        self.resize(1440, 900)
        self.setMinimumSize(1100, 700)

        # Built top-down (plan P5-4, B5): the window's style sheet and every container are in
        # place before their children are added, so each widget's style is resolved once.
        # Built bottom-up, each attach re-styled the whole subtree again (~600 ms of 1.3 s).
        self.setStyleSheet(f"QSplitter::handle {{ background: {C('border.default')}; }}"
                           f"QSplitter::handle:hover {{ background: {C('accent')}; }}")
        central = QWidget()
        self.central = central
        central.setObjectName("EditorRoot")
        central.setStyleSheet(f"#EditorRoot {{ background: {C('bg.app')}; }}")
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        self.topbar = TopBar()
        root.addWidget(self.topbar)

        self.v_split = QSplitter(Qt.Orientation.Vertical)
        self.v_split.setObjectName("VSplit")
        self.v_split.setHandleWidth(1)
        self.v_split.setChildrenCollapsible(False)
        root.addWidget(self.v_split, 1)

        work = QWidget()
        self.v_split.addWidget(work)
        work_lay = QHBoxLayout(work)
        work_lay.setContentsMargins(0, 0, 0, 0)
        work_lay.setSpacing(0)
        self.rail = RailBar()
        work_lay.addWidget(self.rail)
        self.h_split = QSplitter(Qt.Orientation.Horizontal)
        self.h_split.setObjectName("HSplit")
        self.h_split.setHandleWidth(1)
        self.h_split.setChildrenCollapsible(False)
        work_lay.addWidget(self.h_split, 1)

        self.left = QStackedWidget()
        self.left.setObjectName("LeftPanel")
        self.left.setStyleSheet(f"#LeftPanel {{ background: {C('bg.panel')}; }}")
        self.left.setMinimumWidth(L["min.left.w"])
        self.h_split.addWidget(self.left)
        self.media_panel = MediaPanel()
        self.script_panel = ScriptPanel()
        self.ai_panel = AiPanel()
        self.voice_panel = VoicePanel()
        self.edit_video_panel = EditVideoPanel()
        self.subtitle_panel = SubtitlePanel()
        self.export_panel = ExportPanel()
        self.settings_panel = SettingsPanel(config=self.config)
        self.panels = {
            "media": self.media_panel,
            "script": self.script_panel,
            "ai": self.ai_panel,
            "voice": self.voice_panel,
            "subtitle": self.subtitle_panel,
            "edit": self.edit_video_panel,
            "export": self.export_panel,
            "settings": self.settings_panel,
        }
        for key, _icon, _text, _name, title in TABS:
            if key not in self.panels:
                self.panels[key] = PlaceholderPanel(title, LATER_TEXT)
        for key, *_ in TABS:
            self.left.addWidget(self.panels[key])

        self.preview = PreviewPanel()
        self.preview.setMinimumWidth(L["min.preview.w"])
        self.h_split.addWidget(self.preview)

        self.inspector_stack = QStackedWidget()
        self.inspector_stack.setObjectName("Inspector")
        self.inspector_stack.setStyleSheet(f"#Inspector {{ background: {C('bg.panel')}; }}")
        self.inspector_stack.setMinimumWidth(0)
        self.h_split.addWidget(self.inspector_stack)
        self.project_inspector = ProjectInspector()
        self.inspector_stack.addWidget(self.project_inspector)
        self.video_inspector = VideoClipInspector()
        self.inspector_stack.addWidget(self.video_inspector)
        self.multi_inspector = MultiInspector()
        self.inspector_stack.addWidget(self.multi_inspector)
        self.segment_inspector = SegmentInspector()
        self.inspector_stack.addWidget(self.segment_inspector)
        self.style_inspector = SubtitleStyleInspector()
        self.inspector_stack.addWidget(self.style_inspector)
        self._clipboard: Optional[Dict[str, Any]] = None       # Copy / Paste of timeline clips
        # The inspector shows only while something is selected on the timeline, so the
        # preview stays wide otherwise (user decision 2026-12-20; see _sync_inspector)
        self.inspector_stack.hide()
        for i, stretch in enumerate((0, 1, 0)):
            self.h_split.setStretchFactor(i, stretch)

        self.timeline = TimelinePanel()
        self.timeline.lanes.assets = self.assets
        self.timeline.setMinimumHeight(L["min.timeline.h"])
        self.v_split.addWidget(self.timeline)
        self.v_split.setStretchFactor(0, 1)
        self.v_split.setStretchFactor(1, 0)

        saved_h = _sizes(self.prefs.get("h_split"), 3, DEFAULT_H_SIZES)
        if saved_h[0] < 300:
            saved_h = [336, max(400, sum(saved_h) - 336), 0]
        saved_v = _sizes(self.prefs.get("v_split"), 2, DEFAULT_V_SIZES)
        self._saved_h_sizes = list(saved_h)
        self._saved_v_sizes = list(saved_v)
        self._in_settings_page = False
        self._last_editor_panel = "media"
        self.h_split.setSizes(saved_h)
        self.v_split.setSizes(saved_v)
        self._prefs_timer = QTimer(self)
        self._prefs_timer.setSingleShot(True)
        self._prefs_timer.setInterval(500)
        self._prefs_timer.timeout.connect(self.save_prefs)
        self._prefetch_timer = QTimer(self)
        self._prefetch_timer.setSingleShot(True)
        self._prefetch_timer.setInterval(450)
        self._prefetch_timer.timeout.connect(self._start_edge_tts_prefetch)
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
        self.topbar.projectsRequested.connect(self._leave_to_projects)
        self.topbar.exportRequested.connect(self._export)
        self.media_panel.importRequested.connect(self.browse_import)
        self.media_panel.replaceRequested.connect(self.browse_replace_video)
        self.media_panel.useMediaRequested.connect(self._switch_active_media)
        self.media_panel.removeMediaRequested.connect(self._remove_media)
        self.media_panel.relinkMediaRequested.connect(self._open_relink)
        self.preview.relinkRequested.connect(lambda: self._open_relink())
        self.relink_dialog: Optional[RelinkMediaDialog] = None
        self.script_panel.segmentSelected.connect(self._on_script_row_selected)
        self.script_panel.editRequested.connect(self._edit_segment)
        self.script_panel.addSegmentRequested.connect(self._add_segment)
        self.script_panel.deleteSegmentRequested.connect(self._delete_segment)
        self.script_panel.insertRequested.connect(self._insert_segment_near)
        self.script_panel.splitRequested.connect(self._split_segment_at_playhead)
        self.script_panel.mergeRequested.connect(self._merge_with_next)
        self.script_panel.subtitleLinkRequested.connect(self._set_subtitle_link)
        si = self.segment_inspector
        si.textChanged.connect(self._edit_segment_text)
        si.voiceChosen.connect(lambda sid, v: self.doc.do(timeline.set_segments, [sid], voice=v,
                                                          label="សំឡេង (Voice)"))
        si.speedChanged.connect(lambda sid, x: self.doc.do(timeline.set_segments, [sid], speed=x,
                                                           label="ល្បឿន (Speed)", coalesce_key=("segment.speed", sid)))
        si.policyChosen.connect(lambda sid, v: self.doc.do(timeline.set_segments, [sid], timing_policy=v,
                                                           label="ពេលវេលា (Timing)"))
        si.playRequested.connect(self._preview_segment)
        si.regenerateRequested.connect(self._regenerate_segment)
        si.cancelRequested.connect(lambda sid: self._cancel_voices([sid]))
        self.timeline.toolbar.generateAllRequested.connect(self._generate_all_voices)
        self.timeline.toolbar.issuesRequested.connect(lambda: self.open_issues(self.timeline.toolbar.issues))
        self.project_inspector.issuesRequested.connect(
            lambda: self.open_issues(self.project_inspector.tiles[ss.ERROR]))
        self.issues_popover = IssuesPopover(self)
        self.issues_popover.segmentChosen.connect(self._go_to_issue)
        si.leaveRequested.connect(self._leave_segment_edit)
        si.splitRequested.connect(lambda sid, pos: self._split_segment(sid, text_pos=pos))
        si.subtitleTextChanged.connect(self._set_subtitle_text)
        self.ai_panel.goalChanged.connect(self._set_goal)
        self.ai_panel.toneChanged.connect(self._set_tone)
        self.ai_panel.previewPlanRequested.connect(self._preview_smart_prompt)
        self.ai_panel.generateRequested.connect(self._generate_script)
        self.ai_panel.cancelRequested.connect(self._cancel_active_task)
        self.voice_panel.voiceChanged.connect(self._set_voice)
        self.voice_panel.speedChanged.connect(self._set_speed)
        self.voice_panel.toneChanged.connect(self._set_tone)
        self.voice_panel.goalChanged.connect(self._set_goal)
        self.voice_panel.previewRequested.connect(self._preview_voice)
        self.voice_panel.cloneCreated.connect(self._create_clone_voice)
        self.voice_panel.playAudioPathRequested.connect(self._play_audio_path)
        self.voice_panel.playCloneRefRequested.connect(self._play_clone_ref)
        self.voice_panel.stopAudioRequested.connect(self._stop_audio_preview)
        self.voice_panel.deleteCloneRequested.connect(self._delete_clone_voice)
        self.voice_panel.generateRequested.connect(
            lambda: self._generate_script(self.ai_panel.current_goal(), self.ai_panel.current_tone())
        )
        self.project_inspector.goalChanged.connect(self._set_goal)
        self.project_inspector.categoryChanged.connect(
            lambda c: self.doc.do(timeline.set_category, c, label=CATEGORY_LABEL))
        self.project_inspector.voiceBoostChanged.connect(
            lambda b: self.doc.do(timeline.set_voice_boost, b, label=VOICE_BOOST_LABEL))
        self.settings_panel.logsRequested.connect(self._open_logs)
        self.edit_video_panel.overlayAdded.connect(self._add_video_overlay)
        self.edit_video_panel.overlayEdited.connect(self._edit_video_overlay)
        self.edit_video_panel.overlayDeleted.connect(self._delete_video_overlay)
        self.edit_video_panel.videoEditsChanged.connect(self._set_video_edits)
        self.edit_video_panel.avatarChanged.connect(self._set_avatar)
        self.edit_video_panel.testAvatarTalkRequested.connect(self._test_avatar_talk)
        self.edit_video_panel.timelineAction.connect(self._on_timeline_tool)
        self.subtitle_panel.presetChosen.connect(self._choose_subtitle_preset)
        self.subtitle_panel.burnChanged.connect(lambda on: self._set_subtitle_style({"enabled": on}))
        self.subtitle_panel.exportSrtRequested.connect(self._export_srt)
        self.subtitle_panel.importSrtRequested.connect(self._import_srt)
        self.style_inspector.styleChanged.connect(self._set_subtitle_style)
        self.export_panel.aspectChanged.connect(self._set_aspect)
        self.export_panel.origAudioChanged.connect(self._set_orig_audio)
        self.export_panel.voiceQuickChosen.connect(self._on_export_voice_quick_chosen)
        self.export_panel.exportRequested.connect(self._export)
        self.export_panel.cancelRequested.connect(self._cancel_active_task)
        self.settings_panel.backToEditorRequested.connect(self._exit_settings_page)
        self.settings_panel.keysSaved.connect(self._save_api_keys)
        self.settings_panel.installVoxcpmRequested.connect(self._install_voxcpm)
        self.settings_panel.cancelVoxcpmRequested.connect(self._cancel_voxcpm_install)
        self.settings_panel.uninstallVoxcpmRequested.connect(self._uninstall_voxcpm)
        self.settings_panel.themeChanged.connect(lambda cfg: self._apply_ui_theme(cfg, persist=True))
        self.settings_panel.themePreviewed.connect(lambda cfg: self._apply_ui_theme(cfg, persist=False))
        self.settings_panel.themeResetRequested.connect(self._reset_ui_theme)
        self.settings_panel.storageRefreshRequested.connect(self._refresh_storage_report)
        self.settings_panel.storageClearRequested.connect(self._clear_storage_data)
        self.settings_panel.autoCleanToggled.connect(self._set_auto_clean_temp)
        self.timeline.toolbar.toolTriggered.connect(self._on_timeline_tool)
        self.timeline.headers.flagToggled.connect(self._on_track_flag_toggled)
        self.timeline.lanes.selectionChanged.connect(lambda _k, _i: self._sync_inspector())
        vi = self.video_inspector
        vi.inChanged.connect(lambda cid, us: self._trim_video_to(cid, src_in_us=us))
        vi.outChanged.connect(lambda cid, us: self._trim_video_to(cid, src_out_us=us))
        vi.volumeChanged.connect(lambda g: self._set_orig_audio(self.doc.project.timeline.track("orig_audio").muted, g))
        vi.duckToggled.connect(lambda on: self.doc.do(timeline.set_orig_duck, on, label="Duck សំឡេងដើម (Duck)"))
        vi.splitRequested.connect(lambda _cid: self._on_timeline_tool("split"))
        vi.deleteRequested.connect(self._delete_video_clip)
        multi = self.multi_inspector
        multi.voiceChosen.connect(lambda v: self._set_selected_segments(voice=v, label="សំឡេង (Voice)"))
        multi.speedChanged.connect(lambda x: self._set_selected_segments(speed=x, label="ល្បឿន (Speed)",
                                                                          coalesce="multi.speed"))
        multi.policyChosen.connect(lambda v: self._set_selected_segments(timing_policy=v, label="ពេលវេលា (Timing)"))
        multi.deleteRequested.connect(lambda: self._delete_selection(False))
        self.timeline.lanes.clipMoved.connect(self._on_timeline_clip_moved)
        self.timeline.lanes.videoTrimmed.connect(self._on_timeline_video_trimmed)
        self.timeline.lanes.deleteSelectedRequested.connect(lambda: self._on_timeline_tool("delete"))
        self.timeline.lanes.contextActionRequested.connect(self._show_timeline_context_menu)
        self._sound_player = None
        self._last_preview_wav: Optional[str] = None
        self._sound_end_timer = QTimer(self)
        self._sound_end_timer.setSingleShot(True)
        self._sound_end_timer.timeout.connect(self._on_sound_finished)
        self._has_user_edits = False
        self._cancel_event: Optional[threading.Event] = None
        from src.services.export_jobs import ExportQueue
        self._export_queue = ExportQueue()
        self._export_dialog = None
        self._ready_dialog = None
        self._scrim_widget = None
        self._last_encoder = ""
        self._preview_cues = None
        self._cues_ready = False
        self._prefetch_cancel: Optional[threading.Event] = None
        self._voxcpm_installer = None
        self._avatar_demo_timer = QTimer(self)
        self._avatar_demo_timer.setSingleShot(True)
        self._avatar_demo_timer.timeout.connect(lambda: self.preview.set_avatar_talking(False))
        self._processProgress.connect(self._on_process_progress, Qt.ConnectionType.QueuedConnection)
        self._exportStep.connect(self._on_export_step, Qt.ConnectionType.QueuedConnection)
        self._promptPlanReady.connect(self.ai_panel.set_smart_plan, Qt.ConnectionType.QueuedConnection)
        self._genSegment.connect(self._on_gen_segment, Qt.ConnectionType.QueuedConnection)
        self._genStage.connect(self._on_gen_stage, Qt.ConnectionType.QueuedConnection)
        self._gen: Optional[Dict[str, Any]] = None       # the running generation (P3-1)
        self._gen_run = 0
        self._init_voice_jobs(voice_jobs)
        self._voxProgress.connect(self._on_vox_progress, Qt.ConnectionType.QueuedConnection)
        self.preview.importRequested.connect(self.browse_import)
        self.preview.replaceVideoRequested.connect(self.browse_replace_video)
        self.preview.filesDropped.connect(self.doc.import_paths)
        self.preview.seekRequested.connect(self.seek)
        self.preview.videoItemDropped.connect(self._on_video_item_dropped)
        self.preview.overlaySelected.connect(self.edit_video_panel.select_overlay_by_id)
        self.preview.overlayMoved.connect(self._move_video_overlay)
        self.preview.subtitleDragStarted.connect(self._subtitle_drag_started)
        self.preview.subtitleMoved.connect(self._drag_subtitle)
        self.preview.overlayResized.connect(self._resize_video_overlay)
        self.preview.overlayDeleted.connect(self._delete_video_overlay)
        self.preview.avatarMoved.connect(self._move_avatar)
        self.preview.avatarResized.connect(lambda sz: self._set_avatar({"size": sz}))
        self.preview.avatarClosed.connect(lambda: self._set_avatar({"enabled": False}))
        self.preview.cancelProcessingRequested.connect(self._cancel_active_task)
        self.timeline.fx_bar.editTabRequested.connect(self._open_edit_subtab)
        self.timeline.fx_bar.avatarRemoved.connect(lambda: self._set_avatar({"enabled": False}))
        self.timeline.fx_bar.overlayRemoved.connect(self._delete_video_overlay)
        self.timeline.fx_bar.editsResetRequested.connect(lambda: self._set_video_edits(timeline.default_video_edits()))
        self.timeline.lanes.seekRequested.connect(self._seeked)
        self.timeline.lanes.scrubEnded.connect(self._scrub_ended)
        self._init_player(player, player_view)
        self._init_narration_preview(narration_preview)
        self._init_subtitle_preview(subtitle_preview)
        self.overlay = ShortcutsOverlay(self)
        self.topbar.shortcutsRequested.connect(self.overlay.toggle)
        self.overlay.aboutRequested.connect(self.show_about)
        self.about_dialog = None
        self._build_menu()
        self.shortcuts = ShortcutManager(self, blocked=self.overlay.isVisible)
        self._bind_shortcuts()
        self.doc.changed.connect(self._on_doc_changed)
        self.doc.saveStateChanged.connect(self.topbar.set_save_state)
        self.doc.message.connect(self._message)
        self.toasts = toasts.ToastHost(self, self._toast_anchor)
        # autosave (plan 3.5): every 5 s while there are unsaved changes; a save removes it
        self.autosaver = Autosaver(self.session.store, lambda: self.doc.project, lambda: self.doc.dirty)
        self._autosave_timer = QTimer(self)
        self._autosave_timer.setInterval(1000)
        self._autosave_timer.timeout.connect(lambda: self.doc.persisted and self.autosaver.tick())
        self._autosave_timer.start()
        self.recovery_dialog: Optional[RecoveryDialog] = None
        self.indexer.progressChanged.connect(self.media_panel.update_row)
        self._restore_user_defaults()
        _apply_window_branding(self)
        self._check_missing_media()         # plan 3.6 step 1: gone files are marked missing
        self.refresh()
        self.indexer.schedule()             # an opened project may still need its derived files
        QTimer.singleShot(0, self, self._check_recovery)     # cancelled if the window is gone first
        if os.environ.get("QT_QPA_PLATFORM") != "offscreen":
            if bool((self.config or {}).get("auto_clean_temp", True)):
                from src.services.storage_cleaner import auto_clean_stale_temp
                call_async(lambda: auto_clean_stale_temp(24.0), lambda _n: None, lambda _e: None)

    def _on_doc_changed(self, _event: str) -> None:
        self._has_user_edits = True
        self._prefs_timer.start()
        self.refresh()

    def _restore_user_defaults(self) -> None:
        """Restore the user's previously chosen Editor settings (Voice, Tone, Goal, Avatar,
        Subtitles, Aspect Ratio, Original Audio, Export Quality) on fresh projects."""
        saved = self.prefs.get("user_defaults")
        if not isinstance(saved, dict) or not saved:
            return
        if saved.get("export_quality"):
            self.export_panel.set_quality(str(saved["export_quality"]))
        p = self.doc.project
        if self.doc.persisted or p.media or p.segments:
            return
        q = p.copy()
        if isinstance(saved.get("default_voice"), dict):
            q.settings["default_voice"] = dict(saved["default_voice"])
        if saved.get("default_speed") is not None:
            q.settings["default_speed"] = float(saved["default_speed"])
        if saved.get("default_pitch"):
            q.settings["default_pitch"] = str(saved["default_pitch"])
        if saved.get("aspect") in timeline.ASPECTS:
            q.settings["canvas"] = timeline.canvas_for(str(saved["aspect"]), None)
        if saved.get("tone"):
            q.generation["tone"] = str(saved["tone"])
        if saved.get("goal"):
            q.generation["goal"] = str(saved["goal"])
        if isinstance(saved.get("subtitle_styles"), dict):
            q.subtitle_styles.update(saved["subtitle_styles"])
        if isinstance(saved.get("avatar"), dict):
            q.ui["avatar"] = dict(saved["avatar"])
        if isinstance(saved.get("video_edits"), dict):
            q.ui["video_edits"] = dict(saved["video_edits"])
        orig = saved.get("orig_audio")
        if isinstance(orig, dict):
            tr = q.timeline.track("orig_audio")
            if "muted" in orig:
                tr.muted = bool(orig["muted"])
            if "gain" in orig:
                tr.gain = float(orig["gain"])
        self.doc.stack.apply_system(q)

    def _collect_user_defaults(self) -> Dict[str, Any]:
        p = self.doc.project
        orig = p.timeline.track("orig_audio")
        return {
            "default_voice": dict(p.settings.get("default_voice") or {}),
            "default_speed": float(p.settings.get("default_speed", 1.0) or 1.0),
            "default_pitch": str(p.settings.get("default_pitch") or "+0Hz"),
            "aspect": str((p.settings.get("canvas") or {}).get("aspect", "original")),
            "tone": str((p.generation or {}).get("tone") or ""),
            "goal": str((p.generation or {}).get("goal") or ""),
            "subtitle_styles": dict(p.subtitle_styles or {}),
            "avatar": dict(p.ui.get("avatar") or {}),
            "video_edits": dict(p.ui.get("video_edits") or {}),
            "orig_audio": {"muted": bool(orig.muted), "gain": float(orig.gain)},
            "export_quality": self.export_panel.current_quality(),
        }

    # model -> widgets -----------------------------------------------------
    def refresh(self) -> None:
        p = self.doc.project
        self.setWindowTitle(window_title(p.title))
        self.topbar.set_title(p.title or NEW_TITLE)
        s = self.doc.stack
        self.topbar.set_undo_state(s.can_undo, s.can_redo, s.undo_label, s.redo_label)
        canvas = p.settings.get("canvas") or {}
        aspect = str(canvas.get("aspect", "original"))
        self.topbar.aspect.set_value(aspect)
        self.topbar.export.setEnabled(self.doc.has_media)
        self.media_panel.update_project(p, self.assets, self.indexer.state)
        self.ai_panel.update_project(p)
        self.voice_panel.update_project(p)
        self.edit_video_panel.update_project(p)
        self.subtitle_panel.update_project(p)
        self.export_panel.update_project(p)
        self._update_export_summary()
        length = timeline.timeline_length(p)
        self.preview.set_has_media(self.doc.has_media, (canvas.get("w", 1920), canvas.get("h", 1080)), length)
        self.preview.set_overlays(list(p.ui.get("video_overlays") or []))
        self.preview.set_avatar(dict(p.ui.get("avatar") or {}))
        v_edits = p.ui.get("video_edits") or {}
        if self.player_view is not None and hasattr(self.player_view, "set_video_edits"):
            self.player_view.set_video_edits(v_edits)
        if self.player_view is not None and hasattr(self.player_view, "set_aspect_mode"):
            self.player_view.set_aspect_mode(aspect)
        if self.player is not None and hasattr(self.player, "set_playback_rate"):
            self.player.set_playback_rate(float(v_edits.get("speed", 1.0) or 1.0))
        self._apply_track_flags_to_preview(p)
        self.timeline.set_project(p)
        self._schedule_narration_preview(p)
        self._schedule_subtitle_preview(p)
        self._preview_cues = None      # stale: rebuilt when the overlay next needs a cue (B5)
        self._cues_ready = True
        if self.player is not None and hasattr(self.player, "set_video_filter"):
            self.player.set_video_filter(preview_graph.canvas_vf(p))
        self.script_panel.update_project(p, self.timeline.lanes.model.voice)
        self._sync_inspector()
        self._update_voice_status()
        self.project_inspector.update_project(p, overflow=self.timeline.lanes.model.overflow_count)
        self.timeline.toolbar.issues.set_count(len(issues_for(p, self.timeline.lanes.model.voice)))
        self.preview.set_time(self.timeline.lanes.playhead_us, length)
        self.preview.transport.set_enabled(self.doc.has_media, can_play=self.player is not None)
        self.preview.show_missing(len(self._missing_ids()))
        self._update_player_source()

    def _apply_track_flags_to_preview(self, p) -> None:
        """Track headers and the original-audio volume, reflected in the preview (P2-7): mute
        and gain of the original audio (the source sound), and a black picture while the video
        track is hidden, with the sound going on."""
        orig_tr = p.timeline.track("orig_audio")
        video_tr = p.timeline.track("video")
        narration = getattr(self, "_narration_path", None)
        mixes = self.player is not None and hasattr(self.player, "set_narration")
        if mixes and narration:
            # the narration is heard (P3-5): the original audio's gain, mute and ducking are
            # in the mix graph, built like the export's; mpv's own volume stays neutral
            self.player.set_muted(False)
            self.player.set_volume(1.0)
            self.player.set_narration(narration, lambda src, narr: preview_graph.audio_graph(self.doc.project, src, narr))
        else:
            if mixes:
                self.player.set_narration(None)
            if self.player is not None and hasattr(self.player, "set_muted"):
                self.player.set_muted(bool(orig_tr.muted))
            if self.player is not None and hasattr(self.player, "set_volume"):
                self.player.set_volume(float(orig_tr.gain))
        if self.player_view is not None and hasattr(self.player_view, "set_hidden"):
            self.player_view.set_hidden(bool(video_tr.hidden))

    def project_dir(self):
        return self.session.store.project_dir(self.doc.project.id)

    # narration in the preview (P3-5) ---------------------------------------------------------
    def _init_narration_preview(self, narration_preview=None) -> None:
        self._narration_path: Optional[str] = None
        if narration_preview is None and self.player is not None and hasattr(self.player, "set_narration"):
            narration_preview = NarrationPreview(parent=self)
        self.narration_preview = narration_preview
        if narration_preview is not None:
            narration_preview.ready.connect(self._on_narration_ready)

    def _init_subtitle_preview(self, subtitle_preview=None) -> None:
        """Live subtitles (P4-1): the export's ASS, shown by mpv with the export's fonts."""
        if subtitle_preview is None and self.player is not None and hasattr(self.player, "set_subtitles"):
            subtitle_preview = SubtitlePreview(parent=self)
        self.subtitle_preview = subtitle_preview
        if subtitle_preview is None:
            return
        if self.player is not None and hasattr(self.player, "configure_subtitles"):
            self.player.configure_subtitles(_prepare_export_fonts_dir())
        subtitle_preview.ready.connect(self._on_subtitles_ready)

    def _schedule_subtitle_preview(self, p) -> None:
        if getattr(self, "subtitle_preview", None) is None:
            return
        try:
            project_dir = self.project_dir()
        except Exception:
            project_dir = None
        self.subtitle_preview.schedule(p, project_dir)

    def _on_subtitles_ready(self, path) -> None:
        if self.player is not None and hasattr(self.player, "set_subtitles"):
            self.player.set_subtitles(path)

    def _schedule_narration_preview(self, p) -> None:
        if getattr(self, "narration_preview", None) is None:
            return
        try:
            project_dir = self.project_dir()
        except Exception:
            project_dir = None
        self.narration_preview.schedule(p, project_dir)

    def _on_narration_ready(self, path) -> None:
        self._narration_path = path
        self._apply_track_flags_to_preview(self.doc.project)

    def _bind_shortcuts(self) -> None:
        sc = self.shortcuts
        sc.on("undo", lambda _k: self.doc.undo())
        sc.on("redo", lambda _k: self.doc.redo())
        sc.on("save", lambda _k: self.doc.save())
        sc.on("export", lambda _k: self.topbar.export.isEnabled() and self._export())
        sc.on("shortcuts", lambda _k: self.overlay.toggle())
        sc.on("snap", lambda _k: self.timeline.toolbar.snap.toggle())
        sc.on("split", lambda _k: self.doc.has_media and self._on_timeline_tool("split"))
        # Delete keys act on the selection only (the toolbar buttons also fall back to the
        # clip under the playhead)
        sc.on("delete", lambda _k: self.timeline.lanes.selected_kind and self._on_timeline_tool("delete"))
        sc.on("ripple_delete", lambda _k: self.timeline.lanes.selected_kind and self._on_timeline_tool("ripple"))
        sc.on("marker", lambda _k: self._toggle_marker())
        sc.on("copy", lambda _k: self._copy_selection())
        sc.on("paste", lambda _k: self._paste())
        sc.on("in_out", lambda k: self._set_in_out(k))
        sc.on("zoom", lambda k: self.timeline.lanes.zoom_by(-2 if k == "-" else 2))
        sc.on("fit", lambda _k: self.timeline.lanes.fit())
        sc.on("play_pause", lambda _k: self.play_pause())
        sc.on("frame_step", lambda k: self.step_frames(-1 if k == "Left" else 1))
        sc.on("second_step", lambda k: self.step_us(-1_000_000 if k == "Shift+Left" else 1_000_000))
        sc.on("search", lambda _k: self.open_script_search())
        sc.on("regenerate", lambda _k: self._regenerate_selection())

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

    def _open_logs(self, opener=None) -> Path:
        """The logs folder (app.log), as the CTk Studio's Log console showed it (P5-5)."""
        from src.core.paths import LOGS_DIR
        from src.utils.platform_utils import open_path
        LOGS_DIR.mkdir(parents=True, exist_ok=True)
        (opener or open_path)(str(LOGS_DIR))
        return LOGS_DIR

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
            player.playingChanged.connect(self._on_playing_changed)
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
            if not self._missing_on_track():         # preview waits for the relink (plan 3.6)
                url = preview_edl.edl_url(self.doc.project, project_dir)
        self.player.set_source(url)

    def play_pause(self) -> None:
        if self.player is not None and self.doc.has_media:
            self.player.play_pause()

    def _on_playing_changed(self, playing: bool) -> None:
        self.preview.transport.set_playing(playing)
        if not playing and not self._avatar_demo_timer.isActive():
            self.preview.set_avatar_talking(False)

    def _player_moved(self, us: int) -> None:
        """Playback moves the playhead, except while the user drags it."""
        lanes = self.timeline.lanes
        if lanes.scrubbing:
            return
        lanes.set_playhead(us, ensure_visible=True)
        self.preview.set_time(lanes.playhead_us, lanes.model.length_us)
        self._inspector_playhead()
        # Animate Cute Studio Avatar mouth whenever playhead passes through a spoken segment
        p = self.doc.project
        if (p.ui.get("avatar") or {}).get("enabled") and not self._avatar_demo_timer.isActive():
            subs = p.timeline.sub.clips
            speaking = any(sc.start_us <= us <= sc.end_us for sc in subs) if subs else True
            self.preview.set_avatar_talking(speaking)

    def seek(self, us: int) -> None:
        lanes = self.timeline.lanes
        lanes.set_playhead(us, ensure_visible=True)
        self.preview.set_time(lanes.playhead_us, lanes.model.length_us)
        self._inspector_playhead()
        if self.player is not None:
            self.player.seek(lanes.playhead_us, exact=True)

    def _seeked(self, us: int) -> None:
        """A click or drag on the timeline: keyframe seeks while dragging, exact on release."""
        self.preview.set_time(us, self.timeline.lanes.model.length_us)
        self._inspector_playhead()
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
    def _exit_settings_page(self) -> None:
        target = self._last_editor_panel if self._last_editor_panel in self.panels and self._last_editor_panel != "settings" else "media"
        self.rail.select(target, emit=False)
        self.show_panel(target)

    def show_panel(self, key: str, save: bool = True) -> None:
        if key == "settings":
            if not self._in_settings_page:
                if self.preview.isVisible():
                    hs = self.h_split.sizes()
                    if len(hs) == 3 and hs[0] >= 240:
                        self._saved_h_sizes = list(hs)
                if self.timeline.isVisible():
                    vs = self.v_split.sizes()
                    if len(vs) == 2 and vs[0] > 0 and vs[1] > 0:
                        self._saved_v_sizes = list(vs)
                self._in_settings_page = True
                self.preview.hide()
                self.timeline.hide()
            self.left.setCurrentWidget(self.settings_panel)
            if self.settings_panel.nav_stack.currentIndex() == 2:
                self._refresh_storage_report()
            return

        self._last_editor_panel = key
        if self._in_settings_page:
            self._in_settings_page = False
            self.preview.show()
            self.timeline.show()
            self.h_split.setSizes(self._saved_h_sizes)
            self.v_split.setSizes(self._saved_v_sizes)
        self.left.setCurrentWidget(self.panels[key])
        if hasattr(self, "style_inspector"):
            self._sync_inspector()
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
        if self.doc.project.segments:
            self._schedule_edge_tts_prefetch()

    def _set_voice(self, voice: Dict[str, Any]) -> None:
        self.doc.do(
            timeline.set_default_voice,
            voice=voice,
            label="ប្តូរសំឡេង (Voice)",
            coalesce_key="settings.voice",
        )
        if (voice or {}).get("engine") == "edge" and self.doc.project.segments:
            self._start_edge_tts_prefetch()

    def _on_export_voice_quick_chosen(self, key: str) -> None:
        if key in ("piseth", "sreymom"):
            self.voice_panel._switch_to_tab("edge")
            idx = self.voice_panel.std_combo.findData(key)
            if idx >= 0:
                self.voice_panel.std_combo.setCurrentIndex(idx)
            label = "ពិសិដ្ឋ" if key == "piseth" else "ស្រីមុំ"
            gender = "male" if key == "piseth" else "female"
            self._set_voice({"engine": "edge", "voice_id": key, "label": label, "gender": gender})
        elif key == "clone":
            if self.voice_panel._clone_profiles:
                self.voice_panel._switch_to_tab("clone")
                self._set_voice(self.voice_panel.current_voice())
            else:
                self.rail.select("voice")
                self.show_panel("voice")
                self.voice_panel._switch_to_tab("add_clone")

    def _schedule_edge_tts_prefetch(self) -> None:
        """Debounced trigger for Edge Neural TTS prefetch after speed/tone/script edits."""
        if os.environ.get("QT_QPA_PLATFORM") == "offscreen":
            return
        v_info = self.doc.project.settings.get("default_voice") or {}
        if v_info.get("engine") in ("clone", "voxcpm") or not self.doc.project.segments:
            return
        self._prefetch_timer.start()

    def _start_edge_tts_prefetch(self) -> None:
        """Silently warm Standard Edge Neural TTS directly into BOTH project_dir/audio/<hash>.wav
        and global tts_cache across 3 lanes so clicking Export hits cached 48kHz takes in ~0.005s."""
        if os.environ.get("QT_QPA_PLATFORM") == "offscreen":
            return
        p = self.doc.project
        v_info = p.settings.get("default_voice") or {}
        if v_info.get("engine") in ("clone", "voxcpm"):
            return
        texts = [str(s.text or "").strip() for s in p.segments if str(s.text or "").strip()]
        if not texts:
            return
        if self._prefetch_cancel is not None:
            self._prefetch_cancel.set()
        stop_ev = threading.Event()
        self._prefetch_cancel = stop_ev
        vid = "sreymom" if str(v_info.get("voice_id") or "") == "sreymom" else "piseth"
        speed = float(p.settings.get("default_speed", 1.0) or 1.0)
        pitch = str(p.settings.get("default_pitch") or "+0Hz")
        project_dir = self.session.store.project_dir(p.id)

        def _bg():
            try:
                from concurrent.futures import ThreadPoolExecutor
                from src.core.takes import TakeSpec
                from src.services.tts_engine import TakeRequest, TtsEngine

                engine = TtsEngine()

                def _one(txt: str):
                    if stop_ev.is_set():
                        return
                    spec = TakeSpec(engine="edge", voice_id=vid, text=txt, speed=speed, pitch=pitch)
                    try:
                        engine.render(TakeRequest(spec), project_dir, cancelled=stop_ev.is_set)
                    except Exception:
                        pass

                with ThreadPoolExecutor(max_workers=2) as pool:
                    for _ in pool.map(_one, texts):
                        if stop_ev.is_set():
                            break
            except Exception:
                pass

        threading.Thread(target=_bg, name="edge-tts-prefetch", daemon=True).start()

    def _set_speed(self, speed: float) -> None:
        self.doc.do(
            timeline.set_default_voice,
            speed=speed,
            label="កែល្បឿនសំឡេង (Speed)",
            coalesce_key="settings.speed",
        )
        if self.doc.project.segments:
            self._schedule_edge_tts_prefetch()

    def _preview_smart_prompt(self, goal: str, tone: str) -> None:
        p = self.doc.project
        goal_clean = (goal or str((p.generation or {}).get("goal") or "")).strip()
        if not goal_clean:
            self._show_dialog(
                QMessageBox.Icon.Information,
                "ពិនិត្យលំដាប់ Prompt",
                "សូមសរសេរគោលបំណងនៃវីដេអូជាមុនសិន រួចចុច «ពិនិត្យលំដាប់»។",
            )
            self.ai_panel.goal_edit.setFocus()
            return
        duration_sec = max(10.0, timeline.timeline_length(p) / 1_000_000.0) if p.media else 30.0
        cfg = self.config if isinstance(self.config, dict) else {}
        self.ai_panel.preview_plan_btn.setEnabled(False)
        self.ai_panel.status_label.setText("កំពុងវិភាគ កែអក្ខរាវិរុទ្ធ និងរៀបលំដាប់ Prompt...")

        def work():
            from src.utils.prompt_planner import plan_smart_prompt
            return plan_smart_prompt(
                raw_goal=goal_clean,
                video_duration_sec=duration_sec,
                tone=tone,
                groq_api_key=str(cfg.get("groq_api_key") or "").strip(),
                gemini_api_key=str(cfg.get("gemini_api_key") or "").strip(),
            )

        def on_done(plan):
            self.ai_panel.preview_plan_btn.setEnabled(True)
            self.ai_panel.set_smart_plan(plan)
            self.ai_panel.status_label.setText("រៀបលំដាប់ Prompt រួចរាល់ — សូមពិនិត្យជំហានខាងលើ រួចចុច Generate!")

        def on_err(exc: Exception):
            self.ai_panel.preview_plan_btn.setEnabled(True)
            self.ai_panel.status_label.setText(f"វិភាគ Prompt មិនបាន៖ {exc}")

        call_async(work, on_done, on_err)

    def _generate_script(self, goal: str, tone: str) -> None:
        """Progressive generation (plan P3-1, design editor-02): Gemini streams the script and
        each segment lands on the timeline as it is written, its voice queued at once. Groq,
        or a model that does not stream, gives all segments at the end; their voices still
        come one by one. Stop ends both."""
        p = self.doc.project
        goal_clean = (goal or str((p.generation or {}).get("goal") or "")).strip()
        if not goal_clean:
            self._show_dialog(
                QMessageBox.Icon.Information,
                "គោលបំណងនៃវីដេអូ (Video Goal)",
                "សូមបញ្ចូល «គោលបំណងនៃវីដេអូ» ជាមុនសិន ដើម្បីឱ្យ AI សរសេរស្គ្រីបបានត្រឹមត្រូវ និងមិនងាយខុស!",
            )
            self.rail.select("ai")
            self.show_panel("ai")
            self.ai_panel.goal_edit.setFocus()
            return
        if self._gen is not None:
            return
        primary = timeline.primary_media(p)
        video_path = primary.path if (primary and primary.path and os.path.isfile(primary.path)) else ""
        duration_sec = max(10.0, timeline.timeline_length(p) / 1_000_000.0) if p.media else 30.0
        topic = goal_clean

        self._cancel_event = threading.Event()
        cancel_ev = self._cancel_event
        # Pause any unstarted background prefetch so the new voices get the Edge lanes
        self._prefetch_timer.stop()
        if self._prefetch_cancel is not None:
            self._prefetch_cancel.set()
        self._gen_run += 1
        run = self._gen_run
        from src.utils.script_utils import ideal_segment_count
        self._gen = {"run": run, "goal": goal_clean, "tone": tone, "cancel": cancel_ev,
                     "t0": time.monotonic(), "analyzing": True, "analyze_s": 0.0,
                     "expected": ideal_segment_count(duration_sec), "applied": [],
                     "begun": False, "script_done": False}
        if self.voice_jobs is not None:
            self.voice_jobs.reset_batch()
        self.ai_panel.start_generation()
        self.voice_panel.generate_btn.setEnabled(False)
        self._show_gen_progress()
        cfg = self.config if isinstance(self.config, dict) else {}

        smart_enabled = self.ai_panel.is_smart_prompt_enabled()
        if not smart_enabled:
            self.ai_panel.clear_smart_plan()

        def work():
            gemini_key = str(cfg.get("gemini_api_key") or "").strip()
            groq_key = str(cfg.get("groq_api_key") or "").strip()
            v_info = p.settings.get("default_voice") or {}
            speech_speed = float(p.settings.get("default_speed", 1.0) or 1.0)
            vid = str(v_info.get("voice_id") or "piseth")
            saved_g = str(v_info.get("gender") or "")
            if saved_g in ("male", "female"):
                gender = saved_g
            else:
                gender = "male" if vid == "piseth" else ("female" if vid == "sreymom" else "neutral")
            last_err: Optional[Exception] = None

            def emit_ai_msg(m: str) -> None:
                # the progress card shows the stages; model notes go to the log only
                app_logger.info(f"Script generation: {m}")

            def emit_plan(plan_obj: Dict[str, Any]) -> None:
                self._promptPlanReady.emit(plan_obj)

            if video_path and gemini_key and not cancel_ev.is_set():
                try:
                    from src.services.gemini_service import GeminiVideoAnalyzer
                    analyzer = GeminiVideoAnalyzer(api_key=gemini_key)
                    data = analyzer.analyze_and_generate(
                        video_path=video_path,
                        user_goal=topic,
                        tone=tone,
                        voice_gender=gender,
                        speech_speed=speech_speed,
                        smart_prompt=smart_enabled,
                        plan_cb=emit_plan,
                        progress_cb=emit_ai_msg,
                        cancel_check=cancel_ev.is_set,
                        segment_cb=lambda i, seg: self._genSegment.emit(run, i, seg),
                        stage_cb=lambda st: self._genStage.emit(run, st),
                    )
                    items = data.get("segments", []) if isinstance(data, dict) else (data or [])
                    if items:
                        return items
                except InterruptedError:
                    raise
                except Exception as exc:
                    last_err = exc

            if groq_key and not cancel_ev.is_set():
                self._genStage.emit(run, "script")
                from src.services.groq_service import GroqScriptGenerator
                gen = GroqScriptGenerator(api_key=groq_key)
                data = gen.generate_script(
                    user_goal=topic,
                    video_duration_sec=duration_sec,
                    tone=tone,
                    voice_gender=gender,
                    video_path=video_path or None,
                    speech_speed=speech_speed,
                    smart_prompt=smart_enabled,
                    plan_cb=emit_plan,
                    progress_cb=emit_ai_msg,
                    cancel_check=cancel_ev.is_set,
                )
                items = data.get("segments", []) if isinstance(data, dict) else (data or [])
                if items:
                    return items

            if cancel_ev.is_set():
                raise InterruptedError("បានបោះបង់ការបង្កើតស្គ្រីប (Cancelled)")
            if last_err is not None:
                raise last_err
            raise RuntimeError("សូមបញ្ចូល Groq ឬ Gemini API Key ក្នុងផ្ទាំង «កំណត់ (Settings)» ជាមុនសិន។")

        def on_done(items):
            if self._gen is None or self._gen["run"] != run:
                return
            if cancel_ev.is_set():
                self._end_generation("បានបញ្ឈប់ការបង្កើតស្គ្រីប។")
                return
            self._finish_script(items)

        def on_error(exc: Exception):
            if self._gen is None or self._gen["run"] != run:
                return
            if isinstance(exc, InterruptedError) or cancel_ev.is_set():
                self._end_generation("បានបញ្ឈប់ការបង្កើតស្គ្រីប។")
                return
            self._end_generation(f"បង្កើតស្គ្រីបមិនបាន៖ {exc}")
            self._message("error", str(exc))

        self._gen_call_async(work, on_done, on_error)

    def _gen_call_async(self, work, on_done, on_error) -> None:
        """The generation's background call (tests replace it to feed a fake model)."""
        call_async(work, on_done, on_error)

    # progressive generation (P3-1) ------------------------------------------------
    def _gen_key(self):
        return ("generate", self._gen["run"]) if self._gen is not None else None

    def _on_gen_stage(self, run: int, stage: str) -> None:
        g = self._gen
        if g is None or g["run"] != run or not g["analyzing"]:
            return
        if stage == "script":
            g["analyzing"] = False
            g["analyze_s"] = time.monotonic() - g["t0"]
            self._show_gen_progress()

    def _gen_begin(self) -> bool:
        """The old script goes when the first new segment arrives (not before: a failed run
        leaves the project as it was)."""
        g = self._gen
        if g["begun"]:
            return True
        ok = self.doc.do(timeline.begin_generated_script, goal=g["goal"], tone=g["tone"],
                         label="បង្កើតស្គ្រីប AI (Generate Script)", coalesce_key=self._gen_key(), merge=True)
        g["begun"] = ok or not self.doc.project.segments
        return g["begun"]

    def _on_gen_segment(self, run: int, index: int, seg: Dict[str, Any]) -> None:
        g = self._gen
        if g is None or g["run"] != run or g["cancel"].is_set():
            return
        if g["analyzing"]:
            self._on_gen_stage(run, "script")
        applied = g["applied"]
        if index < len(applied):                     # a fallback model writing again
            sid, shown = applied[index]
            if self.doc.do(timeline.reconcile_generated_segment, sid, seg, shown,
                           label="បង្កើតស្គ្រីប AI (Generate Script)", coalesce_key=self._gen_key(), merge=True):
                applied[index] = (sid, self._segment_text(sid, shown))
                self._queue_voice(sid)
            return
        if not self._gen_begin():
            return
        if not self.doc.do(timeline.append_generated_segment, seg,
                           label="បង្កើតស្គ្រីប AI (Generate Script)", coalesce_key=self._gen_key(), merge=True):
            return
        sid = self.doc.project.segments[-1].id
        applied.append((sid, self.doc.project.segments[-1].text))
        self._queue_voice(sid)
        self._show_gen_progress()

    def _segment_text(self, sid: str, default: str) -> str:
        try:
            return self.doc.project.segment_by_id(sid).text
        except timeline.TimelineError:
            return default

    def _finish_script(self, items: List[Dict[str, Any]]) -> None:
        """The whole script, after the unchanged pipeline (purity repair, polish): streamed
        segments take its final text and times unless the user edited them; without a stream
        the script lands now, in one step."""
        g = self._gen
        applied = g["applied"]
        key = self._gen_key()
        label = "បង្កើតស្គ្រីប AI (Generate Script)"
        if not applied:
            self.doc.do(timeline.apply_generated_script, items, goal=g["goal"], tone=g["tone"],
                        label=label, coalesce_key=key, merge=True)
            for s in self.doc.project.segments:
                self._queue_voice(s.id)
        else:
            for i, item in enumerate(items):
                if i < len(applied):
                    sid, shown = applied[i]
                    if self.doc.do(timeline.reconcile_generated_segment, sid, item, shown,
                                   label=label, coalesce_key=key, merge=True):
                        self._queue_voice(sid)
                elif self.doc.do(timeline.append_generated_segment, item, label=label,
                                 coalesce_key=key, merge=True):
                    sid = self.doc.project.segments[-1].id
                    applied.append((sid, self.doc.project.segments[-1].text))
                    self._queue_voice(sid)
        g["script_done"] = True
        g["analyzing"] = False
        g["written"] = len(self.doc.project.segments)
        self._show_gen_progress()
        if self.voice_jobs is None:
            self._start_edge_tts_prefetch()
        self._maybe_end_generation()

    def _queue_voice(self, segment_id: str):
        if self.voice_jobs is None:
            return None
        try:
            project_dir = self.project_dir()
        except Exception:
            project_dir = None
        return self.voice_jobs.submit(self.doc.project, project_dir, segment_id)

    def _gen_state(self) -> Dict[str, Any]:
        g = self._gen or {}
        done, total = self.voice_jobs.counts() if self.voice_jobs is not None else (0, 0)
        return {"analyzing": g.get("analyzing", False), "analyze_s": g.get("analyze_s", 0.0),
                "written": len(g.get("applied", [])) if not g.get("script_done") else g.get("written", 0),
                "expected": g.get("expected", 0), "script_done": g.get("script_done", False),
                "voices_done": done, "voices_total": total}

    def _show_gen_progress(self) -> None:
        if self._gen is not None:
            self.ai_panel.show_generation(self._gen_state())

    def _maybe_end_generation(self) -> None:
        g = self._gen
        if g is None or not g["script_done"]:
            return
        if self.voice_jobs is not None and self.voice_jobs.busy:
            return
        n = len(self.doc.project.segments)
        self._end_generation(f"បង្កើតស្គ្រីបជោគជ័យ៖ {n} ឃ្លា។")

    def _end_generation(self, message: str) -> None:
        self._gen = None
        self._cancel_event = None
        self.voice_panel.generate_btn.setEnabled(True)
        self.ai_panel.end_generation(message)

    def _stop_generation(self) -> None:
        """Stop: the model call ends at its next chunk, queued voices are dropped (one being
        made finishes: it is valid audio); segments already written stay."""
        g = self._gen
        if g is None:
            return
        g["cancel"].set()
        if self.voice_jobs is not None:
            self.voice_jobs.cancel_all()
        self.ai_panel.stopping()
        self._end_generation("បានបញ្ឈប់ការបង្កើតស្គ្រីប។")

    # voice jobs -------------------------------------------------------------------
    def _init_voice_jobs(self, voice_jobs) -> None:
        """The TTS queue (plan 2.2). Given by tests; made here when the app has a display
        (offscreen runs make no network voices unless a test gives a queue)."""
        if voice_jobs is None and os.environ.get("QT_QPA_PLATFORM") != "offscreen":
            from src.ui_qt.voice_jobs import VoiceJobs
            try:
                voice_jobs = VoiceJobs(parent=self)
            except Exception as exc:
                app_logger.warning(f"Voice queue unavailable: {exc}")
                voice_jobs = None
        self.voice_jobs = voice_jobs
        if voice_jobs is None:
            return
        voice_jobs.takeReady.connect(self._on_take_ready)
        voice_jobs.jobFailed.connect(self._on_voice_failed)
        voice_jobs.changed.connect(self._on_voice_jobs_changed)

    def _on_take_ready(self, take_hash: str, take) -> None:
        self.doc.apply_system(timeline.attach_take, take_hash, take)

    def _on_voice_failed(self, take_hash: str, segment_ids, error: str) -> None:
        self.doc.apply_system(timeline.set_segment_error, list(segment_ids), error or "TTS failed")

    def _on_voice_jobs_changed(self) -> None:
        vj = self.voice_jobs
        self.timeline.lanes.set_voice_progress(vj.progress())
        self.script_panel.update_statuses(self.doc.project, self.timeline.lanes.model.voice)
        sid = self.segment_inspector.segment_id
        if sid is not None and self.inspector_stack.currentWidget() is self.segment_inspector:
            view = next((v for v in self.timeline.lanes.model.voice if v.segment == sid), None)
            self.segment_inspector.update_segment(self.doc.project, sid, view)
        self._update_voice_status()
        self._show_gen_progress()
        self._maybe_end_generation()

    def voice_status_text(self) -> str:
        """The timeline toolbar's voice status (designs editor-02/03/05):
        while a script is generated "សំឡេង 4/14 រួចរាល់ · កំពុងផលិត #5, #6"; otherwise
        "កំពុងផលិត #3 ឡើងវិញ · 3 ឃ្លាត្រូវការសំឡេង", or just the count of segments that need a
        voice."""
        p = self.doc.project
        vj = self.voice_jobs
        numbers = {s.id: i for i, s in enumerate(p.segments, 1)}
        queued = set()
        running: List[int] = []
        if vj is not None:
            queued = {sid for sid in vj.progress()}
            running = sorted(numbers[s] for s in vj.running_segments() if s in numbers)
        need = [sid for sid in ss.needs_voice(p) if sid not in queued]
        need_text = f"{len(need)} ឃ្លាត្រូវការសំឡេង" if need else ""
        if self._gen is not None and vj is not None:
            done, total = vj.counts()
            text = f"សំឡេង {done}/{total} រួចរាល់"
            if running:
                text += " · កំពុងផលិត " + ", ".join(f"#{n}" for n in running[:3])
            return text
        if running:
            text = "កំពុងផលិត " + ", ".join(f"#{n}" for n in running[:3]) + " ឡើងវិញ"
            return f"{text} · {need_text}" if need_text else text
        return need_text

    def _update_voice_status(self) -> None:
        """Toolbar status and Generate all. Set only when it changes, so a note the editor
        just wrote there (Copy, Split) is not wiped by an unrelated refresh."""
        text = self.voice_status_text()
        need = bool(self.voice_jobs is not None and
                    [s for s in ss.needs_voice(self.doc.project) if s not in self.voice_jobs.progress()])
        self.timeline.toolbar.generate_all.setVisible(need and self._gen is None)
        if text != getattr(self, "_voice_status", None):
            self._voice_status = text
            self.timeline.toolbar.set_status(text)

    def _cancel_active_task(self) -> None:
        if self._gen is not None:
            self._stop_generation()
            return
        if self._cancel_event is not None:
            self._cancel_event.set()
            self.preview.frame.scan_overlay.cancel_btn.setEnabled(False)
            self.preview.frame.scan_overlay.cancel_btn.setText("កំពុងបោះបង់...")
            self.preview.update_processing("កំពុងបោះបង់ដំណើរការ (Cancelling)...")
            self.ai_panel.status_label.setText("កំពុងបោះបង់ដំណើរការ...")
            self.export_panel.status_label.setText("កំពុងបោះបង់ដំណើរការ...")

    def _on_process_progress(self, pct: int, msg: str) -> None:
        p_val = pct if pct >= 0 else None
        cap = min(96, pct + 10) if (pct is not None and pct >= 0) else None
        self.preview.update_processing(msg, percent=p_val, creep_cap=cap)
        self.ai_panel.set_progress(pct, msg)
        self.export_panel.set_progress(pct, msg)
        if self._export_dialog is not None and self._export_dialog.running and pct >= 0:
            self._export_dialog.set_progress(pct)

    def _update_export_summary(self) -> None:
        p = self.doc.project
        if p is None:
            return
        self.export_panel.set_summary(str(p.export.get("quality") or "original"), self._encoder_label(),
                                      bool(p.export.get("burn_subs", True)), bool(p.export.get("srt", False)))

    # timeline editing tools (Select / Split / Delete / Ripple / Track flags / Drag / Trim / Context)
    def _on_track_flag_toggled(self, track_id: str, flag: str, checked: bool) -> None:
        if track_id == "video" and flag == "mute":
            track_id = "orig_audio"              # the video's sound is the original-audio track
        kw = {}
        if flag == "lock":
            kw["locked"] = checked
            lbl = f"{'ចាក់សោ' if checked else 'ដោះសោ'}ជួរ {track_id}"
        elif flag == "mute":
            kw["muted"] = checked
            lbl = f"{'បិទ' if checked else 'បើក'}សំឡេង {track_id}"
        elif flag == "eye":
            kw["hidden"] = checked
            lbl = f"{'លាក់' if checked else 'បង្ហាញ'}ជួរ {track_id}"
        else:
            return
        self.doc.do(timeline.set_track_flags, track_id, label=lbl, **kw)
        if track_id == "orig_audio" and flag == "mute":
            self.timeline.toolbar.set_status("បានបិទសំឡេងដើមវីដេអូ (Muted)" if checked else "បានបើកសំឡេងដើមវីដេអូឡើងវិញ")
        elif track_id == "sub" and flag == "eye":
            self._set_subtitle_style({"enabled": not checked})

    # markers and In / Out (P2-5) ---------------------------------------------------
    def _near_us(self) -> int:
        """How close counts as "the same place" for M / I / O: 4 px at the zoom, at least a frame."""
        lanes = self.timeline.lanes
        num, den = lanes.model.fps
        frame = int(timecode.US_PER_S * den / max(1, num))
        return max(frame, scale.us_for(4, lanes.pps))

    def _toggle_marker(self) -> None:
        """M: a marker at the playhead, or remove the one already there."""
        if not self.doc.has_media:
            return
        t = self.timeline.lanes.playhead_us
        had = len(self.doc.project.timeline.markers)
        if self.doc.do(timeline.toggle_marker, t, within_us=self._near_us(), label="Marker"):
            added = len(self.doc.project.timeline.markers) > had
            self.timeline.toolbar.set_status(
                f"{'បានដាក់' if added else 'បានលុប'} Marker នៅ {timecode.format_cc(t, always_cc=True)}")

    def _set_in_out(self, key: str) -> None:
        """I / O: the In or Out point at the playhead; pressed again on the same spot, cleared."""
        if not self.doc.has_media:
            return
        t = self.timeline.lanes.playhead_us
        tl = self.doc.project.timeline
        if key == "I":
            same = tl.in_us is not None and abs(tl.in_us - t) <= self._near_us()
            self.doc.do(timeline.set_in_point, None if same else t, label="In")
        else:
            same = tl.out_us is not None and abs(tl.out_us - t) <= self._near_us()
            self.doc.do(timeline.set_out_point, None if same else t, label="Out")

    # inspector (P2-3): shown only while a clip is selected --------------------------
    def _sync_inspector(self) -> None:
        """Show the inspector for the timeline selection, or hide it when nothing it can
        show is selected (a deleted clip, an empty selection; voice and subtitle clips get
        the Segment inspector in Phase 3)."""
        lanes = self.timeline.lanes
        p = self.doc.project
        shown = False
        self._update_subtitle_overlay()          # the drag box shows with subtitle selections
        if len(lanes.selection) >= 2:
            shown = self.multi_inspector.update_selection(p, lanes.selection)
            if shown:
                self.inspector_stack.setCurrentWidget(self.multi_inspector)
            self.script_panel.select_segment(None)
            self._set_inspector_visible(shown)
            return
        sid = self._selected_segment_id()
        self.script_panel.select_segment(sid)
        if sid is not None and not self._style_inspector_wanted():
            view = next((v for v in lanes.model.voice if v.segment == sid), None)
            shown = self.segment_inspector.update_segment(p, sid, view)
            if shown:
                self.inspector_stack.setCurrentWidget(self.segment_inspector)
            self._set_inspector_visible(shown)
            return
        if self._style_inspector_wanted():
            shown = self.style_inspector.update_style(p)
            self.inspector_stack.setCurrentWidget(self.style_inspector)
            self._set_inspector_visible(shown)
            return
        if lanes.selected_kind == "video" and lanes.selected_id:
            media = None
            try:
                _, c = p.clip_by_id(lanes.selected_id)
                media = p.media_by_id(c.media)
            except Exception:
                pass
            sprite = self.assets.sprite(media) if media is not None else None
            shown = self.video_inspector.update_clip(p, lanes.selected_id, lanes.playhead_us, sprite)
            if shown:
                self.inspector_stack.setCurrentWidget(self.video_inspector)
        self._set_inspector_visible(shown)

    # subtitle box on the preview (P4-3) ------------------------------------------------
    def _subtitle_editing(self) -> bool:
        """The drag box shows while subtitles are being styled: the Subtitle panel is open
        or a subtitle clip is selected."""
        if self._in_settings_page:
            return False
        sel = self.timeline.lanes.selection
        return self._last_editor_panel == "subtitle" or (bool(sel) and all(k == "sub" for k, _ in sel))

    def _cues(self):
        """The preview cues, built on first use after an edit: wrapping 500 cues costs ~0.1 s,
        and while mpv draws the subtitles and no drag box shows, nothing needs them."""
        if self._preview_cues is None:
            self._preview_cues = subtitle_renderer.preview_cues(self.doc.project)
        return self._preview_cues

    def _update_subtitle_overlay(self) -> None:
        p = self.doc.project
        if not getattr(self, "_cues_ready", False) or p is None:
            return
        editing = self._subtitle_editing()
        draw_text = not hasattr(self.player, "set_subtitles")
        cue = subtitle_renderer.cue_at(self._cues(), self.timeline.lanes.playhead_us) if editing or draw_text else None
        pos = cue.pos if cue is not None else tuple(subtitle_style.default_style(p.subtitle_styles)["pos"])
        self.preview.set_subtitle(cue, pos, subtitle_renderer.canvas_of(p), editing, draw_text=draw_text)

    # subtitle link and SRT (P4-4) ------------------------------------------------------
    def _laid_out_span(self, segment_id: str):
        """The span a linked subtitle shows now (as the preview and export lay it out)."""
        q = self.doc.project.copy()
        from src.services import narration_mixer
        subtitle_renderer.apply_linked_spans(q, narration_mixer.layout(q))
        clip = next((c for c in q.timeline.sub.clips if c.segment == segment_id), None)
        return (clip.start_us, clip.end_us) if clip is not None else None

    def _set_subtitle_link(self, segment_id: str, what: str, linked: bool) -> None:
        """Unlinking timing freezes the subtitle where it is shown, so it does not jump."""
        if what == "timing":
            span = None if linked else self._laid_out_span(segment_id)
            self.doc.do(timeline.set_subtitle_link, segment_id, timing=linked, span=span,
                        label=LINK_TIMING_LABEL if linked else UNLINK_TIMING_LABEL)
        else:
            if self.doc.do(timeline.set_subtitle_link, segment_id, text=linked,
                           label=LINK_TEXT_LABEL if linked else UNLINK_TEXT_LABEL) and not linked:
                self._select_segment_on_timeline(segment_id)       # its own text is edited there

    def _set_subtitle_text(self, segment_id: str, text: str) -> None:
        self.doc.do(timeline.set_subtitle_text, segment_id, text, label=SUBTITLE_TEXT_LABEL,
                    coalesce_key=f"subtitle.text.{segment_id}")

    def _import_srt(self, path: Optional[str] = None) -> bool:
        """Replace the script with an SRT's cues: one undo step (P4-4)."""
        if path is None:
            path, _ = QFileDialog.getOpenFileName(self, IMPORT_SRT_TITLE, "", "SubRip (*.srt)")
            if not path:
                return False
        try:
            raw = Path(path).read_bytes()
            try:
                text = raw.decode("utf-8-sig")
            except UnicodeDecodeError:
                text = raw.decode("cp1252", errors="replace")
            cues = subtitle_renderer.parse_srt(text)
        except OSError as err:
            self._message("error", f"{IMPORT_SRT_FAILED}: {err}")
            return False
        if not self.doc.do(timeline.import_srt, cues, label=IMPORT_SRT_LABEL):
            return False
        self._message("info", f"{IMPORT_SRT_DONE} {len(self.doc.project.segments)}")
        return True

    def _subtitle_drag_started(self) -> None:
        self._subtitle_drag_seq = getattr(self, "_subtitle_drag_seq", 0) + 1

    def _drag_subtitle(self, x: float, y: float) -> None:
        """One undo step per drag: every move of the same drag merges into it."""
        self.doc.do(timeline.set_subtitle_style, pos=[x, y], label=DRAG_SUBTITLE_LABEL,
                    coalesce_key=("subtitle.drag", getattr(self, "_subtitle_drag_seq", 0)), merge=True)

    def _style_inspector_wanted(self) -> bool:
        """The Style inspector shows while the Subtitle panel is open and nothing but subtitle
        clips is selected (design 06a: the subtitle is selected on the preview)."""
        if getattr(self, "_last_editor_panel", None) != "subtitle" or self._in_settings_page:
            return False
        return all(kind == "sub" for kind, _key in self.timeline.lanes.selection)

    def _selected_segment_id(self) -> Optional[str]:
        """The segment of the single selected voice or subtitle clip (a subtitle clip's key is
        its segment id)."""
        lanes = self.timeline.lanes
        if len(lanes.selection) != 1:
            return None
        kind, key = lanes.selection[0]
        if kind == "sub":
            return key
        if kind == "voice":
            return next((c.segment for c in self.doc.project.timeline.voice.clips if c.id == key), None)
        return None

    def _select_segment_on_timeline(self, sid: str) -> None:
        p = self.doc.project
        clip = next((c for c in p.timeline.voice.clips if c.segment == sid), None)
        if clip is not None:
            self.timeline.lanes.select_clip("voice", clip.id)
        elif any(c.segment == sid for c in p.timeline.sub.clips):
            self.timeline.lanes.select_clip("sub", sid)

    def _on_script_row_selected(self, sid: str, start_us: int) -> None:
        """A Script row chosen: the segment is selected on the timeline (which shows the
        Segment inspector) and the playhead goes to its start."""
        self._select_segment_on_timeline(sid)
        self.seek(start_us)

    def _edit_segment(self, sid: str) -> None:
        """Enter: edit the segment's text in the inspector; Esc comes back here."""
        if self._selected_segment_id() != sid:
            self._select_segment_on_timeline(sid)
        if self.segment_inspector.segment_id == sid and self.inspector_stack.isVisible():
            self._edit_return = self.focusWidget()
            self.segment_inspector.begin_edit()

    def _leave_segment_edit(self) -> None:
        back = getattr(self, "_edit_return", None)
        self._edit_return = None
        if back is not None and back.isVisible():
            back.setFocus(Qt.FocusReason.OtherFocusReason)
        elif self.script_panel.isVisible():
            self.script_panel.list_widget.setFocus(Qt.FocusReason.OtherFocusReason)
        else:
            self.timeline.lanes.view.setFocus(Qt.FocusReason.OtherFocusReason)

    def open_issues(self, anchor) -> IssuesPopover:
        """The Issues popover (P3-4): error and overflow segments; a row selects the clip."""
        pop = self.issues_popover
        pop.set_issues(issues_for(self.doc.project, self.timeline.lanes.model.voice))
        pop.open_at(anchor, above=anchor is self.timeline.toolbar.issues)
        return pop

    def _go_to_issue(self, sid: str) -> None:
        start = next((v.start_us for v in self.timeline.lanes.model.voice if v.segment == sid), None)
        self._select_segment_on_timeline(sid)
        if start is not None:
            self.seek(start)

    def open_script_search(self) -> None:
        """Ctrl/Cmd+F (D12): the Script panel with its search field focused."""
        if self._in_settings_page:
            return
        self.rail.select("script")
        self.show_panel("script")
        self.script_panel.open_search()

    def _regenerate_segment(self, sid: str) -> None:
        self._queue_voices([sid], now=True)

    def _regenerate_selection(self) -> None:
        """R: the selected segments' voices, at the front of the queue."""
        p = self.doc.project
        ids = timeline.selection_segments(p, list(self.timeline.lanes.selection))
        if not ids and self.script_panel.selected_id:
            ids = [self.script_panel.selected_id]
        if ids:
            self._queue_voices(ids, now=True)

    def _generate_all_voices(self) -> None:
        """"ផលិតទាំងអស់ (Generate all)": every draft, stale or failed segment."""
        ids = ss.needs_voice(self.doc.project)
        if ids:
            self._queue_voices(ids, now=False)

    def _queue_voices(self, ids: List[str], now: bool) -> List[str]:
        """Queue voices (NOW for a regenerate, NORMAL for Generate all) and show the toast
        with "បោះបង់": cancelling stops only these segments."""
        if self.voice_jobs is None:
            self._schedule_edge_tts_prefetch()
            return []
        from src.ui_qt.voice_jobs import NORMAL, NOW
        p = self.doc.project
        failed = [sid for sid in ids if p.segment_by_id(sid).last_error]
        if failed:
            self.doc.apply_system(timeline.set_segment_error, failed, None)
        try:
            project_dir = self.project_dir()
        except Exception:
            project_dir = None
        if not self.voice_jobs.busy:
            self.voice_jobs.reset_batch()
        queued = [sid for sid in ids
                  if self.voice_jobs.submit(self.doc.project, project_dir, sid, priority=NOW if now else NORMAL)]
        if not queued:
            if len(ids) == 1:
                self._message("info", "សំឡេងឃ្លានេះរួចរាល់ហើយ។")
            return []
        numbers = {s.id: i for i, s in enumerate(self.doc.project.segments, 1)}
        if len(queued) == 1:
            text = f"កំពុងផលិតសំឡេងឃ្លា #{numbers.get(queued[0], '?')} ឡើងវិញ… ឃ្លាផ្សេងមិនប៉ះពាល់"
        else:
            text = f"កំពុងផលិតសំឡេង {len(queued)} ឃ្លា…"
        self.toasts.show(text, toasts.INFO, CANCEL_VOICE_TEXT, lambda: self._cancel_voices(queued))
        return queued

    def _cancel_voices(self, ids: List[str]) -> None:
        if self.voice_jobs is not None and self.voice_jobs.cancel_segments(ids):
            self.timeline.toolbar.set_status("បានបោះបង់ការផលិតសំឡេង")
            self._voice_status = None

    def _set_inspector_visible(self, visible: bool) -> None:
        stack = self.inspector_stack
        if visible == stack.isVisible():
            return
        if not visible:
            stack.hide()
            return
        sizes = self.h_split.sizes()
        want = L["inspector.w"]
        stack.show()
        if len(sizes) == 3:                    # the inspector takes its width from the preview
            sizes[1] = max(L["min.preview.w"], sizes[1] - want)
            sizes[2] = want
            self.h_split.setSizes(sizes)

    def _inspector_playhead(self) -> None:
        """Split in the inspector needs the playhead inside the clip; the subtitle box
        follows the cue at the playhead (P4-3)."""
        self._update_subtitle_overlay()
        vi = self.video_inspector
        if not vi.clip_id or not self.inspector_stack.isVisible():
            return
        try:
            _, c = self.doc.project.clip_by_id(vi.clip_id)
        except timeline.TimelineError:
            return
        t = self.timeline.lanes.playhead_us
        vi.split.setEnabled(not self.doc.project.timeline.track("video").locked and c.start_us < t < c.end_us)

    def _trim_video_to(self, clip_id: str, src_in_us: Optional[int] = None,
                       src_out_us: Optional[int] = None) -> None:
        """In / Out typed in the inspector: the other edge stays where it is."""
        label = "កាត់ក្បាលវីដេអូ (Trim In)" if src_in_us is not None else "កាត់ចុងវីដេអូ (Trim Out)"
        if not self.doc.do(timeline.trim_video, clip_id, src_in_us=src_in_us, src_out_us=src_out_us, label=label):
            self._sync_inspector()             # refused: show the clip's real values again

    # selections, copy and paste (P2-5b) ---------------------------------------------
    def _set_selected_segments(self, label: str, coalesce: Optional[str] = None, **fields) -> None:
        ids = list(self.multi_inspector.segment_ids)
        if ids:
            key = (coalesce, tuple(ids)) if coalesce else None
            self.doc.do(timeline.set_segments, ids, label=label, coalesce_key=key, **fields)

    def _delete_selection(self, ripple: bool) -> None:
        sel = list(self.timeline.lanes.selection)
        n = len(timeline.selection_video(self.doc.project, sel)) + len(timeline.selection_segments(self.doc.project, sel))
        label = "លុប និងបង្រួមចន្លោះ (Ripple Delete)" if ripple else "លុប (Delete)"
        if self.doc.do(timeline.delete_selection, sel, ripple=ripple, label=label):
            self.timeline.lanes.select_clip("", "")
            self._toast_undo(f"បានលុប {n} (Ripple Delete)" if ripple else f"បានលុប {n} (Delete)")

    def _copy_selection(self) -> None:
        sel = list(self.timeline.lanes.selection)
        if not sel:
            return
        try:
            self._clipboard = timeline.copy_payload(self.doc.project, sel)
        except timeline.TimelineError:
            return
        n = len(self._clipboard["items"])
        self.timeline.toolbar.set_status(f"បានចម្លង {n} (Copy)")

    def _paste(self) -> None:
        """Paste at the playhead, keeping the copied clips' spacing; the pasted clips become
        the selection."""
        if not self._clipboard or not self.doc.has_media:
            return
        got = {}

        def apply(p):
            q, pasted = timeline.paste(p, self._clipboard, self.timeline.lanes.playhead_us)
            got["sel"] = pasted
            return q
        if self.doc.do(apply, label="បិទភ្ជាប់ (Paste)"):
            self.timeline.lanes.set_selection(got.get("sel", []))
            self._toast_undo(f"បានបិទភ្ជាប់ {len(got.get('sel', []))} (Paste)")

    def _delete_video_clip(self, clip_id: str) -> None:
        if self.doc.do(timeline.delete_video_clip, clip_id, ripple=False, label="លុបឃ្លីបវីដេអូ (Delete)"):
            self.timeline.lanes.select_clip("", "")
            self._toast_undo("បានលុបឃ្លីបវីដេអូ (Delete)")

    def _on_timeline_clip_moved(self, kind: str, clip_id: str, new_start_us: int) -> None:
        # snapping happened in the view while dragging (timeline/snapping.py)
        ok = False
        if kind == "video":
            ok = self.doc.do(timeline.move_video, clip_id, new_start_us, label="ផ្លាស់ទីឃ្លីបវីដេអូ (Move Clip)")
        elif kind == "voice":
            ok = self.doc.do(timeline.move_voice, clip_id, new_start_us, label="ផ្លាស់ទីឃ្លាសំឡេង (Move Voice)")
        if not ok:
            self.refresh()          # refused or unknown: put the clip back where the model has it

    def _on_timeline_video_trimmed(self, clip_id: str, edge: str, delta_us: int) -> None:
        p = self.doc.project
        try:
            _, c = p.clip_by_id(clip_id)
        except timeline.TimelineError:
            self.refresh()
            return
        if edge == "in":
            ok = self.doc.do(
                timeline.trim_video,
                clip_id,
                src_in_us=max(0, c.src_in_us + delta_us),
                label="កាត់ក្បាលវីដេអូ (Trim In)",
            )
        else:
            ok = self.doc.do(
                timeline.trim_video,
                clip_id,
                src_out_us=max(c.src_in_us + 100_000, c.src_out_us + delta_us),
                label="កាត់ចុងវីដេអូ (Trim Out)",
            )
        if not ok:
            self.refresh()

    def _show_timeline_context_menu(self, kind: str, clip_id: str, global_pos) -> None:
        from PySide6.QtWidgets import QMenu
        from src.ui_qt.theme import fonts as _fonts

        p = self.doc.project
        orig = p.timeline.track("orig_audio")
        menu = QMenu(self)
        menu.setFont(_fonts.ui_font(tokens.TYPE_SIZE["body"]))

        if kind == "orig_audio":
            if orig.muted:
                menu.addAction("បើកសំឡេងដើមវីដេអូឡើងវិញ (Unmute)", lambda: self._set_orig_audio(False, max(0.15, orig.gain)))
            else:
                menu.addAction("បិទ / លុបសំឡេងដើមវីដេអូ (Mute / Remove)", lambda: self._set_orig_audio(True, orig.gain))
            menu.addSeparator()
            menu.addAction("សំឡេងដើម 15% (Duck)", lambda: self._set_orig_audio(False, 0.15))
            menu.addAction("សំឡេងដើម 50%", lambda: self._set_orig_audio(False, 0.50))
            menu.addAction("សំឡេងដើម 100%", lambda: self._set_orig_audio(False, 1.00))
        elif kind == "video":
            menu.addAction("បំបែកវីដេអូត្រង់នេះ (Split)", lambda: self._on_timeline_tool("split"))
            menu.addAction("លុបឃ្លីបវីដេអូ (Delete)", lambda: self._on_timeline_tool("delete"))
            menu.addAction("លុប និងបង្រួមចន្លោះ (Ripple Delete)", lambda: self._on_timeline_tool("ripple"))
            menu.addSeparator()
            if orig.muted:
                menu.addAction("បើកសំឡេងដើមវីដេអូ (Unmute Original Audio)", lambda: self._set_orig_audio(False, max(0.15, orig.gain)))
            else:
                menu.addAction("បិទ / លុបសំឡេងដើមវីដេអូ (Mute Original Audio)", lambda: self._set_orig_audio(True, orig.gain))
        elif kind in ("voice", "sub"):
            menu.addAction("កែអត្ថបទឃ្លានេះ (Edit Script)", lambda: (self.rail.select("script"), self.show_panel("script")))
            menu.addAction("បំបែកអក្សររត់ (Split Subtitle)", self._split_subtitle_at_playhead)
            sub = next((c for c in p.timeline.sub.clips if c.segment == clip_id), None) if kind == "sub" else None
            if sub is not None:                       # P4-4: unlink / link the subtitle
                from src.ui_qt.panels import script as script_mod
                timing, own = sub.linked, sub.text_override is not None
                menu.addAction(script_mod.MENU_UNLINK_TIMING if timing else script_mod.MENU_LINK_TIMING,
                               lambda: self._set_subtitle_link(clip_id, "timing", not timing))
                menu.addAction(script_mod.MENU_LINK_TEXT if own else script_mod.MENU_UNLINK_TEXT,
                               lambda: self._set_subtitle_link(clip_id, "text", own))
            menu.addAction("លុបឃ្លានេះ (Delete Segment)", lambda: self._on_timeline_tool("delete"))
        else:
            menu.addAction("បំបែកវីដេអូត្រង់នេះ (Split)", lambda: self._on_timeline_tool("split"))
            menu.addAction("+ បន្ថែមចន្លោះខ្មៅ 1s (Insert Gap)", lambda: self._on_timeline_tool("gap"))
            menu.addAction(
                "បើកសំឡេងដើមវិញ" if orig.muted else "បិទ / លុបសំឡេងដើម (Mute Original Audio)",
                lambda: self._set_orig_audio(not orig.muted, orig.gain),
            )
        menu.exec(global_pos)

    def _on_timeline_tool(self, tool: str) -> None:
        p = self.doc.project
        t_us = self.timeline.lanes.playhead_us
        sel_kind = self.timeline.lanes.selected_kind
        sel_id = self.timeline.lanes.selected_id
        if tool == "select":
            self.timeline.toolbar.set_status("ជ្រើសរើស · ចុច/អូសឃ្លីបលើ Timeline ឬចុចស្ដាំ (Right-Click)")
            return
        if tool == "split":
            ok = self.doc.do(timeline.split_video, t_us, label="បំបែកវីដេអូ (Split)")
            if ok:
                self.timeline.toolbar.set_status(f"បានបំបែកវីដេអូត្រង់ {timecode.format_cc(t_us)}")
                self._toast_undo(f"បានបំបែកឃ្លីបនៅ {timecode.format_cc(t_us, always_cc=True)} (Split)")
            return
        if tool == "gap":
            ok = self.doc.do(timeline.insert_gap, t_us, 1_000_000, label="បន្ថែមចន្លោះខ្មៅ (Insert 1s Gap)")
            if ok:
                self.timeline.toolbar.set_status("បានបន្ថែមចន្លោះខ្មៅ 1 វិនាទី")
            return
        if tool in ("delete", "ripple") and len(self.timeline.lanes.selection) >= 2:
            self._delete_selection(tool == "ripple")
            return
        if tool in ("delete", "ripple"):
            # Respect whatever the user selected on the Timeline (Original Audio, Voice, Sub, or Video!)
            if sel_kind == "orig_audio":
                orig = p.timeline.track("orig_audio")
                self._set_orig_audio(True, orig.gain)
                self.timeline.lanes.select_clip("", "")
                self.timeline.toolbar.set_status("បានបិទ / លុបសំឡេងដើមវីដេអូ (Ctrl+Z ដើម្បីត្រឡប់វិញ)")
                return
            if sel_kind == "sub" and sel_id:
                if self.doc.do(timeline.delete_segment, sel_id, label="លុបឃ្លាស្គ្រីប (Delete Segment)"):
                    self._toast_undo("បានលុបឃ្លា (Delete)")
                self.timeline.lanes.select_clip("", "")
                return
            if sel_kind == "voice" and sel_id:
                vc = next((c for c in p.timeline.voice.clips if c.id == sel_id), None)
                if vc is not None:
                    if self.doc.do(timeline.delete_segment, vc.segment, label="លុបឃ្លាសំឡេង (Delete Voice)"):
                        self._toast_undo("បានលុបឃ្លា (Delete)")
                    self.timeline.lanes.select_clip("", "")
                    return
            clip = None
            if sel_kind == "video" and sel_id:
                clip = next((c for c in p.timeline.video.clips if c.id == sel_id), None)
            if clip is None:
                clip = timeline.clip_at(p, t_us)
            if clip is None:
                self._message("error", "គ្មានឃ្លីបវីដេអូនៅត្រង់ទីតាំង Playhead ទេ។")
                return
            is_ripple = tool == "ripple"
            lbl = "លុប និងបង្រួមចន្លោះ (Ripple Delete)" if is_ripple else "លុបឃ្លីបវីដេអូ (Delete)"
            ok = self.doc.do(timeline.delete_video_clip, clip.id, ripple=is_ripple, label=lbl)
            if ok:
                self.timeline.lanes.select_clip("", "")
                self.timeline.toolbar.set_status("បានលុបឃ្លីបវីដេអូរួចរាល់")
                self._toast_undo("បានលុប និងបង្រួមចន្លោះ (Ripple Delete)" if is_ripple else "បានលុបឃ្លីបវីដេអូ (Delete)")

    # interactive video editing (drag-to-video overlays, avatar & color/transform)
    def _on_video_item_dropped(self, payload: Dict[str, Any], nx: float, ny: float) -> None:
        kind = payload.get("kind")
        if kind == "filter":
            self._set_video_edits({"filter": str(payload.get("filter") or "none")})
            self.timeline.toolbar.set_status(f"បានប្រើពណ៌៖ {payload.get('title') or payload.get('filter')}")
        elif kind == "avatar":
            self._set_avatar({"enabled": True, "character": str(payload.get("character") or "piseth_cute"), "x": nx, "y": ny})
            self._test_avatar_talk()
            self.timeline.toolbar.set_status(f"បានដាក់តុក្កតា Studio៖ {payload.get('title') or 'Avatar'}")
        elif kind == "overlay":
            item = dict(payload)
            item["x"] = nx
            item["y"] = ny
            self._add_video_overlay(item)

    def _set_avatar(self, updates: Dict[str, Any]) -> None:
        self.doc.do(
            timeline.set_avatar,
            label="កែតុក្កតា Studio Avatar",
            coalesce_key="video.avatar",
            **updates,
        )

    def _move_avatar(self, nx: float, ny: float) -> None:
        self._set_avatar({"x": nx, "y": ny})

    def _test_avatar_talk(self) -> None:
        if not (self.doc.project.ui.get("avatar") or {}).get("enabled"):
            self._set_avatar({"enabled": True})
        self.preview.set_avatar_talking(True)
        self._avatar_demo_timer.start(3500)

    def _split_subtitle_at_playhead(self) -> None:
        p = self.doc.project
        t_us = self.timeline.lanes.playhead_us
        hit_sc = next((sc for sc in p.timeline.sub.clips if sc.start_us < t_us < sc.end_us), None)
        if hit_sc is None:
            # If playhead sits on the edge of a subtitle clip, split cleanly at its midpoint
            hit_sc = next((sc for sc in p.timeline.sub.clips if sc.start_us <= t_us <= sc.end_us), None)
            if hit_sc is None:
                self._message("error", "សូមដាក់បន្ទាត់ក្រហម Playhead លើឃ្លាអក្សររត់ដែលចង់បំបែក។")
                return
            t_us = (hit_sc.start_us + hit_sc.end_us) // 2
        self._split_segment(hit_sc.segment, at_us=t_us)

    def _delete_subtitle_at_playhead(self) -> None:
        p = self.doc.project
        t_us = self.timeline.lanes.playhead_us
        hit_sc = next((sc for sc in p.timeline.sub.clips if sc.start_us <= t_us <= sc.end_us), None)
        if hit_sc is None:
            self._message("error", "គ្មានឃ្លាអក្សររត់នៅត្រង់ទីតាំង Playhead ទេ។")
            return
        self.doc.do(timeline.delete_segment, hit_sc.segment, label="លុបឃ្លាអក្សររត់ (Delete Subtitle)")

    # Settings: API Keys & VoxCPM Engine Installer ----------------------------
    def _save_api_keys(self, gemini_key: str, groq_key: str) -> None:
        from src.core.config import config_manager
        config_manager.set("gemini_api_key", gemini_key)
        config_manager.set("groq_api_key", groq_key)
        if isinstance(self.config, dict):
            self.config["gemini_api_key"] = gemini_key
            self.config["groq_api_key"] = groq_key

    def _on_vox_progress(self, frac: float, msg: str) -> None:
        self.settings_panel.set_installing(True, frac, msg)

    def _install_voxcpm(self) -> None:
        from src.services.voxcpm_engine_installer import VoxCPMEngineInstaller
        if self._voxcpm_installer is not None:
            return
        inst = VoxCPMEngineInstaller(
            on_progress=lambda f, m: self._voxProgress.emit(float(f), str(m)),
        )
        self._voxcpm_installer = inst
        self.settings_panel.set_installing(True, 0.02, "កំពុងចាប់ផ្តើមដំឡើង VoxCPM Engine...")

        def work():
            return inst.install()

        def on_done(ok: bool):
            self._voxcpm_installer = None
            msg = "ដំឡើង VoxCPM Engine ជោគជ័យ ១០០%! អាចប្រើសំឡេង Clone បានហើយ។" if ok else "ការដំឡើងត្រូវបានបោះបង់។"
            self.settings_panel.set_installing(False, 1.0 if ok else 0.0, msg)
            self.voice_panel.refresh_clones()

        def on_error(exc: Exception):
            self._voxcpm_installer = None
            self.settings_panel.set_installing(False, 0.0, f"ដំឡើងមិនបាន៖ {exc}")
            self._message("error", f"ដំឡើង VoxCPM មិនបាន៖ {exc}")

        call_async(work, on_done, on_error)

    def _cancel_voxcpm_install(self) -> None:
        if self._voxcpm_installer is not None:
            self._voxcpm_installer.cancel()
            self.settings_panel.vox_log.setText("កំពុងបោះបង់ការដំឡើង VoxCPM...")

    def _uninstall_voxcpm(self) -> None:
        if not self._ask_yes_no(
            "លុប VoxCPM Engine",
            "តើបងពិតជាចង់លុប VoxCPM Engine Add-on ចេញមែនទេ?",
        ):
            return
        from src.services.voxcpm_engine_installer import uninstall_engine
        uninstall_engine()
        self.settings_panel.refresh_engine_status()
        self.settings_panel.vox_log.setText("បានលុប VoxCPM Engine ចេញរួចរាល់។")

    def _add_video_overlay(self, payload: Dict[str, Any]) -> None:
        prev_ids = {str(ov.get("id") or "") for ov in (self.doc.project.ui.get("video_overlays") or [])}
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
        # Select newly created overlay so continuous typing / colour edits update it live!
        if payload.get("_live_typing"):
            for ov in (self.doc.project.ui.get("video_overlays") or []):
                oid = str(ov.get("id") or "")
                if oid and oid not in prev_ids:
                    self.edit_video_panel.select_overlay_by_id(oid)
                    break

    def _edit_video_overlay(self, overlay_id: str, updates: Dict[str, Any]) -> None:
        if not overlay_id or not updates:
            return
        self.doc.do(
            timeline.update_video_overlay,
            overlay_id,
            label="កែអក្សរលើវីដេអូ (Edit Overlay)",
            coalesce_key=f"overlay.edit.{overlay_id}",
            **updates,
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

    def _resize_video_overlay(self, overlay_id: str, font_size: int) -> None:
        self.doc.do(
            timeline.update_video_overlay,
            overlay_id,
            font_size=font_size,
            label="ប្តូរទំហំអក្សរលើវីដេអូ (Resize Overlay)",
            coalesce_key=f"overlay.size.{overlay_id}",
        )

    def _open_edit_subtab(self, sub_key: str) -> None:
        self.rail.select("edit")
        self.show_panel("edit")
        self.edit_video_panel.subtabs.set_value(sub_key)
        self.edit_video_panel._switch_subtab(sub_key)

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
        """A new segment at the playhead, in time order in the script (P3-6)."""
        self._insert_segment(self.timeline.lanes.playhead_us)

    def _insert_segment(self, at_us: int, dur_us: Optional[int] = None, index: Optional[int] = None) -> None:
        before = {s.id for s in self.doc.project.segments}
        if self.doc.do(timeline.insert_segment, at_us, "", dur_us, index, label=INSERT_SEGMENT_LABEL):
            new = [s.id for s in self.doc.project.segments if s.id not in before]
            if new:                                  # the new segment is selected, ready to type
                self._select_segment_on_timeline(new[0])
                self._edit_segment(new[0])

    def _insert_segment_near(self, seg_id: str, below: bool) -> None:
        """Script row "Insert above / below": in the gap before / after the row when there is
        one, else touching it; the new row sits right above / below it in the script."""
        p = self.doc.project
        ids = [s.id for s in p.segments]
        if seg_id not in ids:
            return
        i = ids.index(seg_id)
        start, end = timeline.segment_span(p, seg_id)
        if below:
            nxt = timeline.segment_span(p, ids[i + 1])[0] if i + 1 < len(ids) else None
            dur = (nxt - end) if nxt is not None and nxt - end >= timeline.MIN_SEGMENT_US else None
            self._insert_segment(end, dur, i + 1)
            return
        prev_end = timeline.segment_span(p, ids[i - 1])[1] if i > 0 else 0
        if start - prev_end >= timeline.MIN_SEGMENT_US:
            at = max(prev_end, start - 3_000_000)
            self._insert_segment(at, start - at, i)
        else:
            self._insert_segment(max(0, start - timeline.MIN_SEGMENT_US), timeline.MIN_SEGMENT_US, i)

    def _split_segment(self, seg_id: str, text_pos: Optional[int] = None, at_us: Optional[int] = None) -> bool:
        """One undo step; the second half is selected. Both halves re-use a take the project
        already has for their text (split then merge gets the original voice back)."""
        before = {s.id for s in self.doc.project.segments}
        if not self.doc.do(timeline.split_segment, seg_id, text_pos, at_us=at_us, label=SPLIT_SEGMENT_LABEL):
            return False
        new = [s.id for s in self.doc.project.segments if s.id not in before]
        if new:
            self._select_segment_on_timeline(new[0])
        return True

    def _split_segment_at_playhead(self, seg_id: str) -> None:
        """Script row "Split at playhead": at the playhead when it is inside the segment,
        else in the middle of its text."""
        t_us = self.timeline.lanes.playhead_us
        start, end = timeline.segment_span(self.doc.project, seg_id)
        self._split_segment(seg_id, at_us=t_us if start < t_us < end else None)

    def _merge_with_next(self, seg_id: str) -> None:
        if self.doc.do(timeline.merge_segments, seg_id, label=MERGE_SEGMENTS_LABEL):
            self._select_segment_on_timeline(seg_id)

    def _edit_segment_text(self, seg_id: str, text: str) -> None:
        self.doc.do(
            timeline.update_segment_text,
            seg_id,
            text,
            label="កែអត្ថបទស្គ្រីប (Edit Script)",
            coalesce_key=f"segment.text.{seg_id}",
        )
        self._schedule_edge_tts_prefetch()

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

    def _set_subtitle_style(self, updates: Dict[str, Any], coalesce_key: str = "subtitle.style") -> None:
        """One undo step per control; drags of the same control merge (P4-2)."""
        self.doc.do(
            timeline.set_subtitle_style,
            label=STYLE_LABEL,
            coalesce_key=coalesce_key,
            **updates,
        )

    def _choose_subtitle_preset(self, key: str) -> None:
        self.doc.do(timeline.set_subtitle_style, preset=key,
                    label=f"{PRESET_LABEL} {subtitle_style.PRESET_LABELS.get(key, key)}")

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

        os.makedirs(DEFAULT_OUTPUT_DIR, exist_ok=True)
        safe_title = default_export_stem(p, str(DEFAULT_OUTPUT_DIR), ext=".srt")
        out_srt, _ = QFileDialog.getSaveFileName(
            self, "នាំចេញឯកសារ .SRT", os.path.join(str(DEFAULT_OUTPUT_DIR), f"{safe_title}.srt"), "SubRip (*.srt)"
        )
        if not out_srt:
            return
        subtitle_renderer.export_srt(p, out_srt)      # the burned-in cues (P4-4)
        self._show_dialog(QMessageBox.Icon.Information, "នាំចេញ .SRT", f"បានរក្សាទុកឯកសារ .SRT រួចរាល់!\n{out_srt}")

    # Clone voice inline builder / reference playback / delete ----------------
    def _create_clone_voice(self, voice_name: str, src_path: str, gender: str, prompt_txt: str) -> None:
        from src.core.voice_manager import voice_manager

        if not src_path or not os.path.isfile(src_path):
            self._message("error", "រកមិនឃើញឯកសារសំឡេងដែលបានជ្រើសទេ។")
            return
        ext = os.path.splitext(src_path)[1].lower()
        temp_wav = None
        use_path = src_path
        try:
            # If user picked a video file, extract clean mono 24kHz WAV (max 20s) for cloning
            if ext in (".mp4", ".mov", ".mkv", ".webm", ".avi"):
                import subprocess
                from src.utils.ffmpeg_utils import get_ffmpeg_binary
                from src.utils.platform_utils import no_window_flags
                temp_wav = os.path.join(tempfile.gettempdir(), f"aivs_clone_extract_{os.getpid()}.wav")
                subprocess.run(
                    [get_ffmpeg_binary(), "-y", "-i", src_path, "-vn", "-t", "20", "-ac", "1", "-ar", "24000", temp_wav],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    creationflags=no_window_flags(),
                    check=True,
                    timeout=60,
                )
                use_path = temp_wav

            prof = voice_manager.add_voice(
                name=voice_name,
                source_file_path=use_path,
                gender=gender,
                prompt_text=prompt_txt,
            )
            pid = str(prof["id"])
            g_code = "female" if ("ស្រី" in gender or "female" in gender.lower()) else "male"
            self.voice_panel.refresh_clones(select_id=pid)
            self.voice_panel.clear_clone_builder(f"បានបន្ថែមសំឡេង Clone «{prof['name']}» ជោគជ័យ!")
            self.voice_panel._switch_to_tab("clone")
            self._set_voice({"engine": "clone", "voice_id": pid, "label": prof["name"], "gender": g_code})
            self.voice_panel.status_label.setText(f"បានបន្ថែមសំឡេង Clone «{prof['name']}» ({gender}) ជោគជ័យ!")
        except Exception as exc:
            self._message("error", f"បន្ថែមសំឡេង Clone មិនបាន៖ {exc}")
        finally:
            if temp_wav and os.path.isfile(temp_wav):
                try:
                    os.remove(temp_wav)
                except OSError:
                    pass

    def _ensure_sound_player(self):
        # libmpv (audio only), else QtMultimedia when installed: src/ui_qt/player/sound.py
        if self._sound_player is None:
            from src.ui_qt.player.sound import SoundPlayer
            self._sound_player = SoundPlayer(self)
            self._sound_player.finished.connect(self._on_sound_finished)
        return self._sound_player

    def _on_sound_finished(self) -> None:
        self._sound_end_timer.stop()
        self.voice_panel.set_playing_audio(False)
        self.preview.set_avatar_talking(False)

    def _stop_audio_preview(self) -> None:
        self._sound_end_timer.stop()
        if sys.platform == "win32":
            try:
                import winsound
                winsound.PlaySound(None, winsound.SND_PURGE)
            except Exception:
                pass
        if self._sound_player is not None:
            try:
                self._sound_player.stop()
            except Exception:
                pass
        self._avatar_demo_timer.stop()
        self.preview.set_avatar_talking(False)
        self.voice_panel.set_playing_audio(False)
        self.voice_panel.status_label.setText("បានឈប់ចាក់សំឡេង។")
        self.voice_panel.builder_status.setText("បានឈប់ចាក់សំឡេង។")

    @staticmethod
    def _prepare_playable_wav(path: str) -> tuple[str, float]:
        """Return a native Windows PCM WAV path + exact duration_s (converting non-WAV audio via FFmpeg)."""
        import hashlib
        import subprocess
        import wave

        abs_p = os.path.abspath(str(path))
        if abs_p.lower().endswith(".wav"):
            try:
                with wave.open(abs_p, "rb") as w:
                    rate = w.getframerate()
                    if rate > 0 and w.getsampwidth() == 2:
                        return abs_p, max(0.3, w.getnframes() / float(rate))
            except Exception:
                pass
        # Convert non-WAV (MP3/M4A/OGG/MP4) to a cached PCM WAV for instant native winsound playback
        st = os.stat(abs_p)
        sig = hashlib.sha256(f"{abs_p}|{st.st_mtime_ns}|{st.st_size}".encode("utf-8")).hexdigest()[:16]
        wav_out = os.path.join(tempfile.gettempdir(), f"aivs_play_{sig}.wav")
        if not (os.path.isfile(wav_out) and os.path.getsize(wav_out) > 1000):
            from src.utils.ffmpeg_utils import get_ffmpeg_binary
            from src.utils.platform_utils import no_window_flags
            subprocess.run(
                [get_ffmpeg_binary(), "-y", "-hide_banner", "-loglevel", "error",
                 "-i", abs_p, "-vn", "-ac", "1", "-ar", "48000", "-c:a", "pcm_s16le", wav_out],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=no_window_flags(),
                check=True,
                timeout=30,
            )
        dur_s = 3.5
        try:
            with wave.open(wav_out, "rb") as w:
                if w.getframerate() > 0:
                    dur_s = max(0.3, w.getnframes() / float(w.getframerate()))
        except Exception:
            pass
        return wav_out, dur_s

    def _play_audio_path(self, path: str, display_name: str = "", voice_id: str = "") -> None:
        if not path or not os.path.isfile(str(path)):
            self._message("error", "រកមិនឃើញឯកសារសំឡេងទេ។")
            return
        try:
            disp = display_name or os.path.basename(str(path))
            if sys.platform == "win32":
                import winsound
                self._sound_end_timer.stop()
                winsound.PlaySound(None, winsound.SND_PURGE)
                wav_path, dur_s = self._prepare_playable_wav(path)
                winsound.PlaySound(
                    wav_path,
                    winsound.SND_FILENAME | winsound.SND_ASYNC | winsound.SND_NODEFAULT,
                )
                self._sound_end_timer.start(int(round(dur_s * 1000)) + 180)
                if (self.doc.project.ui.get("avatar") or {}).get("enabled"):
                    self.preview.set_avatar_talking(True)
                    self._avatar_demo_timer.start(int(round(dur_s * 1000)) + 100)
            else:
                self._ensure_sound_player().play(str(path))
            self.voice_panel.set_playing_audio(True, disp, voice_id)
            msg = f"កំពុងចាក់សំឡេង៖ {disp}"
            self.voice_panel.status_label.setText(msg)
            self.voice_panel.builder_status.setText(msg)
        except Exception as exc:
            self._message("error", f"ចាក់សំឡេងមិនបាន៖ {exc}")

    def _play_clone_ref(self, voice_id: str) -> None:
        from src.core.voice_manager import voice_manager
        prof = next((p for p in voice_manager.get_all() if str(p.get("id")) == voice_id), None)
        path = (prof or {}).get("file_path") or (prof or {}).get("ref_audio_path") or (prof or {}).get("audio_path")
        if not path or not os.path.isfile(str(path)):
            self._message("error", "រកមិនឃើញឯកសារសំឡេងគំរូដើមទេ។")
            return
        self._play_audio_path(str(path), display_name=str((prof or {}).get("name") or ""), voice_id=voice_id)

    def _delete_clone_voice(self, voice_id: str) -> None:
        from src.core.voice_manager import voice_manager
        prof = next((p for p in voice_manager.get_all() if str(p.get("id")) == voice_id), None)
        if not prof:
            return
        if not self._ask_yes_no(
            "លុបសំឡេង Clone",
            f"តើបងពិតជាចង់លុបសំឡេង Clone «{prof.get('name')}» មែនទេ?",
        ):
            return
        if self.voice_panel._playing_voice_id == voice_id:
            self._stop_audio_preview()
        voice_manager.delete_voice(voice_id)
        self.voice_panel.refresh_clones()
        self.voice_panel.status_label.setText("បានលុបសំឡេង Clone រួចរាល់។")

    def _preview_voice(self, voice: Dict[str, Any], speed: float, pitch: str, custom_text: str = "") -> None:
        engine = str(voice.get("engine") or "edge")
        vid = str(voice.get("voice_id") or "piseth")
        label = str(voice.get("label") or ("ពិសិដ្ឋ" if vid == "piseth" else "ស្រីមុំ"))
        sample_text = custom_text or (
            "សួស្ដីបងប្អូនទាំងអស់គ្នា នេះជាសំឡេងគំរូសម្រាប់ការអត្ថាធិប្បាយវីដេអូខ្មែរ។"
            if vid != "sreymom"
            else "សួស្ដីមិត្តៗទាំងអស់គ្នា នាងខ្ញុំស្រីមុំរួចរាល់ក្នុងការអត្ថាធិប្បាយហើយចាស។"
        )
        # Stop any active playback & pause background prefetch so Preview gets instant clean Edge access
        self._stop_audio_preview()
        if self._last_preview_wav and os.path.isfile(self._last_preview_wav):
            try:
                os.remove(self._last_preview_wav)
            except OSError:
                pass
            self._last_preview_wav = None
        self._cancel_event = threading.Event()
        cancel_ev = self._cancel_event
        self._prefetch_timer.stop()
        if self._prefetch_cancel is not None:
            self._prefetch_cancel.set()
        self.voice_panel.set_preview_busy(True, f"កំពុងបង្កើតសំឡេងគំរូ {label}...")
        if self.doc.has_media:
            self.preview.start_processing(f"កំពុងផលិតសំឡេងគំរូ Neural ({label})...", theme="voice", percent=15, creep_cap=88)

        def work():
            import time as _time
            if cancel_ev.is_set():
                raise InterruptedError("បានបោះបង់")
            from src.core.voice_manager import voice_manager
            from src.services.vocpm_service import VoCPMTTSService

            tts = VoCPMTTSService()
            out_path = os.path.join(tempfile.gettempdir(), f"aivs_qt_preview_{vid}_{int(_time.time() * 1000)}.wav")
            info: Dict[str, Any] = {}
            if engine == "clone":
                prof = next((p for p in voice_manager.get_all() if str(p.get("id")) == vid), None)
                if not prof:
                    raise RuntimeError("រកមិនឃើញសំឡេង Clone នេះទេ។")
                tts.synthesize(
                    sample_text,
                    out_path,
                    voice="custom",
                    speed=speed,
                    reference_audio=prof.get("file_path") or prof.get("ref_audio_path") or prof.get("audio_path"),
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
            self._cancel_event = None
            self.preview.stop_processing()
            if cancel_ev.is_set():
                self.voice_panel.set_preview_busy(False, "បានបោះបង់ការស្តាប់គំរូ។")
                return
            out_path, authentic = res
            self._last_preview_wav = out_path
            tag = "Neural ដើម" if authentic else "Clone"
            self.voice_panel.set_preview_busy(False)
            self._play_audio_path(out_path, display_name=f"{label} ({tag})")

        def on_error(exc: Exception):
            self._cancel_event = None
            self.preview.stop_processing()
            if isinstance(exc, InterruptedError) or cancel_ev.is_set():
                self.voice_panel.set_preview_busy(False, "បានបោះបង់ការស្តាប់គំរូ។")
                return
            self.voice_panel.set_preview_busy(False, f"បង្កើតសំឡេងគំរូមិនបាន៖ {exc}")
            self._message("error", str(exc))

        call_async(work, on_done, on_error)

    def browse_import(self) -> None:
        start = os.path.expanduser("~")
        paths, _ = QFileDialog.getOpenFileNames(self, "ជ្រើសរើសវីដេអូ", start, VIDEO_FILTER)
        if paths:
            self.doc.import_paths(paths)

    def _prepare_video_switch(self) -> None:
        """Stop active playback/prefetch before swapping to a new video."""
        self._prefetch_timer.stop()
        if self._prefetch_cancel is not None:
            self._prefetch_cancel.set()
        if self.player is not None and hasattr(self.player, "set_playing"):
            try:
                self.player.set_playing(False)
            except Exception:
                pass
        self._stop_audio_preview()

    def _after_video_switched(self, video_name: str) -> None:
        self.seek(0)
        self.ai_panel.status_label.setText(f"បានប្តូរវីដេអូទៅ «{video_name}» — សូមបង្កើតស្គ្រីប AI ថ្មី។")
        self.export_panel.status_label.setText("")
        self.timeline.toolbar.set_status(f"បានប្តូរវីដេអូថ្មី៖ {video_name} (Ctrl+Z ដើម្បីត្រឡប់ក្រោយ)")
        self.indexer.schedule()

    def browse_replace_video(self) -> None:
        start = os.path.expanduser("~")
        primary = timeline.primary_media(self.doc.project)
        if primary is not None and primary.path and os.path.isdir(os.path.dirname(primary.path)):
            start = os.path.dirname(primary.path)
        path, _ = QFileDialog.getOpenFileName(self, "ជ្រើសវីដេអូថ្មីដើម្បីប្តូរ (Replace Video)", start, VIDEO_FILTER)
        if not path:
            return
        self._prepare_video_switch()

        def _on_replaced(_ids):
            try:
                self.doc.importFinished.disconnect(_on_replaced)
            except Exception:
                pass
            if _ids:
                self._after_video_switched(os.path.basename(path))

        self.doc.importFinished.connect(_on_replaced)
        self.doc.replace_video_path(path, reset_script=True)

    def _switch_active_media(self, media_id: str) -> None:
        p = self.doc.project
        primary = timeline.primary_media(p)
        if primary is not None and primary.id == media_id:
            return
        try:
            target = p.media_by_id(media_id)
        except timeline.TimelineError:
            return
        self._prepare_video_switch()
        ok = self.doc.do(
            timeline.switch_active_media,
            media_id,
            reset_script=True,
            label="ប្តូរវីដេអូលើ Timeline (Switch Video)",
        )
        if ok:
            self._after_video_switched(os.path.basename(target.path) or target.id)

    def _remove_media(self, media_id: str) -> None:
        self.doc.do(timeline.remove_media, media_id, label="លុបវីដេអូពីមេឌៀ (Remove Media)")

    # Storage & Clear Data ----------------------------------------------------
    def _set_auto_clean_temp(self, enabled: bool) -> None:
        from src.core.config import config_manager
        val = bool(enabled)
        config_manager.set("auto_clean_temp", val)
        if isinstance(self.config, dict):
            self.config["auto_clean_temp"] = val

    def _refresh_storage_report(self, status_msg: str = "") -> None:
        from src.services.storage_cleaner import scan_storage
        active_id = self.doc.project.id if self.doc.persisted else None
        projects_dir = self.session.store.root
        projects_file = self.session.store.index_file

        def work():
            return scan_storage(active_project_id=active_id, projects_dir=projects_dir)

        def on_done(report):
            self.settings_panel.update_storage_report(report, status_msg=status_msg)

        call_async(work, on_done, lambda _e: None)

    def _clear_storage_data(self, categories: list) -> None:
        cats = list(categories or [])
        if not cats:
            return
        if "old_projects" in cats:
            if not self._ask_yes_no(
                "សម្អាតគម្រោងចាស់ៗ (Clear Old Projects)",
                "តើបងពិតជាចង់លុបគម្រោងចាស់ៗទាំងអស់ចេញពីកុំព្យូទ័រមែនទេ?\n"
                "(គម្រោងកំពុងបើក, API Keys, ពណ៌កម្មវិធី, សំឡេង Clone និងវីដេអូ Export មិនត្រូវបានលុបឡើយ។)",
            ):
                return
        from src.services.storage_cleaner import clear_storage, scan_storage
        active_id = self.doc.project.id if self.doc.persisted else None
        projects_dir = self.session.store.root
        projects_file = self.session.store.index_file
        self.settings_panel.storage_status.setText("កំពុងសម្អាតទិន្នន័យ...")

        def work():
            res = clear_storage(
                cats,
                active_project_id=active_id,
                projects_dir=projects_dir,
                projects_file=projects_file,
            )
            report = scan_storage(active_project_id=active_id, projects_dir=projects_dir)
            return res, report

        def on_done(pair):
            res, report = pair
            if "project_caches" in cats:
                try:
                    self.assets.clear()
                except Exception:
                    pass
                self.indexer.schedule()
            extra = f" (គម្រោងចាស់ {res.removed_projects})" if res.removed_projects else ""
            msg = f"បានសម្អាតជោគជ័យ៖ រំដោះទំហំបាន {res.freed_formatted} ({res.removed_files} ឯកសារ){extra}!"
            self.settings_panel.update_storage_report(report, status_msg=msg)
            self.timeline.toolbar.set_status(msg)

        def on_err(exc: Exception):
            self.settings_panel.storage_status.setText(f"សម្អាតមិនបាន៖ {exc}")
            self._message("error", f"សម្អាតមិនបាន៖ {exc}")

        call_async(work, on_done, on_err)

    def _export(self, quality: Optional[str] = None) -> None:
        p = self.doc.project
        if self._missing_ids():
            self._message("error", EXPORT_BLOCKED_TEXT)
            self._open_relink()
            return
        primary = timeline.primary_media(p)
        if primary is None or not primary.path or not os.path.isfile(primary.path):
            self._show_dialog(QMessageBox.Icon.Warning, "នាំចេញ (Export)", "សូមនាំចូលវីដេអូជាមុនសិន។")
            return
        if not p.segments:
            self._show_dialog(
                QMessageBox.Icon.Information,
                "នាំចេញ (Export)",
                "មិនទាន់មានស្គ្រីបអត្ថាធិប្បាយទេ។ សូមចូលផ្ទាំង AI ដើម្បីបង្កើតស្គ្រីបជាមុនសិន។",
            )
            return

        if self._export_dialog is not None:            # one export dialog at a time
            self._export_dialog.raise_()
            return
        from src.core.constants import DEFAULT_OUTPUT_DIR
        from src.ui_qt.dialogs.export import ExportDialog
        os.makedirs(DEFAULT_OUTPUT_DIR, exist_ok=True)
        safe_title = default_export_stem(p, str(DEFAULT_OUTPUT_DIR), ext=".mp4")
        dlg = ExportDialog(
            str(DEFAULT_OUTPUT_DIR), safe_title,
            quality=str(quality or p.export.get("quality") or self.export_panel.current_quality() or "original"),
            aspect=timeline.aspect_of(p), burn_subs=bool(p.export.get("burn_subs", True)),
            srt=bool(p.export.get("srt", False)), length_us=timeline.timeline_length(p),
            io_range=self._io_range(p), encoder=self._encoder_label(), parent=self)
        self._export_dialog = dlg
        dlg.exportRequested.connect(self._start_export)
        dlg.cancelRequested.connect(self._cancel_active_task)
        dlg.finished.connect(self._export_dialog_closed)
        self._scrim().open()
        dlg.open()

    @staticmethod
    def _io_range(p):
        """The In/Out marks as an export range (a missing mark is the start or the end), or None."""
        tl = p.timeline
        if tl.in_us is None and tl.out_us is None:
            return None
        length = timeline.timeline_length(p)
        lo = min(int(tl.in_us or 0), length)
        hi = min(int(tl.out_us if tl.out_us is not None else length), length)
        return (lo, hi) if hi > lo else None

    def _scrim(self):
        if self._scrim_widget is None:
            from src.ui_qt.dialogs.export import Scrim
            self._scrim_widget = Scrim(self)
        return self._scrim_widget

    def _export_dialog_closed(self, _result=0) -> None:
        self._export_dialog = None
        if self._scrim_widget is not None:
            self._scrim_widget.hide()

    def _encoder_label(self) -> str:
        """What the Export panel and dialog show: the encoder of the last export, else the setting."""
        if self._last_encoder:
            return self._last_encoder
        hw = str((self.config or {}).get("hw_accel", "auto") if isinstance(self.config, dict) else "auto")
        return ENCODER_CPU_LABEL if hw.lower() == "cpu" else ENCODER_AUTO_LABEL

    def _on_export_step(self, n: int, label: str) -> None:
        if self._export_dialog is not None:
            self._export_dialog.set_step(n, label)

    def _start_export(self, opts) -> None:
        """Run the export the dialog asked for (plan P5-2): its choices become one undoable
        edit, then the project is exported in the export queue."""
        p = self.doc.project
        want = dict(quality=opts.quality, burn_subs=opts.burn_subs, srt=opts.srt)
        if (any(p.export.get(k) != v for k, v in want.items()) or opts.aspect != timeline.aspect_of(p)):
            self.doc.do(timeline.set_export_options, aspect=opts.aspect, label=EXPORT_OPTIONS_LABEL, **want)
            p = self.doc.project
        out_path = opts.path
        quality = opts.quality
        dlg = self._export_dialog
        if dlg is not None:
            dlg.set_running(True)
        started = time.monotonic()
        primary = timeline.primary_media(p)
        range_us = self._io_range(p) if opts.use_range else None
        total_us = max(1_000_000, (range_us[1] - range_us[0]) if range_us else timeline.timeline_length(p))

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
        # subtitles: the project's own style and burn-in, as the preview shows them (Phase 4)
        sub_styles = {**(p.subtitle_styles or {}), "default": subtitle_style.default_style(p.subtitle_styles)}
        burn_subs = bool(p.export.get("burn_subs", True))
        orig_track = p.timeline.track("orig_audio")
        cfg["studio_keep_original_audio"] = not orig_track.muted
        cfg["bg_audio_volume"] = float(orig_track.gain)
        cfg["studio_aspect_ratio"] = str((p.settings.get("canvas") or {}).get("aspect", "original"))
        cfg["studio_video_quality"] = str(quality or self.export_panel.current_quality() or "original")

        avatar_cfg = dict(p.ui.get("avatar") or {})
        video_edits_cfg = dict(p.ui.get("video_edits") or {})
        overlays_cfg = [dict(ov) for ov in (p.ui.get("video_overlays") or [])]
        self._cancel_event = threading.Event()
        cancel_ev = self._cancel_event
        # Pause any unstarted background prefetch so Export gets 100% of Edge lanes (finished takes stay cached!)
        self._prefetch_timer.stop()
        if self._prefetch_cancel is not None:
            self._prefetch_cancel.set()

        self.topbar.export.setEnabled(False)
        self.export_panel.set_exporting(True)
        is_clone_voice = v_info.get("engine") in ("clone", "voxcpm")
        start_msg = (
            f"កំពុងផលិតសំឡេង Clone ({vlabel}) និងនាំចេញវីដេអូ MP4..."
            if is_clone_voice
            else f"កំពុងផលិតសំឡេង {vlabel} (Neural TTS លឿន) និងនាំចេញវីដេអូ MP4..."
        )
        self.ai_panel.status_label.setText(start_msg)
        self.preview.start_processing(start_msg, theme="export", percent=2, creep_cap=16)

        # Render custom text/badge overlays to a crisp full-res RGBA PNG on the GUI thread (QPainter/QFont safe)
        aspect_val = str((p.settings.get("canvas") or {}).get("aspect", "original")).lower()
        qual_val = str(cfg.get("studio_video_quality") or "original").lower()
        if "9:16" in aspect_val:
            out_w, out_h = 1080, 1920
        elif "16:9" in aspect_val or qual_val == "1080p":
            out_w, out_h = 1920, 1080
        elif qual_val == "720p":
            out_w, out_h = 1280, 720
        elif primary.video and primary.video.w and primary.video.h:
            out_w, out_h = int(primary.video.w), int(primary.video.h)
        else:
            out_w, out_h = 1920, 1080
        if qual_val == "540p":          # quick preview: short side 540, as export_jobs scales it
            k = min(1.0, 540.0 / min(out_w, out_h))
            out_w, out_h = int(out_w * k) // 2 * 2, int(out_h * k) // 2 * 2

        overlay_png_tmp: Optional[str] = None
        if overlays_cfg:
            from src.ui_qt.avatar_renderer import render_overlays_png
            cand_png = os.path.join(tempfile.gettempdir(), f"aivs_qt_overlays_{p.id}.png")
            overlay_png_tmp = render_overlays_png(overlays_cfg, out_w, out_h, cand_png)

        # Pre-render all 16 Cute Studio Avatar lip-sync sprites on the GUI thread (~20ms)
        # so the worker thread NEVER touches Qt QFont/QPainter!
        avatar_sprites_pack: Optional[dict] = None
        if avatar_cfg.get("enabled"):
            from src.ui_qt.avatar_renderer import prerender_avatar_sprites
            avatar_sprites_pack = prerender_avatar_sprites(avatar_cfg, out_w, out_h)

        def work():
            import shutil
            import subprocess
            from src.core.voice_manager import voice_manager
            from src.services.studio_export import StudioCallbacks, StudioExport, StudioExportRequest
            from src.services.tts_engine import TtsEngine
            from src.ui_qt.avatar_renderer import build_video_edits_vf
            from src.utils.ffmpeg_utils import get_ffmpeg_binary, probe_video
            from src.utils.platform_utils import no_window_flags

            ffmpeg_bin = get_ffmpeg_binary()
            narration_tmp = os.path.join(tempfile.gettempdir(), f"aivs_qt_master_{p.id}.wav")
            has_avatar = bool(avatar_cfg.get("enabled"))
            # Stage final MP4 inside %TEMP% first, then atomically move to out_path so Windows Explorer
            # NEVER caches a blank icon on an unfinished 0-byte file and generates the video thumbnail immediately!
            staged_final = os.path.join(tempfile.gettempdir(), f"aivs_qt_final_{p.id}.mp4")
            render_target = (
                os.path.join(tempfile.gettempdir(), f"aivs_qt_base_{p.id}.mp4")
                if has_avatar
                else staged_final
            )
            is_clone = v_info.get("engine") in ("clone", "voxcpm")
            eff_vid = vid
            eff_vlabel = vlabel
            if not is_clone:
                eff_vid = "sreymom" if ("sreymom" in vid.lower() or "ស្រីមុំ" in vlabel) else "piseth"
                eff_vlabel = "ស្រីមុំ" if eff_vid == "sreymom" else "ពិសិដ្ឋ"
            vdur_est = max(1.0, total_us / 1_000_000.0)      # the exported timeline's length
            extra_vf = build_video_edits_vf(video_edits_cfg, duration_s=vdur_est) or None
            export_fonts_dir = _prepare_export_fonts_dir()

            stage_scale = 0.78 if has_avatar else 0.98
            last_pct = [2]

            def on_notify(msg: str) -> None:
                self._processProgress.emit(last_pct[0], str(msg))

            def on_frac(frac: float, msg: str) -> None:
                f = float(frac)
                if f > 1.0:
                    f = f / 100.0
                pct_int = max(last_pct[0], min(98, int(round(f * 100.0 * stage_scale))))
                last_pct[0] = pct_int
                self._processProgress.emit(pct_int, str(msg) if msg else f"កំពុងដំណើរការ {pct_int}%...")

            req = StudioExportRequest(
                project_id=p.id,
                title=p.title or os.path.splitext(os.path.basename(out_path))[0],
                video_path=primary.path,
                segments=[],
                script_text="",
                output_video=render_target,
                narration_path=narration_tmp,
                goal=goal,
                tone=tone,
                voice_label=f"សំឡេង Clone: {eff_vlabel}" if is_clone else eff_vlabel,
                voice_id=eff_vid,
                speed=speed,
                pitch=pitch,
                config=cfg,
                profiles=voice_manager.get_all(),
                fonts_dir=export_fonts_dir,
                ffmpeg=ffmpeg_bin,
                extra_vf=extra_vf,
                overlay_png=overlay_png_tmp,
                keep_narration=has_avatar,
                subtitle_styles=sub_styles,
                burn_subs=burn_subs,
                quality=str(cfg.get("studio_video_quality") or "original"),
                range_us=range_us,
            )
            cbs = StudioCallbacks(
                notify=on_notify,
                progress=on_frac,
                cancelled=cancel_ev.is_set,
                step=lambda n, label: self._exportStep.emit(int(n), str(label)),
            )
            try:
                res = StudioExport(
                    store=self.session.store,
                    engine=TtsEngine(),
                    lanes={"edge": 2, "voxcpm": 1},
                ).run_project(p, req, cbs)          # the timeline as edited: cuts, gaps, takes (P5-1)
            finally:
                if overlay_png_tmp and os.path.isfile(overlay_png_tmp):
                    try:
                        os.remove(overlay_png_tmp)
                    except OSError:
                        pass

            if has_avatar and not cancel_ev.is_set():
                from src.ui_qt.avatar_renderer import composite_avatar_on_mp4
                self._processProgress.emit(80, "កំពុងភ្ជាប់តុក្កតា Studio Cute ហើបមាត់តាមសំឡេង...")
                env_wav = os.path.join(tempfile.gettempdir(), f"aivs_qt_env_{p.id}.wav")
                try:
                    # Prefer pure narration master WAV for 100% clean speech lip-sync (no BG music bleed!)
                    lip_wav = narration_tmp if os.path.isfile(narration_tmp) else env_wav
                    if lip_wav == env_wav:
                        subprocess.run(
                            [ffmpeg_bin, "-y", "-i", res.output, "-vn", "-ac", "1", "-ar", "16000", env_wav],
                            stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL,
                            creationflags=no_window_flags(),
                            timeout=60,
                        )
                    meta = probe_video(res.output)
                    vw, vh = out_w, out_h
                    res_str = str(meta.get("resolution") or "")
                    if "x" in res_str:
                        try:
                            rw_s, rh_s = res_str.lower().split("x", 1)
                            vw, vh = int(rw_s), int(rh_s)
                        except ValueError:
                            pass
                    vdur = float(meta.get("duration") or res.duration_s or 10.0)

                    def on_avatar_prog(f: float) -> None:
                        pct_int = min(98, 80 + int(round(max(0.0, min(1.0, f)) * 18.0)))
                        self._processProgress.emit(pct_int, f"កំពុងភ្ជាប់តុក្កតា Studio Cute ({pct_int}%)...")

                    composite_avatar_on_mp4(
                        ffmpeg_bin=ffmpeg_bin,
                        input_mp4=res.output,
                        narration_wav=lip_wav,
                        output_mp4=staged_final,
                        avatar_cfg=avatar_cfg,
                        video_w=vw,
                        video_h=vh,
                        duration_s=vdur,
                        cancel_check=cancel_ev.is_set,
                        progress_cb=on_avatar_prog,
                        prerendered=avatar_sprites_pack,
                    )
                    res.output = staged_final
                finally:
                    for tmpf in (render_target, env_wav, narration_tmp):
                        try:
                            if tmpf != staged_final and os.path.isfile(tmpf):
                                os.remove(tmpf)
                        except OSError:
                            pass
            elif os.path.isfile(narration_tmp):
                try:
                    os.remove(narration_tmp)
                except OSError:
                    pass

            # Atomically place complete finished MP4 into final destination & notify Windows Explorer for instant thumbnail!
            if os.path.isfile(staged_final):
                os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
                if os.path.isfile(out_path):
                    try:
                        os.remove(out_path)
                    except OSError:
                        pass
                shutil.move(staged_final, out_path)
                _notify_windows_shell_file(out_path)
                res.output = out_path
            if res.srt_path and os.path.isfile(res.srt_path):   # written next to the staged file
                srt_dst = os.path.splitext(res.output)[0] + ".srt"
                if os.path.abspath(res.srt_path) != os.path.abspath(srt_dst):
                    shutil.move(res.srt_path, srt_dst)
                res.srt_path = srt_dst
            ready = {"size": None, "thumbnail": None}
            try:
                meta = probe_video(res.output)
                w_s, _, h_s = str(meta.get("resolution") or "").lower().partition("x")
                ready["size"] = (int(w_s), int(h_s)) if w_s.isdigit() and h_s.isdigit() else None
                thumb = os.path.join(tempfile.gettempdir(), f"aivs_qt_thumb_{p.id}.png")
                subprocess.run([ffmpeg_bin, "-y", "-v", "error", "-ss", f"{min(1.0, res.duration_s / 2):.3f}",
                                "-i", res.output, "-frames:v", "1", "-vf", "scale=192:-2", thumb],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                               creationflags=no_window_flags(), timeout=30)
                ready["thumbnail"] = thumb if os.path.isfile(thumb) else None
            except Exception:   # noqa: BLE001 - the ready card does without them
                pass
            self._processProgress.emit(100, "នាំចេញវីដេអូសម្រេច 100%!")
            return res, ready

        def finish_ui() -> None:
            self._cancel_event = None
            self.preview.stop_processing()
            self.topbar.export.setEnabled(self.doc.has_media)
            self.export_panel.set_exporting(False)
            self.export_panel.export_btn.setEnabled(self.doc.has_media)

        def on_done(result):
            if self._closed:             # the app went back to Home meanwhile
                return
            res, ready = result
            finish_ui()
            if res.encoder:
                self._last_encoder = res.encoder
            self._update_export_summary()
            self.doc.apply_system(timeline.set_last_output, res.output)      # the Library shows it (P6a-1)
            self.ai_panel.status_label.setText(f"នាំចេញជោគជ័យ៖ {os.path.basename(res.output)}")
            self.export_panel.status_label.setText(f"នាំចេញជោគជ័យ៖ {os.path.basename(res.output)}")
            if self._export_dialog is not None:
                self._export_dialog.set_running(False)
                self._export_dialog.accept()
            self._show_video_ready(res.output, res.duration_s, ready.get("size"), res.srt_path,
                                   time.monotonic() - started, ready.get("thumbnail"))

        def on_error(exc: Exception):
            if self._closed:
                return
            finish_ui()
            cancelled = isinstance(exc, InterruptedError) or cancel_ev.is_set() or "បោះបង់" in str(exc)
            text = "បានបោះបង់ការនាំចេញវីដេអូ។" if cancelled else f"នាំចេញមិនបាន៖ {exc}"
            self.ai_panel.status_label.setText(text)
            self.export_panel.status_label.setText(text)
            if self._export_dialog is not None:
                self._export_dialog.set_error(text)
            elif not cancelled:
                self._message("error", text)

        queue = self._export_queue
        call_async(lambda: queue.submit(work).result(), on_done, on_error)

    def _show_video_ready(self, output, duration_s, size, srt_path, took_s, thumbnail) -> None:
        from src.ui_qt.dialogs.video_ready import VideoReadyDialog
        dlg = VideoReadyDialog(output, duration_s, size, srt_path, took_s, thumbnail, parent=self)
        self._ready_dialog = dlg
        dlg.finished.connect(lambda _r: self._scrim().hide())
        self._scrim().open()
        dlg.open()

    def _show_dialog(self, icon: QMessageBox.Icon, title: str, text: str) -> int:
        from src.ui_qt.theme import fonts as _fonts
        box = QMessageBox(icon, title, text, QMessageBox.StandardButton.Ok, self)
        km_f = _fonts.ui_font(tokens.TYPE_SIZE["body"], 400)
        box.setFont(km_f)
        for child in box.findChildren(QWidget):
            child.setFont(km_f)
        return box.exec()

    def _ask_yes_no(self, title: str, text: str) -> bool:
        from src.ui_qt.dialogs.confirm import ask_yes_no
        return ask_yes_no(self, title, text)

    def _leave_to_projects(self) -> None:
        """Back to Home (P6a-1); the shell closes this window. Closing stops running work, so
        ask first."""
        if (self._gen is not None or self._cancel_event is not None) and not self._ask_yes_no(
                LEAVE_TITLE, LEAVE_TEXT):
            return
        self.projectsRequested.emit()

    # relink (P2-8, plan 3.6) ------------------------------------------------------
    def _missing_ids(self) -> List[str]:
        return [m.id for m in self.doc.project.media if m.status == "missing"]

    def _missing_on_track(self) -> bool:
        gone = set(self._missing_ids())
        return any(c.media in gone for c in self.doc.project.timeline.video.clips)

    def _check_missing_media(self) -> None:
        """Mark media whose file is gone as missing (and found ones as ok again); a system
        update, not an undo step."""
        p = self.doc.project
        if mi.mark_missing(p) is not p:
            self.doc.apply_system(mi.mark_missing)

    def _open_relink(self, media_id: Optional[str] = None) -> None:
        ids = self._missing_ids()
        if media_id is None:
            media_id = ids[0] if ids else None
        if media_id is None or media_id not in ids:
            return
        if self.relink_dialog is not None and self.relink_dialog.isVisible():
            self.relink_dialog.raise_()
            return
        dlg = RelinkMediaDialog(self.doc.project.media_by_id(media_id), self.doc._probe, self)
        dlg.relinked.connect(self._apply_relink)
        self.relink_dialog = dlg
        dlg.open()

    def _apply_relink(self, media_id: str, path: str) -> None:
        """Relink one file, then the other missing media found under the new folder with the
        same relative names (plan 3.6, step 4), as one undoable edit."""
        p = self.doc.project
        try:
            media = p.media_by_id(media_id)
            relinks = [(media_id, path, media_fingerprint(path, media.duration_us))]
            for other_id, cand in mi.batch_candidates(p, media_id, path, self._missing_ids()).items():
                other = p.media_by_id(other_id)
                if mi.score_candidate(other, cand, self.doc._probe).kind == mi.EXACT:
                    relinks.append((other_id, cand, media_fingerprint(cand, other.duration_us)))
        except (OSError, timeline.TimelineError) as exc:
            self._message("error", f"{RELINK_FAILED_TEXT}: {exc}")
            return
        if self.doc.do(mi.relink_all, relinks, label="រកឯកសារវិញ (Relink)"):
            for mid, _path, _fp in relinks:
                self.indexer.retry(mid)
            self.indexer.schedule()
            self._toast_undo(f"បានភ្ជាប់ឯកសារវិញ {len(relinks)} (Relinked)")
            if self._missing_ids():                   # more left that the batch could not find
                QTimer.singleShot(0, self, lambda: self._open_relink())

    def _message(self, kind: str, text: str) -> None:
        """Errors and notes as toasts (plan 4.3), not modal boxes."""
        self.toasts.show(text, toasts.ERROR if kind == "error" else toasts.INFO)

    # toasts, autosave and recovery (P2-4) ----------------------------------
    def _toast_anchor(self) -> QRect:
        """The preview area in window coordinates: toasts sit at its bottom-right corner."""
        return QRect(self.preview.mapTo(self, QPoint(0, 0)), self.preview.size())

    def _toast_undo(self, text: str) -> None:
        """A toast with Undo for the edit just made. Undo only applies while that edit is
        still the latest one; afterwards Ctrl/Cmd+Z reaches it."""
        index = self.doc.stack.index

        def undo() -> None:
            if self.doc.stack.index == index:
                self.doc.undo()
        self.toasts.show(text, toasts.INFO, toasts.UNDO_TEXT, undo)

    def resizeEvent(self, e) -> None:
        super().resizeEvent(e)
        if hasattr(self, "toasts"):
            self.toasts.place()

    def _check_recovery(self) -> None:
        """An autosave newer than the last save: offer to restore it."""
        if not self.doc.persisted:
            return
        info = self.session.store.recovery_info(self.doc.project.id)
        if info is None:
            return
        dlg = RecoveryDialog(info.autosave_time, self)
        dlg.restoreChosen.connect(self._restore_autosave)
        dlg.discardChosen.connect(lambda: self.session.store.discard_autosave(self.doc.project.id))
        self.recovery_dialog = dlg
        dlg.open()

    def _restore_autosave(self) -> None:
        pid = self.doc.project.id
        try:
            restored = self.session.store.load_autosave(pid)
        except Exception as exc:            # unreadable autosave: keep the saved project
            self._message("error", f"ស្ដារមិនបាន៖ {exc}")
            return
        self.doc.do(lambda _p: restored, label="ស្ដារការកែប្រែ (Restore)")

    # theme customisation -----------------------------------------------------
    def _apply_ui_theme(self, cfg: Optional[Dict[str, Any]], persist: bool = True) -> None:
        norm = tokens.apply_custom_theme(cfg)
        qss.refresh_app_theme()
        self.central.setStyleSheet(f"#EditorRoot {{ background: {C('bg.app')}; }}")
        self.left.setStyleSheet(f"#LeftPanel {{ background: {C('bg.panel')}; }}")
        self.inspector_stack.setStyleSheet(f"#Inspector {{ background: {C('bg.panel')}; }}")
        self.setStyleSheet(
            f"QSplitter::handle {{ background: {C('border.default')}; }}"
            f"QSplitter::handle:hover {{ background: {C('accent')}; }}"
        )
        W.retheme_tree(self)
        self.settings_panel.sync_theme_ui(norm)
        _apply_window_branding(self)
        if persist:
            self.prefs.set("ui_theme", norm)
            self.prefs.save()

    def _reset_ui_theme(self) -> None:
        norm = tokens.reset_custom_theme()
        qss.refresh_app_theme()
        self.central.setStyleSheet(f"#EditorRoot {{ background: {C('bg.app')}; }}")
        self.left.setStyleSheet(f"#LeftPanel {{ background: {C('bg.panel')}; }}")
        self.inspector_stack.setStyleSheet(f"#Inspector {{ background: {C('bg.panel')}; }}")
        self.setStyleSheet(
            f"QSplitter::handle {{ background: {C('border.default')}; }}"
            f"QSplitter::handle:hover {{ background: {C('accent')}; }}"
        )
        W.retheme_tree(self)
        self.settings_panel.sync_theme_ui(norm)
        _apply_window_branding(self)
        self.prefs.set("ui_theme", None)
        self.prefs.save()

    # prefs and closing -------------------------------------------------------
    def save_prefs(self) -> None:
        if self._in_settings_page:
            self.prefs.set("h_split", self._saved_h_sizes)
            self.prefs.set("v_split", self._saved_v_sizes)
        else:
            self.prefs.set("h_split", self.h_split.sizes())
            self.prefs.set("v_split", self.v_split.sizes())
        if self._has_user_edits or self.prefs.get("user_defaults"):
            self.prefs.set("user_defaults", self._collect_user_defaults())
        self.prefs.save()

    def closeEvent(self, event) -> None:
        self._closed = True
        self._autosave_timer.stop()
        self._prefetch_timer.stop()
        if self._prefetch_cancel is not None:
            self._prefetch_cancel.set()
        self._cancel_active_task()
        self._cancel_voxcpm_install()
        self._stop_audio_preview()
        self.shortcuts.remove()
        self.indexer.cancel_all()
        if self.voice_jobs is not None:
            self.voice_jobs.shutdown()
        self._export_queue.shutdown(wait=False)
        if getattr(self, "narration_preview", None) is not None:
            self.narration_preview.close()
        if getattr(self, "subtitle_preview", None) is not None:
            self.subtitle_preview.close()
        if self._sound_player is not None:
            self._sound_player.shutdown()
        if self.player is not None:
            view = self.player_view
            self.player.shutdown(before_terminate=view.release if view is not None else lambda: None)
        self.doc.flush()
        self.save_prefs()
        self.session.close()
        super().closeEvent(event)
