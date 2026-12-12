import os
import sys
import time
import shutil
import threading
import subprocess
from datetime import datetime
from pathlib import Path
from typing import Optional, Callable
import customtkinter as ctk
import tkinter as tk
from tkinter import filedialog, messagebox

from src.core.config import config_manager
from src.core.voice_manager import voice_manager
from src.core.project_manager import project_manager
from src.core.logger import app_logger
from src.core.paths import is_inside_app_dir
from src.utils.platform_utils import no_window_flags, open_path
from src.core.constants import (
    NARRATION_STYLES, NARRATION_TONE_PRESETS, SUPPORTED_VIDEO_EXTS,
    DEFAULT_GEMINI_MODEL, DEFAULT_GROQ_MODEL, APP_CACHE_DIR, get_default_user_videos_dir,
)
from src.services.gemini_service import GeminiVideoAnalyzer
from src.services.groq_service import GroqScriptGenerator
from src.services.vocpm_service import VoCPMTTSService
from src.services.video_processor import VideoAudioProcessor, generate_ass_file, generate_srt_file
from src.services.narration_layout import (
    LayoutPlanner, atempo_arg, cut_log_text, cut_warning_text, master_length, subtitle_timecodes,
)
from PIL import Image, ImageTk
import cv2
from src.utils.ffmpeg_utils import probe_video, extract_video_thumbnail, get_ffmpeg_binary, detect_hardware_encoder
from src.utils.script_utils import (
    get_tone_preset, parse_timecode_sec, format_sec_timecode, format_timecode_precise, parse_timecode_input,
    effective_voice_params,
)
from src.utils.file_utils import format_file_size, format_duration, sanitize_filename
from src.ui.theme import (
    BG_ROOT, BG_TOPBAR, BG_CARD, BG_CARD_ELEVATED, BG_CARD_HOVER, BG_INPUT,
    BORDER_SUBTLE, BORDER_DEFAULT, BORDER_GLASS_BRIGHT, BORDER_ACTIVE,
    TEXT_TITLE, TEXT_BODY, TEXT_MUTED, TEXT_CAPTION, TEXT_DISABLED,
    ACCENT_PRIMARY, ACCENT_HOVER, ACCENT_CYAN, ACCENT_CYAN_BG,
    BTN_DARK, BTN_DARK_HOVER, SUCCESS, SUCCESS_HOVER, SUCCESS_BG,
    DANGER, DANGER_HOVER, FONT_FAMILY_UI, FONT_FAMILY_KM, FONT_FAMILY_MONO,
    is_light_hex,
)
from src.ui.icons import IconRegistry
from src.ui.liquid_glass import apply_win11_liquid_window, add_glass_sheen, atomic_ui_update, bind_glass_hover, force_clean_repaint, get_glass_orb
from src.ui.components.log_viewer import LogViewer
from src.ui.khmer_ime import enable_khmer_typing
from src.ui.ui_utils import enable_smooth_scroll, refresh_scroll_region, AudioPreviewPlayer

COLOR_CAPCUT_PURPLE = "#38bdf8"
COLOR_CAPCUT_PURPLE_HOVER = "#0ea5e9"
COLOR_BADGE_BG = SUCCESS_BG
COLOR_BADGE_TXT = "#34d399"
COLOR_TIMECODE = ACCENT_CYAN

STUDIO_CATEGORIES = [
    "General",
    "Education",
    "Tutorial",
    "Technology",
    "Khmer",
    "Entertainment",
    "Work",
]


class StudioTab(ctk.CTkFrame):
    """
    Aurora Pro Split-Pane Video Studio:
    - Top: Unified Workspace Header (Project Title, Category, Ratio Presets, 1-Click Auto, Folder, Console)
    - Left: Pinned 16:9 Cinema Stage (never scrolls out of view) + Smooth Scrollable Inspector Deck
    - Right: Zero-Lag O(1) Timeline Table, Active Segment Editor Dock, and High-Contrast Export Bar
    """

    def __init__(self, master, **kwargs):
        super().__init__(master, fg_color=BG_ROOT, **kwargs)

        self.selected_video_path = ""
        self.final_video_path = ""
        self.is_processing = False
        self.cancel_requested = False
        self.current_generation_id = 0
        self.segments_data = []
        self.script_font_size = 13
        self.action_mode = "script"

        # OpenCV + Audio-Synced Native Embedded Video Player State
        self.vcap = None
        self.v_total_frames = 0
        self.v_fps = 30.0
        self.v_duration_sec = 0.0
        self.v_is_playing = False
        self.v_audio_player = AudioPreviewPlayer()
        self.seg_audio_player = AudioPreviewPlayer()
        self.active_player_video = ""
        self.current_preview_ctk = None
        self._preview_tk_img = None
        self._preview_tk_size = None
        self._last_scrub_ts = 0.0
        self._pending_scrub_job = None
        self._pending_scrub_sec = 0.0

        # Grid configuration (Left = Video+Inspector, Mid = Draggable Splitter, Right = Timeline+Editor)
        self.grid_rowconfigure(1, weight=1)
        self.grid_columnconfigure(0, weight=48, uniform="studio_col")
        self.grid_columnconfigure(1, weight=0, minsize=10)
        self.grid_columnconfigure(2, weight=52, uniform="studio_col")
        self.current_col_weights = (48, 52)
        self._col_animating = False
        self._splitter_drag_active = False

        self.active_segment_index = 0
        self._highlighted_row_idx = -1
        self.segment_row_frames = []
        self.segment_row_previews = []
        self.segment_row_tc_labels = []
        self.segment_row_play_btns = []
        self._preview_gen_token = 0

        self._build_top_bar()
        self._build_left_video_pane()
        self._build_splitter()
        self._build_right_script_pane()
        self._build_bottom_console()
        self._restore_studio_prefs()
        self.after(120, self._bind_all_scroll_wheels)

    def _enable_mousewheel_scroll(self, scroll_frame: ctk.CTkScrollableFrame):
        enable_smooth_scroll(scroll_frame)

    def _bind_all_scroll_wheels(self):
        enable_smooth_scroll(getattr(self, "left_pane", None))
        enable_smooth_scroll(getattr(self, "segments_scroll", None))
        self._bind_studio_shortcuts()

    def _bind_studio_shortcuts(self):
        """Bind productivity shortcuts scoped safely so Entry/Textbox typing is never blocked."""
        try:
            top = self.winfo_toplevel()

            def _in_text_widget() -> bool:
                w = top.focus_get()
                if not w:
                    return False
                cls_name = str(w.winfo_class() or "").lower()
                return any(k in cls_name for k in ("entry", "text"))

            def _is_studio_visible() -> bool:
                try:
                    return bool(self.winfo_ismapped())
                except Exception:
                    return False

            def _on_space(ev):
                if _is_studio_visible() and not _in_text_widget():
                    self._toggle_embedded_play()
                    return "break"

            def _on_ctrl_enter(ev):
                if _is_studio_visible() and not self.is_processing:
                    self._on_main_action_click()
                    return "break"

            def _on_ctrl_p(ev):
                if _is_studio_visible() and self.segments_data:
                    self._preview_active_segment()
                    return "break"

            def _on_alt_up(ev):
                if _is_studio_visible():
                    self._prev_segment()
                    return "break"

            def _on_alt_down(ev):
                if _is_studio_visible():
                    self._next_segment()
                    return "break"

            top.bind("<space>", _on_space, add="+")
            top.bind("<Control-Return>", _on_ctrl_enter, add="+")
            top.bind("<Control-p>", _on_ctrl_p, add="+")
            top.bind("<Alt-Up>", _on_alt_up, add="+")
            top.bind("<Alt-Down>", _on_alt_down, add="+")
        except Exception:
            pass

    def stop_all_media(self):
        """Stop all video and segment audio playback cleanly."""
        self._pause_embedded_player()
        self._stop_segment_audio_preview()

    # ==========================================================
    # 1. UNIFIED STUDIO WORKSPACE BAR
    # ==========================================================
    def _build_top_bar(self):
        self.top_bar = ctk.CTkFrame(
            self,
            height=50,
            fg_color=BG_TOPBAR,
            border_width=1,
            border_color=BORDER_DEFAULT,
            corner_radius=16,
        )
        self.top_bar.grid(row=0, column=0, columnspan=3, sticky="ew", padx=4, pady=(0, 10))
        self.top_bar.grid_columnconfigure(0, weight=1)
        add_glass_sheen(self.top_bar, relwidth=0.92)

        title_wrap = ctk.CTkFrame(self.top_bar, fg_color=BG_INPUT, corner_radius=12, border_width=1, border_color=BORDER_DEFAULT)
        title_wrap.grid(row=0, column=0, sticky="ew", padx=(8, 8), pady=6)
        title_wrap.grid_columnconfigure(1, weight=1)

        ctk.CTkLabel(
            title_wrap,
            text="",
            image=IconRegistry.get_image("video", size=15),
        ).grid(row=0, column=0, padx=(10, 4), pady=4)

        self.entry_video_title = ctk.CTkEntry(
            title_wrap,
            placeholder_text="ចំណងជើងគម្រោង / Project Title...",
            fg_color="transparent",
            border_width=0,
            text_color=TEXT_TITLE,
            font=ctk.CTkFont(family=FONT_FAMILY_KM, size=12, weight="bold"),
            height=32,
        )
        self.entry_video_title.grid(row=0, column=1, sticky="ew", padx=(0, 8))
        self.entry_title = self.entry_video_title
        self.after(80, lambda: enable_khmer_typing(self.entry_video_title))

        self.combo_category = ctk.CTkComboBox(
            self.top_bar,
            values=STUDIO_CATEGORIES,
            font=ctk.CTkFont(family=FONT_FAMILY_UI, size=11, weight="bold"),
            fg_color=BG_INPUT,
            border_color=BORDER_DEFAULT,
            button_color=BTN_DARK,
            button_hover_color=BTN_DARK_HOVER,
            text_color=ACCENT_CYAN,
            state="readonly",
            width=120,
            height=34,
            corner_radius=8,
        )
        self.combo_category.set("General")
        self.combo_category.grid(row=0, column=1, padx=(0, 8), pady=6)

        # Splitter Preset Capsule
        layout_box = ctk.CTkFrame(self.top_bar, fg_color=BG_INPUT, corner_radius=12, border_width=1, border_color=BORDER_DEFAULT)
        layout_box.grid(row=0, column=2, padx=(0, 8), pady=6)

        self.btn_layout_video = ctk.CTkButton(
            layout_box,
            text="វីដេអូ 60%",
            font=ctk.CTkFont(family=FONT_FAMILY_KM, size=11),
            fg_color="transparent",
            hover_color=BTN_DARK_HOVER,
            text_color=TEXT_MUTED,
            height=28,
            width=78,
            corner_radius=9,
            command=lambda: self._animate_pane_ratio(60, 40, "video")
        )
        self.btn_layout_video.pack(side="left", padx=2, pady=2)

        self.btn_layout_balance = ctk.CTkButton(
            layout_box,
            text="50 : 50",
            font=ctk.CTkFont(family=FONT_FAMILY_UI, size=11, weight="bold"),
            fg_color=ACCENT_PRIMARY,
            hover_color=ACCENT_HOVER,
            text_color="#ffffff",
            height=28,
            width=64,
            corner_radius=9,
            command=lambda: self._animate_pane_ratio(50, 50, "balance")
        )
        self.btn_layout_balance.pack(side="left", padx=2, pady=2)

        self.btn_layout_script = ctk.CTkButton(
            layout_box,
            text="ស្គ្រីប 60%",
            font=ctk.CTkFont(family=FONT_FAMILY_KM, size=11),
            fg_color="transparent",
            hover_color=BTN_DARK_HOVER,
            text_color=TEXT_MUTED,
            height=28,
            width=78,
            corner_radius=9,
            command=lambda: self._animate_pane_ratio(45, 55, "script")
        )
        self.btn_layout_script.pack(side="left", padx=2, pady=2)

        # Quick 1-Click Auto Pipeline Liquid Glass Capsule
        self.btn_one_click = ctk.CTkButton(
            self.top_bar,
            text=" អូតូ 1-Click",
            image=IconRegistry.get_image("bolt", size=14),
            compound="left",
            font=ctk.CTkFont(family=FONT_FAMILY_KM, size=11, weight="bold"),
            fg_color=BTN_DARK,
            hover_color=BTN_DARK_HOVER,
            border_width=1,
            border_color=BORDER_ACTIVE,
            text_color=TEXT_TITLE,
            text_color_disabled=TEXT_DISABLED,
            width=110,
            height=34,
            corner_radius=12,
            command=self._start_full_pipeline
        )
        self.btn_one_click.grid(row=0, column=3, padx=(0, 6), pady=6)

        self.btn_open_folder = ctk.CTkButton(
            self.top_bar,
            text="",
            image=IconRegistry.get_image("folder", size=16),
            fg_color=BTN_DARK,
            hover_color=BTN_DARK_HOVER,
            border_width=1,
            border_color=BORDER_DEFAULT,
            width=36,
            height=34,
            corner_radius=12,
            command=self._open_output_folder
        )
        self.btn_open_folder.grid(row=0, column=4, padx=(0, 6), pady=6)

        self.btn_toggle_log = ctk.CTkButton(
            self.top_bar,
            text=" Log",
            image=IconRegistry.get_image("waveform", size=14),
            compound="left",
            font=ctk.CTkFont(family=FONT_FAMILY_UI, size=11, weight="bold"),
            fg_color=BTN_DARK,
            hover_color=BTN_DARK_HOVER,
            border_width=1,
            border_color=BORDER_DEFAULT,
            text_color=TEXT_BODY,
            width=76,
            height=34,
            corner_radius=12,
            command=self._toggle_console
        )
        self.btn_toggle_log.grid(row=0, column=5, padx=(0, 8), pady=6)

    def _update_layout_button_styles(self, mode: str):
        if getattr(self, "_layout_btn_mode", None) == mode:
            return
        self._layout_btn_mode = mode
        if not hasattr(self, "_layout_font_bold"):
            self._layout_font_bold = ctk.CTkFont(family=FONT_FAMILY_KM, size=11, weight="bold")
            self._layout_font_norm = ctk.CTkFont(family=FONT_FAMILY_KM, size=11)
        for btn, m in [(self.btn_layout_video, "video"), (self.btn_layout_balance, "balance"), (self.btn_layout_script, "script")]:
            if m == mode:
                btn.configure(fg_color=ACCENT_PRIMARY, text_color="#ffffff", font=self._layout_font_bold)
            else:
                btn.configure(fg_color="transparent", text_color=TEXT_MUTED, font=self._layout_font_norm)

    def _animate_pane_ratio(self, target_w0: int, target_w2: int, mode: str, save: bool = True):
        """Instant crisp pane ratio switch wrapped in Win32 atomic redraw (zero multi-step stutter)."""
        self._update_layout_button_styles(mode)
        if getattr(self, "_pane_anim_job", None) is not None:
            try:
                self.after_cancel(self._pane_anim_job)
            except Exception:
                pass
            self._pane_anim_job = None

        if tuple(self.current_col_weights) != (target_w0, target_w2):
            def _snap():
                self.grid_columnconfigure(0, weight=target_w0, uniform="studio_col")
                self.grid_columnconfigure(2, weight=target_w2, uniform="studio_col")
                self.current_col_weights = (target_w0, target_w2)
            atomic_ui_update(self, _snap)

        if save:
            def _persist_mode():
                try:
                    config_manager.set("studio_pane_mode", mode)
                    config_manager.save()
                except Exception:
                    pass
            self.after(15, _persist_mode)

    def _build_splitter(self):
        """Interactive Draggable Splitter Divider between Video/Inspector Pane and Timeline Pane."""
        self.splitter_frame = ctk.CTkFrame(self, width=10, fg_color="transparent", cursor="sb_h_double_arrow")
        self.splitter_frame.grid(row=1, column=1, sticky="ns", padx=1, pady=(0, 6))
        self.splitter_frame.grid_propagate(False)

        self.splitter_grip = ctk.CTkFrame(self.splitter_frame, width=4, height=58, fg_color=BORDER_DEFAULT, corner_radius=2)
        self.splitter_grip.place(relx=0.5, rely=0.5, anchor="center")

        self._splitter_drag_active = False
        self._drag_target_weights = tuple(self.current_col_weights)
        self._splitter_guide = tk.Frame(self, width=3, bg=ACCENT_CYAN, bd=0, highlightthickness=0)

        def _on_hover_enter(e):
            if not getattr(self, "_splitter_drag_active", False):
                self.splitter_grip.configure(fg_color=BORDER_ACTIVE)

        def _on_hover_leave(e):
            if not getattr(self, "_splitter_drag_active", False):
                self.splitter_grip.configure(fg_color=BORDER_DEFAULT)

        def _compute_split(x_root: int):
            dx = x_root - self._drag_start_x
            desired_left = self._start_left_w + dx
            min_w = 400
            max_w = max(min_w, self._total_pane_w - min_w)
            clamped_left = max(min_w, min(max_w, desired_left))
            w0 = max(36, min(64, int(round((clamped_left / self._total_pane_w) * 100))))
            w2 = 100 - w0
            guide_x = self._left_rel_x + clamped_left + 4
            return w0, w2, guide_x

        def _apply_drag_weights(w0: int, w2: int):
            if (w0, w2) != tuple(self.current_col_weights):
                def _do():
                    self.grid_columnconfigure(0, weight=w0, uniform="studio_col")
                    self.grid_columnconfigure(2, weight=w2, uniform="studio_col")
                    self.current_col_weights = (w0, w2)
                atomic_ui_update(self, _do)

        def _on_drag_start(e):
            self._splitter_drag_active = True
            self.splitter_grip.configure(fg_color=ACCENT_CYAN)
            self._drag_start_x = e.x_root
            left_host = getattr(self, "left_outer", self.left_pane)
            self._start_left_w = left_host.winfo_width()
            self._start_right_w = self.right_pane.winfo_width()
            self._total_pane_w = max(400, self._start_left_w + self._start_right_w)
            self._left_rel_x = left_host.winfo_x()
            self._guide_top_y = left_host.winfo_y()
            self._guide_h = max(200, left_host.winfo_height())
            w0, w2, guide_x = _compute_split(e.x_root)
            self._drag_target_weights = (w0, w2)
            self._splitter_guide.configure(bg=ACCENT_CYAN)
            self._splitter_guide.place(x=guide_x, y=self._guide_top_y, height=self._guide_h)
            self._splitter_guide.lift()

        def _on_drag_motion(e):
            if not getattr(self, "_splitter_drag_active", False):
                return
            w0, w2, guide_x = _compute_split(e.x_root)
            self._drag_target_weights = (w0, w2)
            # Instant O(1) native guide movement: zero CTkCanvas reflow or double-text ghosting
            self._splitter_guide.place(x=guide_x, y=self._guide_top_y, height=self._guide_h)

            if w0 >= 56:
                self._update_layout_button_styles("video")
            elif w0 <= 44:
                self._update_layout_button_styles("script")
            else:
                self._update_layout_button_styles("balance")

        def _on_drag_end(e):
            if not getattr(self, "_splitter_drag_active", False):
                return
            self._splitter_drag_active = False
            self.splitter_grip.configure(fg_color=BORDER_DEFAULT)
            self._splitter_guide.place_forget()

            if getattr(self, "_drag_start_x", None) is not None:
                w0, w2, _ = _compute_split(e.x_root)
                _apply_drag_weights(w0, w2)
                mode = "video" if w0 >= 56 else ("script" if w0 <= 44 else "balance")
                def _persist():
                    try:
                        config_manager.set("studio_pane_mode", mode)
                        config_manager.save()
                    except Exception:
                        pass
                self.after(15, _persist)

        for target in (self.splitter_frame, self.splitter_grip):
            target.bind("<Enter>", _on_hover_enter)
            target.bind("<Leave>", _on_hover_leave)
            target.bind("<ButtonPress-1>", _on_drag_start)
            target.bind("<B1-Motion>", _on_drag_motion)
            target.bind("<ButtonRelease-1>", _on_drag_end)

    # ==========================================================
    # 2. LEFT PANE: PINNED CINEMA STAGE + SMOOTH INSPECTOR DECK
    # ==========================================================
    def _build_left_video_pane(self):
        self.left_outer = ctk.CTkFrame(
            self,
            fg_color=BG_CARD,
            border_width=1,
            border_color=BORDER_DEFAULT,
            corner_radius=18,
        )
        self.left_outer.grid(row=1, column=0, sticky="nsew", padx=(4, 0), pady=(0, 6))
        self.left_outer.grid_columnconfigure(0, weight=1)
        self.left_outer.grid_rowconfigure(2, weight=1)

        # --- PINNED STAGE HEADER ---
        stage_hdr = ctk.CTkFrame(self.left_outer, fg_color="transparent")
        stage_hdr.grid(row=0, column=0, sticky="ew", padx=14, pady=(10, 6))
        stage_hdr.grid_columnconfigure(1, weight=1)

        ctk.CTkLabel(
            stage_hdr,
            text=" 01 • ឆាកវីដេអូដើម",
            image=IconRegistry.get_image("video", size=15),
            compound="left",
            font=ctk.CTkFont(family=FONT_FAMILY_KM, size=12, weight="bold"),
            text_color=TEXT_TITLE
        ).grid(row=0, column=0, sticky="w")

        self.lbl_video_meta = ctk.CTkLabel(
            stage_hdr,
            text="មិនទាន់មានវីដេអូ",
            font=ctk.CTkFont(family=FONT_FAMILY_KM, size=10, weight="bold"),
            fg_color=BG_CARD_ELEVATED,
            text_color=TEXT_MUTED,
            corner_radius=6,
            padx=8,
            pady=2,
            anchor="e"
        )
        self.lbl_video_meta.grid(row=0, column=1, sticky="e", padx=(0, 6))

        self.btn_change_vdo_top = ctk.CTkButton(
            stage_hdr,
            text=" ប្តូរវីដេអូ",
            image=IconRegistry.get_image("upload_light", size=12),
            compound="left",
            font=ctk.CTkFont(family=FONT_FAMILY_KM, size=10, weight="bold"),
            fg_color=ACCENT_PRIMARY,
            hover_color=ACCENT_HOVER,
            border_width=1,
            border_color=BORDER_ACTIVE,
            text_color="#ffffff",
            width=84,
            height=24,
            corner_radius=8,
            command=self._on_browse_video
        )
        self.btn_change_vdo_top.grid(row=0, column=2, sticky="e", padx=(0, 6))

        self._monitor_expanded = False
        self.btn_expand_monitor = ctk.CTkButton(
            stage_hdr,
            text="ពង្រីក",
            font=ctk.CTkFont(family=FONT_FAMILY_KM, size=10, weight="bold"),
            fg_color=BTN_DARK,
            hover_color=BTN_DARK_HOVER,
            border_width=1,
            border_color=BORDER_DEFAULT,
            text_color=ACCENT_CYAN,
            width=58,
            height=24,
            corner_radius=8,
            command=self._toggle_monitor_size
        )
        self.btn_expand_monitor.grid(row=0, column=3, sticky="e")

        # --- PINNED 16:9 CINEMA MONITOR (Never scrolls off-screen!) ---
        self.video_dropzone = ctk.CTkFrame(
            self.left_outer,
            height=228,
            fg_color=BG_INPUT,
            border_width=1,
            border_color=BORDER_DEFAULT,
            corner_radius=14
        )
        self.video_dropzone.grid(row=1, column=0, sticky="ew", padx=12, pady=(0, 8))
        self.video_dropzone.pack_propagate(False)
        bind_glass_hover(self.video_dropzone, normal_border=BORDER_DEFAULT, hover_border=BORDER_ACTIVE)

        self.dz_empty_box = ctk.CTkFrame(self.video_dropzone, fg_color="transparent", cursor="hand2")
        self.dz_empty_box.place(relx=0.5, rely=0.5, anchor="center")

        self.lbl_dz_icon = ctk.CTkLabel(
            self.dz_empty_box,
            text="",
            image=get_glass_orb("upload", size=46, tint="cyan", icon_size=22)
        )
        self.lbl_dz_icon.pack(pady=(0, 6))

        self.lbl_dz_title = ctk.CTkLabel(
            self.dz_empty_box,
            text="ចុចទីនេះដើម្បីបញ្ចូលវីដេអូ (Import Video)",
            font=ctk.CTkFont(family=FONT_FAMILY_KM, size=13, weight="bold"),
            text_color=TEXT_TITLE
        )
        self.lbl_dz_title.pack(pady=(0, 2))

        self.lbl_dz_sub = ctk.CTkLabel(
            self.dz_empty_box,
            text="MP4, MOV, MKV, WebM, AVI • ចុច Space ដើម្បីចាក់/ផ្អាក",
            font=ctk.CTkFont(family=FONT_FAMILY_KM, size=10),
            text_color=TEXT_MUTED
        )
        self.lbl_dz_sub.pack(pady=(0, 10))

        self.btn_browse_video = ctk.CTkButton(
            self.dz_empty_box,
            text=" ជ្រើសរើសវីដេអូ",
            image=IconRegistry.get_image("plus", size=14),
            compound="left",
            font=ctk.CTkFont(family=FONT_FAMILY_KM, size=12, weight="bold"),
            fg_color=ACCENT_PRIMARY,
            hover_color=ACCENT_HOVER,
            text_color="#ffffff",
            text_color_disabled=TEXT_DISABLED,
            border_width=1,
            border_color=BORDER_ACTIVE,
            width=182,
            height=36,
            corner_radius=12,
            command=self._on_browse_video
        )
        self.btn_browse_video.pack()

        for clickable in (self.video_dropzone, self.dz_empty_box, self.lbl_dz_icon, self.lbl_dz_title, self.lbl_dz_sub):
            clickable.bind("<Button-1>", lambda e: self._on_browse_video() if not self.selected_video_path else None)

        # Embedded Video Player Preview Box
        self.dz_preview_box = ctk.CTkFrame(self.video_dropzone, fg_color="#050b16", corner_radius=12)

        self.player_ctrl_bar = ctk.CTkFrame(self.dz_preview_box, fg_color=BG_TOPBAR, height=40, corner_radius=10, border_width=1, border_color=BORDER_SUBTLE)
        self.player_ctrl_bar.pack(side="bottom", fill="x", padx=5, pady=(2, 5))
        self.player_ctrl_bar.pack_propagate(False)
        self.player_ctrl_bar.grid_columnconfigure(2, weight=1)

        self.screen_frame = ctk.CTkFrame(self.dz_preview_box, fg_color="#000000", corner_radius=8)
        self.screen_frame.pack(side="top", fill="both", expand=True, padx=5, pady=(5, 2))
        self.screen_frame.bind(
            "<Configure>",
            lambda ev: setattr(self, "_cached_screen_sz", (ev.width, ev.height))
            if ev.width > 80 and ev.height > 60 else None,
            add="+",
        )

        self.lbl_video_preview = ctk.CTkLabel(
            self.screen_frame,
            text="",
            fg_color="#000000",
            corner_radius=6,
            cursor="hand2"
        )
        self.lbl_video_preview.place(relx=0.5, rely=0.5, anchor="center")
        self.lbl_video_preview.bind("<Button-1>", lambda e: self._toggle_embedded_play())

        self.btn_vdo_play = ctk.CTkButton(
            self.player_ctrl_bar,
            text="",
            image=IconRegistry.get_image("play", size=15),
            width=30,
            height=28,
            fg_color=ACCENT_PRIMARY,
            hover_color=ACCENT_HOVER,
            corner_radius=7,
            command=self._toggle_embedded_play
        )
        self.btn_vdo_play.grid(row=0, column=0, padx=(6, 4), pady=5)

        self.btn_vdo_stop = ctk.CTkButton(
            self.player_ctrl_bar,
            text="",
            image=IconRegistry.get_image("stop", size=14),
            width=30,
            height=28,
            fg_color=BTN_DARK,
            hover_color=BTN_DARK_HOVER,
            corner_radius=7,
            command=self._stop_embedded_player
        )
        self.btn_vdo_stop.grid(row=0, column=1, padx=(0, 6), pady=5)

        self.vdo_slider = ctk.CTkSlider(
            self.player_ctrl_bar,
            from_=0,
            to=100,
            number_of_steps=1000,
            height=14,
            progress_color=COLOR_CAPCUT_PURPLE,
            button_color="#a5b4fc",
            button_hover_color="#c7d2fe",
            command=self._on_vdo_slider_scrub
        )
        self.vdo_slider.grid(row=0, column=2, sticky="ew", padx=4, pady=5)
        self.vdo_slider.set(0)

        self.lbl_vdo_timecode = ctk.CTkLabel(
            self.player_ctrl_bar,
            text="00:00 / 00:00",
            font=ctk.CTkFont(family=FONT_FAMILY_MONO, size=10, weight="bold"),
            text_color=ACCENT_CYAN,
            width=82
        )
        self.lbl_vdo_timecode.grid(row=0, column=3, padx=(4, 6), pady=5)

        self.btn_change_vdo = ctk.CTkButton(
            self.player_ctrl_bar,
            text=" ប្តូរវីដេអូ",
            image=IconRegistry.get_image("upload", size=12),
            compound="left",
            font=ctk.CTkFont(family=FONT_FAMILY_KM, size=10, weight="bold"),
            text_color=TEXT_TITLE,
            width=82,
            height=28,
            fg_color=BTN_DARK,
            hover_color=BTN_DARK_HOVER,
            corner_radius=7,
            command=self._on_browse_video
        )
        self.btn_change_vdo.grid(row=0, column=4, padx=(0, 6), pady=5)

        self.btn_play_preview = self.btn_vdo_play

        # Subtle separator between pinned monitor and scrollable inspector deck
        ctk.CTkFrame(self.left_outer, height=1, fg_color=BORDER_SUBTLE).grid(row=1, column=0, sticky="sew", padx=12)

        # --- SCROLLABLE INSPECTOR DECK ---
        self.left_pane = ctk.CTkScrollableFrame(self.left_outer, fg_color="transparent", corner_radius=0)
        self.left_pane.grid(row=2, column=0, sticky="nsew", padx=4, pady=(2, 6))
        self.left_pane.grid_columnconfigure(0, weight=1)
        enable_smooth_scroll(self.left_pane)

        # CARD 02: TOPIC & GOAL + QUICK PROMPT CHIPS (Collapsible)
        step2_card = ctk.CTkFrame(self.left_pane, fg_color=BG_CARD_ELEVATED, border_width=1, border_color=BORDER_DEFAULT, corner_radius=14)
        step2_card.pack(fill="x", padx=8, pady=(4, 10))
        add_glass_sheen(step2_card, relwidth=0.84)
        bind_glass_hover(step2_card, normal_border=BORDER_DEFAULT, hover_border=BORDER_ACTIVE)

        s2_top = ctk.CTkFrame(step2_card, fg_color="transparent")
        s2_top.pack(fill="x", padx=12, pady=(8, 6))

        ctk.CTkLabel(
            s2_top,
            text=" 02 • គោលបំណងនៃវីដេអូ (Topic & Goal)",
            image=IconRegistry.get_image("edit", size=14),
            compound="left",
            font=ctk.CTkFont(family=FONT_FAMILY_KM, size=12, weight="bold"),
            text_color=TEXT_TITLE
        ).pack(side="left")

        self._card2_open = True
        self.btn_toggle_c2 = ctk.CTkButton(
            s2_top,
            text="លាក់",
            font=ctk.CTkFont(family=FONT_FAMILY_KM, size=10, weight="bold"),
            fg_color=BTN_DARK,
            hover_color=BTN_DARK_HOVER,
            text_color=TEXT_MUTED,
            width=48,
            height=22,
            corner_radius=7,
            command=lambda: self._toggle_card_section(2)
        )
        self.btn_toggle_c2.pack(side="right")

        self._goal_expanded = False
        self.btn_expand_goal = ctk.CTkButton(
            s2_top,
            text="ពង្រីក",
            font=ctk.CTkFont(family=FONT_FAMILY_KM, size=10, weight="bold"),
            fg_color=BTN_DARK,
            hover_color=BTN_DARK_HOVER,
            text_color=ACCENT_CYAN,
            width=54,
            height=22,
            corner_radius=7,
            command=self._toggle_goal_expand
        )
        self.btn_expand_goal.pack(side="right", padx=(0, 6))

        self.s2_body = ctk.CTkFrame(step2_card, fg_color="transparent")
        self.s2_body.pack(fill="x")

        chips_row = ctk.CTkFrame(self.s2_body, fg_color="transparent")
        chips_row.pack(fill="x", padx=12, pady=(0, 6))

        goal_templates = [
            ("បង្រៀន Step-by-Step", "បង្រៀនពីរបៀបប្រើប្រាស់មុខងារក្នុងវីដេអូនេះមួយជំហានម្ដងៗឱ្យងាយយល់ និងអនុវត្តតាមបានភ្លាមៗ"),
            ("សម្រាយរឿង", "សម្រាយសាច់រឿងក្នុងវីដេអូនេះឱ្យជក់ចិត្ត មានមនោសញ្ចេតនា និងទាក់ទាញអារម្មណ៍អ្នកទស្សនាពីដើមដល់ចប់"),
            ("Review ផលិតផល", "បង្ហាញចំណុចពិសេស អត្ថប្រយោជន៍ពិតៗ និងជំរុញឱ្យអ្នកមើលចាប់អារម្មណ៍សាកល្បងប្រើប្រាស់"),
        ]
        for chip_lbl, chip_prompt in goal_templates:
            ctk.CTkButton(
                chips_row,
                text=chip_lbl,
                font=ctk.CTkFont(family=FONT_FAMILY_KM, size=10),
                fg_color=BG_INPUT,
                hover_color=BTN_DARK_HOVER,
                border_width=1,
                border_color=BORDER_DEFAULT,
                text_color=TEXT_MUTED,
                height=24,
                width=96,
                corner_radius=12,
                command=lambda p=chip_prompt: self._apply_goal_chip(p)
            ).pack(side="left", padx=(0, 5))

        self.txt_goal = ctk.CTkTextbox(
            self.s2_body,
            height=116,
            wrap="word",
            fg_color=BG_INPUT,
            border_width=1,
            border_color=BORDER_DEFAULT,
            text_color=TEXT_TITLE,
            font=ctk.CTkFont(family=FONT_FAMILY_KM, size=13),
            corner_radius=8
        )
        self.txt_goal.pack(fill="x", padx=12, pady=(0, 2))
        try:
            self.txt_goal._textbox.configure(spacing1=4, spacing2=3, spacing3=4, padx=6, pady=6)
        except Exception:
            pass
        self._goal_height = 116
        self._goal_drag_state = {"y": 0, "h": 116}

        self.goal_resize_grip = ctk.CTkFrame(
            self.s2_body,
            height=18,
            fg_color="transparent",
            corner_radius=6,
            cursor="sb_v_double_arrow"
        )
        self.goal_resize_grip.pack(fill="x", padx=16, pady=(0, 8))
        self.goal_resize_grip.pack_propagate(False)
        self.lbl_goal_grip = ctk.CTkLabel(
            self.goal_resize_grip,
            text="══  ទាញឡើង/ចុះ ដើម្បីបង្រីក-បង្រួមប្រអប់ (Drag to Resize)  ══",
            font=ctk.CTkFont(family=FONT_FAMILY_KM, size=9),
            text_color=TEXT_CAPTION,
            cursor="sb_v_double_arrow"
        )
        self.lbl_goal_grip.pack(expand=True, fill="both")

        for grip_w in (self.goal_resize_grip, self.lbl_goal_grip):
            grip_w.bind("<ButtonPress-1>", self._on_goal_drag_start)
            grip_w.bind("<B1-Motion>", self._on_goal_drag_move)
            grip_w.bind("<ButtonRelease-1>", self._on_goal_drag_end)
            grip_w.bind("<Double-Button-1>", lambda _e: self._toggle_goal_expand())
            grip_w.bind("<Enter>", lambda _e: self.lbl_goal_grip.configure(text_color=ACCENT_CYAN))
            grip_w.bind("<Leave>", lambda _e: self.lbl_goal_grip.configure(text_color=TEXT_CAPTION))

        self.after(90, lambda: enable_khmer_typing(self.txt_goal))

        # CARD 03: KHMER VOICE & NARRATION TONE (Collapsible)
        v_card = ctk.CTkFrame(self.left_pane, fg_color=BG_CARD_ELEVATED, border_width=1, border_color=BORDER_DEFAULT, corner_radius=14)
        v_card.pack(fill="x", padx=8, pady=(0, 10))
        add_glass_sheen(v_card, relwidth=0.84)
        bind_glass_hover(v_card, normal_border=BORDER_DEFAULT, hover_border=BORDER_ACTIVE)

        v_top = ctk.CTkFrame(v_card, fg_color="transparent")
        v_top.pack(fill="x", padx=12, pady=(8, 6))

        ctk.CTkLabel(
            v_top,
            text=" 03 • សំឡេង & ទម្រង់និយាយ (Voice & Tone)",
            image=IconRegistry.get_image("sound", size=14),
            compound="left",
            font=ctk.CTkFont(family=FONT_FAMILY_KM, size=12, weight="bold"),
            text_color=TEXT_TITLE
        ).pack(side="left")

        self._card3_open = True
        self.btn_toggle_c3 = ctk.CTkButton(
            v_top,
            text="លាក់",
            font=ctk.CTkFont(family=FONT_FAMILY_KM, size=10, weight="bold"),
            fg_color=BTN_DARK,
            hover_color=BTN_DARK_HOVER,
            text_color=TEXT_MUTED,
            width=48,
            height=22,
            corner_radius=7,
            command=lambda: self._toggle_card_section(3)
        )
        self.btn_toggle_c3.pack(side="right")

        self.v_body = ctk.CTkFrame(v_card, fg_color="transparent")
        self.v_body.pack(fill="x")

        self.seg_voice_mode = ctk.CTkSegmentedButton(
            self.v_body,
            values=["សំឡេងស្តង់ដារ (ពិសិដ្ឋ & ស្រីមុំ)", "សំឡេង Clone ផ្ទាល់ខ្លួន"],
            font=ctk.CTkFont(family=FONT_FAMILY_KM, size=10, weight="bold"),
            fg_color=BG_INPUT,
            selected_color=ACCENT_CYAN_BG if is_light_hex(BG_ROOT) else ACCENT_PRIMARY,
            selected_hover_color=ACCENT_CYAN_BG if is_light_hex(BG_ROOT) else ACCENT_HOVER,
            unselected_color=BG_INPUT,
            unselected_hover_color=BTN_DARK_HOVER,
            text_color=TEXT_TITLE if is_light_hex(BG_ROOT) else "#ffffff",
            text_color_disabled=TEXT_DISABLED,
            height=34,
            corner_radius=8,
            command=self._on_voice_mode_changed
        )
        self.seg_voice_mode.set("សំឡេងស្តង់ដារ (ពិសិដ្ឋ & ស្រីមុំ)")
        self.seg_voice_mode.pack(fill="x", padx=12, pady=(0, 8))

        self.frame_std_voice = ctk.CTkFrame(self.v_body, fg_color="transparent")
        self.frame_std_voice.pack(fill="x", padx=12, pady=(0, 6))
        self.frame_std_voice.grid_columnconfigure(0, weight=1)

        self.combo_std_voice = ctk.CTkComboBox(
            self.frame_std_voice,
            values=["ពិសិដ្ឋ (Piseth - ប្រុស)", "ស្រីមុំ (Sreymom - ស្រី)"],
            font=ctk.CTkFont(family=FONT_FAMILY_KM, size=12, weight="bold"),
            fg_color=BG_INPUT,
            border_color=BORDER_DEFAULT,
            button_color=BTN_DARK,
            button_hover_color=BTN_DARK_HOVER,
            text_color=TEXT_TITLE,
            state="readonly",
            height=34,
            command=self._on_std_voice_selected
        )
        self.combo_std_voice.set("ពិសិដ្ឋ (Piseth - ប្រុស)")
        self.combo_std_voice.grid(row=0, column=0, sticky="ew", padx=(0, 6))

        self.btn_sample_std = ctk.CTkButton(
            self.frame_std_voice,
            text=" ស្តាប់គំរូ",
            image=IconRegistry.get_image("sound", size=12),
            compound="left",
            font=ctk.CTkFont(family=FONT_FAMILY_KM, size=10, weight="bold"),
            fg_color=SUCCESS_BG,
            hover_color="#065f46",
            border_width=1,
            border_color="#059669",
            text_color="#34d399",
            text_color_disabled=TEXT_DISABLED,
            width=86,
            height=34,
            corner_radius=8,
            command=self._preview_selected_voice_sample
        )
        self.btn_sample_std.grid(row=0, column=1)

        self.frame_clone_voice = ctk.CTkFrame(self.v_body, fg_color="transparent")
        self.frame_clone_voice.grid_columnconfigure(0, weight=1)

        clone_vals = self._get_cloned_voice_dropdown_values()
        self.combo_clone_voice = ctk.CTkComboBox(
            self.frame_clone_voice,
            values=clone_vals if clone_vals else ["មិនទាន់មានសំឡេង Clone"],
            font=ctk.CTkFont(family=FONT_FAMILY_KM, size=12),
            fg_color=BG_INPUT,
            border_color=BORDER_DEFAULT,
            button_color=BTN_DARK,
            button_hover_color=BTN_DARK_HOVER,
            text_color=TEXT_TITLE,
            height=34,
            command=self._on_clone_voice_selected
        )
        if clone_vals:
            self.combo_clone_voice.set(clone_vals[0])
        self.combo_clone_voice.grid(row=0, column=0, sticky="ew", padx=(0, 6))

        btn_quick_clone = ctk.CTkButton(
            self.frame_clone_voice,
            text=" Clone ថ្មី",
            image=IconRegistry.get_image("plus", size=12),
            compound="left",
            font=ctk.CTkFont(family=FONT_FAMILY_KM, size=11, weight="bold"),
            fg_color=ACCENT_PRIMARY,
            hover_color=ACCENT_HOVER,
            text_color="#ffffff",
            width=86,
            height=34,
            corner_radius=8,
            command=self._on_quick_upload_clone
        )
        btn_quick_clone.grid(row=0, column=1)

        self.combo_voice = self.combo_std_voice

        self.lbl_cloned_status = ctk.CTkLabel(
            self.v_body,
            text=" សំឡេងស្តង់ដារលឿន (Fast TTS - ០% GPU/VoxCPM)",
            image=IconRegistry.get_image("check", size=12),
            compound="left",
            font=ctk.CTkFont(family=FONT_FAMILY_KM, size=10),
            text_color="#34d399"
        )
        self.lbl_cloned_status.pack(anchor="w", padx=12, pady=(0, 6))

        ctk.CTkLabel(
            self.v_body,
            text="ទម្រង់សំឡេង (Narration Tone):",
            font=ctk.CTkFont(family=FONT_FAMILY_KM, size=11, weight="bold"),
            text_color=TEXT_MUTED
        ).pack(anchor="w", padx=12, pady=(0, 4))

        self.combo_tone = ctk.CTkComboBox(
            self.v_body,
            values=NARRATION_STYLES,
            font=ctk.CTkFont(family=FONT_FAMILY_KM, size=12),
            dropdown_font=ctk.CTkFont(family=FONT_FAMILY_KM, size=12),
            fg_color=BG_INPUT,
            border_color=BORDER_DEFAULT,
            button_color=BTN_DARK,
            button_hover_color=BTN_DARK_HOVER,
            text_color=TEXT_TITLE,
            state="readonly",
            height=34,
            command=self._on_tone_selected
        )
        self.combo_tone.set(NARRATION_STYLES[0])
        self.combo_tone.pack(fill="x", padx=12, pady=(0, 4))

        self.lbl_tone_hint = ctk.CTkLabel(
            self.v_body,
            text=get_tone_preset(NARRATION_STYLES[0]).get("hint_km", ""),
            font=ctk.CTkFont(family=FONT_FAMILY_KM, size=10),
            text_color=TEXT_MUTED,
            wraplength=360,
            justify="left",
            anchor="w"
        )
        self.lbl_tone_hint.pack(fill="x", padx=12, pady=(0, 10))

        # CARD 04: SUBTITLE & EXPORT SETTINGS SUMMARY + INLINE HARDSUB SWITCH
        self.var_burn_sub = tk.BooleanVar(value=bool(config_manager.get("studio_burn_sub", True)))
        self.var_export_srt = tk.BooleanVar(value=bool(config_manager.get("studio_export_srt", False)))
        self.var_sub_box = tk.BooleanVar(value=bool(config_manager.get("studio_sub_box", False)))
        self.var_karaoke_sub = tk.BooleanVar(value=bool(config_manager.get("studio_karaoke_sub", True)))
        self.combo_sub_color = tk.StringVar(value=str(config_manager.get("studio_sub_color", "ពណ៌លឿង (Yellow Highlight)")))
        self.combo_sub_size = tk.StringVar(value=str(config_manager.get("studio_sub_size", "មធ្យម (36px)")))
        self.combo_sub_pos = tk.StringVar(value=str(config_manager.get("studio_sub_pos", "ខាងក្រោម (Bottom)")))
        self.combo_vdo_quality = tk.StringVar(value=str(config_manager.get("studio_vdo_quality", "ច្បាស់ដើម (Original)")))
        self.combo_aspect_ratio = tk.StringVar(value=str(config_manager.get("studio_aspect_ratio", "រក្សាទំហំដើម (Original)")))
        self.combo_voice_boost = tk.StringVar(value=str(config_manager.get("studio_voice_boost", "ធម្មតា (100%)")))
        self.slider_bg_vol = tk.DoubleVar(value=float(config_manager.get("bg_audio_volume", 0.15)))

        edit_card = ctk.CTkFrame(self.left_pane, fg_color=BG_CARD_ELEVATED, border_width=1, border_color=BORDER_DEFAULT, corner_radius=14)
        edit_card.pack(fill="x", padx=8, pady=(0, 8))
        add_glass_sheen(edit_card, relwidth=0.84)
        bind_glass_hover(edit_card, normal_border=BORDER_DEFAULT, hover_border=BORDER_ACTIVE)

        s4_top = ctk.CTkFrame(edit_card, fg_color="transparent")
        s4_top.pack(fill="x", padx=12, pady=(8, 4))

        ctk.CTkLabel(
            s4_top,
            text=" 04 • កាត់ត & Subtitle ខ្មែរ",
            image=IconRegistry.get_image("subtitles", size=14),
            compound="left",
            font=ctk.CTkFont(family=FONT_FAMILY_KM, size=12, weight="bold"),
            text_color=TEXT_TITLE
        ).pack(side="left")

        self._card4_open = True
        self.btn_toggle_c4 = ctk.CTkButton(
            s4_top,
            text="លាក់",
            font=ctk.CTkFont(family=FONT_FAMILY_KM, size=10, weight="bold"),
            fg_color=BTN_DARK,
            hover_color=BTN_DARK_HOVER,
            text_color=TEXT_MUTED,
            width=48,
            height=22,
            corner_radius=7,
            command=lambda: self._toggle_card_section(4)
        )
        self.btn_toggle_c4.pack(side="right")

        self.s4_body = ctk.CTkFrame(edit_card, fg_color="transparent")
        self.s4_body.pack(fill="x", padx=12, pady=(0, 8))
        self.s4_body.grid_columnconfigure(0, weight=1)

        self.lbl_step4_summary = ctk.CTkLabel(
            self.s4_body,
            text="",
            font=ctk.CTkFont(family=FONT_FAMILY_KM, size=10),
            text_color=ACCENT_CYAN
        )
        self.lbl_step4_summary.grid(row=0, column=0, sticky="w", pady=(2, 0))
        self._refresh_step4_summary()

        s4_right = ctk.CTkFrame(self.s4_body, fg_color="transparent")
        s4_right.grid(row=0, column=1, sticky="e")

        ctk.CTkSwitch(
            s4_right,
            text="Hardsub",
            variable=self.var_burn_sub,
            font=ctk.CTkFont(family=FONT_FAMILY_UI, size=10, weight="bold"),
            text_color=TEXT_BODY,
            progress_color=SUCCESS,
            width=74,
            command=lambda: (self._refresh_step4_summary(), self._save_studio_prefs())
        ).pack(side="left", padx=(0, 8))

        ctk.CTkButton(
            s4_right,
            text=" សារ៉េលម្អិត",
            image=IconRegistry.get_image("settings", size=13),
            compound="left",
            font=ctk.CTkFont(family=FONT_FAMILY_KM, size=11, weight="bold"),
            fg_color=BTN_DARK,
            hover_color=BTN_DARK_HOVER,
            text_color=TEXT_TITLE,
            height=32,
            width=106,
            corner_radius=8,
            command=self._open_video_settings_modal
        ).pack(side="left")

        # EXPORT COMPLETE RESULT QUICK BAR (Appears automatically once exported video exists)
        self.export_result_card = ctk.CTkFrame(
            self.left_pane,
            fg_color=SUCCESS_BG,
            border_width=1,
            border_color=SUCCESS,
            corner_radius=10
        )
        self.export_result_card.grid_columnconfigure(0, weight=1)
        self.export_result_card.grid_columnconfigure(1, weight=1)

        ctk.CTkLabel(
            self.export_result_card,
            text=" វីដេអូសម្រេចរួចរាល់ (Export Ready)",
            image=IconRegistry.get_image("check", size=14),
            compound="left",
            font=ctk.CTkFont(family=FONT_FAMILY_KM, size=12, weight="bold"),
            text_color="#6ee7b7"
        ).grid(row=0, column=0, columnspan=2, sticky="w", padx=12, pady=(8, 4))

        ctk.CTkButton(
            self.export_result_card,
            text=" ចាក់មើលវីដេអូលទ្ធផល",
            image=IconRegistry.get_image("play_light", size=13),
            compound="left",
            font=ctk.CTkFont(family=FONT_FAMILY_KM, size=11, weight="bold"),
            fg_color=SUCCESS,
            hover_color=SUCCESS_HOVER,
            text_color="#ffffff",
            height=34,
            corner_radius=8,
            command=self._play_output_video
        ).grid(row=1, column=0, sticky="ew", padx=(12, 6), pady=(0, 10))

        ctk.CTkButton(
            self.export_result_card,
            text=" បើកទីតាំង Folder",
            image=IconRegistry.get_image("folder", size=14),
            compound="left",
            font=ctk.CTkFont(family=FONT_FAMILY_KM, size=11, weight="bold"),
            fg_color="#065f46",
            hover_color="#047857",
            text_color="#ecfdf5",
            height=34,
            corner_radius=8,
            command=self._open_output_folder
        ).grid(row=1, column=1, sticky="ew", padx=(0, 12), pady=(0, 10))

    def _save_studio_prefs(self):
        """Persist Studio Step 3 (voice/tone) & Step 4 (subtitles/quality/ducking) so settings survive restart."""
        try:
            prefs = {
                "studio_voice_mode": self.seg_voice_mode.get() if hasattr(self, "seg_voice_mode") else "សំឡេងស្តង់ដារ (ពិសិដ្ឋ & ស្រីមុំ)",
                "studio_std_voice": self.combo_std_voice.get() if hasattr(self, "combo_std_voice") else "ពិសិដ្ឋ (Piseth - ប្រុស)",
                "studio_clone_voice": self.combo_clone_voice.get() if hasattr(self, "combo_clone_voice") else "",
                "studio_tone": self.combo_tone.get() if hasattr(self, "combo_tone") else NARRATION_STYLES[0],
                "studio_burn_sub": bool(self.var_burn_sub.get()),
                "studio_export_srt": bool(self.var_export_srt.get()),
                "studio_sub_box": bool(self.var_sub_box.get()),
                "studio_karaoke_sub": bool(self.var_karaoke_sub.get()),
                "studio_sub_color": self.combo_sub_color.get(),
                "studio_sub_size": self.combo_sub_size.get(),
                "studio_sub_pos": self.combo_sub_pos.get(),
                "studio_vdo_quality": self.combo_vdo_quality.get(),
                "studio_aspect_ratio": self.combo_aspect_ratio.get(),
                "studio_voice_boost": self.combo_voice_boost.get(),
                "bg_audio_volume": round(float(self.slider_bg_vol.get()), 2),
                "studio_monitor_expanded": bool(getattr(self, "_monitor_expanded", False)),
                "studio_goal_height": int(getattr(self, "_goal_height", 116)),
                "studio_card2_open": bool(getattr(self, "_card2_open", True)),
                "studio_card3_open": bool(getattr(self, "_card3_open", True)),
                "studio_card4_open": bool(getattr(self, "_card4_open", True)),
            }
            config_manager.config.update(prefs)
            prev_job = getattr(self, "_prefs_save_job", None)
            if prev_job is not None:
                try:
                    self.after_cancel(prev_job)
                except Exception:
                    pass
            self._prefs_save_job = self.after(150, lambda: config_manager.save())
        except Exception:
            pass

    def _toggle_monitor_size(self, save: bool = True):
        """Expand or shrink Option 01 (Video Monitor) smoothly."""
        self._monitor_expanded = not getattr(self, "_monitor_expanded", False)
        new_h = 372 if self._monitor_expanded else 228
        def _apply():
            self.video_dropzone.configure(height=new_h)
            if hasattr(self, "btn_expand_monitor"):
                self.btn_expand_monitor.configure(
                    text="បង្រួម" if self._monitor_expanded else "ពង្រីក"
                )
        atomic_ui_update(self, _apply)
        self.after(35, lambda: refresh_scroll_region(self.left_pane))
        if self.vcap is not None and self.vcap.isOpened() and not self.v_is_playing:
            try:
                cur_sec = float(self.vdo_slider.get())
                self.after(50, lambda s=cur_sec: self._seek_and_render_frame(s))
            except Exception:
                pass
        if save:
            self._save_studio_prefs()

    def _toggle_card_section(self, card_num: int, save: bool = True):
        """Collapse or expand Option 02, 03, or 04 cleanly and refresh scrollregion."""
        mapping = {
            2: ("_card2_open", "s2_body", "btn_toggle_c2"),
            3: ("_card3_open", "v_body", "btn_toggle_c3"),
            4: ("_card4_open", "s4_body", "btn_toggle_c4"),
        }
        if card_num not in mapping:
            return
        flag_attr, body_attr, btn_attr = mapping[card_num]
        is_open = not getattr(self, flag_attr, True)
        setattr(self, flag_attr, is_open)
        body = getattr(self, body_attr, None)
        btn = getattr(self, btn_attr, None)
        def _apply():
            if body is not None:
                if is_open:
                    if card_num == 4:
                        body.pack(fill="x", padx=12, pady=(0, 8))
                    else:
                        body.pack(fill="x")
                else:
                    body.pack_forget()
            if btn is not None:
                btn.configure(
                    text="លាក់" if is_open else "បើក",
                    text_color=TEXT_MUTED if is_open else ACCENT_CYAN
                )
        atomic_ui_update(self, _apply)
        self.after(30, lambda: refresh_scroll_region(self.left_pane))
        if save:
            self._save_studio_prefs()

    def _restore_studio_prefs(self):
        """Restore saved Studio pane ratio, voice, tone, and Step 4 settings on startup."""
        try:
            saved_pane = config_manager.get("studio_pane_mode", "balance")
            if saved_pane == "video":
                self._update_layout_button_styles("video")
                self.grid_columnconfigure(0, weight=60, uniform="studio_col")
                self.grid_columnconfigure(2, weight=40, uniform="studio_col")
                self.current_col_weights = (60, 40)
            elif saved_pane == "script":
                self._update_layout_button_styles("script")
                self.grid_columnconfigure(0, weight=45, uniform="studio_col")
                self.grid_columnconfigure(2, weight=55, uniform="studio_col")
                self.current_col_weights = (45, 55)

            saved_tone = config_manager.get("studio_tone", "")
            if saved_tone and saved_tone in NARRATION_STYLES and hasattr(self, "combo_tone"):
                self.combo_tone.set(saved_tone)
                self.lbl_tone_hint.configure(text=get_tone_preset(saved_tone).get("hint_km", ""))

            saved_std = config_manager.get("studio_std_voice", "")
            if saved_std in ("ពិសិដ្ឋ (Piseth - ប្រុស)", "ស្រីមុំ (Sreymom - ស្រី)") and hasattr(self, "combo_std_voice"):
                self.combo_std_voice.set(saved_std)

            saved_clone = config_manager.get("studio_clone_voice", "")
            if saved_clone and hasattr(self, "combo_clone_voice") and saved_clone in self.combo_clone_voice._values:
                self.combo_clone_voice.set(saved_clone)

            saved_vmode = config_manager.get("studio_voice_mode", "")
            if saved_vmode and ("Clone" in saved_vmode or "ស្តង់ដារ" in saved_vmode) and hasattr(self, "seg_voice_mode"):
                self.seg_voice_mode.set(saved_vmode)
                if "Clone" in saved_vmode:
                    self.frame_std_voice.pack_forget()
                    self.frame_clone_voice.pack(fill="x", padx=12, pady=(0, 6))
                    self.combo_voice = self.combo_clone_voice
                    self._refresh_clone_label()
            self._refresh_step4_summary()

            if bool(config_manager.get("studio_monitor_expanded", False)) and not getattr(self, "_monitor_expanded", False):
                self._toggle_monitor_size(save=False)
            saved_goal_h = config_manager.get("studio_goal_height", 116)
            if isinstance(saved_goal_h, (int, float)) and 75 <= int(saved_goal_h) <= 380:
                self._set_goal_height(int(saved_goal_h), save=False)
            for c_num, key in ((2, "studio_card2_open"), (3, "studio_card3_open"), (4, "studio_card4_open")):
                if not bool(config_manager.get(key, True)):
                    self._toggle_card_section(c_num, save=False)
        except Exception:
            pass

    def _apply_goal_chip(self, template_text: str):
        cur = self.txt_goal.get("1.0", "end-1c").strip()
        self.txt_goal.delete("1.0", "end")
        self.txt_goal.insert("1.0", template_text if not cur else f"{cur} — {template_text}")

    def _set_goal_height(self, height_px: int, save: bool = True):
        """Apply constrained height (75-380px) to Topic & Goal textbox with coalesced scroll refresh."""
        clamped = max(75, min(380, int(height_px)))
        if clamped != getattr(self, "_goal_height", None):
            self._goal_height = clamped
            self.txt_goal.configure(height=clamped)
        is_exp = clamped >= 180
        if is_exp != getattr(self, "_goal_expanded", None):
            self._goal_expanded = is_exp
            if hasattr(self, "btn_expand_goal"):
                self.btn_expand_goal.configure(
                    text="បង្រួម" if is_exp else "ពង្រីក",
                    fg_color=ACCENT_PRIMARY if is_exp else BTN_DARK,
                    text_color="#ffffff" if is_exp else ACCENT_CYAN,
                )
        prev_job = getattr(self, "_goal_scroll_job", None)
        if prev_job is not None:
            try:
                self.after_cancel(prev_job)
            except Exception:
                pass
        self._goal_scroll_job = self.after(28, lambda: refresh_scroll_region(self.left_pane))
        if save:
            self._save_studio_prefs()

    def _on_goal_drag_start(self, event):
        self._goal_drag_state = {
            "y": event.y_root,
            "h": int(getattr(self, "_goal_height", self.txt_goal.cget("height") or 116)),
        }
        self._goal_drag_pending_h = self._goal_drag_state["h"]

    def _on_goal_drag_move(self, event):
        dy = event.y_root - self._goal_drag_state.get("y", event.y_root)
        self._goal_drag_pending_h = self._goal_drag_state.get("h", 116) + dy
        if getattr(self, "_goal_drag_job", None) is None:
            def _flush():
                self._goal_drag_job = None
                if self.winfo_exists():
                    self._set_goal_height(self._goal_drag_pending_h, save=False)
            self._goal_drag_job = self.after(16, _flush)

    def _on_goal_drag_end(self, _event):
        job = getattr(self, "_goal_drag_job", None)
        if job is not None:
            try:
                self.after_cancel(job)
            except Exception:
                pass
            self._goal_drag_job = None
        if hasattr(self, "_goal_drag_pending_h"):
            self._set_goal_height(self._goal_drag_pending_h, save=True)
        else:
            self._save_studio_prefs()

    def _toggle_goal_expand(self):
        if not getattr(self, "_card2_open", True):
            self._toggle_card_section(2)
        target_h = 116 if getattr(self, "_goal_expanded", False) else 240
        self._set_goal_height(target_h, save=True)

    def _preview_selected_voice_sample(self):
        v_label, gender = self._get_active_voice_context()
        if gender == "female":
            sample = "សួស្ដីមិត្តៗទាំងអស់គ្នា នាងខ្ញុំស្រីមុំរួចរាល់ក្នុងការអត្ថាធិប្បាយវីដេអូជូនអ្នកហើយចាស!"
        else:
            sample = "សួស្ដីបងប្អូនទាំងអស់គ្នា ខ្ញុំបាទពិសិដ្ឋរួចរាល់ក្នុងការអត្ថាធិប្បាយវីដេអូជូនអ្នកហើយ!"
        self._preview_segment_voice(sample)

    def _refresh_step4_summary(self):
        if not hasattr(self, "lbl_step4_summary"):
            return
        sub_s = "Hardsub បើក" if self.var_burn_sub.get() else "Hardsub បិទ"
        asp_raw = self.combo_aspect_ratio.get() if hasattr(self, "combo_aspect_ratio") else ""
        asp_s = "9:16" if "9:16" in asp_raw else ("16:9" if "16:9" in asp_raw else self.combo_vdo_quality.get().split("(")[0].strip())
        duck_pct = int(round(float(self.slider_bg_vol.get()) * 100))
        hw_tag = "Auto GPU" if str(config_manager.get("hw_accel", "auto")).lower() != "cpu" else "CPU"
        self.lbl_step4_summary.configure(text=f"{sub_s} | {asp_s} | ដើម {duck_pct}% | {hw_tag}")

    # ==========================================================
    # 3. RIGHT PANE: ULTRA-SMOOTH O(1) TIMELINE & EDITOR WORKSTATION
    # ==========================================================
    def _build_right_script_pane(self):
        self.right_pane = ctk.CTkFrame(
            self,
            fg_color=BG_CARD,
            border_width=1,
            border_color=BORDER_DEFAULT,
            corner_radius=18,
        )
        self.right_pane.grid(row=1, column=2, sticky="nsew", padx=(0, 4), pady=(0, 6))
        self.right_pane.grid_rowconfigure(2, weight=1)
        self.right_pane.grid_columnconfigure(0, weight=1)

        head_row = ctk.CTkFrame(self.right_pane, fg_color="transparent")
        head_row.grid(row=0, column=0, sticky="ew", padx=14, pady=(10, 6))
        head_row.grid_columnconfigure(0, weight=1)

        title_left = ctk.CTkFrame(head_row, fg_color="transparent")
        title_left.grid(row=0, column=0, sticky="w")

        ctk.CTkLabel(
            title_left,
            text=" ស្គ្រីប",
            image=IconRegistry.get_image("subtitles", size=15),
            compound="left",
            font=ctk.CTkFont(family=FONT_FAMILY_KM, size=13, weight="bold"),
            text_color=TEXT_TITLE
        ).pack(side="left", padx=(0, 8))

        self.lbl_seg_badge = ctk.CTkLabel(
            title_left,
            text="0 ឃ្លា",
            font=ctk.CTkFont(family=FONT_FAMILY_KM, size=10, weight="bold"),
            fg_color=SUCCESS_BG,
            text_color=SUCCESS if is_light_hex(BG_ROOT) else "#34d399",
            corner_radius=8,
            padx=7,
            pady=2
        )
        self.lbl_seg_badge.pack(side="left", padx=(0, 7))

        self.lbl_pacing_info = ctk.CTkLabel(
            title_left,
            text="0 ពាក្យ",
            font=ctk.CTkFont(family=FONT_FAMILY_KM, size=10, weight="bold"),
            text_color=TEXT_MUTED
        )
        self.lbl_pacing_info.pack(side="left")

        right_tools = ctk.CTkFrame(head_row, fg_color="transparent")
        right_tools.grid(row=0, column=1, sticky="e")

        self.btn_auto_fit = ctk.CTkButton(
            right_tools,
            text=" តម្រៀប",
            image=IconRegistry.get_image("refresh", size=11),
            compound="left",
            font=ctk.CTkFont(family=FONT_FAMILY_KM, size=10, weight="bold"),
            fg_color=BTN_DARK,
            hover_color=BTN_DARK_HOVER,
            text_color=ACCENT_CYAN,
            height=28,
            width=76,
            corner_radius=7,
            command=self._auto_fit_segment_timings
        )
        self.btn_auto_fit.pack(side="left", padx=(0, 5))

        self.btn_add_segment = ctk.CTkButton(
            right_tools,
            text=" បន្ថែម",
            image=IconRegistry.get_image("plus", size=12),
            compound="left",
            font=ctk.CTkFont(family=FONT_FAMILY_KM, size=10, weight="bold"),
            fg_color=BTN_DARK,
            hover_color=BTN_DARK_HOVER,
            text_color=TEXT_TITLE,
            height=28,
            width=72,
            corner_radius=7,
            command=self._add_segment
        )
        self.btn_add_segment.pack(side="left", padx=(0, 5))

        font_box = ctk.CTkFrame(right_tools, fg_color=BG_INPUT, corner_radius=7, border_width=1, border_color=BORDER_DEFAULT)
        font_box.pack(side="left")

        ctk.CTkButton(
            font_box, text="A-", width=28, height=26, fg_color="transparent",
            font=ctk.CTkFont(family=FONT_FAMILY_UI, size=10, weight="bold"),
            hover_color=BTN_DARK_HOVER, text_color=TEXT_BODY, command=self._font_decrease
        ).pack(side="left")

        self.lbl_font_size = ctk.CTkLabel(
            font_box, text="13px", font=ctk.CTkFont(family=FONT_FAMILY_MONO, size=10, weight="bold"),
            text_color=ACCENT_CYAN, width=34
        )
        self.lbl_font_size.pack(side="left")

        ctk.CTkButton(
            font_box, text="A+", width=28, height=26, fg_color="transparent",
            font=ctk.CTkFont(family=FONT_FAMILY_UI, size=10, weight="bold"),
            hover_color=BTN_DARK_HOVER, text_color=TEXT_BODY, command=self._font_increase
        ).pack(side="left")

        table_hdr = ctk.CTkFrame(self.right_pane, height=32, fg_color=BG_CARD_ELEVATED, corner_radius=8)
        table_hdr.grid(row=1, column=0, sticky="ew", padx=12, pady=(0, 4))
        table_hdr.grid_columnconfigure(0, weight=0, minsize=34)
        table_hdr.grid_columnconfigure(1, weight=0, minsize=94)
        table_hdr.grid_columnconfigure(2, weight=1)
        table_hdr.grid_columnconfigure(3, weight=0, minsize=68)

        ctk.CTkLabel(table_hdr, text="#", font=ctk.CTkFont(family=FONT_FAMILY_MONO, size=10, weight="bold"), text_color=TEXT_CAPTION, width=34).grid(row=0, column=0, padx=2, pady=4)
        ctk.CTkLabel(table_hdr, text="ម៉ោងវីដេអូ", font=ctk.CTkFont(family=FONT_FAMILY_KM, size=10, weight="bold"), text_color=TEXT_MUTED, width=94).grid(row=0, column=1, padx=2, pady=4)
        ctk.CTkLabel(table_hdr, text="អត្ថបទអត្ថាធិប្បាយ (ចុចជ្រើសរើសដើម្បីកែសម្រួល)", font=ctk.CTkFont(family=FONT_FAMILY_KM, size=10, weight="bold"), text_color=TEXT_MUTED, anchor="w").grid(row=0, column=2, sticky="ew", padx=6, pady=4)
        ctk.CTkLabel(table_hdr, text="ស្តាប់", font=ctk.CTkFont(family=FONT_FAMILY_KM, size=10, weight="bold"), text_color=TEXT_MUTED, width=68).grid(row=0, column=3, padx=2, pady=4)

        self.segments_scroll = ctk.CTkScrollableFrame(
            self.right_pane,
            fg_color=BG_INPUT,
            border_width=1,
            border_color=BORDER_SUBTLE,
            corner_radius=10,
        )
        self.segments_scroll.grid(row=2, column=0, sticky="nsew", padx=12, pady=(0, 4))
        self.segments_scroll.grid_columnconfigure(0, weight=1)

        self._render_empty_timeline_card()

        self.txt_full_script = ctk.CTkTextbox(
            self.right_pane,
            height=1,
            fg_color=BG_INPUT,
            border_width=0,
            text_color=TEXT_TITLE,
            font=ctk.CTkFont(family=FONT_FAMILY_KM, size=12)
        )

        # Dedicated Active Segment Liquid Glass Editor Dock
        self.editor_card = ctk.CTkFrame(
            self.right_pane,
            fg_color=BG_CARD_ELEVATED,
            border_width=1,
            border_color=BORDER_ACTIVE,
            corner_radius=14
        )
        self.editor_card.grid(row=3, column=0, sticky="ew", padx=12, pady=(2, 6))
        self.editor_card.grid_columnconfigure(0, weight=1)
        add_glass_sheen(self.editor_card, relwidth=0.86)

        ed_head = ctk.CTkFrame(self.editor_card, fg_color="transparent")
        ed_head.pack(fill="x", padx=12, pady=(7, 4))
        ed_head.grid_columnconfigure(0, weight=1)

        ed_head_left = ctk.CTkFrame(ed_head, fg_color="transparent")
        ed_head_left.grid(row=0, column=0, sticky="w")

        self.lbl_editor_title = ctk.CTkLabel(
            ed_head_left,
            text="ឃ្លា #1",
            font=ctk.CTkFont(family=FONT_FAMILY_KM, size=11, weight="bold"),
            fg_color=ACCENT_CYAN_BG,
            text_color=ACCENT_CYAN,
            corner_radius=8,
            padx=8,
            pady=2
        )
        self.lbl_editor_title.pack(side="left", padx=(0, 8))

        self.entry_seg_start = ctk.CTkEntry(
            ed_head_left, width=70, height=24, fg_color=BG_INPUT,
            border_color=BORDER_DEFAULT, text_color=ACCENT_CYAN,
            font=ctk.CTkFont(family=FONT_FAMILY_MONO, size=10, weight="bold"),
            justify="center"
        )
        self.entry_seg_start.pack(side="left")
        self.entry_seg_start.bind("<FocusOut>", lambda e: self._on_segment_timecode_changed())
        self.entry_seg_start.bind("<Return>", lambda e: self._on_segment_timecode_changed())

        ctk.CTkLabel(ed_head_left, text="→", text_color=TEXT_MUTED, font=ctk.CTkFont(size=11)).pack(side="left", padx=4)

        self.entry_seg_end = ctk.CTkEntry(
            ed_head_left, width=70, height=24, fg_color=BG_INPUT,
            border_color=BORDER_DEFAULT, text_color=ACCENT_CYAN,
            font=ctk.CTkFont(family=FONT_FAMILY_MONO, size=10, weight="bold"),
            justify="center"
        )
        self.entry_seg_end.pack(side="left", padx=(0, 8))
        self.entry_seg_end.bind("<FocusOut>", lambda e: self._on_segment_timecode_changed())
        self.entry_seg_end.bind("<Return>", lambda e: self._on_segment_timecode_changed())

        self.lbl_editor_voice = ctk.CTkLabel(
            ed_head_left,
            text="ពិសិដ្ឋ",
            font=ctk.CTkFont(family=FONT_FAMILY_KM, size=10, weight="bold"),
            fg_color=SUCCESS_BG,
            text_color=SUCCESS if is_light_hex(BG_ROOT) else "#34d399",
            corner_radius=6,
            padx=8,
            pady=2
        )
        self.lbl_editor_voice.pack(side="left")

        ed_nav = ctk.CTkFrame(ed_head, fg_color="transparent")
        ed_nav.grid(row=0, column=1, sticky="e")

        self.btn_editor_prev = ctk.CTkButton(
            ed_nav,
            text="",
            image=IconRegistry.get_image("chevron_left", size=12),
            fg_color=BTN_DARK,
            hover_color=BTN_DARK_HOVER,
            width=28,
            height=26,
            corner_radius=6,
            command=self._prev_segment
        )
        self.btn_editor_prev.pack(side="left", padx=(0, 4))

        self.btn_editor_next = ctk.CTkButton(
            ed_nav,
            text="",
            image=IconRegistry.get_image("chevron_right", size=12),
            fg_color=BTN_DARK,
            hover_color=BTN_DARK_HOVER,
            width=28,
            height=26,
            corner_radius=6,
            command=self._next_segment
        )
        self.btn_editor_next.pack(side="left")

        ed_body = ctk.CTkFrame(self.editor_card, fg_color="transparent")
        ed_body.pack(fill="x", padx=12, pady=(0, 8))
        ed_body.grid_columnconfigure(0, weight=1)

        self.txt_active_segment = ctk.CTkTextbox(
            ed_body,
            fg_color=BG_INPUT,
            border_color=BORDER_DEFAULT,
            border_width=1,
            text_color=TEXT_TITLE,
            font=ctk.CTkFont(family=FONT_FAMILY_KM, size=13),
            height=64,
            wrap="word",
            corner_radius=8,
            activate_scrollbars=True
        )
        self.txt_active_segment.grid(row=0, column=0, sticky="ew", padx=(0, 8))
        enable_khmer_typing(self.txt_active_segment)
        self.txt_active_segment.bind("<KeyRelease>", self._on_active_segment_text_changed)

        ed_actions = ctk.CTkFrame(ed_body, fg_color="transparent")
        ed_actions.grid(row=0, column=1, sticky="ns")

        self.btn_editor_play = ctk.CTkButton(
            ed_actions,
            text=" ស្តាប់",
            image=IconRegistry.get_image("sound_light", size=13),
            compound="left",
            font=ctk.CTkFont(family=FONT_FAMILY_KM, size=11, weight="bold"),
            fg_color="#059669",
            hover_color="#047857",
            text_color="#ffffff",
            text_color_disabled=TEXT_DISABLED,
            width=82,
            height=30,
            corner_radius=7,
            command=self._preview_active_segment
        )
        self.btn_editor_play.pack(pady=(0, 5))

        act_sub = ctk.CTkFrame(ed_actions, fg_color="transparent")
        act_sub.pack()

        self.btn_editor_copy = ctk.CTkButton(
            act_sub,
            text="",
            image=IconRegistry.get_image("copy", size=13),
            fg_color=BTN_DARK,
            hover_color=BTN_DARK_HOVER,
            width=38,
            height=28,
            corner_radius=7,
            command=self._copy_active_segment
        )
        self.btn_editor_copy.pack(side="left", padx=(0, 6))

        self.btn_editor_del = ctk.CTkButton(
            act_sub,
            text="",
            image=IconRegistry.get_image("trash", size=13),
            fg_color=BTN_DARK,
            hover_color="#7f1d1d",
            width=38,
            height=28,
            corner_radius=7,
            command=self._delete_active_segment
        )
        self.btn_editor_del.pack(side="left")

        self.editor_card.grid_remove()

        # High-Contrast Workflow Action Bar
        self.bot_bar = ctk.CTkFrame(self.right_pane, fg_color="transparent")
        self.bot_bar.grid(row=4, column=0, sticky="ew", padx=12, pady=(2, 6))
        self.bot_bar.grid_columnconfigure(0, weight=1)

        self.btn_main_action = ctk.CTkButton(
            self.bot_bar,
            text=" 1. បង្កើត Script អត្ថាធិប្បាយ (Generate Script)",
            image=IconRegistry.get_image("sparkles_light", size=17),
            compound="left",
            font=ctk.CTkFont(family=FONT_FAMILY_KM, size=13, weight="bold"),
            fg_color=ACCENT_PRIMARY,
            hover_color=ACCENT_HOVER,
            border_width=1,
            border_color=BORDER_ACTIVE,
            text_color="#ffffff",
            text_color_disabled=TEXT_DISABLED,
            height=44,
            corner_radius=14,
            command=self._on_main_action_click
        )
        self.btn_main_action.grid(row=0, column=0, sticky="ew")

        self.btn_regenerate_script = ctk.CTkButton(
            self.bot_bar,
            text=" បង្កើតថ្មី",
            image=IconRegistry.get_image("refresh_light", size=13),
            compound="left",
            font=ctk.CTkFont(family=FONT_FAMILY_KM, size=11, weight="bold"),
            fg_color=BTN_DARK,
            hover_color=BTN_DARK_HOVER,
            border_width=1,
            border_color=BORDER_DEFAULT,
            text_color=TEXT_BODY,
            text_color_disabled=TEXT_DISABLED,
            width=114,
            height=44,
            corner_radius=14,
            command=self._start_script_only
        )

        # Sleek Integrated Liquid Glass Progress & Status Strip
        self.loading_frame = ctk.CTkFrame(
            self.right_pane,
            fg_color=BG_INPUT,
            border_width=1,
            border_color=BORDER_DEFAULT,
            corner_radius=12
        )
        self.loading_frame.grid(row=5, column=0, sticky="ew", padx=12, pady=(0, 10))

        loading_inner = ctk.CTkFrame(self.loading_frame, fg_color="transparent")
        loading_inner.pack(fill="x", padx=12, pady=7)

        status_top_row = ctk.CTkFrame(loading_inner, fg_color="transparent")
        status_top_row.pack(fill="x", pady=(0, 5))

        self.btn_cancel = ctk.CTkButton(
            status_top_row,
            text=" បោះបង់",
            image=IconRegistry.get_image("stop", size=12),
            compound="left",
            font=ctk.CTkFont(family=FONT_FAMILY_KM, size=10, weight="bold"),
            fg_color=DANGER,
            hover_color=DANGER_HOVER,
            text_color="#ffffff",
            width=84,
            height=24,
            corner_radius=6,
            command=self._on_cancel_clicked
        )

        self.lbl_percentage = ctk.CTkLabel(
            status_top_row,
            text="0%",
            font=ctk.CTkFont(family=FONT_FAMILY_MONO, size=11, weight="bold"),
            text_color=ACCENT_CYAN,
            anchor="e"
        )
        self.lbl_percentage.pack(side="right", padx=(6, 0))

        self.lbl_loading_status = ctk.CTkLabel(
            status_top_row,
            text="ប្រព័ន្ធរួចរាល់សម្រាប់ដំណើរការ (Ready)",
            font=ctk.CTkFont(family=FONT_FAMILY_KM, size=11),
            text_color=TEXT_MUTED,
            anchor="w"
        )
        self.lbl_loading_status.pack(side="left", fill="x", expand=True)

        self.progress_bar = ctk.CTkProgressBar(
            loading_inner,
            mode="determinate",
            height=6,
            corner_radius=3,
            fg_color="#12294a",
            progress_color=COLOR_CAPCUT_PURPLE
        )
        self.progress_bar.pack(fill="x")
        self.progress_bar.set(0)

    def _render_empty_timeline_card(self):
        empty_wrap = ctk.CTkFrame(self.segments_scroll, fg_color="transparent")
        empty_wrap.pack(fill="x", padx=14, pady=42)

        ctk.CTkLabel(
            empty_wrap,
            text="",
            image=get_glass_orb("sparkles", size=48, tint="indigo", icon_size=24)
        ).pack(pady=(0, 8))

        self.empty_label = ctk.CTkLabel(
            empty_wrap,
            text="មិនទាន់មាន Script អត្ថាធិប្បាយនៅឡើយ\n១. បញ្ចូលវីដេអូខាងឆ្វេង  →  ២. ចុច [ 1. បង្កើត Script ]\nឬចុច [ + បន្ថែមឃ្លា ] ដើម្បីបង្កើតដោយផ្ទាល់ដៃ",
            font=ctk.CTkFont(family=FONT_FAMILY_KM, size=12),
            text_color=TEXT_MUTED,
            justify="center",
            wraplength=420
        )
        self.empty_label.pack()

    # ==========================================================
    # 4. BOTTOM CONSOLE DRAWER
    # ==========================================================
    def _build_bottom_console(self):
        self._console_visible = False
        self.console_frame = ctk.CTkFrame(self, fg_color="transparent")
        self.console_frame.grid(row=2, column=0, columnspan=3, sticky="ew", padx=4, pady=(0, 2))

        self.log_viewer = LogViewer(self.console_frame, height=104)
        self.log_viewer.pack(fill="x")
        self.log_viewer.append_log("ស្ទូឌីយោផលិតវីដេអូខ្មែររួចរាល់។ សូមបញ្ចូលវីដេអូដើម្បីចាប់ផ្ដើម!", "INFO")
        self.console_frame.grid_remove()

    def _show_export_result_card(self):
        if hasattr(self, "export_result_card"):
            if self.final_video_path and os.path.exists(self.final_video_path):
                try:
                    self.export_result_card.pack(fill="x", padx=8, pady=(0, 10))
                except Exception:
                    pass
            else:
                try:
                    self.export_result_card.pack_forget()
                except Exception:
                    pass
            self.after(30, lambda: refresh_scroll_region(self.left_pane))

    def _reset_script_and_progress(self, clear_goal: bool = False):
        """Clear generated script/export state and reset action and progress controls."""
        self.final_video_path = ""
        self.segments_data = []
        self.active_segment_index = 0
        self._show_export_result_card()
        if clear_goal:
            try:
                self.txt_goal.delete("1.0", "end")
            except Exception:
                pass
        try:
            self.txt_full_script.delete("1.0", "end")
        except Exception:
            pass
        self._render_segments_ui()
        self._update_action_mode("script")
        self.cancel_requested = False
        try:
            self.btn_cancel.pack_forget()
        except Exception:
            pass
        try:
            self.progress_bar.stop()
            self.progress_bar.set(0)
            self.lbl_percentage.configure(text="0%", text_color=ACCENT_CYAN)
            self.lbl_loading_status.configure(text="ប្រព័ន្ធរួចរាល់សម្រាប់ដំណើរការ (Ready)", text_color=TEXT_MUTED)
        except Exception:
            pass

    def reset_project(self):
        self.stop_all_media()
        if self.vcap:
            try:
                self.vcap.release()
            except Exception:
                pass
            self.vcap = None
        self.active_player_video = ""
        self.selected_video_path = ""
        try:
            self.entry_video_title.delete(0, "end")
            self.combo_category.set("General")
        except Exception:
            pass
        try:
            self.dz_preview_box.place_forget()
            self.dz_empty_box.place(relx=0.5, rely=0.5, anchor="center")
            self.lbl_dz_icon.configure(image=IconRegistry.get_image("upload", size=36))
            self.lbl_dz_title.configure(text="ចុចទីនេះដើម្បីបញ្ចូលវីដេអូ (Import Video)", text_color=TEXT_TITLE)
            self.lbl_dz_sub.configure(text="MP4, MOV, MKV, WebM, AVI • ចុច Space ដើម្បីចាក់/ផ្អាក")
            self.btn_browse_video.configure(state="normal", text=" ជ្រើសរើសវីដេអូ")
        except Exception:
            pass
        self.lbl_video_meta.configure(text="មិនទាន់មានវីដេអូ", text_color=TEXT_MUTED)
        self._reset_script_and_progress(clear_goal=True)
        self.log_viewer.append_log("បានចាប់ផ្តើមគម្រោងថ្មី (New Project Ready)", "INFO")

    def load_project_data(self, proj_dict: dict):
        """Restores a project from Library/History with video, title, category, goal, tone, and segments."""
        try:
            self.stop_all_media()
            v_path = proj_dict.get("video_path", "")
            if v_path and os.path.exists(v_path):
                self.selected_video_path = v_path
                sz = os.path.getsize(v_path)
                meta = probe_video(v_path)
                sz_str = format_file_size(sz)
                res_str = meta.get("resolution", "1080p")
                self._load_video_preview(v_path)
                vname = Path(v_path).name
                short_name = (vname[:20] + "...") if len(vname) > 23 else vname
                self.lbl_video_meta.configure(text=f"{short_name} • {sz_str} • {res_str}", text_color=ACCENT_CYAN)

            title = proj_dict.get("title", "")
            if hasattr(self, "entry_title"):
                self.entry_title.delete(0, "end")
                if title:
                    self.entry_title.insert(0, title)

            cat = proj_dict.get("category", "General")
            if hasattr(self, "combo_category") and cat in STUDIO_CATEGORIES:
                self.combo_category.set(cat)

            goal = proj_dict.get("goal", "")
            if hasattr(self, "txt_goal"):
                self.txt_goal.delete("1.0", "end")
                if goal:
                    self.txt_goal.insert("1.0", goal)

            tone = proj_dict.get("tone", "")
            if tone and hasattr(self, "combo_tone"):
                try:
                    self.combo_tone.set(tone)
                    self._on_tone_selected(tone)
                except Exception:
                    pass

            voice = proj_dict.get("voice", "")
            if voice:
                try:
                    if "Clone" in voice:
                        if hasattr(self, "seg_voice_mode"):
                            self.seg_voice_mode.set("សំឡេង Clone ផ្ទាល់ខ្លួន")
                            self._on_voice_mode_changed("សំឡេង Clone ផ្ទាល់ខ្លួន")
                        if hasattr(self, "combo_clone_voice"):
                            for v in self.combo_clone_voice._values:
                                if voice in v or v in voice:
                                    self.combo_clone_voice.set(v)
                                    break
                    else:
                        if hasattr(self, "seg_voice_mode"):
                            self.seg_voice_mode.set("សំឡេងស្តង់ដារ (ពិសិដ្ឋ & ស្រីមុំ)")
                            self._on_voice_mode_changed("សំឡេងស្តង់ដារ (ពិសិដ្ឋ & ស្រីមុំ)")
                        if hasattr(self, "combo_std_voice"):
                            if "ស្រីមុំ" in voice or "sreymom" in voice.lower():
                                self.combo_std_voice.set("ស្រីមុំ (Sreymom - ស្រី)")
                            else:
                                self.combo_std_voice.set("ពិសិដ្ឋ (Piseth - ប្រុស)")
                except Exception:
                    pass

            segments = proj_dict.get("segments", [])
            if segments:
                self.segments_data = [dict(s) for s in segments]
                self._render_segments_ui()
                self._update_action_mode("download")
            else:
                self.segments_data = []
                self._render_segments_ui()
                self._update_action_mode("script")

            final_v = proj_dict.get("final_video_path", "")
            self.final_video_path = final_v if (final_v and os.path.exists(final_v)) else ""
            self._show_export_result_card()

            disp_name = title or (Path(v_path).name if v_path else "គម្រោង")
            self.log_viewer.append_log(f"បានបើកគម្រោង '{disp_name}' មកកាន់ Studio ជោគជ័យ!", "SUCCESS")
        except Exception as e:
            app_logger.error(f"Error loading project into Studio: {e}")
            self.log_viewer.append_log(f"បរាជ័យក្នុងការផ្ទុកគម្រោង: {e}", "ERROR")

    def _toggle_console(self):
        if getattr(self, "_console_visible", False):
            self._console_visible = False
            self.console_frame.grid_remove()
            self.btn_toggle_log.configure(text=" Log", fg_color=BTN_DARK)
        else:
            self._console_visible = True
            self.console_frame.grid()
            self.btn_toggle_log.configure(text=" Hide", fg_color=ACCENT_PRIMARY)

    def _apply_script_font_inplace(self):
        """Update script row & editor font size in 1ms without destroying/rebuilding timeline widgets."""
        f_obj = ctk.CTkFont(family=FONT_FAMILY_KM, size=self.script_font_size)
        for lbl in self.segment_row_previews:
            try:
                if lbl.winfo_exists():
                    lbl.configure(font=f_obj)
            except Exception:
                pass
        if hasattr(self, "txt_active_segment") and self.txt_active_segment.winfo_exists():
            self.txt_active_segment.configure(font=f_obj)

    def _font_increase(self):
        if self.script_font_size < 20:
            self.script_font_size += 1
            self.lbl_font_size.configure(text=f"{self.script_font_size}px")
            self._apply_script_font_inplace()

    def _font_decrease(self):
        if self.script_font_size > 10:
            self.script_font_size -= 1
            self.lbl_font_size.configure(text=f"{self.script_font_size}px")
            self._apply_script_font_inplace()

    def _add_segment(self):
        """Append a new editable script segment with continuous timecodes."""
        last_end_sec = 0.0
        if self.segments_data:
            last_end_sec = parse_timecode_sec(self.segments_data[-1].get("end", "00:00"))
        new_end_sec = last_end_sec + 5.0
        if self.v_duration_sec > 0 and last_end_sec < self.v_duration_sec:
            new_end_sec = min(self.v_duration_sec, last_end_sec + 5.0)
        self.segments_data.append({
            "start": format_timecode_precise(last_end_sec),
            "end": format_timecode_precise(max(last_end_sec + 1.0, new_end_sec)),
            "text": ""
        })
        self.active_segment_index = len(self.segments_data) - 1
        self._render_segments_ui()
        try:
            self.txt_active_segment.focus()
        except Exception:
            pass

    def _delete_active_segment(self):
        """Delete the currently selected script segment cleanly."""
        idx = self.active_segment_index
        if not self.segments_data or idx < 0 or idx >= len(self.segments_data):
            return
        self.segments_data.pop(idx)
        if self.active_segment_index >= len(self.segments_data):
            self.active_segment_index = max(0, len(self.segments_data) - 1)
        self._render_segments_ui()
        full_text = self._get_full_script_text()
        self.txt_full_script.delete("1.0", "end")
        self.txt_full_script.insert("1.0", full_text)

    def _on_segment_timecode_changed(self):
        idx = self.active_segment_index
        if not (0 <= idx < len(self.segments_data)):
            return
        seg = self.segments_data[idx]
        # Accept SS, MM:SS, MM:SS.cc or HH:MM:SS(.cc); store it as MM:SS.cc. Invalid input
        # puts back the previous value.
        values = []
        for entry, key, default in ((self.entry_seg_start, "start", "00:00"), (self.entry_seg_end, "end", "00:05")):
            typed = entry.get().strip()
            sec = parse_timecode_input(typed) if typed else parse_timecode_input(default)
            value = format_timecode_precise(sec) if sec is not None else seg.get(key, default)
            if value != typed:
                entry.delete(0, "end")
                entry.insert(0, value)
            values.append(value)
        s_val, e_val = values
        seg["start"] = s_val
        seg["end"] = e_val
        if idx < len(self.segment_row_tc_labels):
            try:
                lbl = self.segment_row_tc_labels[idx]
                if lbl.winfo_exists():
                    lbl.configure(text=f"{s_val} - {e_val}")
            except Exception:
                pass

    def _update_pacing_indicator(self):
        """Show live Khmer word count and estimated spoken fit vs video duration."""
        if not hasattr(self, "lbl_pacing_info"):
            return
        all_txt = " ".join(s.get("text", "").strip() for s in self.segments_data if s.get("text", "").strip())
        if not all_txt:
            self.lbl_pacing_info.configure(text="0 ពាក្យ", text_color=TEXT_MUTED)
            return
        import re
        words = [w for w in re.split(r"\s+", all_txt) if w]
        est_words = max(len(words), int(round(len(all_txt.replace(" ", "")) / 5.2)))
        tone_str = self.combo_tone.get() if hasattr(self, "combo_tone") else NARRATION_STYLES[0]
        preset = get_tone_preset(tone_str)
        wps = float(preset.get("words_per_sec", 3.4)) * float(config_manager.get("speech_speed", 1.06))
        est_sec = max(1, int(round(est_words / max(1.4, wps))))
        if self.v_duration_sec > 1.0:
            v_sec = int(round(self.v_duration_sec))
            ratio = est_sec / max(1.0, self.v_duration_sec)
            if ratio > 1.18:
                col = "#f59e0b"
                fit_tag = "វែង"
            elif ratio < 0.55:
                col = ACCENT_CYAN
                fit_tag = "ខ្លី"
            else:
                col = "#34d399"
                fit_tag = "សមស្រប"
            self.lbl_pacing_info.configure(text=f"{est_words} ពាក្យ • ~{est_sec}s/{v_sec}s ({fit_tag})", text_color=col)
        else:
            self.lbl_pacing_info.configure(text=f"{est_words} ពាក្យ (~{est_sec}s)", text_color=ACCENT_CYAN)

    def _auto_fit_segment_timings(self):
        """Distribute segment [start - end] timecodes proportionally by text length across video duration."""
        if not self.segments_data:
            messagebox.showinfo("តម្រៀបម៉ោង", "សូមបង្កើត ឬបន្ថែមឃ្លា Script ជាមុនសិន!")
            return
        total_dur = self.v_duration_sec if self.v_duration_sec > 2.0 else max(10.0, len(self.segments_data) * 5.0)
        weights = [max(4, len((s.get("text") or "").strip())) for s in self.segments_data]
        w_sum = max(1, sum(weights))
        cur = 0.0
        for i, seg in enumerate(self.segments_data):
            seg_dur = (total_dur - cur) if i == len(self.segments_data) - 1 else max(1.5, total_dur * (weights[i] / w_sum))
            end_t = min(total_dur, cur + seg_dur)
            if i == len(self.segments_data) - 1:
                end_t = total_dur
            seg["start"] = format_timecode_precise(cur)
            seg["end"] = format_timecode_precise(max(cur + 1.0, end_t))
            cur = end_t
        btn_play_font = ctk.CTkFont(family=FONT_FAMILY_KM, size=10, weight="bold")
        for idx, seg in enumerate(self.segments_data):
            if idx < len(self.segment_row_tc_labels) and self.segment_row_tc_labels[idx].winfo_exists():
                self.segment_row_tc_labels[idx].configure(text=f"{seg['start']} - {seg['end']}")
        if 0 <= self.active_segment_index < len(self.segments_data):
            cur_s = self.segments_data[self.active_segment_index]
            self.entry_seg_start.delete(0, "end")
            self.entry_seg_start.insert(0, cur_s["start"])
            self.entry_seg_end.delete(0, "end")
            self.entry_seg_end.insert(0, cur_s["end"])
        self.log_viewer.append_log(f"បានតម្រៀបម៉ោង {len(self.segments_data)} ឃ្លាស្វ័យប្រវត្តិ ({format_sec_timecode(total_dur)})!", "SUCCESS")

    # ==========================================================
    # 5. DYNAMIC O(1) TIMELINE TABLE RENDERER
    # ==========================================================
    def _on_main_action_click(self):
        if not self.segments_data:
            self._start_script_only()
        else:
            self._start_voice_and_merge()

    def _update_action_mode(self, mode: str):
        self.action_mode = mode
        if mode == "download" and self.segments_data:
            self.btn_main_action.configure(
                text=" 2. ផលិតសំឡេង & ទាញយក Video (Export Video)",
                image=IconRegistry.get_image("download_light", size=17),
                compound="left",
                fg_color=SUCCESS if not self.is_processing else "#163055",
                hover_color=SUCCESS_HOVER,
                border_width=1,
                border_color="#6ee7b7" if not self.is_processing else BORDER_DEFAULT,
                text_color="#ffffff",
                text_color_disabled=TEXT_DISABLED,
            )
            try:
                self.btn_main_action.grid_configure(padx=(0, 8))
                self.btn_regenerate_script.grid(row=0, column=1)
            except Exception:
                pass
        else:
            self.btn_main_action.configure(
                text=" 1. បង្កើត Script អត្ថាធិប្បាយ (Generate Script)",
                image=IconRegistry.get_image("sparkles_light", size=17),
                compound="left",
                fg_color=ACCENT_PRIMARY if not self.is_processing else "#163055",
                hover_color=ACCENT_HOVER,
                border_width=1,
                border_color=BORDER_ACTIVE if not self.is_processing else BORDER_DEFAULT,
                text_color="#ffffff",
                text_color_disabled=TEXT_DISABLED,
            )
            try:
                self.btn_regenerate_script.grid_forget()
                self.btn_main_action.grid_configure(padx=0)
            except Exception:
                pass

    def _render_segments_ui(self):
        for widget in self.segments_scroll.winfo_children():
            widget.destroy()

        self.segment_row_frames = []
        self.segment_row_previews = []
        self.segment_row_tc_labels = []
        self.segment_row_play_btns = []
        self._highlighted_row_idx = -1

        if not self.segments_data:
            self._render_empty_timeline_card()
            self.lbl_seg_badge.configure(text="0 ឃ្លា")
            self._update_pacing_indicator()
            self._update_action_mode("script")
            try:
                self.editor_card.grid_remove()
            except Exception:
                pass
            return

        self._update_action_mode("download")
        self.lbl_seg_badge.configure(text=f"{len(self.segments_data)} ឃ្លា")
        self._update_pacing_indicator()
        try:
            self.editor_card.grid()
        except Exception:
            pass

        row_font = ctk.CTkFont(family=FONT_FAMILY_KM, size=self.script_font_size)
        mono_font = ctk.CTkFont(family=FONT_FAMILY_MONO, size=10, weight="bold")
        idx_font = ctk.CTkFont(family=FONT_FAMILY_MONO, size=10, weight="bold")
        play_ico = IconRegistry.get_image("sound", size=12)

        btn_play_font = ctk.CTkFont(family=FONT_FAMILY_KM, size=10, weight="bold")
        for idx, seg in enumerate(self.segments_data):
            row_f = ctk.CTkFrame(
                self.segments_scroll,
                fg_color=BG_CARD_ELEVATED,
                corner_radius=12,
                border_width=1,
                border_color=BORDER_DEFAULT,
                cursor="hand2"
            )
            row_f.pack(fill="x", pady=3, padx=3)
            row_f.grid_columnconfigure(0, weight=0, minsize=34)
            row_f.grid_columnconfigure(1, weight=0, minsize=94)
            row_f.grid_columnconfigure(2, weight=1)
            row_f.grid_columnconfigure(3, weight=0, minsize=66)

            lbl_idx = ctk.CTkLabel(
                row_f,
                text=f"{idx + 1:02d}",
                font=idx_font,
                text_color=TEXT_CAPTION,
                width=30
            )
            lbl_idx.grid(row=0, column=0, padx=(4, 2), pady=7)

            start = seg.get("start", "00:00")
            end = seg.get("end", "00:05")
            lbl_tc = ctk.CTkLabel(
                row_f,
                text=f"{start} - {end}",
                font=mono_font,
                fg_color=ACCENT_CYAN_BG,
                text_color=COLOR_TIMECODE,
                corner_radius=5,
                padx=6,
                pady=2,
                width=86
            )
            lbl_tc._is_tc_label = True
            lbl_tc.grid(row=0, column=1, padx=2, pady=7)

            txt_val = seg.get("text", "")
            disp_txt = (txt_val[:68] + "...") if len(txt_val) > 70 else txt_val
            lbl_prev = ctk.CTkLabel(
                row_f,
                text=disp_txt or "(ទទេ - ចុចបញ្ចូលអត្ថបទ)",
                font=row_font,
                text_color=TEXT_TITLE if txt_val else TEXT_MUTED,
                anchor="w",
                justify="left"
            )
            lbl_prev.grid(row=0, column=2, sticky="ew", padx=8, pady=7)

            btn_play_seg = ctk.CTkButton(
                row_f,
                text=" ស្តាប់",
                image=play_ico,
                compound="left",
                width=62,
                height=26,
                fg_color=BTN_DARK,
                hover_color=BTN_DARK_HOVER,
                text_color=TEXT_BODY,
                corner_radius=6,
                font=btn_play_font,
                command=lambda i=idx: self._preview_segment_by_index(i)
            )
            btn_play_seg.grid(row=0, column=3, padx=(2, 6), pady=6)

            for w in (row_f, lbl_idx, lbl_tc, lbl_prev):
                w.bind("<Button-1>", lambda e, i=idx: self._select_segment(i))

            self.segment_row_frames.append(row_f)
            self.segment_row_previews.append(lbl_prev)
            self.segment_row_tc_labels.append(lbl_tc)
            self.segment_row_play_btns.append(btn_play_seg)

        initial_idx = min(max(0, self.active_segment_index), len(self.segments_data) - 1)
        self._select_segment(initial_idx, seek_video=False)
        self.after(25, lambda: enable_smooth_scroll(self.segments_scroll))

    def _select_segment(self, idx: int, seek_video: bool = True):
        if not self.segments_data or idx < 0 or idx >= len(self.segments_data):
            return

        # O(1) row highlight update (only touch previous row & newly selected row!)
        prev_idx = self._highlighted_row_idx
        if 0 <= prev_idx < len(self.segment_row_frames) and prev_idx != idx:
            try:
                old_rf = self.segment_row_frames[prev_idx]
                if old_rf.winfo_exists():
                    old_rf.configure(fg_color=BG_CARD_ELEVATED, border_color=BORDER_DEFAULT, border_width=1)
            except Exception:
                pass

        if 0 <= idx < len(self.segment_row_frames):
            try:
                new_rf = self.segment_row_frames[idx]
                if new_rf.winfo_exists():
                    new_rf.configure(fg_color=ACCENT_CYAN_BG, border_color=BORDER_ACTIVE, border_width=2)
            except Exception:
                pass
        self._highlighted_row_idx = idx
        self.active_segment_index = idx

        seg = self.segments_data[idx]
        start = seg.get("start", "00:00")
        end = seg.get("end", "00:05")
        self.lbl_editor_title.configure(text=f"ឃ្លា #{idx + 1}")
        if hasattr(self, "entry_seg_start"):
            self.entry_seg_start.delete(0, "end")
            self.entry_seg_start.insert(0, start)
        if hasattr(self, "entry_seg_end"):
            self.entry_seg_end.delete(0, "end")
            self.entry_seg_end.insert(0, end)

        v_label, _ = self._get_active_voice_context()
        if "Clone" in v_label:
            clean_v = v_label.replace("សំឡេង Clone:", "Clone:").strip()[:16]
        elif "ស្រីមុំ" in v_label:
            clean_v = "ស្រីមុំ"
        else:
            clean_v = "ពិសិដ្ឋ"
        self.lbl_editor_voice.configure(text=clean_v)

        self.txt_active_segment.delete("1.0", "end")
        self.txt_active_segment.insert("1.0", seg.get("text", ""))

        self.btn_editor_prev.configure(state="normal" if idx > 0 else "disabled")
        self.btn_editor_next.configure(state="normal" if idx < len(self.segments_data) - 1 else "disabled")

        if seek_video and self.vcap is not None and not self.v_is_playing:
            try:
                sec = parse_timecode_sec(start)
                self._schedule_coalesced_seek(sec)
            except Exception:
                pass

    def _on_active_segment_text_changed(self, event=None):
        idx = self.active_segment_index
        if 0 <= idx < len(self.segments_data):
            new_text = self.txt_active_segment.get("1.0", "end-1c").strip()
            self.segments_data[idx]["text"] = new_text

            if idx < len(self.segment_row_previews):
                disp_txt = (new_text[:68] + "...") if len(new_text) > 70 else new_text
                self.segment_row_previews[idx].configure(
                    text=disp_txt or "(ទទេ - ចុចបញ្ចូលអត្ថបទ)",
                    text_color=TEXT_TITLE if new_text else TEXT_MUTED
                )

            sync_job = getattr(self, "_seg_edit_sync_job", None)
            if sync_job is not None:
                try:
                    self.after_cancel(sync_job)
                except Exception:
                    pass
            def _sync_full_script():
                self._seg_edit_sync_job = None
                try:
                    if not self.winfo_exists():
                        return
                    full_text = self._get_full_script_text()
                    self.txt_full_script.delete("1.0", "end")
                    self.txt_full_script.insert("1.0", full_text)
                except Exception:
                    pass
                self._update_pacing_indicator()
            self._seg_edit_sync_job = self.after(120, _sync_full_script)

    def _prev_segment(self):
        if self.segments_data and self.active_segment_index > 0:
            self._select_segment(self.active_segment_index - 1)

    def _next_segment(self):
        if self.segments_data and self.active_segment_index < len(self.segments_data) - 1:
            self._select_segment(self.active_segment_index + 1)

    def _copy_active_segment(self):
        text = self.txt_active_segment.get("1.0", "end-1c").strip()
        if text:
            self.clipboard_clear()
            self.clipboard_append(text)
            self.btn_editor_copy.configure(fg_color=SUCCESS_BG, image=IconRegistry.get_image("check", size=13))
            self.after(1300, lambda: self.btn_editor_copy.configure(fg_color=BTN_DARK, image=IconRegistry.get_image("copy", size=13)) if self.btn_editor_copy.winfo_exists() else None)

    def _preview_segment_by_index(self, idx: int):
        if 0 <= idx < len(self.segments_data):
            self._select_segment(idx, seek_video=False)
            txt = self.segments_data[idx].get("text", "").strip()
            if txt:
                self._preview_segment_voice(txt)

    def _preview_active_segment(self):
        text = self.txt_active_segment.get("1.0", "end-1c").strip()
        if text:
            self._preview_segment_voice(text)

    def _get_full_script_text(self) -> str:
        if self.segments_data:
            texts = [s.get("text", "").strip() for s in self.segments_data if s.get("text", "").strip()]
            if texts:
                return " ".join(texts)
        try:
            return self.txt_full_script.get("1.0", "end").strip()
        except Exception:
            return ""

    def _update_segment_text(self, index: int, new_text: str):
        if 0 <= index < len(self.segments_data):
            self.segments_data[index]["text"] = new_text
            sync_job = getattr(self, "_seg_edit_sync_job", None)
            if sync_job is not None:
                try:
                    self.after_cancel(sync_job)
                except Exception:
                    pass
            def _sync_full_script():
                self._seg_edit_sync_job = None
                try:
                    if not self.winfo_exists():
                        return
                    full_text = self._get_full_script_text()
                    self.txt_full_script.delete("1.0", "end")
                    self.txt_full_script.insert("1.0", full_text)
                except Exception:
                    pass
                self._update_pacing_indicator()
            self._seg_edit_sync_job = self.after(120, _sync_full_script)

    def _stop_segment_audio_preview(self):
        self._preview_gen_token += 1
        self.seg_audio_player.stop()

    def _preview_segment_voice(self, text: str):
        if not text or not text.strip():
            return
        self._stop_embedded_player_audio_only()
        self._preview_gen_token += 1
        my_tok = self._preview_gen_token
        self.seg_audio_player.stop()

        if hasattr(self, "btn_editor_play") and self.btn_editor_play.winfo_exists():
            self.btn_editor_play.configure(text=" កំពុងបង្កើត...", state="disabled")
        if hasattr(self, "btn_sample_std") and self.btn_sample_std.winfo_exists():
            self.btn_sample_std.configure(text=" កំពុងសំយោគ...", state="disabled")

        def _synth_and_play():
            try:
                self.log_viewer.append_log(f"កំពុងសំយោគសំឡេងសាកល្បង: '{text[:32]}...'", "INFO")

                voice_mode = self.seg_voice_mode.get() if hasattr(self, "seg_voice_mode") else "សំឡេងស្តង់ដារ"
                is_clone = ("Clone" in voice_mode or "ផ្ទាល់ខ្លួន" in voice_mode)
                ref_audio = None
                clean_v = "piseth"
                if is_clone:
                    clean_v = "custom"
                    v_label = self.combo_clone_voice.get() if hasattr(self, "combo_clone_voice") else ""
                    clean_name = v_label.replace("សំឡេង Clone:", "").replace("Clone:", "").strip()
                    for p in voice_manager.get_all():
                        if p.get("name") == clean_name:
                            ref_audio = p.get("file_path")
                            break
                    if not ref_audio:
                        ref_audio = config_manager.get("cloned_voice_path")
                else:
                    v_choice = self.combo_std_voice.get() if hasattr(self, "combo_std_voice") else "ពិសិដ្ឋ"
                    clean_v = "sreymom" if ("ស្រីមុំ" in v_choice or "sreymom" in v_choice.lower()) else "piseth"

                out_dir = APP_CACHE_DIR / "thumbs"
                out_dir.mkdir(parents=True, exist_ok=True)
                temp_wav = str(out_dir / "seg_preview.wav")
                tts = VoCPMTTSService()
                selected_tone = self.combo_tone.get() if hasattr(self, "combo_tone") else ""
                tone_preset = get_tone_preset(selected_tone)
                eff_speed = float(config_manager.get("speech_speed", 1.06)) * float(tone_preset.get("rate_mult", 1.0))
                eff_pitch = str(tone_preset.get("pitch", "+0Hz"))
                if is_clone:
                    if not ref_audio or not os.path.exists(str(ref_audio)):
                        raise RuntimeError("សូម Upload សំឡេងគំរូជាមុនសិន ដោយចុចលើប៊ូតុង [Clone ថ្មី]!")
                    out = tts.synthesize(
                        text, temp_wav, voice="custom", speed=eff_speed, pitch=eff_pitch,
                        reference_audio=ref_audio,
                        prompt_text=config_manager.get("cloned_voice_prompt", ""),
                        control_instruction=config_manager.get("cloned_voice_style", "") or tone_preset.get("style", "")
                    )
                else:
                    out = tts.synthesize(text, temp_wav, voice=clean_v, speed=eff_speed, pitch=eff_pitch, reference_audio=None)

                if my_tok == self._preview_gen_token and out and os.path.exists(out):
                    self.seg_audio_player.play(out, start_sec=0.0)
            except Exception as ex:
                app_logger.warning(f"Preview voice error: {ex}")
                self.log_viewer.append_log(f"មិនអាចចាក់សំឡេងសាកល្បង: {ex}", "ERROR")
                self.after(0, lambda err=str(ex): messagebox.showwarning("សំឡេងសាកល្បង", err))
            finally:
                def _restore_btn():
                    if hasattr(self, "btn_editor_play") and self.btn_editor_play.winfo_exists():
                        self.btn_editor_play.configure(text=" ស្តាប់", state="normal")
                    if hasattr(self, "btn_sample_std") and self.btn_sample_std.winfo_exists():
                        self.btn_sample_std.configure(text=" ស្តាប់គំរូ", state="normal")
                self.after(0, _restore_btn)

        threading.Thread(target=_synth_and_play, daemon=True).start()

    def _stop_embedded_player_audio_only(self):
        self.v_audio_player.stop()

    # ==========================================================
    # 6. VIDEO UPLOAD & THROTTLED ZERO-JANK PLAYBACK
    # ==========================================================
    def _format_mmss(self, sec: float) -> str:
        s = max(0, int(round(sec)))
        return f"{s // 60:02d}:{s % 60:02d}"

    def _load_video_preview(self, video_path: str, preloaded: Optional[dict] = None):
        self._stop_embedded_player()
        if not video_path or not os.path.exists(video_path):
            return
        self.active_player_video = video_path
        if self.vcap:
            try:
                self.vcap.release()
            except Exception:
                pass
        self.vcap = cv2.VideoCapture(video_path)
        if not self.vcap.isOpened():
            app_logger.warning(f"Could not open video with cv2: {video_path}")
            return

        if preloaded and preloaded.get("total_frames"):
            self.v_total_frames = int(preloaded["total_frames"])
            self.v_fps = float(preloaded.get("fps") or 30.0)
        else:
            self.v_total_frames = int(self.vcap.get(cv2.CAP_PROP_FRAME_COUNT))
            self.v_fps = self.vcap.get(cv2.CAP_PROP_FPS) or 30.0
        if self.v_fps <= 0 or self.v_fps > 120:
            self.v_fps = 30.0
        self.v_duration_sec = self.v_total_frames / self.v_fps if self.v_total_frames > 0 else 0.0

        dur_fmt = self._format_mmss(self.v_duration_sec)
        self.vdo_slider.configure(from_=0, to=max(self.v_duration_sec, 0.1))
        self.vdo_slider.set(0)
        self.lbl_vdo_timecode.configure(text=f"00:00 / {dur_fmt}")
        try:
            vw = int(self.vcap.get(cv2.CAP_PROP_FRAME_WIDTH))
            vh = int(self.vcap.get(cv2.CAP_PROP_FRAME_HEIGHT))
            if hasattr(self, "lbl_video_meta") and vw > 0 and vh > 0:
                self.lbl_video_meta.configure(
                    text=f"{vw}x{vh} • {int(round(self.v_fps))}fps • {dur_fmt}",
                    text_color=ACCENT_CYAN,
                )
        except Exception:
            pass

        self.dz_empty_box.place_forget()
        self.dz_preview_box.place(relx=0.5, rely=0.5, anchor="center", relwidth=0.985, relheight=0.965)
        self.update_idletasks()

        if preloaded and preloaded.get("first_frame") is not None:
            self._display_cv2_frame(preloaded["first_frame"])
        else:
            ret, frame = self.vcap.read()
            if ret:
                self._display_cv2_frame(frame)

    def _display_cv2_frame(self, frame):
        try:
            h, w = frame.shape[:2]
            cached_sz = getattr(self, "_cached_screen_sz", None)
            if cached_sz is None or not self.v_is_playing:
                sf_w = self.screen_frame.winfo_width() if hasattr(self, "screen_frame") else 0
                sf_h = self.screen_frame.winfo_height() if hasattr(self, "screen_frame") else 0
                if sf_w > 80 and sf_h > 60:
                    cached_sz = (sf_w, sf_h)
                    self._cached_screen_sz = cached_sz
            sf_w, sf_h = cached_sz if cached_sz else (0, 0)
            target_w = min(760, max(360, sf_w - 6)) if sf_w > 80 else 480
            target_h = min(420, max(165, sf_h - 6)) if sf_h > 60 else 174
            scale = min(target_w / w, target_h / h)
            nw, nh = max(1, int(w * scale)), max(1, int(h * scale))
            interp = cv2.INTER_LINEAR if (self.v_is_playing or scale >= 1.0) else cv2.INTER_AREA
            resized = cv2.resize(frame, (nw, nh), interpolation=interp)
            rgb = cv2.cvtColor(resized, cv2.COLOR_BGR2RGB)

            if nw < target_w or nh < target_h:
                top = (target_h - nh) // 2
                bottom = target_h - nh - top
                left = (target_w - nw) // 2
                right = target_w - nw - left
                rgb = cv2.copyMakeBorder(rgb, top, bottom, left, right, cv2.BORDER_CONSTANT, value=(0, 0, 0))

            canvas_img = Image.fromarray(rgb)
            inner_lbl = getattr(self.lbl_video_preview, "_label", None)
            if inner_lbl is not None and inner_lbl.winfo_exists():
                if self._preview_tk_img is not None and self._preview_tk_size == (target_w, target_h):
                    self._preview_tk_img.paste(canvas_img)
                else:
                    self._preview_tk_img = ImageTk.PhotoImage(canvas_img)
                    self._preview_tk_size = (target_w, target_h)
                    inner_lbl.configure(image=self._preview_tk_img)
            else:
                self.current_preview_ctk = ctk.CTkImage(light_image=canvas_img, dark_image=canvas_img, size=(target_w, target_h))
                self.lbl_video_preview.configure(image=self.current_preview_ctk)
        except Exception as e:
            app_logger.debug(f"Frame render note: {e}")

    def _toggle_embedded_play(self):
        if self.v_is_playing:
            self._pause_embedded_player()
        else:
            self._play_embedded_player()

    def _play_embedded_player(self):
        if not self.active_player_video or not os.path.exists(self.active_player_video):
            if self.selected_video_path and os.path.exists(self.selected_video_path):
                self._load_video_preview(self.selected_video_path)
            else:
                return

        if not self.vcap or not self.vcap.isOpened():
            self._load_video_preview(self.active_player_video)

        self._stop_segment_audio_preview()
        self.v_is_playing = True
        self.btn_vdo_play.configure(image=IconRegistry.get_image("pause", size=15), fg_color=DANGER)

        curr_sec = float(self.vdo_slider.get())
        if curr_sec >= self.v_duration_sec - 0.5:
            curr_sec = 0.0
            self.vdo_slider.set(0)
            self.vcap.set(cv2.CAP_PROP_POS_FRAMES, 0)

        self._play_wall_start = time.perf_counter()
        self._play_media_offset = curr_sec
        self._last_slider_tick = -1

        vid_ref = self.active_player_video
        threading.Thread(target=lambda: self.v_audio_player.play(vid_ref, start_sec=curr_sec), daemon=True).start()
        self._embedded_player_loop()

    def _embedded_player_loop(self):
        if not self.v_is_playing or not self.vcap or not self.vcap.isOpened():
            return

        elapsed = time.perf_counter() - getattr(self, "_play_wall_start", time.perf_counter())
        curr_sec = min(self.v_duration_sec, getattr(self, "_play_media_offset", 0.0) + elapsed)
        if self.v_duration_sec > 0 and curr_sec >= self.v_duration_sec - 0.04:
            self._stop_embedded_player()
            return

        target_frame = int(curr_sec * self.v_fps) if self.v_fps > 0 else 0
        t_frame_start = time.perf_counter()
        cur_frame = int(self.vcap.get(cv2.CAP_PROP_POS_FRAMES))
        diff = target_frame - cur_frame

        if diff > 12 or diff < -2:
            self.vcap.set(cv2.CAP_PROP_POS_FRAMES, max(0, target_frame))
        elif diff > 1:
            for _ in range(diff - 1):
                self.vcap.grab()
        ret, frame = self.vcap.read()
        if ret:
            self._display_cv2_frame(frame)
            curr_tick = int(curr_sec * 10)
            last_tick = getattr(self, "_last_slider_tick", -1)
            if curr_tick != last_tick:
                self._last_slider_tick = curr_tick
                self.vdo_slider.set(curr_sec)
                c_str = self._format_mmss(curr_sec)
                t_str = self._format_mmss(self.v_duration_sec)
                self.lbl_vdo_timecode.configure(text=f"{c_str} / {t_str}")

            target_ms = max(24, min(40, int(1000 / min(30.0, self.v_fps or 30.0))))
            spent_ms = int((time.perf_counter() - t_frame_start) * 1000)
            delay = max(8, target_ms - spent_ms)
            self.after(delay, self._embedded_player_loop)
        else:
            self._stop_embedded_player()

    def _pause_embedded_player(self):
        self.v_is_playing = False
        if hasattr(self, "btn_vdo_play") and self.btn_vdo_play.winfo_exists():
            self.btn_vdo_play.configure(image=IconRegistry.get_image("play", size=15), fg_color=ACCENT_PRIMARY)
        self.v_audio_player.stop()

    def _stop_embedded_player(self):
        self.v_is_playing = False
        if hasattr(self, "btn_vdo_play") and self.btn_vdo_play.winfo_exists():
            self.btn_vdo_play.configure(image=IconRegistry.get_image("play", size=15), fg_color=ACCENT_PRIMARY)
        self.v_audio_player.stop()

        if self.vcap and self.vcap.isOpened():
            self.vcap.set(cv2.CAP_PROP_POS_FRAMES, 0)
            ret, frame = self.vcap.read()
            if ret:
                self._display_cv2_frame(frame)

        if hasattr(self, "vdo_slider"):
            self.vdo_slider.set(0)
        t_str = self._format_mmss(self.v_duration_sec)
        if hasattr(self, "lbl_vdo_timecode"):
            self.lbl_vdo_timecode.configure(text=f"00:00 / {t_str}")

    def _decode_seek_frame_now(self, seek_sec: float):
        self._last_scrub_ts = time.perf_counter()
        self._pending_scrub_job = None
        if self.vcap and self.vcap.isOpened() and self.v_fps > 0:
            target_frame = max(0, int(seek_sec * self.v_fps))
            self.vcap.set(cv2.CAP_PROP_POS_FRAMES, target_frame)
            ret, frame = self.vcap.read()
            if ret:
                self._display_cv2_frame(frame)

    def _schedule_coalesced_seek(self, seek_sec: float):
        """Coalesce rapid segment-click seeks so UI selection highlights paint in 0ms without H.264 decode jank."""
        seek_sec = max(0.0, min(self.v_duration_sec or seek_sec, float(seek_sec)))
        self._pending_scrub_sec = seek_sec
        if hasattr(self, "vdo_slider"):
            self.vdo_slider.set(seek_sec)
        c_str = self._format_mmss(seek_sec)
        t_str = self._format_mmss(self.v_duration_sec)
        self.lbl_vdo_timecode.configure(text=f"{c_str} / {t_str}")
        if self._pending_scrub_job is not None:
            try:
                self.after_cancel(self._pending_scrub_job)
            except Exception:
                pass
        self._pending_scrub_job = self.after(18, lambda: self._decode_seek_frame_now(self._pending_scrub_sec))

    def _on_vdo_slider_scrub(self, val):
        seek_sec = float(val)
        c_str = self._format_mmss(seek_sec)
        t_str = self._format_mmss(self.v_duration_sec)
        self.lbl_vdo_timecode.configure(text=f"{c_str} / {t_str}")

        now = time.perf_counter()
        self._pending_scrub_sec = seek_sec
        if now - self._last_scrub_ts >= 0.036:
            self._decode_seek_frame_now(seek_sec)
        elif self._pending_scrub_job is None:
            self._pending_scrub_job = self.after(32, lambda: self._decode_seek_frame_now(self._pending_scrub_sec))

        if self.v_is_playing and self.active_player_video:
            self._play_wall_start = time.perf_counter()
            self._play_media_offset = seek_sec
            vid_ref = self.active_player_video
            threading.Thread(target=lambda: self.v_audio_player.play(vid_ref, start_sec=seek_sec), daemon=True).start()

    # ==========================================================
    # 6B. VIDEO UPLOAD & CONTROLS
    # ==========================================================
    def _on_browse_video(self):
        f = filedialog.askopenfilename(
            title="ជ្រើសរើសវីដេអូ",
            filetypes=[("Video Files", "*.mp4;*.mov;*.mkv;*.avi;*.webm"), ("All Files", "*.*")]
        )
        if not f:
            return

        vname = Path(f).name
        try:
            self.dz_preview_box.place_forget()
            self.dz_empty_box.place(relx=0.5, rely=0.5, anchor="center")
            self.lbl_dz_icon.configure(image=IconRegistry.get_image("refresh", size=34))
            self.lbl_dz_title.configure(text="កំពុងផ្ទុកវីដេអូ (Loading Video)...", text_color=ACCENT_CYAN)
            self.lbl_dz_sub.configure(text=vname)
            self.btn_browse_video.configure(state="disabled", text=" កំពុងដំណើរការ...")
            self.lbl_video_meta.configure(text=f"កំពុងអាន: {vname}...", text_color=ACCENT_CYAN)
            self.update_idletasks()
        except Exception:
            pass

        def _load_worker():
            try:
                sz = os.path.getsize(f)
                cap = cv2.VideoCapture(f)
                fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
                fc = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
                vw = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 0)
                vh = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0)
                ret_f, first_frame = cap.read()
                cap.release()
                if not ret_f:
                    first_frame = None

                if fc > 0 and fps > 0 and vw > 0 and vh > 0:
                    meta = {
                        "duration": fc / fps,
                        "resolution": f"{vw}x{vh}",
                        "has_audio": True,
                        "total_frames": fc,
                        "fps": fps,
                        "first_frame": first_frame,
                    }
                    threading.Thread(target=lambda p=f: probe_video(p), daemon=True).start()
                else:
                    meta = probe_video(f)
                    meta["first_frame"] = first_frame

                sz_str = format_file_size(sz)
                res_str = meta.get("resolution", "1080p")

                def _apply_ui():
                    try:
                        had_prev_project = bool(
                            self.selected_video_path
                            or self.segments_data
                            or self.final_video_path
                        )
                        self.stop_all_media()
                        self.selected_video_path = f
                        self._reset_script_and_progress(clear_goal=had_prev_project)
                        self._load_video_preview(f, preloaded=meta)
                        short_name = (vname[:18] + "...") if len(vname) > 21 else vname
                        self.lbl_video_meta.configure(text=f"{short_name} • {sz_str} • {res_str}", text_color=ACCENT_CYAN)
                        if had_prev_project or not self.entry_video_title.get().strip():
                            self.entry_video_title.delete(0, "end")
                            self.entry_video_title.insert(0, Path(f).stem)
                        if hasattr(self, "_update_pacing_indicator"):
                            self._update_pacing_indicator()
                        self.log_viewer.append_log(f"បានបញ្ចូលវីដេអូជោគជ័យ: {vname} ({sz_str})", "SUCCESS")
                    finally:
                        self.lbl_dz_icon.configure(image=IconRegistry.get_image("upload", size=36))
                        self.lbl_dz_title.configure(text="ចុចទីនេះដើម្បីបញ្ចូលវីដេអូ (Import Video)", text_color=TEXT_TITLE)
                        self.lbl_dz_sub.configure(text="MP4, MOV, MKV, WebM, AVI • ចុច Space ដើម្បីចាក់/ផ្អាក")
                        self.btn_browse_video.configure(state="normal", text=" ជ្រើសរើសវីដេអូ")

                self.after(0, _apply_ui)
            except Exception as err:
                def _on_err(err=err):
                    self.lbl_dz_icon.configure(image=IconRegistry.get_image("upload", size=36))
                    self.lbl_dz_title.configure(text="ចុចទីនេះដើម្បីបញ្ចូលវីដេអូ (Import Video)", text_color=TEXT_TITLE)
                    self.lbl_dz_sub.configure(text="MP4, MOV, MKV, WebM, AVI • ចុច Space ដើម្បីចាក់/ផ្អាក")
                    self.btn_browse_video.configure(state="normal", text=" ជ្រើសរើសវីដេអូ")
                    self.lbl_video_meta.configure(text="បរាជ័យក្នុងការផ្ទុកវីដេអូ", text_color=DANGER)
                    self.log_viewer.append_log(f"មិនអាចបញ្ចូលវីដេអូបាន: {err}", "ERROR")
                    messagebox.showerror("កំហុស Upload Video", f"មិនអាចបើកវីដេអូបានទេ:\n{err}")

                self.after(0, _on_err)

        threading.Thread(target=_load_worker, daemon=True).start()

    def _open_output_folder(self):
        out_dir = config_manager.get_output_dir()
        out_dir.mkdir(parents=True, exist_ok=True)
        open_path(out_dir)

    def _play_input_video(self):
        if self.selected_video_path and os.path.exists(self.selected_video_path):
            if self.active_player_video != self.selected_video_path:
                self._load_video_preview(self.selected_video_path)
            self._toggle_embedded_play()

    def _play_output_video(self):
        if self.final_video_path and os.path.exists(self.final_video_path):
            self._load_video_preview(self.final_video_path)
            self._play_embedded_player()

    def _show_loading(self, message: str, initial_pct: float = 0.0):
        self.cancel_requested = False
        pct = int(min(max(initial_pct, 0.0), 1.0) * 100)
        self.lbl_percentage.configure(text=f"{pct}%", text_color="#38bdf8")
        self.lbl_loading_status.configure(text=f"[{pct}%] {message}", text_color=COLOR_TIMECODE)
        if getattr(self, "_progress_bar_theme", None) != COLOR_CAPCUT_PURPLE:
            self._progress_bar_theme = COLOR_CAPCUT_PURPLE
            self.progress_bar.configure(mode="determinate", progress_color=COLOR_CAPCUT_PURPLE)
        self.progress_bar.set(min(max(initial_pct, 0.0), 1.0))
        try:
            if not self.btn_cancel.winfo_ismapped():
                self.btn_cancel.pack(side="right", padx=(6, 0))
        except Exception:
            pass

    def _update_loading(self, progress_float: float, message: str):
        if self.cancel_requested:
            return
        pct = int(min(max(progress_float, 0.0), 1.0) * 100)
        self.lbl_percentage.configure(text=f"{pct}%", text_color="#38bdf8")
        self.lbl_loading_status.configure(text=f"[{pct}%] {message}", text_color=COLOR_TIMECODE)
        if getattr(self, "_progress_bar_theme", None) != COLOR_CAPCUT_PURPLE:
            self._progress_bar_theme = COLOR_CAPCUT_PURPLE
            self.progress_bar.configure(mode="determinate", progress_color=COLOR_CAPCUT_PURPLE)
        self.progress_bar.set(min(max(progress_float, 0.0), 1.0))
        try:
            if not self.btn_cancel.winfo_ismapped():
                self.btn_cancel.pack(side="right", padx=(6, 0))
        except Exception:
            pass

    def _hide_loading(self, success_message: str = "ដំណើរការបានសម្រេចជោគជ័យ!"):
        try:
            self.progress_bar.stop()
        except Exception:
            pass
        try:
            self.btn_cancel.pack_forget()
        except Exception:
            pass
        if self.cancel_requested or "បោះបង់" in success_message or "Cancelled" in success_message:
            self.lbl_percentage.configure(text="--", text_color="#ef4444")
            if getattr(self, "_progress_bar_theme", None) != "#ef4444":
                self._progress_bar_theme = "#ef4444"
                self.progress_bar.configure(mode="determinate", progress_color="#ef4444")
            self.progress_bar.set(0)
            self.lbl_loading_status.configure(text=f"[បោះបង់] {success_message}", text_color="#ef4444")
        else:
            self.lbl_percentage.configure(text="100%", text_color="#10b981")
            if getattr(self, "_progress_bar_theme", None) != SUCCESS:
                self._progress_bar_theme = SUCCESS
                self.progress_bar.configure(mode="determinate", progress_color=SUCCESS)
            self.progress_bar.set(1.0)
            self.lbl_loading_status.configure(text=f"[100%] {success_message}", text_color=COLOR_BADGE_TXT)

    def _on_cancel_clicked(self):
        self.cancel_requested = True
        self.current_generation_id += 1
        self.is_processing = False
        self.log_viewer.append_log("អ្នកប្រើប្រាស់បានចុចបោះបង់ដំណើរការ (Operation cancelled by user)", "WARNING")
        self._hide_loading("បានបោះបង់ដំណើរការ (Cancelled)")
        self._set_buttons_state("normal")

    # ==========================================================
    # 7. VIDEO SETTINGS MODAL & VOICE CONTROLS
    # ==========================================================
    def _open_video_settings_modal(self):
        """Opens modern modal dialog to configure Video Editing & Subtitle options."""
        modal = ctk.CTkToplevel(self)
        modal.title("ការកំណត់កាត់តវីដេអូ & Subtitle ខ្មែរ (Video & Subtitle Settings)")
        modal.geometry("520x620")
        modal.resizable(False, False)
        modal.configure(fg_color=BG_ROOT)

        modal.transient(self.winfo_toplevel())
        modal.grab_set()
        modal.focus()
        modal.after(15, lambda: apply_win11_liquid_window(modal))

        # Center calculation
        try:
            x = self.winfo_toplevel().winfo_x() + (self.winfo_toplevel().winfo_width() // 2) - 260
            y = self.winfo_toplevel().winfo_y() + (self.winfo_toplevel().winfo_height() // 2) - 310
            modal.geometry(f"+{max(0, x)}+{max(0, y)}")
        except Exception:
            pass

        # Modal Header
        hdr = ctk.CTkFrame(modal, fg_color=BG_TOPBAR, height=50, corner_radius=0, border_width=1, border_color=BORDER_DEFAULT)
        hdr.pack(fill="x", pady=(0, 10))
        add_glass_sheen(hdr, relwidth=0.92)
        ctk.CTkLabel(
            hdr,
            text="ការកំណត់កាត់តវីដេអូ & Subtitle ខ្មែរ",
            font=ctk.CTkFont(family=FONT_FAMILY_KM, size=13, weight="bold"),
            text_color=TEXT_TITLE
        ).pack(side="left", padx=16, pady=10)

        body = ctk.CTkScrollableFrame(modal, fg_color="transparent")
        body.pack(fill="both", expand=True, padx=16, pady=0)
        modal.after(40, lambda: enable_smooth_scroll(body))

        # Section 1: Subtitle អក្សរខ្មែរ (Khmer Subtitles)
        card_sub = ctk.CTkFrame(body, fg_color=BG_CARD, border_width=1, border_color=BORDER_DEFAULT, corner_radius=14)
        card_sub.pack(fill="x", pady=(0, 10))
        add_glass_sheen(card_sub, relwidth=0.86)
        bind_glass_hover(card_sub, normal_border=BORDER_DEFAULT, hover_border=BORDER_ACTIVE)

        ctk.CTkLabel(
            card_sub,
            text="១. កំណត់ Subtitle អក្សរខ្មែរ (Kantumruy Pro):",
            font=ctk.CTkFont(family=FONT_FAMILY_KM, size=12, weight="bold"),
            text_color="#38bdf8"
        ).pack(anchor="w", padx=12, pady=(10, 6))

        chk1 = ctk.CTkCheckBox(
            card_sub,
            text="ដាក់ Subtitle អក្សរខ្មែរលើវីដេអូ (Burn-in Hardsubs)",
            variable=self.var_burn_sub,
            font=ctk.CTkFont(family=FONT_FAMILY_KM, size=11, weight="bold"),
            text_color=TEXT_BODY,
            fg_color=ACCENT_PRIMARY,
            hover_color=ACCENT_HOVER,
            checkmark_color="#ffffff"
        )
        chk1.pack(anchor="w", padx=12, pady=(0, 6))

        chk2 = ctk.CTkCheckBox(
            card_sub,
            text="បង្កើតឯកសារ Subtitle (.srt) សម្រាប់ TikTok/FB/YouTube",
            variable=self.var_export_srt,
            font=ctk.CTkFont(family=FONT_FAMILY_KM, size=11),
            text_color=TEXT_MUTED,
            fg_color=ACCENT_PRIMARY,
            hover_color=ACCENT_HOVER,
            checkmark_color="#ffffff"
        )
        chk2.pack(anchor="w", padx=12, pady=(0, 10))

        grid_style = ctk.CTkFrame(card_sub, fg_color="transparent")
        grid_style.pack(fill="x", padx=12, pady=(0, 8))
        grid_style.grid_columnconfigure(0, weight=1)
        grid_style.grid_columnconfigure(1, weight=1)

        c_col = ctk.CTkFrame(grid_style, fg_color="transparent")
        c_col.grid(row=0, column=0, sticky="ew", padx=(0, 6))
        ctk.CTkLabel(c_col, text="ពណ៌ Highlight Subtitle:", font=ctk.CTkFont(family=FONT_FAMILY_KM, size=11), text_color=TEXT_MUTED).pack(anchor="w")
        m_combo_color = ctk.CTkComboBox(
            c_col,
            values=["ពណ៌លឿង (Yellow Highlight)", "ពណ៌ខៀវខ្ចី (Cyan Highlight)", "ពណ៌បៃតងខ្ចី (Green Highlight)", "ពណ៌ស (White)"],
            font=ctk.CTkFont(family=FONT_FAMILY_KM, size=11),
            fg_color=BG_INPUT,
            border_color=BORDER_DEFAULT,
            button_color=BTN_DARK,
            button_hover_color=BTN_DARK_HOVER,
            height=32,
            command=lambda val: self.combo_sub_color.set(val) if hasattr(self, "combo_sub_color") else None
        )
        if hasattr(self, "combo_sub_color"):
            m_combo_color.set(self.combo_sub_color.get())
        m_combo_color.pack(fill="x", pady=(2, 0))

        s_col = ctk.CTkFrame(grid_style, fg_color="transparent")
        s_col.grid(row=0, column=1, sticky="ew", padx=(6, 0))
        ctk.CTkLabel(s_col, text="ទំហំអក្សរ Subtitle:", font=ctk.CTkFont(family=FONT_FAMILY_KM, size=11), text_color=TEXT_MUTED).pack(anchor="w")
        m_combo_size = ctk.CTkComboBox(
            s_col,
            values=["មធ្យម (36px)", "ធំ (44px)", "តូច (28px)", "ធំបំផុត (52px)"],
            font=ctk.CTkFont(family=FONT_FAMILY_KM, size=11),
            fg_color=BG_INPUT,
            border_color=BORDER_DEFAULT,
            button_color=BTN_DARK,
            button_hover_color=BTN_DARK_HOVER,
            height=32,
            command=lambda val: self.combo_sub_size.set(val) if hasattr(self, "combo_sub_size") else None
        )
        if hasattr(self, "combo_sub_size"):
            m_combo_size.set(self.combo_sub_size.get())
        m_combo_size.pack(fill="x", pady=(2, 0))

        pos_row = ctk.CTkFrame(card_sub, fg_color="transparent")
        pos_row.pack(fill="x", padx=12, pady=(0, 8))
        pos_row.grid_columnconfigure(0, weight=1)
        pos_row.grid_columnconfigure(1, weight=1)

        p_col = ctk.CTkFrame(pos_row, fg_color="transparent")
        p_col.grid(row=0, column=0, sticky="ew", padx=(0, 6))
        ctk.CTkLabel(p_col, text="ទីតាំង Subtitle:", font=ctk.CTkFont(family=FONT_FAMILY_KM, size=11), text_color=TEXT_MUTED).pack(anchor="w")
        m_combo_pos = ctk.CTkComboBox(
            p_col,
            values=["ខាងក្រោម (Bottom)", "កណ្ដាល (Center)", "ខាងលើ (Top)"],
            font=ctk.CTkFont(family=FONT_FAMILY_KM, size=11),
            fg_color=BG_INPUT,
            border_color=BORDER_DEFAULT,
            button_color=BTN_DARK,
            button_hover_color=BTN_DARK_HOVER,
            height=32,
            command=lambda val: self.combo_sub_pos.set(val) if hasattr(self, "combo_sub_pos") else None
        )
        if hasattr(self, "combo_sub_pos"):
            m_combo_pos.set(self.combo_sub_pos.get())
        m_combo_pos.pack(fill="x", pady=(2, 0))

        box_col = ctk.CTkFrame(pos_row, fg_color="transparent")
        box_col.grid(row=0, column=1, sticky="ew", padx=(6, 0))
        ctk.CTkCheckBox(
            box_col,
            text="ផ្ទៃខ្មៅក្រោមអក្សរ (Pill Box)",
            variable=self.var_sub_box,
            font=ctk.CTkFont(family=FONT_FAMILY_KM, size=11),
            text_color=TEXT_BODY,
            fg_color=ACCENT_PRIMARY,
            hover_color=ACCENT_HOVER
        ).pack(anchor="w", pady=(8, 4))
        ctk.CTkCheckBox(
            box_col,
            text="Highlight តាមពាក្យ (Karaoke)",
            variable=self.var_karaoke_sub,
            font=ctk.CTkFont(family=FONT_FAMILY_KM, size=11),
            text_color=TEXT_BODY,
            fg_color=ACCENT_PRIMARY,
            hover_color=ACCENT_HOVER
        ).pack(anchor="w")

        # Section 2: គុណភាពវីដេអូ & សំឡេង (Video Quality & Audio Controls)
        card_vdo = ctk.CTkFrame(body, fg_color=BG_CARD, border_width=1, border_color=BORDER_DEFAULT, corner_radius=14)
        card_vdo.pack(fill="x", pady=(0, 10))
        add_glass_sheen(card_vdo, relwidth=0.86)
        bind_glass_hover(card_vdo, normal_border=BORDER_DEFAULT, hover_border=BORDER_ACTIVE)

        ctk.CTkLabel(
            card_vdo,
            text="២. កាត់តគុណភាពវីដេអូ & កម្រិតសំឡេង (Video Quality & Audio):",
            font=ctk.CTkFont(family=FONT_FAMILY_KM, size=12, weight="bold"),
            text_color="#34d399"
        ).pack(anchor="w", padx=12, pady=(10, 6))

        grid_q = ctk.CTkFrame(card_vdo, fg_color="transparent")
        grid_q.pack(fill="x", padx=12, pady=(0, 10))
        grid_q.grid_columnconfigure(0, weight=1)
        grid_q.grid_columnconfigure(1, weight=1)

        q_col = ctk.CTkFrame(grid_q, fg_color="transparent")
        q_col.grid(row=0, column=0, sticky="ew", padx=(0, 6))
        ctk.CTkLabel(q_col, text="គុណភាពវីដេអូ (Resolution):", font=ctk.CTkFont(family=FONT_FAMILY_KM, size=11), text_color=TEXT_MUTED).pack(anchor="w")
        m_combo_q = ctk.CTkComboBox(
            q_col,
            values=["ច្បាស់ដើម (Original)", "1080p Full HD", "720p HD"],
            font=ctk.CTkFont(family=FONT_FAMILY_KM, size=11),
            fg_color=BG_INPUT,
            border_color=BORDER_DEFAULT,
            button_color=BTN_DARK,
            button_hover_color=BTN_DARK_HOVER,
            height=32,
            command=lambda val: self.combo_vdo_quality.set(val) if hasattr(self, "combo_vdo_quality") else None
        )
        if hasattr(self, "combo_vdo_quality"):
            m_combo_q.set(self.combo_vdo_quality.get())
        m_combo_q.pack(fill="x", pady=(2, 0))

        v_col = ctk.CTkFrame(grid_q, fg_color="transparent")
        v_col.grid(row=0, column=1, sticky="ew", padx=(6, 0))
        ctk.CTkLabel(v_col, text="សំឡេងអត្ថាធិប្បាយ AI:", font=ctk.CTkFont(family=FONT_FAMILY_KM, size=11), text_color=TEXT_MUTED).pack(anchor="w")
        m_combo_b = ctk.CTkComboBox(
            v_col,
            values=["ធម្មតា (100%)", "បង្កើនសំឡេង (125%)", "ច្បាស់ខ្លាំង (150%)"],
            font=ctk.CTkFont(family=FONT_FAMILY_KM, size=11),
            fg_color=BG_INPUT,
            border_color=BORDER_DEFAULT,
            button_color=BTN_DARK,
            button_hover_color=BTN_DARK_HOVER,
            height=32,
            command=lambda val: self.combo_voice_boost.set(val) if hasattr(self, "combo_voice_boost") else None
        )
        if hasattr(self, "combo_voice_boost"):
            m_combo_b.set(self.combo_voice_boost.get())
        m_combo_b.pack(fill="x", pady=(2, 0))

        asp_frame = ctk.CTkFrame(card_vdo, fg_color="transparent")
        asp_frame.pack(fill="x", padx=12, pady=(0, 10))
        ctk.CTkLabel(asp_frame, text="ទម្រង់អេក្រង់ចេញ (Aspect Ratio Export):", font=ctk.CTkFont(family=FONT_FAMILY_KM, size=11), text_color=TEXT_MUTED).pack(anchor="w")
        m_combo_asp = ctk.CTkComboBox(
            asp_frame,
            values=["រក្សាទំហំដើម (Original)", "បញ្ឈរ TikTok / Reels (9:16 Blur-Fill)", "ផ្ដេក YouTube (16:9)"],
            font=ctk.CTkFont(family=FONT_FAMILY_KM, size=11),
            fg_color=BG_INPUT,
            border_color=BORDER_DEFAULT,
            button_color=BTN_DARK,
            button_hover_color=BTN_DARK_HOVER,
            height=32,
            command=lambda val: self.combo_aspect_ratio.set(val) if hasattr(self, "combo_aspect_ratio") else None
        )
        if hasattr(self, "combo_aspect_ratio"):
            m_combo_asp.set(self.combo_aspect_ratio.get())
        m_combo_asp.pack(fill="x", pady=(2, 0))

        # Ducking Slider
        duck_frame = ctk.CTkFrame(card_vdo, fg_color="transparent")
        duck_frame.pack(fill="x", padx=12, pady=(0, 14))

        curr_duck = self.slider_bg_vol.get() if hasattr(self, "slider_bg_vol") else 0.15
        lbl_duck_val = ctk.CTkLabel(
            duck_frame,
            text=f"បន្ថយសំឡេងវីដេអូដើម (Background Ducking): {int(round(curr_duck * 100))}%",
            font=ctk.CTkFont(family=FONT_FAMILY_KM, size=11),
            text_color=TEXT_BODY
        )
        lbl_duck_val.pack(anchor="w")

        def _on_m_duck(val):
            pct = int(round(val * 100))
            lbl_duck_val.configure(text=f"បន្ថយសំឡេងវីដេអូដើម (Background Ducking): {pct}%")
            if hasattr(self, "slider_bg_vol"):
                self.slider_bg_vol.set(val)
            if hasattr(self, "lbl_bg_vol"):
                self.lbl_bg_vol.configure(text=f"បន្ថយសំឡេងដើម (Background Ducking): {pct}%")

        m_slider_duck = ctk.CTkSlider(
            duck_frame,
            from_=0.0,
            to=0.50,
            number_of_steps=50,
            command=_on_m_duck,
            height=16,
            button_color=ACCENT_PRIMARY,
            button_hover_color=ACCENT_HOVER,
            progress_color=ACCENT_PRIMARY
        )
        m_slider_duck.set(curr_duck)
        m_slider_duck.pack(fill="x", pady=(4, 0))

        # Bottom Bar: Save & Close Button
        bot = ctk.CTkFrame(modal, fg_color=BG_TOPBAR, height=54, border_width=1, border_color=BORDER_DEFAULT)
        bot.pack(fill="x", side="bottom")

        def _save_and_close():
            self._refresh_step4_summary()
            self._save_studio_prefs()
            modal.destroy()

        btn_save = ctk.CTkButton(
            bot,
            text="រក្សាទុក និងរួចរាល់ (Save & Close)",
            font=ctk.CTkFont(family=FONT_FAMILY_KM, size=12, weight="bold"),
            fg_color=ACCENT_PRIMARY,
            hover_color=ACCENT_HOVER,
            border_width=1,
            border_color=BORDER_ACTIVE,
            text_color="#ffffff",
            height=38,
            corner_radius=12,
            command=_save_and_close
        )
        btn_save.pack(pady=8, padx=16, fill="x")
        modal.protocol("WM_DELETE_WINDOW", _save_and_close)

    def _get_active_voice_context(self) -> tuple[str, str]:
        """Return (active_voice_label, speaker_gender) matching current UI selection."""
        voice_mode = self.seg_voice_mode.get() if hasattr(self, "seg_voice_mode") else "សំឡេងស្តង់ដារ"
        if "Clone" in voice_mode or "ផ្ទាល់ខ្លួន" in voice_mode:
            v_label = self.combo_clone_voice.get() if hasattr(self, "combo_clone_voice") else "Clone"
            clean_name = v_label.replace("សំឡេង Clone:", "").replace("Clone:", "").strip()
            gender = "neutral"
            for p in voice_manager.get_all():
                if p.get("name") == clean_name:
                    g_val = str(p.get("gender", "")).lower()
                    if "ស្រី" in g_val or "female" in g_val:
                        gender = "female"
                    elif "ប្រុស" in g_val or "male" in g_val:
                        gender = "male"
                    break
            return v_label, gender

        v_label = self.combo_std_voice.get() if hasattr(self, "combo_std_voice") else "ពិសិដ្ឋ (Piseth - ប្រុស)"
        if "ស្រីមុំ" in v_label or "sreymom" in v_label.lower():
            return v_label, "female"
        return v_label, "male"

    def _on_tone_selected(self, choice: str = ""):
        tone_str = choice or (self.combo_tone.get() if hasattr(self, "combo_tone") else NARRATION_STYLES[0])
        preset = get_tone_preset(tone_str)
        if hasattr(self, "lbl_tone_hint"):
            self.lbl_tone_hint.configure(text=preset.get("hint_km", ""))
        self._update_pacing_indicator()
        if self.segments_data and hasattr(self, "btn_regenerate_script"):
            self.btn_regenerate_script.configure(
                text=" បង្កើតថ្មី",
                text_color=ACCENT_CYAN
            )
        self._save_studio_prefs()

    def _on_voice_mode_changed(self, mode: str):
        if "ស្តង់ដារ" in mode:
            if hasattr(self, "frame_clone_voice"):
                self.frame_clone_voice.pack_forget()
            if hasattr(self, "frame_std_voice"):
                self.frame_std_voice.pack(fill="x", padx=12, pady=(0, 6))
            self.combo_voice = self.combo_std_voice
            if hasattr(self, "lbl_cloned_status"):
                self.lbl_cloned_status.configure(
                    text=" សំឡេងស្តង់ដារលឿន (Fast TTS - ០% GPU/VoxCPM)",
                    image=IconRegistry.get_image("check", size=12),
                    text_color="#34d399"
                )
        else:
            if hasattr(self, "frame_std_voice"):
                self.frame_std_voice.pack_forget()
            if hasattr(self, "frame_clone_voice"):
                self.frame_clone_voice.pack(fill="x", padx=12, pady=(0, 6))
            self.combo_voice = self.combo_clone_voice
            self._refresh_clone_label()
            # Pre-warm VoxCPM daemon in background ONLY when user chooses Voice Clone
            def _bg_prewarm():
                try:
                    svc = VoCPMTTSService()
                    if svc.has_local_voxcpm() and not svc.is_clone_daemon_ready():
                        try:
                            self.after(0, lambda: self.lbl_cloned_status.configure(text=" កំពុងរៀបចំ GPU VoxCPM ជាមុន...", text_color="#38bdf8") if hasattr(self, "lbl_cloned_status") and self.lbl_cloned_status.winfo_exists() else None)
                        except Exception:
                            return
                        ok = svc.prewarm_clone_daemon()
                        if ok:
                            try:
                                self.after(0, self._refresh_clone_label)
                            except Exception:
                                pass
                except Exception:
                    pass
            threading.Thread(target=_bg_prewarm, daemon=True).start()
        if self.segments_data:
            self._select_segment(self.active_segment_index)
        self._save_studio_prefs()

    def _on_std_voice_selected(self, choice: str = ""):
        self.combo_voice = self.combo_std_voice
        if hasattr(self, "lbl_cloned_status"):
            self.lbl_cloned_status.configure(
                text=" សំឡេងស្តង់ដារលឿន (Fast TTS - ០% GPU/VoxCPM)",
                image=IconRegistry.get_image("check", size=12),
                text_color="#34d399"
            )
        if self.segments_data:
            self._select_segment(self.active_segment_index)
        self._save_studio_prefs()

    def _on_clone_voice_selected(self, choice: str = ""):
        self.combo_voice = self.combo_clone_voice
        self._refresh_clone_label()
        if self.segments_data:
            self._select_segment(self.active_segment_index)
        self._save_studio_prefs()

    def sync_clone_voice_dropdown(self):
        """Refresh Clone voice dropdown list cleanly without forcing active mode switch."""
        cloned_vals = self._get_cloned_voice_dropdown_values()
        if hasattr(self, "combo_clone_voice"):
            cur = self.combo_clone_voice.get()
            vals = cloned_vals if cloned_vals else ["មិនទាន់មានសំឡេង Clone"]
            self.combo_clone_voice.configure(values=vals)
            if cur in vals:
                self.combo_clone_voice.set(cur)
            else:
                def_p = voice_manager.get_default()
                if def_p:
                    self.combo_clone_voice.set(f"សំឡេង Clone: {def_p.get('name')}")
                else:
                    self.combo_clone_voice.set(vals[0])
        self._refresh_clone_label()

    def _get_cloned_voice_dropdown_values(self):
        vals = []
        for p in voice_manager.get_all():
            vals.append(f"សំឡេង Clone: {p.get('name')}")
        return vals

    def _get_voice_dropdown_values(self):
        vals = [
            "សំឡេងដើម: ពិសិដ្ឋ (Piseth - TTS)",
            "សំឡេងដើម: ស្រីមុំ (Sreymom - TTS)"
        ]
        for p in voice_manager.get_all():
            vname = f"សំឡេង Clone: {p.get('name')}"
            if vname not in vals:
                vals.append(vname)
        return vals

    def _on_voice_selected(self, choice: str = ""):
        self._refresh_clone_label()

    def _refresh_clone_label(self):
        curr = self.combo_clone_voice.get() if hasattr(self, "combo_clone_voice") else ""
        if "Clone" in curr:
            clean_name = curr.replace("សំឡេង Clone:", "").replace("Clone:", "").strip()
            if hasattr(self, "lbl_cloned_status"):
                self.lbl_cloned_status.configure(
                    text=f" AI Voice Cloning (VoxCPM) - សំយោគតាមសំឡេង: {clean_name}",
                    image=IconRegistry.get_image("clone", size=12),
                    text_color=SUCCESS
                )
        else:
            if hasattr(self, "lbl_cloned_status"):
                self.lbl_cloned_status.configure(
                    text=" AI Voice Cloning (VoxCPM) - សំឡេងគំរូផ្ទាល់ខ្លួន",
                    image=IconRegistry.get_image("clone", size=12),
                    text_color="#38bdf8"
                )

    def _on_quick_upload_clone(self):
        f = filedialog.askopenfilename(
            title="ជ្រើសរើសឯកសារសំឡេងសម្រាប់ Clone (Voice Sample)",
            filetypes=[("Audio Files", "*.wav;*.mp3;*.m4a;*.ogg;*.flac"), ("All Files", "*.*")]
        )
        if f:
            profile = voice_manager.add_voice(Path(f).stem, f, "ប្រុស (Male)")
            voice_manager.set_default(profile["id"])
            config_manager.set("cloned_voice_path", f)
            config_manager.set("cloned_voice_name", profile["name"])
            config_manager.set("default_voice", "cloned")
            config_manager.save()
            self.refresh_voice_options(f)
            self.log_viewer.append_log(f"បានបន្ថែមសំឡេងទៅ Voice Library: {profile['name']}", "SUCCESS")
            messagebox.showinfo("ជោគជ័យ", f"បានបញ្ចូលសំឡេង '{profile['name']}' ទៅក្នុង Voice Library ជោគជ័យ!")

    def refresh_voice_options(self, ref_path: str = ""):
        cloned_vals = self._get_cloned_voice_dropdown_values()
        if hasattr(self, "combo_clone_voice"):
            self.combo_clone_voice.configure(values=cloned_vals if cloned_vals else ["មិនទាន់មានសំឡេង Clone"])
            def_p = voice_manager.get_default()
            if def_p:
                self.combo_clone_voice.set(f"សំឡេង Clone: {def_p.get('name')}")
            elif ref_path:
                self.combo_clone_voice.set(f"សំឡេង Clone: {Path(ref_path).stem}")
        if hasattr(self, "seg_voice_mode"):
            self.seg_voice_mode.set("សំឡេង Clone ផ្ទាល់ខ្លួន")
            self._on_voice_mode_changed("សំឡេង Clone ផ្ទាល់ខ្លួន")
        self._refresh_clone_label()

    # ==========================================================
    # 8. WORKFLOW EXECUTION THREADS
    # ==========================================================
    def _validate_inputs(self) -> bool:
        if not self.selected_video_path or not os.path.exists(self.selected_video_path):
            messagebox.showwarning("បញ្ជាក់", "សូមបញ្ចូលឯកសារវីដេអូជាមុនសិន!")
            return False

        g_key = config_manager.get("gemini_api_key", "").strip()
        groq_key = config_manager.get("groq_api_key", "").strip()
        if not g_key and not groq_key:
            messagebox.showwarning("បញ្ជាក់", "សូមចូល Settings ដើម្បីដាក់ Gemini Key ឬ Groq Key!")
            return False

        return True

    def _set_buttons_state(self, state: str):
        self.is_processing = (state == "disabled")
        for btn in [
            getattr(self, "btn_main_action", None),
            getattr(self, "btn_regenerate_script", None),
            getattr(self, "btn_one_click", None),
        ]:
            if btn and btn.winfo_exists():
                btn.configure(state=state)
        if hasattr(self, "btn_main_action") and self.btn_main_action.winfo_exists():
            if self.is_processing:
                self.btn_main_action.configure(fg_color="#1e293b", text_color_disabled=TEXT_DISABLED)
            else:
                self._update_action_mode(self.action_mode)

    def _start_full_pipeline(self):
        if self.is_processing:
            return
        self.cancel_requested = False
        self.current_generation_id += 1
        gen_id = self.current_generation_id
        threading.Thread(target=self._run_full_pipeline_thread, args=(gen_id,), daemon=True).start()

    def _start_script_only(self):
        if self.is_processing:
            return
        self.cancel_requested = False
        self.current_generation_id += 1
        gen_id = self.current_generation_id
        threading.Thread(target=self._run_script_only_thread, args=(gen_id,), daemon=True).start()

    def _start_voice_and_merge(self):
        if self.is_processing:
            return
        if not self.selected_video_path or not os.path.exists(self.selected_video_path):
            messagebox.showwarning("បញ្ជាក់", "សូមបញ្ចូលឯកសារវីដេអូជាមុនសិន!")
            return
        if not self.segments_data and not self._get_full_script_text():
            messagebox.showwarning("បញ្ជាក់", "សូមបញ្ចូល ឬបង្កើតអត្ថបទ Script ជាមុនសិន!")
            return

        # Prompt user to choose where to save the narrated video (default to personal Videos/Downloads, never project cache)
        clean_stem = sanitize_filename(Path(self.selected_video_path).stem)
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        default_name = f"{clean_stem}_{stamp}_narrated.mp4"
        saved_dir = str(config_manager.get("last_export_dir", "") or "").strip()
        initial_dir = None
        if saved_dir and os.path.isdir(saved_dir):
            try:
                if not is_inside_app_dir(saved_dir):
                    initial_dir = saved_dir
            except Exception:
                initial_dir = saved_dir
        if not initial_dir:
            initial_dir = str(get_default_user_videos_dir())

        target_file = filedialog.asksaveasfilename(
            title="ជ្រើសរើសទីតាំងដើម្បីរក្សាទុកវីដេអូ (Save Video As...)",
            initialdir=initial_dir,
            initialfile=default_name,
            defaultextension=".mp4",
            filetypes=[("MP4 Video", "*.mp4"), ("All Files", "*.*")]
        )
        if not target_file:
            # User clicked cancel
            return
        try:
            chosen_parent = str(Path(target_file).resolve().parent)
            if not is_inside_app_dir(chosen_parent):
                config_manager.set("last_export_dir", chosen_parent)
                config_manager.save()
        except Exception:
            pass

        self.cancel_requested = False
        self.current_generation_id += 1
        gen_id = self.current_generation_id
        threading.Thread(target=self._run_voice_merge_thread, args=(gen_id, target_file), daemon=True).start()

    def _generate_script_with_ai(
        self,
        gen_id: int,
        v_path: str,
        goal: str,
        tone: str,
        v_dur: float,
        speaker_gender: str,
        progress_callback: Callable[[str], None]
    ) -> dict:
        """Shared Gemini + Groq script generator respecting exact video duration, tone, and speaker gender."""
        gemini_key = config_manager.get("gemini_api_key", "").strip()
        groq_key = config_manager.get("groq_api_key", "").strip()
        script_data = None

        if gemini_key:
            try:
                self.after(0, lambda: self._update_loading(0.20, "Gemini AI កំពុងវិភាគវីដេអូ និងរៀបរៀង Script តាមទម្រង់សំឡេង..."))
                analyzer = GeminiVideoAnalyzer(
                    api_key=gemini_key,
                    model_name=config_manager.get("gemini_model", DEFAULT_GEMINI_MODEL)
                )
                script_data = analyzer.analyze_and_generate(
                    video_path=v_path,
                    user_goal=goal,
                    tone=tone,
                    voice_gender=speaker_gender,
                    progress_cb=progress_callback,
                    cancel_check=lambda: (gen_id != self.current_generation_id or self.cancel_requested)
                )
            except InterruptedError:
                raise
            except Exception as gem_err:
                if gen_id != self.current_generation_id or self.cancel_requested:
                    raise InterruptedError("ដំណើរការត្រូវបានបោះបង់")
                if groq_key:
                    self.log_viewer.append_log(f"Gemini API Error: {gem_err}. ប្តូរទៅ Groq AI...", "WARNING")
                else:
                    raise gem_err

        if gen_id != self.current_generation_id or self.cancel_requested:
            raise InterruptedError("ដំណើរការត្រូវបានបោះបង់")

        if not script_data and groq_key:
            self.after(0, lambda: self._update_loading(0.25, "កំពុងហៅ Groq AI រៀបចំ Script តាមទម្រង់សំឡេង..."))
            groq_gen = GroqScriptGenerator(
                api_key=groq_key,
                model_name=config_manager.get("groq_model", DEFAULT_GROQ_MODEL)
            )
            script_data = groq_gen.generate_script(
                user_goal=goal,
                video_duration_sec=v_dur,
                tone=tone,
                voice_gender=speaker_gender,
                progress_cb=progress_callback,
                cancel_check=lambda: (gen_id != self.current_generation_id or self.cancel_requested)
            )

        if not script_data:
            raise RuntimeError("មិនអាចបង្កើត Script បានទេ! សូមពិនិត្យមើល API Keys ក្នុងផ្ទាំង Settings។")
        return script_data

    def _run_full_pipeline_thread(self, gen_id: int):
        if not self._validate_inputs():
            return
        if gen_id != self.current_generation_id or self.cancel_requested:
            return
        self.is_processing = True
        self._set_buttons_state("disabled")
        self.after(0, lambda: self._show_loading("ចាប់ផ្តើម 1-Click Pipeline (Script + Voice + Merge)...", 0.05))
        try:
            v_path = self.selected_video_path
            goal = self.txt_goal.get("1.0", "end").strip()
            tone = self.combo_tone.get()
            voice_label, speaker_gender = self._get_active_voice_context()
            v_meta = probe_video(v_path)
            v_dur = float(v_meta.get("duration", 60.0))

            self.log_viewer.append_log("=== ចាប់ផ្តើម CapCut 1-Click Pipeline ===", "INFO")

            def progress_callback(m: str, pct_override: Optional[float] = None):
                if gen_id != self.current_generation_id or self.cancel_requested:
                    return
                self.log_viewer.append_log(m, "INFO")
                if pct_override is not None:
                    p = pct_override
                else:
                    lm = m.lower()
                    p = 0.20
                    if "upload" in lm:
                        p = 0.15
                    elif "processing frames" in lm or "ស៊ុមរូបភាព" in m:
                        p = 0.25
                    elif "កំពុងរៀបរៀង script" in m or "យល់សកម្មភាព" in m or "កំពុងបង្កើត script" in m:
                        p = 0.38
                    elif "ជោគជ័យ" in m and "script" in lm:
                        p = 0.50
                    elif "vocpm" in lm or "voxcpm" in lm or "សំឡេង" in m:
                        p = 0.65
                    elif "ffmpeg" in lm or "កាត់ត" in m or "ducking" in lm:
                        p = 0.88
                    elif "១០០%" in m or "សម្រេច" in m:
                        p = 1.00
                self.after(0, lambda progress=p, msg=m: self._update_loading(progress, msg))

            self.after(0, lambda: self._update_loading(0.12, "កំពុងវិភាគវីដេអូ និងបង្កើត Script អត្ថាធិប្បាយ..."))

            script_data = self._generate_script_with_ai(
                gen_id, v_path, goal, tone, v_dur, speaker_gender, progress_callback
            )

            if gen_id != self.current_generation_id or self.cancel_requested:
                return

            # Extract segments & full script
            self.segments_data = script_data.get("segments", [])
            full_script = script_data.get("full_script", "")
            if not full_script and self.segments_data:
                full_script = " ".join([s.get("text", "") for s in self.segments_data])

            ui_done = threading.Event()
            def _apply_full_script_ui():
                try:
                    self._render_segments_ui()
                    self.txt_full_script.delete("1.0", "end")
                    self.txt_full_script.insert("1.0", full_script)
                finally:
                    ui_done.set()
            self.after(0, _apply_full_script_ui)
            ui_done.wait(timeout=3.0)
            self.after(0, lambda: self._update_loading(0.52, f"បង្កើត Script និង Timecodes ជោគជ័យ ({len(self.segments_data)} segments)!"))
            self.log_viewer.append_log(f"បង្កើត Script និង Timecodes ជោគជ័យ ({len(self.segments_data)} segments)!", "SUCCESS")

            if gen_id != self.current_generation_id or self.cancel_requested:
                return

            self._execute_voice_and_merge(v_path, full_script, progress_callback)
            if gen_id == self.current_generation_id and not self.cancel_requested:
                self.after(0, lambda: self._hide_loading("បានផលិតវីដេអូអត្ថាធិប្បាយជោគជ័យ ១០០%!"))

        except InterruptedError:
            self.log_viewer.append_log("ដំណើរការត្រូវបានបោះបង់ដោយជោគជ័យ។", "WARNING")
            self.after(0, lambda: self._hide_loading("បានបោះបង់ដំណើរការ (Cancelled)"))
        except Exception as e:
            if gen_id == self.current_generation_id and not self.cancel_requested:
                self.log_viewer.append_log(f"បរាជ័យ: {e}", "ERROR")
                self.after(0, lambda err=str(e): (self._hide_loading(f"កំហុស: {err}"), messagebox.showerror("កំហុស", err)))
        finally:
            if gen_id == self.current_generation_id:
                self.is_processing = False
                self.after(0, lambda: self._set_buttons_state("normal"))

    def _run_script_only_thread(self, gen_id: int):
        if not self._validate_inputs():
            return
        if gen_id != self.current_generation_id or self.cancel_requested:
            return
        self.is_processing = True
        self._set_buttons_state("disabled")
        self.after(0, lambda: self._show_loading("កំពុងវិភាគវីដេអូ និងបង្កើត Script អត្ថាធិប្បាយ...", 0.10))
        try:
            v_path = self.selected_video_path
            goal = self.txt_goal.get("1.0", "end").strip()
            tone = self.combo_tone.get()
            voice_label, speaker_gender = self._get_active_voice_context()
            meta = probe_video(v_path)
            v_dur = float(meta.get("duration", 60.0))

            self.log_viewer.append_log(f"=== ចាប់ផ្តើមវិភាគ និងបង្កើត Script ({tone}) ===", "INFO")

            def progress_callback(m: str, pct_override: Optional[float] = None):
                if gen_id != self.current_generation_id or self.cancel_requested:
                    return
                self.log_viewer.append_log(m, "INFO")
                if pct_override is not None:
                    p = pct_override
                else:
                    lm = m.lower()
                    p = 0.30
                    if "upload" in lm:
                        p = 0.25
                    elif "processing frames" in lm:
                        p = 0.45
                    elif "កំពុងរៀបរៀង" in m or "យល់សកម្មភាព" in m:
                        p = 0.65
                    elif "ជោគជ័យ" in m:
                        p = 0.90
                self.after(0, lambda progress=p, msg=m: self._update_loading(progress, msg))

            self.after(0, lambda: self._update_loading(0.20, "កំពុងដំណើរការវិភាគ..."))

            script_data = self._generate_script_with_ai(
                gen_id, v_path, goal, tone, v_dur, speaker_gender, progress_callback
            )

            if gen_id != self.current_generation_id or self.cancel_requested:
                return

            self.segments_data = script_data.get("segments", [])
            full_script = script_data.get("full_script", "")
            if not full_script and self.segments_data:
                full_script = " ".join([s.get("text", "") for s in self.segments_data])

            def _apply_script_only_ui():
                self._render_segments_ui()
                self.txt_full_script.delete("1.0", "end")
                self.txt_full_script.insert("1.0", full_script)
                if hasattr(self, "btn_regenerate_script") and self.btn_regenerate_script.winfo_exists():
                    self.btn_regenerate_script.configure(
                        text=" បង្កើតថ្មី",
                        text_color=TEXT_BODY
                    )
            self.after(0, _apply_script_only_ui)

            # Auto-save project in Video Library
            try:
                save_speed, save_pitch = effective_voice_params(tone, config_manager.get("speech_speed", 1.0))
                project_manager.save_project(
                    title=self.entry_title.get().strip() or Path(v_path).stem,
                    video_path=v_path,
                    segments=self.segments_data,
                    goal=goal,
                    tone=tone,
                    voice=voice_label,
                    speed=save_speed,
                    voice_id=self._selected_voice_id(),
                    pitch=save_pitch,
                    category=self.combo_category.get() if hasattr(self, "combo_category") else "General",
                    duration=meta.get("duration", 0.0),
                    resolution=meta.get("resolution", "1080p")
                )
            except Exception as save_err:
                app_logger.debug(f"Auto-save project note: {save_err}")

            self.after(0, lambda: self._update_loading(0.95, "កំពុងផ្ទុក Script ទៅក្នុងតារាង..."))
            self.log_viewer.append_log("បង្កើត Script រួចរាល់! លោកអ្នកអាចកែសម្រួលពាក្យពេចន៍ក្នុងតារាង រួចចុចបង្កើតសំឡេង។", "SUCCESS")
            self.after(0, lambda: self._hide_loading("បានបង្កើត Script និង Timecodes រួចរាល់!"))

        except InterruptedError:
            self.log_viewer.append_log("ដំណើរការបង្កើត Script ត្រូវបានបោះបង់ដោយជោគជ័យ។", "WARNING")
            self.after(0, lambda: self._hide_loading("បានបោះបង់ដំណើរការ (Cancelled)"))
        except Exception as e:
            if gen_id == self.current_generation_id and not self.cancel_requested:
                self.log_viewer.append_log(f"បរាជ័យ: {e}", "ERROR")
                self.after(0, lambda err=str(e): (self._hide_loading(f"កំហុស: {err}"), messagebox.showerror("កំហុស", err)))
        finally:
            if gen_id == self.current_generation_id:
                self.is_processing = False
                self.after(0, lambda: self._set_buttons_state("normal"))

    def _run_voice_merge_thread(self, gen_id: int, target_file: Optional[str] = None):
        if not self.selected_video_path or not os.path.exists(self.selected_video_path):
            messagebox.showwarning("បញ្ជាក់", "សូមបញ្ចូលឯកសារវីដេអូជាមុនសិន!")
            return

        text = self._get_full_script_text()
        if not text:
            messagebox.showwarning("បញ្ជាក់", "សូមបញ្ចូលអត្ថបទ Script សម្រាប់បង្កើតសំឡេង!")
            return

        if gen_id != self.current_generation_id or self.cancel_requested:
            return

        self.is_processing = True
        self._set_buttons_state("disabled")
        self.after(0, lambda: self._show_loading("កំពុងត្រួតពិនិត្យវីដេអូ និងរៀបចំបន្ទាត់ពេលវេលា...", 0.05))
        last_progress = [0.05]

        def progress_callback(m: str, pct_override: Optional[float] = None):
            if gen_id != self.current_generation_id or self.cancel_requested:
                return
            self.log_viewer.append_log(m, "INFO")
            if pct_override is not None:
                p = pct_override
            else:
                lm = m.lower()
                p = last_progress[0]
                if "ទាញយក" in m or "ផ្ទុក" in m:
                    p = max(p, 0.10)
                elif "ស៊ីចង្វាក់" in m and "១០០%" in m:
                    p = max(p, 0.78)
                elif "subtitle" in lm or "hardsub" in lm:
                    p = max(p, 0.80)
                elif "ffmpeg" in lm or "muxing" in lm or "កាត់ត" in m:
                    p = max(p, 0.85)
                elif "រក្សាទុក" in m:
                    p = max(p, 0.96)
                elif "សម្រេចជោគជ័យ ១០០%" in m:
                    p = 1.00
            last_progress[0] = p
            self.after(0, lambda progress=p, msg=m: self._update_loading(progress, msg))

        try:
            self._execute_voice_and_merge(self.selected_video_path, text, progress_callback, target_output_video=target_file)
            if gen_id == self.current_generation_id and not self.cancel_requested:
                self.after(0, lambda: self._hide_loading("បានផលិតសំឡេង និងផ្គុំ Video រួចរាល់!"))
        except InterruptedError:
            self.log_viewer.append_log("ដំណើរការផលិតសំឡេងត្រូវបានបោះបង់ដោយជោគជ័យ។", "WARNING")
            self.after(0, lambda: self._hide_loading("បានបោះបង់ដំណើរការ (Cancelled)"))
        except Exception as e:
            if gen_id == self.current_generation_id and not self.cancel_requested:
                self.log_viewer.append_log(f"បរាជ័យ: {e}", "ERROR")
                self.after(0, lambda err=str(e): (self._hide_loading(f"កំហុស: {err}"), messagebox.showerror("កំហុស", err)))
        finally:
            if gen_id == self.current_generation_id:
                self.is_processing = False
                self.after(0, lambda: self._set_buttons_state("normal"))

    def _selected_voice_id(self) -> str:
        """Id of the voice selected in the Studio: "piseth", "sreymom", a clone profile id, or
        "custom" when the clone voice has no saved profile."""
        voice_mode = self.seg_voice_mode.get() if hasattr(self, "seg_voice_mode") else "សំឡេងស្តង់ដារ"
        if "Clone" in voice_mode or "ផ្ទាល់ខ្លួន" in voice_mode:
            label = self.combo_clone_voice.get() if hasattr(self, "combo_clone_voice") else ""
            name = label.replace("សំឡេង Clone:", "").replace("Clone:", "").strip()
            for profile in voice_manager.get_all():
                if profile.get("name") == name:
                    return profile.get("id") or "custom"
            return "custom"
        label = self.combo_std_voice.get() if hasattr(self, "combo_std_voice") else ""
        return "sreymom" if ("ស្រីមុំ" in label or "sreymom" in label.lower()) else "piseth"

    def _confirm_export_despite_cut(self, message: str) -> bool:
        """Ask whether to export although narration would be cut at the video end.

        Called from the export worker thread: the dialog runs on the UI thread and this call waits
        for the answer. Closing the dialog counts as Cancel.
        """
        if threading.current_thread() is threading.main_thread():
            return self._show_cut_warning_dialog(message)
        answer = {"export": False}
        done = threading.Event()

        def _ask():
            try:
                answer["export"] = self._show_cut_warning_dialog(message)
            except Exception as dlg_err:
                app_logger.warning(f"Cut warning dialog failed: {dlg_err}")
            finally:
                done.set()

        self.after(0, _ask)
        done.wait()
        return answer["export"]

    def _show_cut_warning_dialog(self, message: str) -> bool:
        """Modal dialog with the cut warning. Returns True for Export anyway, False for Cancel."""
        result = {"export": False}
        dlg = ctk.CTkToplevel(self)
        dlg.title("សំឡេងលើសវីដេអូ (Narration past video end)")
        dlg.configure(fg_color=BG_ROOT)
        dlg.resizable(False, False)
        dlg.transient(self.winfo_toplevel())

        card = ctk.CTkFrame(dlg, fg_color=BG_CARD, border_width=1, border_color=BORDER_DEFAULT, corner_radius=14)
        card.pack(fill="both", expand=True, padx=16, pady=16)
        ctk.CTkLabel(
            card, text=message, justify="left", anchor="w", wraplength=460,
            font=ctk.CTkFont(family=FONT_FAMILY_KM, size=12), text_color=TEXT_BODY,
        ).pack(fill="x", padx=16, pady=(16, 12))

        def _close(export: bool):
            result["export"] = export
            try:
                dlg.grab_release()
            except Exception:
                pass
            dlg.destroy()

        btn_row = ctk.CTkFrame(card, fg_color="transparent")
        btn_row.pack(fill="x", padx=16, pady=(0, 16))
        btn_font = ctk.CTkFont(family=FONT_FAMILY_KM, size=12, weight="bold")
        btn_cancel = ctk.CTkButton(
            btn_row, text="បោះបង់ (Cancel)", font=btn_font, height=34,
            fg_color=BTN_DARK, hover_color=BTN_DARK_HOVER, text_color=TEXT_TITLE,
            command=lambda: _close(False),
        )
        btn_cancel.pack(side="right")
        ctk.CTkButton(
            btn_row, text="នាំចេញទោះយ៉ាងណា (Export anyway)", font=btn_font, height=34,
            fg_color=DANGER, hover_color=DANGER_HOVER, text_color="#ffffff",
            command=lambda: _close(True),
        ).pack(side="right", padx=(0, 8))

        dlg.protocol("WM_DELETE_WINDOW", lambda: _close(False))
        dlg.bind("<Escape>", lambda e: _close(False))

        def _grab():
            try:
                dlg.grab_set()
                btn_cancel.focus_set()
            except Exception:
                pass

        dlg.after(50, _grab)
        dlg.wait_window()
        return result["export"]

    def _execute_voice_and_merge(
        self,
        video_path: str,
        script_text: str,
        progress_cb: Optional[Callable[[str], None]] = None,
        target_output_video: Optional[str] = None
    ):
        out_dir = config_manager.get_output_dir()
        out_dir.mkdir(parents=True, exist_ok=True)

        def notify(m: str):
            self.log_viewer.append_log(m, "INFO")
            if progress_cb:
                progress_cb(m)

        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        clean_name = sanitize_filename(Path(video_path).stem)
        temp_audio = str(out_dir / f"{clean_name}_{stamp}_narration.wav")
        final_video = target_output_video or str(out_dir / f"{clean_name}_{stamp}_narrated.mp4")

        # 1. Synthesize Audio (Standard Khmer TTS or Cloned Voice)
        if self.cancel_requested:
            raise InterruptedError("ដំណើរការត្រូវបានបោះបង់")

        mode_str = "auto"
        saved_mode = config_manager.get("tts_mode", "Auto (Local VoxCPM / Cloud Fallback)")
        if "Local" in saved_mode:
            mode_str = "local"
        elif "Cloud" in saved_mode:
            mode_str = "cloud"
        else:
            mode_str = "auto"

        tts_service = VoCPMTTSService(
            api_key=config_manager.get("vocpm_api_key", ""),
            api_url=config_manager.get("vocpm_api_url", "https://api.vocpm.net/api/v1/tts"),
            mode=mode_str
        )

        voice_mode = self.seg_voice_mode.get() if hasattr(self, "seg_voice_mode") else "សំឡេងស្តង់ដារ"
        selected_tone = self.combo_tone.get() if hasattr(self, "combo_tone") else ""
        tone_preset = NARRATION_TONE_PRESETS.get(selected_tone, {})
        eff_speed, eff_pitch = effective_voice_params(selected_tone, config_manager.get("speech_speed", 1.0))

        ref_audio = None
        prompt_txt = None
        style_instr = tone_preset.get("style", "")

        if "Clone" in voice_mode or "ផ្ទាល់ខ្លួន" in voice_mode:
            voice = "custom"
            voice_label = self.combo_clone_voice.get() if hasattr(self, "combo_clone_voice") else "Clone"
            clean_name = voice_label.replace("សំឡេង Clone:", "").replace("Clone:", "").strip()
            matched = None
            for p in voice_manager.get_all():
                if p.get("name") == clean_name:
                    matched = p
                    break
            if matched:
                ref_audio = matched.get("file_path")
            else:
                ref_audio = config_manager.get("cloned_voice_path")

            prompt_txt = config_manager.get("cloned_voice_prompt", "")
            style_instr = config_manager.get("cloned_voice_style", "") or tone_preset.get("style", "")
            if not ref_audio or not os.path.exists(str(ref_audio)):
                raise RuntimeError("សូម Upload សំឡេងគំរូជាមុនសិន ដោយចុចលើប៊ូតុង [+ Clone]!")
        else:
            voice_label = self.combo_std_voice.get() if hasattr(self, "combo_std_voice") else "ពិសិដ្ឋ"
            if "ស្រីមុំ" in voice_label or "sreymom" in voice_label.lower():
                voice = "sreymom"
            else:
                voice = "piseth"

        v_meta = probe_video(video_path)
        v_duration = float(v_meta.get("duration", 60.0))

        # Precision Timeline Alignment: Synthesize per segment and align to exact video motion timecodes
        synced_segments_for_subs = [dict(s) for s in self.segments_data] if self.segments_data else []
        if self.segments_data and len(self.segments_data) > 0:
            notify(f"កំពុងផលិតសំឡេងស៊ីចង្វាក់គ្នា ({len(self.segments_data)} ឈុត) តាមពេលវេលាវីដេអូ...")
            temp_seg_dir = APP_CACHE_DIR / "seg_tmp"
            temp_seg_dir.mkdir(parents=True, exist_ok=True)

            rate = 24000
            total_samples = master_length(v_duration, rate)
            import numpy as np
            import wave
            master_samples = np.zeros(total_samples, dtype=np.int32)

            is_standard = (voice != "custom")
            valid_segs = [(idx, seg) for idx, seg in enumerate(self.segments_data) if seg.get("text", "").strip()]
            synthesized_results = {}

            if is_standard and len(valid_segs) > 1:
                # High-speed parallel synthesis (up to 6 concurrent workers) for Piseth / Sreymom (strictly Standard TTS)
                import concurrent.futures

                def _synth_worker(item):
                    if self.cancel_requested:
                        return None
                    i, s = item
                    st_txt = s.get("text", "").strip()
                    wav_file = str(temp_seg_dir / f"seg_{i}_{os.getpid()}.wav")
                    try:
                        tts_service.synthesize(
                            text=st_txt,
                            output_file_path=wav_file,
                            voice=voice,
                            speed=eff_speed,
                            pitch=eff_pitch,
                            progress_cb=None
                        )
                    except Exception:
                        time.sleep(0.25)
                        tts_service.synthesize(
                            text=st_txt,
                            output_file_path=wav_file,
                            voice=voice,
                            speed=eff_speed,
                            pitch=eff_pitch,
                            progress_cb=None
                        )
                    return i, s, wav_file

                completed_count = 0
                max_w = min(6, len(valid_segs))
                with concurrent.futures.ThreadPoolExecutor(max_workers=max_w) as executor:
                    futures = [executor.submit(_synth_worker, item) for item in valid_segs]
                    for fut in concurrent.futures.as_completed(futures):
                        if self.cancel_requested:
                            raise InterruptedError("ដំណើរការត្រូវបានបោះបង់")
                        res = fut.result()
                        if not res:
                            continue
                        i, s, wav_path = res
                        synthesized_results[i] = (s, wav_path)
                        completed_count += 1
                        pct = 0.15 + (completed_count / len(valid_segs)) * 0.60
                        step_msg = f"ផលិតសំឡេងជោគជ័យ {completed_count}/{len(valid_segs)} (ម៉ោង {s.get('start', '00:00')})..."
                        self.after(0, lambda p=pct, m=step_msg: self._update_loading(p, m))
                        self.log_viewer.append_log(step_msg, "INFO")
            else:
                # Sequential synthesis for Custom Cloned Voice (VoxCPM) or single segment
                for pos, (idx, seg) in enumerate(valid_segs):
                    if self.cancel_requested:
                        raise InterruptedError("ដំណើរការត្រូវបានបោះបង់")

                    seg_txt = seg.get("text", "").strip()
                    seg_wav = str(temp_seg_dir / f"seg_{idx}_{os.getpid()}.wav")

                    pct_start = 0.15 + (pos / len(valid_segs)) * 0.60
                    pct_done = 0.15 + ((pos + 1) / len(valid_segs)) * 0.60
                    step_msg = f"ផលិតសំឡេងឈុតទី {pos+1}/{len(valid_segs)} (ម៉ោង {seg.get('start', '00:00')})..."
                    self.after(0, lambda p=pct_start, m=step_msg: self._update_loading(p, m))
                    self.log_viewer.append_log(step_msg, "INFO")

                    def _clone_prog_cb(msg_txt, cur_p=pct_start):
                        p_use = 0.10 if ("ទាញយក" in msg_txt or "ផ្ទុក" in msg_txt) else cur_p
                        self.after(0, lambda m=msg_txt, p=p_use: self._update_loading(p, m))
                        self.log_viewer.append_log(msg_txt, "INFO")
                    try:
                        tts_service.synthesize(
                            text=seg_txt,
                            output_file_path=seg_wav,
                            voice=voice,
                            speed=eff_speed,
                            pitch=eff_pitch,
                            progress_cb=_clone_prog_cb,
                            reference_audio=ref_audio,
                            prompt_text=prompt_txt,
                            control_instruction=style_instr
                        )
                    except Exception as seg_err:
                        app_logger.warning(f"Retrying segment {idx+1} after pause: {seg_err}")
                        time.sleep(0.8)
                        tts_service.synthesize(
                            text=seg_txt,
                            output_file_path=seg_wav,
                            voice=voice,
                            speed=eff_speed,
                            pitch=eff_pitch,
                            progress_cb=_clone_prog_cb,
                            reference_audio=ref_audio,
                            prompt_text=prompt_txt,
                            control_instruction=style_instr
                        )

                    self.after(0, lambda p=pct_done, m=f"ផលិតសំឡេងជោគជ័យ {pos+1}/{len(valid_segs)}": self._update_loading(p, m))
                    synthesized_results[idx] = (seg, seg_wav)

            # Mix in strict chronological order locked to video movement timestamps (ZERO overlap)
            planner = LayoutPlanner(rate, len(master_samples))
            placements = []
            for pos, (idx, _) in enumerate(valid_segs):
                if idx not in synthesized_results:
                    continue
                s, wav_path = synthesized_results[idx]
                if os.path.exists(wav_path) and os.path.getsize(wav_path) > 100:
                    try:
                        with wave.open(wav_path, "rb") as wf:
                            seg_ch = wf.getnchannels()
                            seg_rate = wf.getframerate()
                            raw_data = wf.readframes(wf.getnframes())
                        seg_pcm = np.frombuffer(raw_data, dtype=np.int16).astype(np.float32)
                        if seg_ch > 1:
                            seg_pcm = seg_pcm.reshape(-1, seg_ch).mean(axis=1)
                        # Resample if needed (e.g. VoxCPM outputs 48kHz while master timeline is 24kHz)
                        if seg_rate != rate and len(seg_pcm) > 1:
                            new_len = max(1, int(round(len(seg_pcm) * (rate / float(seg_rate)))))
                            old_x = np.linspace(0.0, 1.0, len(seg_pcm))
                            new_x = np.linspace(0.0, 1.0, new_len)
                            seg_pcm = np.interp(new_x, old_x, seg_pcm)
                        # Peak-normalize so cloned voices are loud and crystal clear
                        peak = float(np.max(np.abs(seg_pcm))) if len(seg_pcm) > 0 else 0.0
                        if peak > 200.0:
                            seg_pcm = seg_pcm * (28000.0 / peak)
                        seg_int32 = np.clip(seg_pcm, -32768, 32767).astype(np.int32)

                        # Start at the video timestamp without overlapping the previous take, and
                        # speed up (atempo, at most 1.35x) a take that would run into the next line.
                        next_seg = valid_segs[pos + 1][1] if pos + 1 < len(valid_segs) else None
                        actual_start, fit_ratio = planner.propose(s, len(seg_int32), next_seg)
                        if fit_ratio != 1.0:
                            fitted_wav = wav_path + ".fit.wav"
                            try:
                                ff_flags = no_window_flags()
                                subprocess.run(
                                    [get_ffmpeg_binary(), "-y", "-i", wav_path, "-ac", "1", "-ar", str(rate), "-filter:a", f"atempo={atempo_arg(fit_ratio)}", fitted_wav],
                                    stdout=subprocess.DEVNULL,
                                    stderr=subprocess.DEVNULL,
                                    creationflags=ff_flags,
                                    check=True,
                                )
                                if os.path.exists(fitted_wav) and os.path.getsize(fitted_wav) > 100:
                                    with wave.open(fitted_wav, "rb") as fwf:
                                        f_raw = fwf.readframes(fwf.getnframes())
                                    f_pcm = np.frombuffer(f_raw, dtype=np.int16).astype(np.float32)
                                    f_peak = float(np.max(np.abs(f_pcm))) if len(f_pcm) > 0 else 0.0
                                    if f_peak > 200.0:
                                        f_pcm = f_pcm * (28000.0 / f_peak)
                                    seg_int32 = np.clip(f_pcm, -32768, 32767).astype(np.int32)
                            except Exception:
                                pass
                            finally:
                                try:
                                    if os.path.exists(fitted_wav):
                                        os.remove(fitted_wav)
                                except Exception:
                                    pass

                        placement = planner.commit(idx, actual_start, fit_ratio, len(seg_int32))
                        placements.append(placement)
                        if placement.placed:
                            # Soft 15ms fade-in/out on slice to prevent clicks/pops at boundaries
                            fade_n = min(int(0.015 * rate), len(seg_int32) // 6)
                            if fade_n > 8:
                                seg_f = seg_int32.astype(np.float32)
                                seg_f[:fade_n] *= np.linspace(0.0, 1.0, fade_n, dtype=np.float32)
                                seg_f[-fade_n:] *= np.linspace(1.0, 0.0, fade_n, dtype=np.float32)
                                seg_int32 = seg_f.astype(np.int32)
                            master_samples[placement.start:placement.end] = seg_int32[:placement.end - placement.start]
                            if 0 <= idx < len(synced_segments_for_subs):
                                sub_start, sub_end = subtitle_timecodes(placement)
                                synced_segments_for_subs[idx]["start"] = sub_start
                                synced_segments_for_subs[idx]["end"] = sub_end
                    except Exception as mix_e:
                        app_logger.warning(f"Error mixing segment {idx}: {mix_e}")
                    finally:
                        try:
                            os.remove(wav_path)
                        except Exception:
                            pass

            # Write master timeline WAV file with instant numpy conversion
            master_clipped = np.clip(master_samples, -32768, 32767).astype(np.int16)
            with wave.open(temp_audio, "wb") as wf:
                wf.setnchannels(1)
                wf.setsampwidth(2)
                wf.setframerate(rate)
                wf.writeframes(master_clipped.tobytes())

            notify("សំឡេងត្រូវបានផ្គុំស៊ីចង្វាក់គ្នាតាមម៉ោងវីដេអូ ១០០%!")

            # Narration that still runs past the video end is cut: say so before exporting.
            cut_warning = cut_warning_text(placements)
            if cut_warning:
                cut_log = cut_log_text(placements)
                app_logger.warning(cut_log)
                self.log_viewer.append_log(cut_log, "WARNING")
                if not self._confirm_export_despite_cut(cut_warning):
                    try:
                        os.remove(temp_audio)
                    except Exception:
                        pass
                    self.log_viewer.append_log("Export cancelled: narration past video end", "WARNING")
                    raise InterruptedError("បានបោះបង់ការនាំចេញ ព្រោះសំឡេងលើសវីដេអូ")
                self.log_viewer.append_log("Export anyway: narration past video end will be cut", "WARNING")
        else:
            self.after(0, lambda: self._update_loading(0.60, "កំពុងផលិតសំឡេងភាសាខ្មែរ (Khmer TTS)..."))
            tts_service.synthesize(
                text=script_text,
                output_file_path=temp_audio,
                voice=voice,
                speed=eff_speed,
                progress_cb=notify,
                reference_audio=ref_audio,
                prompt_text=prompt_txt,
                control_instruction=style_instr
            )

        # 2. Merge Audio & Video & Khmer Subtitles
        if self.cancel_requested:
            raise InterruptedError("ដំណើរការត្រូវបានបោះបង់")

        # Subtitle Handling (ASS Hardsubs & SRT Softsubs)
        subtitles_ass_path = None
        burn_subs = getattr(self, "var_burn_sub", None) and bool(self.var_burn_sub.get())
        export_srt = getattr(self, "var_export_srt", None) and bool(self.var_export_srt.get())

        if self.segments_data and len(self.segments_data) > 0:
            color_choice = "yellow"
            if hasattr(self, "combo_sub_color"):
                c_val = self.combo_sub_color.get().lower()
                if "cyan" in c_val or "ខៀវ" in c_val:
                    color_choice = "cyan"
                elif "green" in c_val or "បៃតង" in c_val:
                    color_choice = "green"
                elif "white" in c_val or "ស" in c_val:
                    color_choice = "white"
                else:
                    color_choice = "yellow"

            font_size = 38
            if hasattr(self, "combo_sub_size"):
                import re
                m = re.search(r"(\d+)", self.combo_sub_size.get())
                if m:
                    font_size = int(m.group(1))

            aspect_ratio = "original"
            if hasattr(self, "combo_aspect_ratio"):
                a_val = self.combo_aspect_ratio.get().lower()
                if "9:16" in a_val or "tiktok" in a_val:
                    aspect_ratio = "9:16"
                elif "16:9" in a_val or "youtube" in a_val:
                    aspect_ratio = "16:9"

            res_x, res_y = 1920, 1080
            if aspect_ratio == "9:16":
                res_x, res_y = 1080, 1920
            elif aspect_ratio == "16:9":
                res_x, res_y = 1920, 1080
            else:
                try:
                    res_str = v_meta.get("resolution", "1920x1080")
                    if "x" in res_str:
                        rx, ry = res_str.split("x")
                        res_x, res_y = int(rx), int(ry)
                except Exception:
                    pass

            sub_pos = self.combo_sub_pos.get() if hasattr(self, "combo_sub_pos") else "bottom"
            sub_box = bool(self.var_sub_box.get()) if hasattr(self, "var_sub_box") else False
            karaoke_hl = bool(self.var_karaoke_sub.get()) if hasattr(self, "var_karaoke_sub") else True

            if burn_subs:
                sub_tmp_dir = APP_CACHE_DIR / "sub_tmp"
                sub_tmp_dir.mkdir(parents=True, exist_ok=True)
                temp_ass = str(sub_tmp_dir / f"{Path(final_video).stem}.ass")
                try:
                    generate_ass_file(
                        synced_segments_for_subs,
                        temp_ass,
                        font_size=font_size,
                        color_choice=color_choice,
                        res_x=res_x,
                        res_y=res_y,
                        sub_position=sub_pos,
                        sub_box=sub_box,
                        karaoke_highlight=karaoke_hl,
                    )
                    subtitles_ass_path = temp_ass
                    notify("បានរៀបចំ Subtitle អក្សរខ្មែរ (Kantumruy Pro) រួចរាល់!")
                except Exception as ass_err:
                    app_logger.warning(f"Could not generate ASS subtitle: {ass_err}")

            if export_srt:
                srt_path = str(Path(final_video).with_suffix(".srt"))
                try:
                    generate_srt_file(synced_segments_for_subs, srt_path)
                    notify(f"បានបង្កើតឯកសារ Subtitle (.srt): {Path(srt_path).name}")
                except Exception as srt_err:
                    app_logger.warning(f"Could not generate SRT subtitle: {srt_err}")

        # Quality & Audio ducking settings from Step 4 UI
        video_quality = "original"
        if hasattr(self, "combo_vdo_quality"):
            q_val = self.combo_vdo_quality.get().lower()
            if "1080p" in q_val:
                video_quality = "1080p"
            elif "720p" in q_val:
                video_quality = "720p"

        aspect_ratio = "original"
        if hasattr(self, "combo_aspect_ratio"):
            a_val = self.combo_aspect_ratio.get().lower()
            if "9:16" in a_val or "tiktok" in a_val:
                aspect_ratio = "9:16"
            elif "16:9" in a_val or "youtube" in a_val:
                aspect_ratio = "16:9"

        bg_vol = float(config_manager.get("bg_audio_volume", 0.15))
        if hasattr(self, "slider_bg_vol"):
            try:
                bg_vol = float(self.slider_bg_vol.get())
            except Exception:
                pass

        narration_vol = 1.0
        if hasattr(self, "combo_voice_boost"):
            b_val = self.combo_voice_boost.get()
            if "150%" in b_val:
                narration_vol = 1.5
            elif "125%" in b_val:
                narration_vol = 1.25

        self.after(0, lambda: self._update_loading(0.85, "សំឡេងត្រូវបានបង្កើតរួចរាល់! កំពុងកាត់តវីដេអូ Subtitle និងផ្គុំសំឡេង..."))
        processor = VideoAudioProcessor()

        def _ff_percent(frac: float, msg: str):
            p = 0.85 + max(0.0, min(1.0, frac)) * 0.12
            self.after(0, lambda prog=p, txt=msg: self._update_loading(prog, txt))

        try:
            processor.merge_narration(
                video_path=video_path,
                narration_audio_path=temp_audio,
                output_path=final_video,
                keep_original_audio=bool(config_manager.get("keep_original_audio", True)),
                bg_audio_volume=bg_vol,
                narration_volume=narration_vol,
                subtitles_ass_path=subtitles_ass_path,
                video_quality=video_quality,
                aspect_ratio=aspect_ratio,
                progress_cb=notify,
                percent_cb=_ff_percent,
                cancel_check=lambda: bool(self.cancel_requested),
            )
        finally:
            for tmp_p in (subtitles_ass_path, temp_audio):
                if tmp_p and os.path.exists(tmp_p):
                    try:
                        os.remove(tmp_p)
                    except Exception:
                        pass
        self.after(0, lambda: self._update_loading(0.98, "កំពុងរក្សាទុកវីដេអូសម្រេច..."))

        self.final_video_path = final_video
        self.after(0, self._show_export_result_card)
        self.after(0, lambda fp=final_video: messagebox.showinfo("ជោគជ័យ", f"វីដេអូសម្រេចត្រូវបានរក្សាទុកដោយជោគជ័យ!\n\nទីតាំង:\n{fp}"))

        # Auto-save / update in Video Library
        try:
            meta = probe_video(video_path)
            project_manager.save_project(
                title=self.entry_title.get().strip() or Path(video_path).stem,
                video_path=video_path,
                segments=self.segments_data,
                goal=self.txt_goal.get("1.0", "end").strip() if hasattr(self, "txt_goal") else "",
                tone=self.combo_tone.get() if hasattr(self, "combo_tone") else "",
                voice=voice_label,
                speed=eff_speed,
                voice_id=self._selected_voice_id(),
                pitch=eff_pitch,
                category=self.combo_category.get() if hasattr(self, "combo_category") else "General",
                final_video_path=final_video,
                duration=meta.get("duration", 0.0),
                resolution=meta.get("resolution", "1080p")
            )
        except Exception as save_err:
            app_logger.debug(f"Auto-save project note: {save_err}")

        self.log_viewer.append_log("=== ដំណើរការផលិតវីដេអូសម្រេចដោយជោគជ័យ ១០០% ===", "SUCCESS")
