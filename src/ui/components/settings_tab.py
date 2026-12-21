import os
import threading
import webbrowser
from pathlib import Path
from typing import Optional, Callable
import customtkinter as ctk
from tkinter import filedialog, messagebox, colorchooser

from src.core.config import config_manager
from src.core.constants import DEFAULT_GEMINI_MODEL, DEFAULT_GROQ_MODEL, SUPPORTED_GEMINI_MODELS, SUPPORTED_GROQ_MODELS, OUTPUT_DIR
from src.core.project_manager import project_manager
from src.utils.ffmpeg_utils import detect_hardware_encoder
from src.utils.editor_launch import qt_available
from src.ui.theme import (
    BG_ROOT, BG_TOPBAR, BG_CARD, BG_CARD_ELEVATED, BG_INPUT, BORDER_DEFAULT, BORDER_SUBTLE, BORDER_ACTIVE,
    TEXT_TITLE, TEXT_BODY, TEXT_MUTED, TEXT_DISABLED, ACCENT_PRIMARY, ACCENT_HOVER,
    BTN_DARK, BTN_DARK_HOVER, SUCCESS, SUCCESS_BG, DANGER,
    FONT_FAMILY_UI, FONT_FAMILY_KM, FONT_FAMILY_MONO,
    THEME_PRESETS, CUSTOM_COLOR_ROLES, get_active_theme_config,
    get_resolved_role_colors, apply_theme_tokens, is_valid_hex,
)
from src.ui.icons import IconRegistry
from src.ui.liquid_glass import add_glass_sheen, bind_glass_hover, get_glass_orb
from src.ui.khmer_ime import enable_khmer_typing
from src.ui.ui_utils import enable_smooth_scroll, refresh_scroll_region

COLOR_BLUE_BTN = ACCENT_PRIMARY
COLOR_BLUE_BTN_HOVER = ACCENT_HOVER
COLOR_GREEN_BTN = "#10b981"
COLOR_GREEN_BTN_HOVER = "#059669"
COLOR_RED_BTN = "#ef4444"
COLOR_RED_BTN_HOVER = "#dc2626"


class SettingsTab(ctk.CTkFrame):
    """
    Modern Settings Tab with airy cards and pure vector icons (zero emojis):
    - Working filter pills: All, AI Studio, API Keys, Voice & Audio, Video Output, System & Data
    - Google Gemini & Groq API Key cards with mask/reveal, Save, Test (using active model + timeout), Clear
    - Full Voice Audio prefs: Standard vs Clone separation info, Speech Speed slider, Ducking slider, Keep Original Audio switch
    - Output folder picker + real Storage Cache cleanup & DB cleanup synced to LibraryTab
    """

    def __init__(self, master, on_log=None, on_db_cleared=None, on_theme_changed=None, **kwargs):
        super().__init__(master, fg_color=BG_ROOT, **kwargs)
        self.on_log = on_log
        self.on_db_cleared = on_db_cleared
        self.on_theme_changed = on_theme_changed
        self.active_category = "all"
        self.gemini_revealed = False
        self.groq_revealed = False
        self._pending_preset, self._pending_custom_colors = get_active_theme_config()
        self._color_role_controls = {}
        self._preset_buttons = {}

        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(2, weight=1)

        self._build_header()
        self._build_category_pills()
        self._build_scroll_content()
        self._build_sticky_footer()
        self._update_key_badges()
        self.after(60, lambda: enable_smooth_scroll(self.scroll_frame))

    def _build_header(self):
        head = ctk.CTkFrame(self, fg_color="transparent")
        head.grid(row=0, column=0, sticky="ew", padx=6, pady=(6, 8))
        head.grid_columnconfigure(0, weight=1)

        title_row = ctk.CTkFrame(head, fg_color="transparent")
        title_row.pack(fill="x")

        ctk.CTkLabel(
            title_row,
            text="",
            image=get_glass_orb("settings", size=38, tint="indigo", icon_size=19)
        ).pack(side="left", padx=(0, 10))

        ctk.CTkLabel(
            title_row,
            text="ការកំណត់ប្រព័ន្ធ (Settings)",
            font=ctk.CTkFont(family=FONT_FAMILY_KM, size=20, weight="bold"),
            text_color=TEXT_TITLE
        ).pack(side="left")

        ctk.CTkLabel(
            head,
            text="គ្រប់គ្រង API Keys, ម៉ូឌែល AI, ល្បឿនសំឡេង, ទីតាំងរក្សាទុក និងការសម្អាតទិន្នន័យ",
            font=ctk.CTkFont(family=FONT_FAMILY_KM, size=11),
            text_color=TEXT_MUTED
        ).pack(anchor="w", pady=(4, 0))

    def _build_category_pills(self):
        pills_frame = ctk.CTkFrame(self, fg_color="transparent")
        pills_frame.grid(row=1, column=0, sticky="ew", padx=6, pady=(4, 10))
        self._pills_frame = pills_frame
        self._pill_layout = None

        self.pill_defs = [
            ("all", "ទាំងអស់", "folder"),
            ("appearance", "ពណ៌ & រចនាបថ", "sparkles"),
            ("api_keys", "API Keys", "key"),
            ("ai_studio", "ម៉ូឌែល AI", "sparkles"),
            ("voice_audio", "សំឡេង & ល្បឿន", "sound"),
            ("video_subs", "រក្សាទុក", "video"),
            ("system", "ប្រព័ន្ធ & ទិន្នន័យ", "database"),
            ("about", "អំពី & អាជ្ញាប័ណ្ណ", "info"),
        ]

        self.pill_buttons = {}
        for cat_id, title, icon_name in self.pill_defs:
            btn = ctk.CTkButton(
                pills_frame,
                text=f" {title}",
                image=IconRegistry.get_image(icon_name, size=13),
                compound="left",
                font=ctk.CTkFont(family=FONT_FAMILY_KM, size=11),
                width=40,  # hug the label (CTk's default minimum is 140 px)
                height=34,
                corner_radius=16,
                fg_color=BG_CARD,
                text_color=TEXT_MUTED,
                hover_color=BTN_DARK_HOVER,
                border_width=1,
                border_color=BORDER_DEFAULT,
                command=lambda c=cat_id: self._select_category(c)
            )
            self.pill_buttons[cat_id] = btn

        self._apply_pill_styles()
        self._reflow_pills()
        pills_frame.bind("<Configure>", lambda _e: self._reflow_pills())

    def _reflow_pills(self):
        """Lay the pills out left to right, wrapping onto another row when the tab is narrow."""
        frame = self._pills_frame
        avail = frame.winfo_width()
        if avail <= 1:  # not mapped yet: one row until the real width is known
            avail = 10 ** 6
        layout, row, x = [], 0, 0
        for btn in self.pill_buttons.values():
            w = btn.winfo_reqwidth() + 6
            if x and x + w > avail:
                row, x = row + 1, 0
            layout.append((row, x))
            x += w
        if layout == self._pill_layout:
            return
        self._pill_layout = layout
        rows = layout[-1][0] + 1
        self._pill_rows = getattr(self, "_pill_rows", [])
        while len(self._pill_rows) < rows:
            self._pill_rows.append(ctk.CTkFrame(frame, fg_color="transparent"))
        for i, rf in enumerate(self._pill_rows):
            if i < rows:
                rf.pack(fill="x", pady=(0, 6 if i < rows - 1 else 0))
            else:
                rf.pack_forget()
        for btn in self.pill_buttons.values():
            btn.pack_forget()
        for btn, (r, _x) in zip(self.pill_buttons.values(), layout):
            btn.pack(in_=self._pill_rows[r], side="left", padx=(0, 6))
            btn.lift()  # the row frames were created after the pills; keep the pills on top

    def _select_category(self, cat_id: str):
        self.active_category = cat_id
        self._apply_pill_styles()
        self.after_idle(self._reflow_pills)  # the bold active label is wider
        self._filter_sections()
        try:
            self.scroll_frame._parent_canvas.yview_moveto(0.0)
        except Exception:
            pass

    def _apply_pill_styles(self):
        for cid, btn in self.pill_buttons.items():
            if cid == self.active_category:
                btn.configure(
                    fg_color=COLOR_BLUE_BTN,
                    text_color="#ffffff",
                    border_color=BORDER_ACTIVE,
                    font=ctk.CTkFont(family=FONT_FAMILY_KM, size=11, weight="bold")
                )
            else:
                btn.configure(
                    fg_color=BG_CARD,
                    text_color=TEXT_MUTED,
                    border_color=BORDER_DEFAULT,
                    font=ctk.CTkFont(family=FONT_FAMILY_KM, size=11)
                )

    def _build_scroll_content(self):
        self.scroll_frame = ctk.CTkScrollableFrame(self, fg_color="transparent")
        self.scroll_frame.grid(row=2, column=0, sticky="nsew", padx=4, pady=(0, 8))
        self.scroll_frame.grid_columnconfigure(0, weight=1)

        cfg = config_manager.config

        # SECTION 1: API KEYS
        self.sec_api_keys = ctk.CTkFrame(self.scroll_frame, fg_color=BG_CARD, border_width=1, border_color=BORDER_DEFAULT, corner_radius=16)
        self.sec_api_keys.pack(fill="x", pady=(0, 14))
        self.sec_api_keys.grid_columnconfigure(0, weight=1)
        add_glass_sheen(self.sec_api_keys, relwidth=0.90)
        bind_glass_hover(self.sec_api_keys, normal_border=BORDER_DEFAULT, hover_border=BORDER_ACTIVE)

        sec_hdr = ctk.CTkFrame(self.sec_api_keys, fg_color="transparent")
        sec_hdr.pack(fill="x", padx=18, pady=(14, 8))
        ctk.CTkLabel(
            sec_hdr,
            text=" សេវាកម្ម AI & កូនសោ API (AI API Keys)",
            image=IconRegistry.get_image("key", size=16),
            compound="left",
            font=ctk.CTkFont(family=FONT_FAMILY_KM, size=13, weight="bold"),
            text_color=TEXT_TITLE
        ).pack(side="left")

        ctk.CTkFrame(self.sec_api_keys, height=1, fg_color=BORDER_DEFAULT).pack(fill="x", padx=18, pady=(0, 12))

        # Gemini Key
        item_gemini = ctk.CTkFrame(self.sec_api_keys, fg_color="transparent")
        item_gemini.pack(fill="x", padx=18, pady=(0, 16))

        gem_top = ctk.CTkFrame(item_gemini, fg_color="transparent")
        gem_top.pack(fill="x", pady=(0, 6))

        ctk.CTkLabel(
            gem_top,
            text="Google Gemini AI (Video Analysis & Khmer Script)",
            font=ctk.CTkFont(family=FONT_FAMILY_UI, size=13, weight="bold"),
            text_color=TEXT_TITLE
        ).pack(side="left", padx=(0, 10))

        self.badge_gemini = ctk.CTkLabel(
            gem_top,
            text="មិនទាន់កំណត់",
            font=ctk.CTkFont(family=FONT_FAMILY_KM, size=10, weight="bold"),
            fg_color=BG_CARD_ELEVATED,
            text_color=TEXT_MUTED,
            corner_radius=5,
            padx=8,
            pady=2
        )
        self.badge_gemini.pack(side="left")

        ctk.CTkButton(
            gem_top,
            text=" យក Key ឥតគិតថ្លៃ",
            image=IconRegistry.get_image("link", size=13),
            compound="left",
            font=ctk.CTkFont(family=FONT_FAMILY_KM, size=11),
            fg_color="transparent",
            hover_color=BTN_DARK_HOVER,
            text_color="#38bdf8",
            height=26,
            command=lambda: webbrowser.open("https://aistudio.google.com/app/apikey")
        ).pack(side="right")

        gem_input_row = ctk.CTkFrame(item_gemini, fg_color="transparent")
        gem_input_row.pack(fill="x")
        gem_input_row.grid_columnconfigure(0, weight=1)

        self.entry_gemini_key = ctk.CTkEntry(
            gem_input_row,
            placeholder_text="បញ្ចូល Gemini API Key (AIzaSy...)",
            show="*",
            fg_color=BG_INPUT,
            border_color=BORDER_DEFAULT,
            text_color=TEXT_TITLE,
            font=ctk.CTkFont(family=FONT_FAMILY_MONO, size=12),
            height=38,
            corner_radius=8
        )
        self.entry_gemini_key.grid(row=0, column=0, sticky="ew", padx=(0, 8))
        self.entry_gemini_key.insert(0, cfg.get("gemini_api_key", ""))

        self.btn_eye_gemini = ctk.CTkButton(
            gem_input_row,
            text="",
            image=IconRegistry.get_image("eye", size=15),
            width=38,
            height=38,
            fg_color=BTN_DARK,
            hover_color=BTN_DARK_HOVER,
            corner_radius=8,
            command=self._toggle_gemini_reveal
        )
        self.btn_eye_gemini.grid(row=0, column=1, padx=(0, 6))

        ctk.CTkButton(
            gem_input_row,
            text=" រក្សាទុក",
            image=IconRegistry.get_image("check_light", size=13),
            compound="left",
            font=ctk.CTkFont(family=FONT_FAMILY_KM, size=11, weight="bold"),
            fg_color=COLOR_BLUE_BTN,
            hover_color=COLOR_BLUE_BTN_HOVER,
            width=100,
            height=38,
            corner_radius=8,
            command=self._save_gemini_key
        ).grid(row=0, column=2, padx=(0, 6))

        self.btn_test_gemini = ctk.CTkButton(
            gem_input_row,
            text=" សាកល្បង",
            image=IconRegistry.get_image("sparkles_light", size=13),
            compound="left",
            font=ctk.CTkFont(family=FONT_FAMILY_KM, size=11, weight="bold"),
            fg_color="#059669",
            hover_color="#047857",
            text_color="#ffffff",
            text_color_disabled=TEXT_DISABLED,
            width=104,
            height=38,
            corner_radius=8,
            command=self._test_gemini_key
        )
        self.btn_test_gemini.grid(row=0, column=3, padx=(0, 6))

        ctk.CTkButton(
            gem_input_row,
            text=" លុប",
            image=IconRegistry.get_image("trash_light", size=13),
            compound="left",
            font=ctk.CTkFont(family=FONT_FAMILY_KM, size=11, weight="bold"),
            fg_color=COLOR_RED_BTN,
            hover_color=COLOR_RED_BTN_HOVER,
            width=72,
            height=38,
            corner_radius=8,
            command=self._clear_gemini_key
        ).grid(row=0, column=4)

        # Groq Key
        item_groq = ctk.CTkFrame(self.sec_api_keys, fg_color="transparent")
        item_groq.pack(fill="x", padx=18, pady=(6, 18))

        groq_top = ctk.CTkFrame(item_groq, fg_color="transparent")
        groq_top.pack(fill="x", pady=(0, 6))

        ctk.CTkLabel(
            groq_top,
            text="Groq AI (Fallback Fast Script LLM)",
            font=ctk.CTkFont(family=FONT_FAMILY_UI, size=13, weight="bold"),
            text_color=TEXT_TITLE
        ).pack(side="left", padx=(0, 10))

        self.badge_groq = ctk.CTkLabel(
            groq_top,
            text="មិនទាន់កំណត់",
            font=ctk.CTkFont(family=FONT_FAMILY_KM, size=10, weight="bold"),
            fg_color=BG_CARD_ELEVATED,
            text_color=TEXT_MUTED,
            corner_radius=5,
            padx=8,
            pady=2
        )
        self.badge_groq.pack(side="left")

        ctk.CTkButton(
            groq_top,
            text=" យក Key ឥតគិតថ្លៃ",
            image=IconRegistry.get_image("link", size=13),
            compound="left",
            font=ctk.CTkFont(family=FONT_FAMILY_KM, size=11),
            fg_color="transparent",
            hover_color=BTN_DARK_HOVER,
            text_color="#38bdf8",
            height=26,
            command=lambda: webbrowser.open("https://console.groq.com/keys")
        ).pack(side="right")

        groq_input_row = ctk.CTkFrame(item_groq, fg_color="transparent")
        groq_input_row.pack(fill="x")
        groq_input_row.grid_columnconfigure(0, weight=1)

        self.entry_groq_key = ctk.CTkEntry(
            groq_input_row,
            placeholder_text="បញ្ចូល Groq API Key (gsk_...)",
            show="*",
            fg_color=BG_INPUT,
            border_color=BORDER_DEFAULT,
            text_color=TEXT_TITLE,
            font=ctk.CTkFont(family=FONT_FAMILY_MONO, size=12),
            height=38,
            corner_radius=8
        )
        self.entry_groq_key.grid(row=0, column=0, sticky="ew", padx=(0, 8))
        self.entry_groq_key.insert(0, cfg.get("groq_api_key", ""))

        self.btn_eye_groq = ctk.CTkButton(
            groq_input_row,
            text="",
            image=IconRegistry.get_image("eye", size=15),
            width=38,
            height=38,
            fg_color=BTN_DARK,
            hover_color=BTN_DARK_HOVER,
            corner_radius=8,
            command=self._toggle_groq_reveal
        )
        self.btn_eye_groq.grid(row=0, column=1, padx=(0, 6))

        ctk.CTkButton(
            groq_input_row,
            text=" រក្សាទុក",
            image=IconRegistry.get_image("check_light", size=13),
            compound="left",
            font=ctk.CTkFont(family=FONT_FAMILY_KM, size=11, weight="bold"),
            fg_color=COLOR_BLUE_BTN,
            hover_color=COLOR_BLUE_BTN_HOVER,
            width=100,
            height=38,
            corner_radius=8,
            command=self._save_groq_key
        ).grid(row=0, column=2, padx=(0, 6))

        self.btn_test_groq = ctk.CTkButton(
            groq_input_row,
            text=" សាកល្បង",
            image=IconRegistry.get_image("sparkles_light", size=13),
            compound="left",
            font=ctk.CTkFont(family=FONT_FAMILY_KM, size=11, weight="bold"),
            fg_color="#059669",
            hover_color="#047857",
            text_color="#ffffff",
            text_color_disabled=TEXT_DISABLED,
            width=104,
            height=38,
            corner_radius=8,
            command=self._test_groq_key
        )
        self.btn_test_groq.grid(row=0, column=3, padx=(0, 6))

        ctk.CTkButton(
            groq_input_row,
            text=" លុប",
            image=IconRegistry.get_image("trash_light", size=13),
            compound="left",
            font=ctk.CTkFont(family=FONT_FAMILY_KM, size=11, weight="bold"),
            fg_color=COLOR_RED_BTN,
            hover_color=COLOR_RED_BTN_HOVER,
            width=72,
            height=38,
            corner_radius=8,
            command=self._clear_groq_key
        ).grid(row=0, column=4)

        # SECTION 2: AI STUDIO MODELS
        self.sec_ai_studio = ctk.CTkFrame(self.scroll_frame, fg_color=BG_CARD, border_width=1, border_color=BORDER_DEFAULT, corner_radius=16)
        self.sec_ai_studio.pack(fill="x", pady=(0, 14))
        add_glass_sheen(self.sec_ai_studio, relwidth=0.90)
        bind_glass_hover(self.sec_ai_studio, normal_border=BORDER_DEFAULT, hover_border=BORDER_ACTIVE)

        sec_hdr2 = ctk.CTkFrame(self.sec_ai_studio, fg_color="transparent")
        sec_hdr2.pack(fill="x", padx=18, pady=(14, 8))
        ctk.CTkLabel(
            sec_hdr2,
            text=" ម៉ូឌែល AI វិភាគវីដេអូ (AI Models)",
            image=IconRegistry.get_image("sparkles", size=16),
            compound="left",
            font=ctk.CTkFont(family=FONT_FAMILY_KM, size=13, weight="bold"),
            text_color=TEXT_TITLE
        ).pack(side="left")

        ctk.CTkFrame(self.sec_ai_studio, height=1, fg_color=BORDER_DEFAULT).pack(fill="x", padx=18, pady=(0, 12))

        row_gem_m = ctk.CTkFrame(self.sec_ai_studio, fg_color="transparent")
        row_gem_m.pack(fill="x", padx=18, pady=(0, 10))
        ctk.CTkLabel(
            row_gem_m,
            text="Gemini Vision Model:",
            font=ctk.CTkFont(family=FONT_FAMILY_UI, size=12),
            text_color=TEXT_BODY,
            width=190,
            anchor="w"
        ).pack(side="left")

        self.combo_gemini_model = ctk.CTkComboBox(
            row_gem_m,
            values=SUPPORTED_GEMINI_MODELS,
            fg_color=BG_INPUT,
            border_color=BORDER_DEFAULT,
            button_color=BTN_DARK,
            button_hover_color=BTN_DARK_HOVER,
            text_color=TEXT_TITLE,
            state="readonly",
            width=260,
            height=34
        )
        cur_gem = cfg.get("gemini_model", DEFAULT_GEMINI_MODEL)
        self.combo_gemini_model.set(cur_gem if cur_gem in SUPPORTED_GEMINI_MODELS else DEFAULT_GEMINI_MODEL)
        self.combo_gemini_model.pack(side="left")

        row_groq_m = ctk.CTkFrame(self.sec_ai_studio, fg_color="transparent")
        row_groq_m.pack(fill="x", padx=18, pady=(0, 16))
        ctk.CTkLabel(
            row_groq_m,
            text="Groq Fast LLM Model:",
            font=ctk.CTkFont(family=FONT_FAMILY_UI, size=12),
            text_color=TEXT_BODY,
            width=190,
            anchor="w"
        ).pack(side="left")

        self.combo_groq_model = ctk.CTkComboBox(
            row_groq_m,
            values=SUPPORTED_GROQ_MODELS,
            fg_color=BG_INPUT,
            border_color=BORDER_DEFAULT,
            button_color=BTN_DARK,
            button_hover_color=BTN_DARK_HOVER,
            text_color=TEXT_TITLE,
            width=260,
            height=34
        )
        self.combo_groq_model.set(cfg.get("groq_model", DEFAULT_GROQ_MODEL))
        self.combo_groq_model.pack(side="left")

        # SECTION 3: VOICE AUDIO & SPEED PREFERENCES
        self.sec_voice_audio = ctk.CTkFrame(self.scroll_frame, fg_color=BG_CARD, border_width=1, border_color=BORDER_DEFAULT, corner_radius=16)
        self.sec_voice_audio.pack(fill="x", pady=(0, 14))
        add_glass_sheen(self.sec_voice_audio, relwidth=0.90)
        bind_glass_hover(self.sec_voice_audio, normal_border=BORDER_DEFAULT, hover_border=BORDER_ACTIVE)

        sec_hdr3 = ctk.CTkFrame(self.sec_voice_audio, fg_color="transparent")
        sec_hdr3.pack(fill="x", padx=18, pady=(14, 8))
        ctk.CTkLabel(
            sec_hdr3,
            text=" ការកំណត់សំឡេង និងល្បឿននិយាយ (Voice & Audio)",
            image=IconRegistry.get_image("sound", size=16),
            compound="left",
            font=ctk.CTkFont(family=FONT_FAMILY_KM, size=13, weight="bold"),
            text_color=TEXT_TITLE
        ).pack(side="left")

        ctk.CTkFrame(self.sec_voice_audio, height=1, fg_color=BORDER_DEFAULT).pack(fill="x", padx=18, pady=(0, 12))

        ctk.CTkLabel(
            self.sec_voice_audio,
            text="សំឡេងស្តង់ដារ (ពិសិដ្ឋ/ស្រីមុំ) ដំណើរការលឿនដាច់ដោយឡែកពីប្រព័ន្ធ Clone (VoxCPM)។",
            font=ctk.CTkFont(family=FONT_FAMILY_KM, size=11),
            text_color="#34d399"
        ).pack(anchor="w", padx=18, pady=(0, 10))

        # Speech Speed Slider
        spd_row = ctk.CTkFrame(self.sec_voice_audio, fg_color="transparent")
        spd_row.pack(fill="x", padx=18, pady=(2, 2))
        ctk.CTkLabel(
            spd_row,
            text="ល្បឿននិយាយគោល (Base Speech Speed):",
            font=ctk.CTkFont(family=FONT_FAMILY_KM, size=12),
            text_color=TEXT_BODY
        ).pack(side="left")

        cur_speed = float(cfg.get("speech_speed", 1.0))
        self.lbl_speed_val = ctk.CTkLabel(
            spd_row,
            text=f"{cur_speed:.2f}x",
            font=ctk.CTkFont(family=FONT_FAMILY_MONO, size=12, weight="bold"),
            text_color="#38bdf8"
        )
        self.lbl_speed_val.pack(side="right")

        self.slider_speed = ctk.CTkSlider(
            self.sec_voice_audio,
            from_=0.80,
            to=1.40,
            number_of_steps=24,
            command=self._on_slider_speed
        )
        self.slider_speed.set(cur_speed)
        self.slider_speed.pack(fill="x", padx=18, pady=(2, 12))

        # Background Ducking Slider
        duck_row = ctk.CTkFrame(self.sec_voice_audio, fg_color="transparent")
        duck_row.pack(fill="x", padx=18, pady=(2, 2))
        ctk.CTkLabel(
            duck_row,
            text="កម្រិតសំឡេងដើមក្នុងវីដេអូ (Background Audio Volume):",
            font=ctk.CTkFont(family=FONT_FAMILY_KM, size=12),
            text_color=TEXT_BODY
        ).pack(side="left")

        current_vol = float(cfg.get("bg_audio_volume", 0.15))
        self.lbl_duck_val = ctk.CTkLabel(
            duck_row,
            text=f"{int(round(current_vol * 100))}%",
            font=ctk.CTkFont(family=FONT_FAMILY_MONO, size=12, weight="bold"),
            text_color="#38bdf8"
        )
        self.lbl_duck_val.pack(side="right")

        self.slider_duck = ctk.CTkSlider(
            self.sec_voice_audio,
            from_=0.0,
            to=0.5,
            number_of_steps=20,
            command=self._on_slider_duck
        )
        self.slider_duck.set(current_vol)
        self.slider_duck.pack(fill="x", padx=18, pady=(2, 12))

        # Keep Original Audio Toggle
        self.var_keep_orig = ctk.BooleanVar(value=bool(cfg.get("keep_original_audio", True)))
        ctk.CTkSwitch(
            self.sec_voice_audio,
            text="រក្សាទុកសំឡេងដើមពីវីដេអូ (បើក = លាយសំឡេងតិចៗជាមួយ Sidechain Ducking, បិទ = ស្ងាត់សំឡេងដើម)",
            variable=self.var_keep_orig,
            font=ctk.CTkFont(family=FONT_FAMILY_KM, size=11),
            text_color=TEXT_BODY,
            progress_color=ACCENT_PRIMARY
        ).pack(anchor="w", padx=18, pady=(0, 10))

        # TTS Disk Cache Toggle
        self.var_tts_cache = ctk.BooleanVar(value=bool(cfg.get("tts_cache_enabled", True)))
        ctk.CTkSwitch(
            self.sec_voice_audio,
            text="បើក TTS Audio Cache (ចាក់សាកល្បងម្ដងទៀត និង Export សាថ្មីក្នុងល្បឿន 0.01s)",
            variable=self.var_tts_cache,
            font=ctk.CTkFont(family=FONT_FAMILY_KM, size=11),
            text_color=TEXT_BODY,
            progress_color="#10b981"
        ).pack(anchor="w", padx=18, pady=(0, 12))

        # Performance & GPU Acceleration Row (Voice Clone Steps + Video Render Encoder)
        perf_grid = ctk.CTkFrame(self.sec_voice_audio, fg_color="transparent")
        perf_grid.pack(fill="x", padx=18, pady=(2, 16))
        perf_grid.grid_columnconfigure(0, weight=1)
        perf_grid.grid_columnconfigure(1, weight=1)

        steps_col = ctk.CTkFrame(perf_grid, fg_color="transparent")
        steps_col.grid(row=0, column=0, sticky="ew", padx=(0, 8))
        ctk.CTkLabel(
            steps_col,
            text="គុណភាព និងល្បឿន Voice Clone (VoxCPM):",
            font=ctk.CTkFont(family=FONT_FAMILY_KM, size=11, weight="bold"),
            text_color=TEXT_MUTED
        ).pack(anchor="w", pady=(0, 4))
        cur_steps = int(cfg.get("voxcpm_steps", 8) or 8)
        step_label = "6 Steps - លឿនបំផុត (Fast)" if cur_steps <= 6 else ("12 Steps - គុណភាពខ្ពស់ (HQ)" if cur_steps >= 12 else "8 Steps - ស្តង់ដារ & ល្អ (Balanced)")
        self.combo_clone_steps = ctk.CTkComboBox(
            steps_col,
            values=["6 Steps - លឿនបំផុត (Fast)", "8 Steps - ស្តង់ដារ & ល្អ (Balanced)", "12 Steps - គុណភាពខ្ពស់ (HQ)"],
            font=ctk.CTkFont(family=FONT_FAMILY_KM, size=11),
            fg_color=BG_INPUT,
            border_color=BORDER_DEFAULT,
            button_color=BTN_DARK,
            button_hover_color=BTN_DARK_HOVER,
            text_color=TEXT_TITLE,
            state="readonly",
            height=34
        )
        self.combo_clone_steps.set(step_label)
        self.combo_clone_steps.pack(fill="x")

        hw_col = ctk.CTkFrame(perf_grid, fg_color="transparent")
        hw_col.grid(row=0, column=1, sticky="ew", padx=(8, 0))
        hw_hdr = ctk.CTkFrame(hw_col, fg_color="transparent")
        hw_hdr.pack(fill="x", pady=(0, 4))
        ctk.CTkLabel(
            hw_hdr,
            text="ម៉ាស៊ីន Render វីដេអូ (Video Encoder):",
            font=ctk.CTkFont(family=FONT_FAMILY_KM, size=11, weight="bold"),
            text_color=TEXT_MUTED
        ).pack(side="left")
        self.lbl_hw_badge = ctk.CTkLabel(
            hw_hdr,
            text="កំពុងពិនិត្យ GPU...",
            font=ctk.CTkFont(family=FONT_FAMILY_MONO, size=10, weight="bold"),
            text_color="#38bdf8"
        )
        self.lbl_hw_badge.pack(side="right")

        self.combo_hw_accel = ctk.CTkComboBox(
            hw_col,
            values=["Auto (GPU NVENC/QSV -> CPU)", "CPU Only (libx264 Compatible)"],
            font=ctk.CTkFont(family=FONT_FAMILY_KM, size=11),
            fg_color=BG_INPUT,
            border_color=BORDER_DEFAULT,
            button_color=BTN_DARK,
            button_hover_color=BTN_DARK_HOVER,
            text_color=TEXT_TITLE,
            state="readonly",
            height=34
        )
        cur_hw = str(cfg.get("hw_accel", "auto")).lower()
        self.combo_hw_accel.set("CPU Only (libx264 Compatible)" if cur_hw == "cpu" else "Auto (GPU NVENC/QSV -> CPU)")
        self.combo_hw_accel.pack(fill="x")

        def _detect_hw_ui():
            hw = detect_hardware_encoder()
            def _upd():
                if hasattr(self, "lbl_hw_badge") and self.lbl_hw_badge.winfo_exists():
                    col = "#34d399" if hw.get("is_hw") else TEXT_MUTED
                    self.lbl_hw_badge.configure(text=hw.get("label", "CPU"), text_color=col)
            try:
                self.after(0, _upd)
            except Exception:
                pass
        threading.Thread(target=_detect_hw_ui, daemon=True).start()

        # SECTION 3b: VOICE CLONE ENGINE (optional VoxCPM add-on)
        self._build_voice_engine_section()

        # SECTION 4: OUTPUT DIRECTORY
        self.sec_video_subs = ctk.CTkFrame(self.scroll_frame, fg_color=BG_CARD, border_width=1, border_color=BORDER_DEFAULT, corner_radius=16)
        self.sec_video_subs.pack(fill="x", pady=(0, 14))
        add_glass_sheen(self.sec_video_subs, relwidth=0.90)
        bind_glass_hover(self.sec_video_subs, normal_border=BORDER_DEFAULT, hover_border=BORDER_ACTIVE)

        sec_hdr4 = ctk.CTkFrame(self.sec_video_subs, fg_color="transparent")
        sec_hdr4.pack(fill="x", padx=18, pady=(14, 8))
        ctk.CTkLabel(
            sec_hdr4,
            text=" ទីតាំងរក្សាទុកវីដេអូ (Output Folder)",
            image=IconRegistry.get_image("video", size=16),
            compound="left",
            font=ctk.CTkFont(family=FONT_FAMILY_KM, size=13, weight="bold"),
            text_color=TEXT_TITLE
        ).pack(side="left")

        ctk.CTkFrame(self.sec_video_subs, height=1, fg_color=BORDER_DEFAULT).pack(fill="x", padx=18, pady=(0, 12))

        dir_row = ctk.CTkFrame(self.sec_video_subs, fg_color="transparent")
        dir_row.pack(fill="x", padx=18, pady=(0, 16))
        dir_row.grid_columnconfigure(0, weight=1)

        self.entry_out_dir = ctk.CTkEntry(
            dir_row,
            fg_color=BG_INPUT,
            border_color=BORDER_DEFAULT,
            text_color=TEXT_TITLE,
            font=ctk.CTkFont(family=FONT_FAMILY_KM, size=12),
            height=38,
            corner_radius=8
        )
        self.entry_out_dir.grid(row=0, column=0, sticky="ew", padx=(0, 8))
        self.entry_out_dir.insert(0, str(config_manager.get_output_dir()))
        self.after(60, lambda: enable_khmer_typing(self.entry_out_dir))

        ctk.CTkButton(
            dir_row,
            text=" ជ្រើស Folder",
            image=IconRegistry.get_image("folder", size=14),
            compound="left",
            font=ctk.CTkFont(family=FONT_FAMILY_KM, size=11, weight="bold"),
            fg_color=BTN_DARK,
            hover_color=BTN_DARK_HOVER,
            width=128,
            height=38,
            corner_radius=8,
            command=self._browse_dir
        ).grid(row=0, column=1)

        # SECTION 5: SYSTEM STORAGE & DATABASE CLEANUP
        self.sec_system = ctk.CTkFrame(self.scroll_frame, fg_color=BG_CARD, border_width=1, border_color=BORDER_DEFAULT, corner_radius=16)
        self.sec_system.pack(fill="x", pady=(0, 14))
        add_glass_sheen(self.sec_system, relwidth=0.90)
        bind_glass_hover(self.sec_system, normal_border=BORDER_DEFAULT, hover_border=BORDER_ACTIVE)

        sec_hdr5 = ctk.CTkFrame(self.sec_system, fg_color="transparent")
        sec_hdr5.pack(fill="x", padx=18, pady=(14, 8))
        ctk.CTkLabel(
            sec_hdr5,
            text=" ប្រព័ន្ធផ្ទុកទិន្នន័យ និង Database (System Storage)",
            image=IconRegistry.get_image("database", size=16),
            compound="left",
            font=ctk.CTkFont(family=FONT_FAMILY_KM, size=13, weight="bold"),
            text_color=TEXT_TITLE
        ).pack(side="left")

        ctk.CTkFrame(self.sec_system, height=1, fg_color=BORDER_DEFAULT).pack(fill="x", padx=18, pady=(0, 12))

        ctk.CTkLabel(
            self.sec_system,
            text="សម្អាតឯកសារ Cache បណ្តោះអាសន្ន ឬសម្អាតប្រវត្តិគម្រោងទាំងអស់ក្នុងបណ្ណាល័យ៖",
            font=ctk.CTkFont(family=FONT_FAMILY_KM, size=11),
            text_color=TEXT_MUTED
        ).pack(anchor="w", padx=18, pady=(0, 10))

        row_cleanup = ctk.CTkFrame(self.sec_system, fg_color="transparent")
        row_cleanup.pack(fill="x", padx=18, pady=(0, 16))

        # Qt editor beta (needs PySide6; takes effect after a restart)
        self.var_editor_beta = ctk.BooleanVar(value=bool(cfg.get("editor_qt_beta", True)))
        beta_text = "Studio បើកក្នុង Editor ថ្មី (បិទ = ប្រើ Studio ចាស់ Classic · ចាប់ផ្តើមកម្មវិធីឡើងវិញ ដើម្បីប្រើ)"
        if not qt_available():
            beta_text += " · មិនទាន់មាន PySide6"
        self._row_editor_beta = ctk.CTkSwitch(
            self.sec_system,
            text=beta_text,
            variable=self.var_editor_beta,
            font=ctk.CTkFont(family=FONT_FAMILY_KM, size=11),
            text_color=TEXT_BODY,
            progress_color=ACCENT_PRIMARY
        )

        self.lbl_storage_size = ctk.CTkLabel(
            row_cleanup,
            text=self._get_storage_size_text(),
            font=ctk.CTkFont(family=FONT_FAMILY_KM, size=12, weight="bold"),
            text_color="#38bdf8"
        )
        self.lbl_storage_size.pack(side="left")

        ctk.CTkButton(
            row_cleanup,
            text=" លុបប្រវត្តិ Database",
            image=IconRegistry.get_image("trash", size=13),
            compound="left",
            font=ctk.CTkFont(family=FONT_FAMILY_KM, size=11, weight="bold"),
            fg_color=BTN_DARK,
            hover_color="#7f1d1d",
            height=36,
            corner_radius=8,
            command=self._clear_projects_db
        ).pack(side="right", padx=(8, 0))

        ctk.CTkButton(
            row_cleanup,
            text=" សម្អាតទិន្នន័យ Cache",
            image=IconRegistry.get_image("trash_light", size=13),
            compound="left",
            font=ctk.CTkFont(family=FONT_FAMILY_KM, size=11, weight="bold"),
            fg_color=COLOR_RED_BTN,
            hover_color=COLOR_RED_BTN_HOVER,
            height=36,
            corner_radius=8,
            command=self._clear_video_data
        ).pack(side="right")
        self._row_editor_beta.pack(anchor="w", padx=18, pady=(0, 16))

        # SECTION 6: APPEARANCE & FULL COLOR CUSTOMIZER
        self.sec_appearance = ctk.CTkFrame(self.scroll_frame, fg_color=BG_CARD, border_width=1, border_color=BORDER_DEFAULT, corner_radius=16)
        self.sec_appearance.pack(fill="x", pady=(0, 14))

        sec_hdr6 = ctk.CTkFrame(self.sec_appearance, fg_color="transparent")
        sec_hdr6.pack(fill="x", padx=18, pady=(14, 8))
        ctk.CTkLabel(
            sec_hdr6,
            text=" កំណត់ពណ៌ទូទាំងកម្មវិធី (Full Theme & Color Customizer)",
            image=IconRegistry.get_image("sparkles", size=16),
            compound="left",
            font=ctk.CTkFont(family=FONT_FAMILY_KM, size=13, weight="bold"),
            text_color=TEXT_TITLE
        ).pack(side="left")

        ctk.CTkFrame(self.sec_appearance, height=1, fg_color=BORDER_DEFAULT).pack(fill="x", padx=18, pady=(0, 12))

        ctk.CTkLabel(
            self.sec_appearance,
            text="ជ្រើសរើសម៉ូដពណ៌សម្រាប់ផ្ទៃកម្មវិធី ឬកំណត់ពណ៌ផ្ទាល់ខ្លួនសម្រាប់គ្រប់ផ្នែកទាំងអស់ (អនុវត្តភ្លាមៗ និងរក្សាទុកស្វ័យប្រវត្តិ)៖",
            font=ctk.CTkFont(family=FONT_FAMILY_KM, size=11),
            text_color=TEXT_MUTED
        ).pack(anchor="w", padx=18, pady=(0, 10))

        presets_grid = ctk.CTkFrame(self.sec_appearance, fg_color="transparent")
        presets_grid.pack(fill="x", padx=18, pady=(0, 12))
        for c_idx in range(4):
            presets_grid.grid_columnconfigure(c_idx, weight=1, uniform="preset_col")

        self._preset_buttons = {}
        for idx, (p_name, p_cols) in enumerate(THEME_PRESETS.items()):
            r_i, c_i = divmod(idx, 4)
            is_sel = (p_name == self._pending_preset)
            p_btn = ctk.CTkButton(
                presets_grid,
                text=p_name,
                font=ctk.CTkFont(family=FONT_FAMILY_UI, size=11, weight="bold" if is_sel else "normal"),
                fg_color=p_cols["accent_primary"] if is_sel else BG_INPUT,
                hover_color=p_cols["accent_primary"],
                border_width=1,
                border_color=p_cols["accent_cyan"] if is_sel else BORDER_DEFAULT,
                text_color="#ffffff" if is_sel else TEXT_BODY,
                height=36,
                corner_radius=10,
                command=lambda pn=p_name: self._select_theme_preset(pn)
            )
            p_btn.grid(row=r_i, column=c_i, sticky="ew", padx=4, pady=4)
            self._preset_buttons[p_name] = p_btn

        role_labels = [
            ("bg_root", "ពណ៌ផ្ទៃខាងក្រោយ (Background)"),
            ("bg_card", "ពណ៌ផ្ទាំងកាត (Card Surface)"),
            ("border_default", "ពណ៌ស៊ុម & គែមកញ្ចក់ (Glass Border)"),
            ("accent_primary", "ពណ៌ប៊ូតុងចម្បង (Primary Accent)"),
            ("accent_cyan", "ពណ៌រំលេច & ម៉ោង (Highlight / Timecode)"),
            ("success", "ពណ៌ជោគជ័យ / Export (Success)"),
            ("text_title", "ពណ៌អក្សរចម្បង (Text Title)"),
        ]

        roles_grid = ctk.CTkFrame(self.sec_appearance, fg_color="transparent")
        roles_grid.pack(fill="x", padx=18, pady=(0, 12))
        roles_grid.grid_columnconfigure(0, weight=1)
        roles_grid.grid_columnconfigure(1, weight=1)

        resolved_cols = get_resolved_role_colors(self._pending_preset, self._pending_custom_colors)
        self._color_role_controls = {}
        for idx, (role_key, role_title) in enumerate(role_labels):
            r_i, c_i = divmod(idx, 2)
            cell = ctk.CTkFrame(roles_grid, fg_color=BG_INPUT, border_width=1, border_color=BORDER_SUBTLE, corner_radius=10)
            cell.grid(row=r_i, column=c_i, sticky="ew", padx=4, pady=4)
            cell.grid_columnconfigure(1, weight=1)

            hex_val = resolved_cols.get(role_key, "#1d63dc")
            swatch = ctk.CTkButton(
                cell,
                text="",
                width=28,
                height=28,
                corner_radius=8,
                fg_color=hex_val,
                hover_color=hex_val,
                border_width=1,
                border_color="#ffffff",
                command=lambda rk=role_key: self._pick_custom_color(rk)
            )
            swatch.grid(row=0, column=0, padx=(8, 8), pady=8)

            info_f = ctk.CTkFrame(cell, fg_color="transparent")
            info_f.grid(row=0, column=1, sticky="ew", pady=4)
            ctk.CTkLabel(
                info_f,
                text=role_title,
                font=ctk.CTkFont(family=FONT_FAMILY_KM, size=10, weight="bold"),
                text_color=TEXT_BODY,
                anchor="w"
            ).pack(anchor="w")

            hex_entry = ctk.CTkEntry(
                info_f,
                width=92,
                height=24,
                fg_color=BG_CARD,
                border_color=BORDER_DEFAULT,
                text_color=TEXT_TITLE,
                font=ctk.CTkFont(family=FONT_FAMILY_MONO, size=10, weight="bold")
            )
            hex_entry.insert(0, hex_val)
            hex_entry.pack(anchor="w", pady=(2, 0))
            hex_entry.bind("<FocusOut>", lambda _e, rk=role_key: self._on_hex_entry_committed(rk))
            hex_entry.bind("<Return>", lambda _e, rk=role_key: self._on_hex_entry_committed(rk))

            ctk.CTkButton(
                cell,
                text="ជ្រើសពណ៌",
                font=ctk.CTkFont(family=FONT_FAMILY_KM, size=10, weight="bold"),
                fg_color=BTN_DARK,
                hover_color=BTN_DARK_HOVER,
                text_color=TEXT_TITLE,
                width=74,
                height=28,
                corner_radius=7,
                command=lambda rk=role_key: self._pick_custom_color(rk)
            ).grid(row=0, column=2, padx=(6, 8), pady=8)

            self._color_role_controls[role_key] = (swatch, hex_entry)

        theme_act_row = ctk.CTkFrame(self.sec_appearance, fg_color="transparent")
        theme_act_row.pack(fill="x", padx=18, pady=(2, 16))

        ctk.CTkButton(
            theme_act_row,
            text=" ស្តារពណ៌ដើម (Reset Default)",
            image=IconRegistry.get_image("refresh", size=13),
            compound="left",
            font=ctk.CTkFont(family=FONT_FAMILY_KM, size=11, weight="bold"),
            fg_color=BTN_DARK,
            hover_color=BTN_DARK_HOVER,
            text_color=TEXT_BODY,
            height=36,
            corner_radius=10,
            command=self._reset_default_theme
        ).pack(side="left")

        self.btn_apply_theme = ctk.CTkButton(
            theme_act_row,
            text=" អនុវត្តពណ៌ទូទាំងកម្មវិធី (Apply Theme)",
            image=IconRegistry.get_image("check_light", size=14),
            compound="left",
            font=ctk.CTkFont(family=FONT_FAMILY_KM, size=12, weight="bold"),
            fg_color=COLOR_BLUE_BTN,
            hover_color=COLOR_BLUE_BTN_HOVER,
            border_width=1,
            border_color=BORDER_ACTIVE,
            text_color="#ffffff",
            height=36,
            width=260,
            corner_radius=10,
            command=self._apply_theme_now
        )
        self.btn_apply_theme.pack(side="right")

        # SECTION 7: ABOUT & THIRD-PARTY LICENCES
        self._build_about_section()

    # ------------------------------------------------------------------
    # About & third-party licences (notices written by packaging/make_notices.py)
    # ------------------------------------------------------------------
    def _build_about_section(self):
        from src.__version__ import APP_NAME, COPYRIGHT_HOLDER, __version__
        from src.core.licences import GENERATE_HINT, licences_dir, load_notices

        self.sec_about = ctk.CTkFrame(self.scroll_frame, fg_color=BG_CARD, border_width=1, border_color=BORDER_DEFAULT, corner_radius=16)
        self.sec_about.pack(fill="x", pady=(0, 14))
        add_glass_sheen(self.sec_about, relwidth=0.90)
        bind_glass_hover(self.sec_about, normal_border=BORDER_DEFAULT, hover_border=BORDER_ACTIVE)

        hdr = ctk.CTkFrame(self.sec_about, fg_color="transparent")
        hdr.pack(fill="x", padx=18, pady=(14, 8))
        ctk.CTkLabel(
            hdr,
            text=" អំពីកម្មវិធី និងអាជ្ញាប័ណ្ណ (About & Licences)",
            image=IconRegistry.get_image("info", size=16),
            compound="left",
            font=ctk.CTkFont(family=FONT_FAMILY_KM, size=13, weight="bold"),
            text_color=TEXT_TITLE
        ).pack(side="left")
        ctk.CTkLabel(
            hdr, text=f"v{__version__}", font=ctk.CTkFont(family=FONT_FAMILY_MONO, size=10, weight="bold"),
            text_color=TEXT_MUTED
        ).pack(side="right")

        ctk.CTkFrame(self.sec_about, height=1, fg_color=BORDER_DEFAULT).pack(fill="x", padx=18, pady=(0, 12))

        ctk.CTkLabel(
            self.sec_about,
            text=f"{APP_NAME} {__version__}\n© 2026 {COPYRIGHT_HOLDER}. All rights reserved.",
            justify="left", anchor="w",
            font=ctk.CTkFont(family=FONT_FAMILY_UI, size=12, weight="bold"), text_color=TEXT_TITLE
        ).pack(fill="x", padx=18, pady=(0, 6))
        ctk.CTkLabel(
            self.sec_about,
            text="កម្មវិធីនេះប្រើសមាសធាតុរបស់ភាគីទីបី ដែលមានអាជ្ញាប័ណ្ណ (Licence) ផ្ទាល់ខ្លួន។ "
                 "ជ្រើសសមាសធាតុមួយ ដើម្បីមើលអាជ្ញាប័ណ្ណពេញ និងតំណទៅកូដប្រភព (Source)។",
            justify="left", anchor="w", wraplength=760,
            font=ctk.CTkFont(family=FONT_FAMILY_KM, size=11), text_color=TEXT_BODY
        ).pack(fill="x", padx=18, pady=(0, 10))

        self._licence_dir = licences_dir()
        notices = load_notices(self._licence_dir)
        self._licence_components = list(notices["components"]) if notices else []
        if not self._licence_components:
            ctk.CTkLabel(
                self.sec_about,
                text=f"រកមិនឃើញឯកសារអាជ្ញាប័ណ្ណ (notices) ក្នុង {self._licence_dir}។ "
                     f"ពេលដំណើរការពីកូដប្រភព សូមរត់ពាក្យបញ្ជា: {GENERATE_HINT}",
                justify="left", anchor="w", wraplength=760,
                font=ctk.CTkFont(family=FONT_FAMILY_KM, size=11), text_color=DANGER
            ).pack(fill="x", padx=18, pady=(0, 16))
            return

        self._licence_labels = [
            f"{c.get('name', '?')}  {c.get('version', '')}  —  {c.get('license', '')}"
            for c in self._licence_components
        ]
        pick_row = ctk.CTkFrame(self.sec_about, fg_color="transparent")
        pick_row.pack(fill="x", padx=18, pady=(0, 8))
        pick_row.grid_columnconfigure(0, weight=1)
        self.opt_licence = ctk.CTkOptionMenu(
            pick_row,
            values=self._licence_labels,
            command=self._on_licence_selected,
            dynamic_resizing=False,
            height=34,
            fg_color=BG_INPUT,
            button_color=BTN_DARK,
            button_hover_color=BTN_DARK_HOVER,
            text_color=TEXT_TITLE,
            font=ctk.CTkFont(family=FONT_FAMILY_UI, size=12),
            dropdown_font=ctk.CTkFont(family=FONT_FAMILY_UI, size=12),
        )
        self.opt_licence.grid(row=0, column=0, sticky="ew", padx=(0, 8))
        ctk.CTkLabel(
            pick_row, text=f"{len(self._licence_components)} components",
            font=ctk.CTkFont(family=FONT_FAMILY_MONO, size=10), text_color=TEXT_MUTED
        ).grid(row=0, column=1)

        self.txt_licence = ctk.CTkTextbox(
            self.sec_about, height=260, wrap="word", fg_color=BG_INPUT, border_width=1,
            border_color=BORDER_DEFAULT, text_color=TEXT_BODY,
            font=ctk.CTkFont(family=FONT_FAMILY_MONO, size=11), corner_radius=8
        )
        self.txt_licence.pack(fill="x", padx=18, pady=(0, 8))

        btn_row = ctk.CTkFrame(self.sec_about, fg_color="transparent")
        btn_row.pack(fill="x", padx=18, pady=(0, 16))
        self.btn_licence_source = ctk.CTkButton(
            btn_row, text=" បើកកូដប្រភព (Source)", image=IconRegistry.get_image("link", size=13),
            compound="left", font=ctk.CTkFont(family=FONT_FAMILY_KM, size=11, weight="bold"),
            fg_color=BTN_DARK, hover_color=BTN_DARK_HOVER, text_color=TEXT_TITLE, height=34, corner_radius=8,
            command=self._open_licence_source
        )
        self.btn_licence_source.pack(side="left")
        ctk.CTkButton(
            btn_row, text=" បើកថតអាជ្ញាប័ណ្ណ (Licences folder)", image=IconRegistry.get_image("database", size=13),
            compound="left", font=ctk.CTkFont(family=FONT_FAMILY_KM, size=11, weight="bold"),
            fg_color=BTN_DARK, hover_color=BTN_DARK_HOVER, text_color=TEXT_TITLE, height=34, corner_radius=8,
            command=self._open_licence_folder
        ).pack(side="left", padx=(8, 0))

        self.opt_licence.set(self._licence_labels[0])
        self._on_licence_selected(self._licence_labels[0])

    def _selected_licence(self) -> Optional[dict]:
        try:
            idx = self._licence_labels.index(self.opt_licence.get())
        except (AttributeError, ValueError):
            return None
        return self._licence_components[idx]

    def _on_licence_selected(self, _label: str):
        from src.core.licences import read_component_text
        comp = self._selected_licence()
        if comp is None:
            return
        text = read_component_text(comp, self._licence_dir) or "(licence text not found)"
        self.txt_licence.configure(state="normal")
        self.txt_licence.delete("1.0", "end")
        self.txt_licence.insert("1.0", text)
        self.txt_licence.configure(state="disabled")
        has_source = bool(comp.get("source_url") or comp.get("homepage"))
        self.btn_licence_source.configure(state="normal" if has_source else "disabled")

    def _open_licence_source(self):
        comp = self._selected_licence()
        url = (comp or {}).get("source_url") or (comp or {}).get("homepage")
        if url and url.startswith(("https://", "http://")):
            webbrowser.open(url)

    def _open_licence_folder(self):
        from src.utils.platform_utils import open_path
        if not open_path(self._licence_dir):
            messagebox.showinfo("Licences", str(self._licence_dir))

    def _build_sticky_footer(self):
        footer = ctk.CTkFrame(
            self,
            fg_color=BG_TOPBAR,
            border_width=1,
            border_color=BORDER_DEFAULT,
            corner_radius=16
        )
        footer.grid(row=3, column=0, sticky="ew", padx=6, pady=(2, 4))
        footer.grid_columnconfigure(0, weight=1)
        add_glass_sheen(footer, relwidth=0.92)

        ctk.CTkLabel(
            footer,
            text="រាល់ការផ្លាស់ប្តូរទាំងអស់នឹងអនុវត្តភ្លាមៗក្នុង Studio បន្ទាប់ពីចុចរក្សាទុក",
            font=ctk.CTkFont(family=FONT_FAMILY_KM, size=11),
            text_color=TEXT_MUTED
        ).grid(row=0, column=0, sticky="w", padx=16, pady=8)

        self.btn_save_all = ctk.CTkButton(
            footer,
            text=" រក្សាទុកការកំណត់ទាំងអស់ (Save All Settings)",
            image=IconRegistry.get_image("check_light", size=15),
            compound="left",
            font=ctk.CTkFont(family=FONT_FAMILY_KM, size=12, weight="bold"),
            fg_color=COLOR_BLUE_BTN,
            hover_color=COLOR_BLUE_BTN_HOVER,
            border_width=1,
            border_color=BORDER_ACTIVE,
            text_color="#ffffff",
            width=295,
            height=38,
            corner_radius=12,
            command=self._save_all_settings
        )
        self.btn_save_all.grid(row=0, column=1, sticky="e", padx=10, pady=7)

    # ------------------------------------------------------------------
    # Voice Clone engine (optional VoxCPM add-on)
    # ------------------------------------------------------------------
    def _build_voice_engine_section(self):
        self.sec_voice_engine = ctk.CTkFrame(self.scroll_frame, fg_color=BG_CARD, border_width=1, border_color=BORDER_DEFAULT, corner_radius=16)
        self.sec_voice_engine.pack(fill="x", pady=(0, 14))
        add_glass_sheen(self.sec_voice_engine, relwidth=0.90)
        bind_glass_hover(self.sec_voice_engine, normal_border=BORDER_DEFAULT, hover_border=BORDER_ACTIVE)

        hdr = ctk.CTkFrame(self.sec_voice_engine, fg_color="transparent")
        hdr.pack(fill="x", padx=18, pady=(14, 8))
        ctk.CTkLabel(
            hdr,
            text=" ម៉ាស៊ីន Voice Clone (VoxCPM Engine)",
            image=IconRegistry.get_image("clone", size=16),
            compound="left",
            font=ctk.CTkFont(family=FONT_FAMILY_KM, size=13, weight="bold"),
            text_color=TEXT_TITLE
        ).pack(side="left")
        self.lbl_engine_badge = ctk.CTkLabel(
            hdr, text="", font=ctk.CTkFont(family=FONT_FAMILY_MONO, size=10, weight="bold"), text_color=TEXT_MUTED
        )
        self.lbl_engine_badge.pack(side="right")

        ctk.CTkFrame(self.sec_voice_engine, height=1, fg_color=BORDER_DEFAULT).pack(fill="x", padx=18, pady=(0, 12))

        self.lbl_engine_status = ctk.CTkLabel(
            self.sec_voice_engine, text="", justify="left", anchor="w", wraplength=760,
            font=ctk.CTkFont(family=FONT_FAMILY_KM, size=11), text_color=TEXT_BODY
        )
        self.lbl_engine_status.pack(fill="x", padx=18, pady=(0, 8))

        self.engine_progress_row = ctk.CTkFrame(self.sec_voice_engine, fg_color="transparent")
        self.engine_progress = ctk.CTkProgressBar(self.engine_progress_row, height=8, progress_color="#10b981")
        self.engine_progress.set(0)
        self.engine_progress.pack(fill="x", pady=(0, 4))
        self.lbl_engine_progress = ctk.CTkLabel(
            self.engine_progress_row, text="", anchor="w",
            font=ctk.CTkFont(family=FONT_FAMILY_KM, size=10), text_color=TEXT_MUTED
        )
        self.lbl_engine_progress.pack(fill="x")

        btn_row = ctk.CTkFrame(self.sec_voice_engine, fg_color="transparent")
        btn_row.pack(fill="x", padx=18, pady=(4, 16))
        self.btn_engine_install = ctk.CTkButton(
            btn_row, text=" ដំឡើង Voice Clone Engine", image=IconRegistry.get_image("download_light", size=13),
            compound="left", font=ctk.CTkFont(family=FONT_FAMILY_KM, size=11, weight="bold"),
            fg_color=COLOR_BLUE_BTN, hover_color=COLOR_BLUE_BTN_HOVER, height=36, corner_radius=8, command=self._on_engine_install
        )
        self.btn_engine_cancel = ctk.CTkButton(
            btn_row, text=" បោះបង់ (Cancel)", font=ctk.CTkFont(family=FONT_FAMILY_KM, size=11, weight="bold"),
            fg_color=BTN_DARK, hover_color=BTN_DARK_HOVER, height=36, corner_radius=8, command=self._on_engine_cancel
        )
        self.btn_engine_uninstall = ctk.CTkButton(
            btn_row, text=" លុប Engine ចេញ", image=IconRegistry.get_image("trash_light", size=13),
            compound="left", font=ctk.CTkFont(family=FONT_FAMILY_KM, size=11, weight="bold"),
            fg_color=COLOR_RED_BTN, hover_color=COLOR_RED_BTN_HOVER, height=36, corner_radius=8,
            command=self._on_engine_uninstall
        )
        self._engine_installer = None
        self._refresh_engine_status()

    def _engine_log(self, msg: str, level: str = "INFO"):
        if self.on_log:
            try:
                self.after(0, lambda m=msg, l=level: self.on_log(m, l))
            except Exception:
                pass

    def _refresh_engine_status(self):
        from src.services.voxcpm_engine_installer import resolve_engine, read_manifest
        busy = self._engine_installer is not None
        loc = resolve_engine()
        for b in (self.btn_engine_install, self.btn_engine_cancel, self.btn_engine_uninstall):
            b.pack_forget()
        if busy:
            self.btn_engine_cancel.pack(side="left")
            return
        if loc is not None and loc.kind == "installed":
            m = read_manifest() or {}
            self.lbl_engine_badge.configure(text=f"READY · {str(m.get('device', '')).upper()}", text_color="#34d399")
            self.lbl_engine_status.configure(text=(
                f"បានដំឡើងរួចរាល់ — PyTorch {m.get('torch', '?')} ដំណើរការលើ {str(m.get('device', '?')).upper()}។ "
                "Model VoxCPM2 (~2.5 GB) នឹងត្រូវទាញយកនៅពេលប្រើ Voice Clone លើកដំបូង។"
            ))
            self.btn_engine_uninstall.pack(side="left")
        elif loc is not None and loc.kind == "legacy":
            self.lbl_engine_badge.configure(text="DEV · VoxCPM/.venv", text_color="#38bdf8")
            self.lbl_engine_status.configure(text=(
                "កំពុងប្រើ VoxCPM/.venv ក្នុង Folder គម្រោង (Developer)។ "
                "អ្នកអាចដំឡើង Engine ផ្លូវការ ដើម្បីប្រើជំនួសវិញ។"
            ))
            self.btn_engine_install.pack(side="left")
        else:
            self.lbl_engine_badge.configure(text="NOT INSTALLED", text_color=TEXT_MUTED)
            self.lbl_engine_status.configure(text=(
                "Voice Clone (VoxCPM) ជាផ្នែកបន្ថែមស្រេចចិត្ត។ សំឡេងស្តង់ដារ (ពិសិដ្ឋ/ស្រីមុំ) ដំណើរការបានដោយមិនចាំបាច់ដំឡើងទេ។ "
                "ការដំឡើងនឹងទាញយក PyTorch & Libraries ប្រហែល 1–3.5 GB និង Model ~2.5 GB នៅពេលប្រើលើកដំបូង។"
            ))
            self.btn_engine_install.pack(side="left")

    def _set_engine_progress(self, fraction: float, msg: str):
        def _upd():
            if self.engine_progress.winfo_exists():
                self.engine_progress.set(max(0.0, min(1.0, fraction)))
                self.lbl_engine_progress.configure(text=f"{int(fraction * 100)}%  ·  {msg}")
        try:
            self.after(0, _upd)
        except Exception:
            pass

    def _on_engine_install(self):
        from src.services.voxcpm_engine_installer import (
            VoxCPMEngineInstaller, estimated_download_gb, MODEL_SIZE_GB, MIN_FREE_GB,
        )
        gb = estimated_download_gb()
        if not messagebox.askyesno(
            "ដំឡើង Voice Clone Engine",
            f"ការដំឡើងនឹងទាញយកប្រហែល {gb:.1f} GB (Python, PyTorch & Libraries)។\n"
            f"Model VoxCPM2 (~{MODEL_SIZE_GB:.1f} GB) នឹងទាញយកនៅពេលប្រើ Voice Clone លើកដំបូង។\n"
            f"ត្រូវការទំហំទំនេរយ៉ាងហោចណាស់ {MIN_FREE_GB:.0f} GB។\n\n"
            f"This downloads about {gb:.1f} GB now, plus the ~{MODEL_SIZE_GB:.1f} GB model on first use. Continue?"
        ):
            return
        self._engine_installer = VoxCPMEngineInstaller(on_progress=self._set_engine_progress, on_log=self._engine_log)
        self.engine_progress.set(0)
        self.lbl_engine_progress.configure(text="0%  ·  កំពុងចាប់ផ្តើម...")
        self.engine_progress_row.pack(fill="x", padx=18, pady=(0, 6), before=self.btn_engine_install.master)
        self._refresh_engine_status()
        self._engine_log("កំពុងដំឡើង Voice Clone Engine (VoxCPM)...", "INFO")

        def _worker():
            ok = self._engine_installer.install()
            def _done():
                self._engine_installer = None
                if not self.winfo_exists():
                    return
                if not ok:
                    self.engine_progress_row.pack_forget()
                self._refresh_engine_status()
                if ok:
                    self._engine_log("Voice Clone Engine ត្រូវបានដំឡើងដោយជោគជ័យ!", "SUCCESS")
                else:
                    self._engine_log("ការដំឡើង Voice Clone Engine មិនបានបញ្ចប់ទេ (មើល Log ខាងលើ)។", "WARNING")
            try:
                self.after(0, _done)
            except Exception:
                pass
        threading.Thread(target=_worker, daemon=True).start()

    def _on_engine_cancel(self):
        if self._engine_installer is not None:
            self.btn_engine_cancel.configure(state="disabled", text=" កំពុងបោះបង់...")
            self._engine_installer.cancel()

    def _on_engine_uninstall(self):
        from src.services.voxcpm_engine_installer import VoxCPMEngineInstaller, ENGINE_DIR
        if not messagebox.askyesno(
            "លុប Voice Clone Engine",
            "តើចង់លុប Voice Clone Engine (PyTorch & Libraries) ចេញពីកុំព្យូទ័រមែនទេ?\n"
            "សំឡេងគំរូ និងការកំណត់របស់អ្នកមិនត្រូវបានលុបទេ។\n\n"
            f"{ENGINE_DIR}"
        ):
            return
        self.btn_engine_uninstall.configure(state="disabled", text=" កំពុងលុប...")

        def _worker():
            VoxCPMEngineInstaller(on_log=self._engine_log).uninstall()
            def _done():
                if self.winfo_exists():
                    self.btn_engine_uninstall.configure(state="normal", text=" លុប Engine ចេញ")
                    self.engine_progress_row.pack_forget()
                    self._refresh_engine_status()
            try:
                self.after(0, _done)
            except Exception:
                pass
        threading.Thread(target=_worker, daemon=True).start()

    def _filter_sections(self):
        cat = self.active_category
        sections = [
            ("appearance", self.sec_appearance),
            ("api_keys", self.sec_api_keys),
            ("ai_studio", self.sec_ai_studio),
            ("voice_audio", self.sec_voice_audio),
            ("voice_audio", self.sec_voice_engine),
            ("video_subs", self.sec_video_subs),
            ("system", self.sec_system),
            ("about", self.sec_about),
        ]

        for s_cat, frame in sections:
            if cat == "all" or cat == s_cat:
                frame.pack(fill="x", pady=(0, 14))
            else:
                frame.pack_forget()
        self.after(30, lambda: refresh_scroll_region(self.scroll_frame))

    def _toggle_gemini_reveal(self):
        self.gemini_revealed = not self.gemini_revealed
        self.entry_gemini_key.configure(show="" if self.gemini_revealed else "*")
        self.btn_eye_gemini.configure(fg_color=COLOR_BLUE_BTN if self.gemini_revealed else BTN_DARK)

    def _toggle_groq_reveal(self):
        self.groq_revealed = not self.groq_revealed
        self.entry_groq_key.configure(show="" if self.groq_revealed else "*")
        self.btn_eye_groq.configure(fg_color=COLOR_BLUE_BTN if self.groq_revealed else BTN_DARK)

    def _update_key_badges(self):
        gem_key = self.entry_gemini_key.get().strip()
        if gem_key:
            self.badge_gemini.configure(text="បានកំណត់ (Ready)", fg_color=SUCCESS_BG, text_color="#34d399")
        else:
            self.badge_gemini.configure(text="មិនទាន់កំណត់", fg_color=BG_CARD_ELEVATED, text_color=TEXT_MUTED)

        groq_key = self.entry_groq_key.get().strip()
        if groq_key:
            self.badge_groq.configure(text="បានកំណត់ (Ready)", fg_color=SUCCESS_BG, text_color="#34d399")
        else:
            self.badge_groq.configure(text="មិនទាន់កំណត់", fg_color=BG_CARD_ELEVATED, text_color=TEXT_MUTED)

    def _save_gemini_key(self):
        key = self.entry_gemini_key.get().strip()
        config_manager.set("gemini_api_key", key)
        config_manager.save()
        self._update_key_badges()
        if self.on_log:
            self.on_log("កូនសោ Gemini API ត្រូវបានរក្សាទុកដោយជោគជ័យ!", "SUCCESS")
        messagebox.showinfo("ជោគជ័យ", "កូនសោ Google Gemini API ត្រូវបានរក្សាទុកដោយជោគជ័យ!")

    def _clear_gemini_key(self):
        if messagebox.askyesno("បញ្ជាក់", "តើអ្នកចង់លុបកូនសោ Gemini API Key មែនទេ?"):
            self.entry_gemini_key.delete(0, "end")
            config_manager.set("gemini_api_key", "")
            config_manager.save()
            self._update_key_badges()
            messagebox.showinfo("ជោគជ័យ", "បានលុបកូនសោ Gemini API Key រួចរាល់។")

    def _test_gemini_key(self):
        key = self.entry_gemini_key.get().strip()
        if not key:
            messagebox.showwarning("បញ្ជាក់", "សូមបញ្ចូល Gemini API Key ជាមុនសិន!")
            return

        self.btn_test_gemini.configure(state="disabled", text=" កំពុងតេស្ត...")

        def _worker():
            err_msg = None
            try:
                from google import genai
                from google.genai import types
                client = genai.Client(api_key=key, http_options=types.HttpOptions(timeout=15000))
                model_try = self.combo_gemini_model.get().strip()
                if not model_try or model_try == "gemini-3.8-flash":
                    model_try = DEFAULT_GEMINI_MODEL
                client.models.generate_content(
                    model=model_try,
                    contents="ping"
                )
            except Exception as e:
                err_msg = str(e)

            def _done():
                if self.btn_test_gemini.winfo_exists():
                    self.btn_test_gemini.configure(state="normal", text=" សាកល្បង")
                if not err_msg or "AFC" in err_msg:
                    self._update_key_badges()
                    messagebox.showinfo("ជោគជ័យ", "កូនសោ Google Gemini API ត្រឹមត្រូវ និងដំណើរការល្អឥតខ្ចោះ!")
                else:
                    messagebox.showerror("កំហុស API", f"ការសាកល្បង Gemini API បរាជ័យ:\n{err_msg}")

            self.after(0, _done)

        threading.Thread(target=_worker, daemon=True).start()

    def _save_groq_key(self):
        key = self.entry_groq_key.get().strip()
        config_manager.set("groq_api_key", key)
        config_manager.save()
        self._update_key_badges()
        if self.on_log:
            self.on_log("កូនសោ Groq API ត្រូវបានរក្សាទុកដោយជោគជ័យ!", "SUCCESS")
        messagebox.showinfo("ជោគជ័យ", "កូនសោ Groq API ត្រូវបានរក្សាទុកដោយជោគជ័យ!")

    def _clear_groq_key(self):
        if messagebox.askyesno("បញ្ជាក់", "តើអ្នកចង់លុបកូនសោ Groq API Key មែនទេ?"):
            self.entry_groq_key.delete(0, "end")
            config_manager.set("groq_api_key", "")
            config_manager.save()
            self._update_key_badges()
            messagebox.showinfo("ជោគជ័យ", "បានលុបកូនសោ Groq API Key រួចរាល់។")

    def _test_groq_key(self):
        key = self.entry_groq_key.get().strip()
        if not key:
            messagebox.showwarning("បញ្ជាក់", "សូមបញ្ចូល Groq API Key ជាមុនសិន!")
            return

        self.btn_test_groq.configure(state="disabled", text=" កំពុងតេស្ត...")

        def _worker():
            err_msg = None
            try:
                import requests
                headers = {"Authorization": f"Bearer {key}"}
                resp = requests.get("https://api.groq.com/openai/v1/models", headers=headers, timeout=8)
                if resp.status_code != 200:
                    err_msg = resp.text
            except Exception as e:
                err_msg = str(e)

            def _done():
                if self.btn_test_groq.winfo_exists():
                    self.btn_test_groq.configure(state="normal", text=" សាកល្បង")
                if not err_msg:
                    self._update_key_badges()
                    messagebox.showinfo("ជោគជ័យ", "កូនសោ Groq API ត្រឹមត្រូវ និងដំណើរការល្អឥតខ្ចោះ!")
                else:
                    messagebox.showerror("កំហុស API", f"ការសាកល្បង Groq API បរាជ័យ:\n{err_msg}")

            self.after(0, _done)

        threading.Thread(target=_worker, daemon=True).start()

    def _on_slider_speed(self, val):
        self.lbl_speed_val.configure(text=f"{float(val):.2f}x")

    def _on_slider_duck(self, val):
        self.lbl_duck_val.configure(text=f"{int(round(float(val) * 100))}%")

    def _browse_dir(self):
        folder = filedialog.askdirectory(initialdir=self.entry_out_dir.get() or os.path.expanduser("~"))
        if folder:
            self.entry_out_dir.delete(0, "end")
            self.entry_out_dir.insert(0, folder)

    def _get_storage_size_text(self) -> str:
        try:
            out_dir = config_manager.get_output_dir()
            if not out_dir.exists():
                return "ទំហំទិន្នន័យបច្ចុប្បន្ន: 0.00 MB"
            total = sum(f.stat().st_size for f in out_dir.glob("**/*") if f.is_file())
            return f"ទំហំទិន្នន័យបច្ចុប្បន្ន: {total / (1024 * 1024):.2f} MB"
        except Exception:
            return "ទំហំទិន្នន័យបច្ចុប្បន្ន: 0.00 MB"

    def refresh_storage_info(self):
        if not hasattr(self, "lbl_storage_size"):
            return
        def _worker():
            txt = self._get_storage_size_text()
            try:
                if self.winfo_exists():
                    self.after(0, lambda t=txt: self.lbl_storage_size.configure(text=t) if self.lbl_storage_size.winfo_exists() else None)
            except Exception:
                pass
        threading.Thread(target=_worker, daemon=True).start()

    def _clear_video_data(self):
        if not messagebox.askyesno("បញ្ជាក់ការសម្អាត", "តើអ្នកប្រាកដជាចង់លុបទិន្នន័យវីដេអូ និង Cache ទាំងអស់ចេញពីប្រព័ន្ធមែនទេ?"):
            return

        deleted_count = 0
        try:
            out_dir = config_manager.get_output_dir()
            if out_dir.exists():
                for item in sorted(out_dir.glob("**/*"), reverse=True):
                    if item.is_file():
                        try:
                            item.unlink()
                            deleted_count += 1
                        except Exception:
                            pass
                    elif item.is_dir():
                        try:
                            item.rmdir()
                        except Exception:
                            pass

            self.refresh_storage_info()
            if self.on_log:
                self.on_log(f"បានសម្អាតទិន្នន័យវីដេអូ និង Cache ({deleted_count} ឯកសារ) រួចរាល់!", "SUCCESS")
            messagebox.showinfo("ជោគជ័យ", f"បានសម្អាតទិន្នន័យ Cache ({deleted_count} ឯកសារ) រួចរាល់!")
        except Exception as e:
            messagebox.showerror("កំហុស", f"មិនអាចសម្អាតទិន្នន័យបានទេ: {e}")

    def _clear_projects_db(self):
        if not messagebox.askyesno("បញ្ជាក់ការលុប Database", "តើអ្នកប្រាកដជាចង់លុបប្រវត្តិគម្រោងទាំងអស់ចេញពី Database មែនទេ?"):
            return
        try:
            project_manager.clear_all()
            if self.on_db_cleared:
                self.on_db_cleared()
            if self.on_log:
                self.on_log("បានលុបប្រវត្តិ Database Projects ទាំងអស់រួចរាល់!", "SUCCESS")
            messagebox.showinfo("ជោគជ័យ", "បានលុបប្រវត្តិគម្រោងទាំងអស់ចេញពី Database រួចរាល់!")
        except Exception as e:
            messagebox.showerror("កំហុស", f"មិនអាចលុប Database បានទេ: {e}")

    def _sync_color_controls_ui(self):
        resolved = get_resolved_role_colors(self._pending_preset, self._pending_custom_colors)
        for p_name, btn in self._preset_buttons.items():
            is_sel = (p_name == self._pending_preset)
            p_cols = THEME_PRESETS[p_name]
            btn.configure(
                fg_color=p_cols["accent_primary"] if is_sel else BG_INPUT,
                border_color=p_cols["accent_cyan"] if is_sel else BORDER_DEFAULT,
                text_color="#ffffff" if is_sel else TEXT_BODY,
                font=ctk.CTkFont(family=FONT_FAMILY_UI, size=11, weight="bold" if is_sel else "normal")
            )
        for role_key, (swatch, hex_entry) in self._color_role_controls.items():
            hx = resolved.get(role_key, "#1d63dc")
            swatch.configure(fg_color=hx, hover_color=hx)
            hex_entry.delete(0, "end")
            hex_entry.insert(0, hx)

    def _select_theme_preset(self, preset_name: str):
        self._pending_preset = preset_name
        self._pending_custom_colors = {}
        self._sync_color_controls_ui()
        self._apply_theme_now()

    def _pick_custom_color(self, role_key: str):
        resolved = get_resolved_role_colors(self._pending_preset, self._pending_custom_colors)
        cur_hex = resolved.get(role_key, "#1d63dc")
        chosen = colorchooser.askcolor(color=cur_hex, title="ជ្រើសរើសពណ៌ (Choose Color)", parent=self)
        if chosen and chosen[1]:
            hx = chosen[1].lower()
            self._pending_custom_colors[role_key] = hx
            self._sync_color_controls_ui()

    def _on_hex_entry_committed(self, role_key: str):
        if role_key not in self._color_role_controls:
            return
        swatch, hex_entry = self._color_role_controls[role_key]
        val = hex_entry.get().strip()
        if not val.startswith("#") and len(val) == 6:
            val = "#" + val
        if is_valid_hex(val):
            hx = val.lower()
            self._pending_custom_colors[role_key] = hx
            swatch.configure(fg_color=hx, hover_color=hx)
        else:
            resolved = get_resolved_role_colors(self._pending_preset, self._pending_custom_colors)
            hex_entry.delete(0, "end")
            hex_entry.insert(0, resolved.get(role_key, "#1d63dc"))

    def _reset_default_theme(self):
        self._pending_preset = "Liquid Glass Sapphire"
        self._pending_custom_colors = {}
        self._sync_color_controls_ui()
        self._apply_theme_now()

    def _apply_theme_now(self):
        for role_key in list(self._color_role_controls.keys()):
            self._on_hex_entry_committed(role_key)
        apply_theme_tokens(self._pending_preset, self._pending_custom_colors, save=True)
        if self.on_log:
            self.on_log(f"បានប្តូរពណ៌កម្មវិធីទៅ '{self._pending_preset}' រួចរាល់!", "SUCCESS")
        if self.on_theme_changed:
            self.on_theme_changed()

    def _save_all_settings(self):
        out_dir = self.entry_out_dir.get().strip() or str(OUTPUT_DIR)
        steps_txt = self.combo_clone_steps.get() if hasattr(self, "combo_clone_steps") else "8"
        vox_steps = 6 if "6" in steps_txt else (12 if "12" in steps_txt else 8)
        hw_txt = self.combo_hw_accel.get() if hasattr(self, "combo_hw_accel") else "Auto"
        hw_mode = "cpu" if "cpu only" in hw_txt.lower() else "auto"

        for role_key in list(self._color_role_controls.keys()):
            self._on_hex_entry_committed(role_key)

        new_data = {
            "gemini_api_key": self.entry_gemini_key.get().strip(),
            "gemini_model": self.combo_gemini_model.get().strip(),
            "groq_api_key": self.entry_groq_key.get().strip(),
            "groq_model": self.combo_groq_model.get().strip(),
            "speech_speed": round(float(self.slider_speed.get()), 2),
            "bg_audio_volume": round(float(self.slider_duck.get()), 2),
            "keep_original_audio": bool(self.var_keep_orig.get()),
            "tts_cache_enabled": bool(self.var_tts_cache.get()) if hasattr(self, "var_tts_cache") else True,
            "editor_qt_beta": bool(self.var_editor_beta.get()),
            "voxcpm_steps": vox_steps,
            "hw_accel": hw_mode,
            "ui_theme_preset": self._pending_preset,
            "ui_custom_colors": dict(self._pending_custom_colors),
            "output_dir": out_dir
        }
        if config_manager.save(new_data):
            apply_theme_tokens(self._pending_preset, self._pending_custom_colors, save=False)
            self._update_key_badges()
            self.refresh_storage_info()
            if self.on_log:
                self.on_log("ការកំណត់ទាំងអស់ត្រូវបានរក្សាទុកដោយជោគជ័យ!", "SUCCESS")
            if self.on_theme_changed:
                self.on_theme_changed()
            messagebox.showinfo("ជោគជ័យ", "ការកំណត់ទាំងអស់ត្រូវបានរក្សាទុកដោយជោគជ័យ!")
        else:
            messagebox.showerror("កំហុស", "មិនអាចរក្សាទុកការកំណត់បានឡើយ។")
