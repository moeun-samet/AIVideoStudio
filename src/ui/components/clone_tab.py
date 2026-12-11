import os
import threading
import time
from pathlib import Path
from typing import Callable, Optional
import customtkinter as ctk
from tkinter import filedialog, messagebox

from src.core.voice_manager import voice_manager
from src.core.config import config_manager
from src.services.vocpm_service import VoCPMTTSService
from src.utils.ffmpeg_utils import detect_hardware_encoder
from src.ui.theme import (
    BG_ROOT, BG_TOPBAR, BG_CARD, BG_CARD_ELEVATED, BG_INPUT, BORDER_DEFAULT, BORDER_SUBTLE, BORDER_ACTIVE,
    TEXT_TITLE, TEXT_BODY, TEXT_MUTED, TEXT_CAPTION, TEXT_DISABLED,
    ACCENT_PRIMARY, ACCENT_HOVER, ACCENT_CYAN, ACCENT_CYAN_BG,
    BTN_DARK, BTN_DARK_HOVER, SUCCESS, SUCCESS_BG, DANGER,
    FONT_FAMILY_UI, FONT_FAMILY_KM, FONT_FAMILY_MONO
)
from src.ui.icons import IconRegistry
from src.ui.liquid_glass import apply_win11_liquid_window, add_glass_sheen, bind_glass_hover, get_glass_orb
from src.ui.khmer_ime import enable_khmer_typing
from src.ui.ui_utils import enable_smooth_scroll, AudioPreviewPlayer

COLOR_BLUE_BTN = ACCENT_PRIMARY
COLOR_BLUE_BTN_HOVER = ACCENT_HOVER
COLOR_BADGE_CYAN_BG = "#083344"
COLOR_BADGE_CYAN_TXT = "#22d3ee"
COLOR_BADGE_GREEN_BG = "#064e3b"
COLOR_BADGE_GREEN_TXT = "#34d399"
COLOR_DELETE_HOVER = "#991b1b"


class AddVoiceModal(ctk.CTkToplevel):
    """Modal dialog for adding a clean custom reference voice for VoxCPM cloning."""

    def __init__(self, parent, on_added_callback: Callable):
        super().__init__(parent)
        self.on_added_callback = on_added_callback

        self.title("Add Custom Voice - បញ្ចូលសំឡេងថ្មី")
        self.geometry("560x580")
        self.resizable(False, False)
        self.configure(fg_color=BG_CARD)
        self.transient(parent.winfo_toplevel())
        self.grab_set()
        self.after(15, lambda: apply_win11_liquid_window(self))

        self.selected_file_path = ""
        self._build_ui()

    def _build_ui(self):
        head_box = ctk.CTkFrame(self, fg_color="transparent")
        head_box.pack(fill="x", padx=24, pady=(20, 10))

        title_row = ctk.CTkFrame(head_box, fg_color="transparent")
        title_row.pack(fill="x")

        ctk.CTkLabel(
            title_row,
            image=IconRegistry.get_image("clone", size=18),
            text=""
        ).pack(side="left", padx=(0, 8))

        ctk.CTkLabel(
            title_row,
            text="បញ្ចូលសំឡេង Clone ផ្ទាល់ខ្លួន (Add Custom Voice)",
            font=ctk.CTkFont(family=FONT_FAMILY_KM, size=15, weight="bold"),
            text_color=TEXT_TITLE
        ).pack(side="left")

        ctk.CTkLabel(
            head_box,
            text="ជ្រើសឯកសារសំឡេងច្បាស់ (៥ ទៅ ២០ វិនាទី គ្មានសំឡេងរំខាន) សម្រាប់ប្រើក្នុង VoxCPM។",
            font=ctk.CTkFont(family=FONT_FAMILY_KM, size=11),
            text_color=TEXT_MUTED
        ).pack(anchor="w", pady=(4, 0))

        # 1. Voice Name
        ctk.CTkLabel(
            self,
            text="ឈ្មោះសំឡេង (Voice Name):",
            font=ctk.CTkFont(family=FONT_FAMILY_KM, size=12, weight="bold"),
            text_color=TEXT_BODY
        ).pack(anchor="w", padx=24, pady=(8, 4))

        self.entry_name = ctk.CTkEntry(
            self,
            placeholder_text="ឧ. Samet Narrator, My Studio Voice...",
            fg_color=BG_INPUT,
            border_color=BORDER_DEFAULT,
            text_color=TEXT_TITLE,
            font=ctk.CTkFont(family=FONT_FAMILY_KM, size=13),
            height=38,
            corner_radius=8
        )
        self.entry_name.pack(fill="x", padx=24, pady=(0, 10))
        self.after(50, lambda: enable_khmer_typing(self.entry_name))

        # 2. Gender Selection
        ctk.CTkLabel(
            self,
            text="ប្រភេទសំឡេង (Speaker Gender):",
            font=ctk.CTkFont(family=FONT_FAMILY_KM, size=12, weight="bold"),
            text_color=TEXT_BODY
        ).pack(anchor="w", padx=24, pady=(2, 4))

        self.combo_gender = ctk.CTkComboBox(
            self,
            values=["ប្រុស (Male)", "ស្រី (Female)", "ទូទៅ (Neutral)"],
            fg_color=BG_INPUT,
            border_color=BORDER_DEFAULT,
            button_color=BTN_DARK,
            button_hover_color=BTN_DARK_HOVER,
            text_color=TEXT_TITLE,
            state="readonly",
            height=36
        )
        self.combo_gender.set("ប្រុស (Male)")
        self.combo_gender.pack(fill="x", padx=24, pady=(0, 10))

        # 3. Reference Transcript (Optional)
        ctk.CTkLabel(
            self,
            text="អត្ថបទគំរូក្នុងសំឡេង (Optional Reference Transcript):",
            font=ctk.CTkFont(family=FONT_FAMILY_KM, size=11, weight="bold"),
            text_color=TEXT_MUTED
        ).pack(anchor="w", padx=24, pady=(2, 4))

        self.entry_prompt_text = ctk.CTkEntry(
            self,
            placeholder_text="ឧ. សរសេរពាក្យដែលនិយាយក្នុងសំឡេងគំរូ (ទុកទទេក៏បាន)...",
            fg_color=BG_INPUT,
            border_color=BORDER_DEFAULT,
            text_color=TEXT_TITLE,
            font=ctk.CTkFont(family=FONT_FAMILY_KM, size=12),
            height=36,
            corner_radius=8
        )
        self.entry_prompt_text.pack(fill="x", padx=24, pady=(0, 12))
        self.after(50, lambda: enable_khmer_typing(self.entry_prompt_text))

        # 4. Upload Dropzone (clickable Liquid Glass card)
        self.dropzone = ctk.CTkFrame(
            self,
            height=140,
            fg_color=BG_INPUT,
            border_width=1,
            border_color=BORDER_ACTIVE,
            corner_radius=14,
            cursor="hand2"
        )
        self.dropzone.pack(fill="x", padx=24, pady=(0, 10))
        self.dropzone.pack_propagate(False)
        add_glass_sheen(self.dropzone, relwidth=0.86)

        dz_center = ctk.CTkFrame(self.dropzone, fg_color="transparent")
        dz_center.place(relx=0.5, rely=0.5, anchor="center")

        lbl_dz_1 = ctk.CTkLabel(
            dz_center,
            text="ចុចទីនេះ ឬចុចប៊ូតុងខាងក្រោមដើម្បីជ្រើសឯកសារសំឡេង",
            font=ctk.CTkFont(family=FONT_FAMILY_KM, size=12, weight="bold"),
            text_color=TEXT_TITLE
        )
        lbl_dz_1.pack(pady=(0, 2))

        lbl_dz_2 = ctk.CTkLabel(
            dz_center,
            text="WAV, MP3, M4A, OGG, FLAC (៣ ទៅ ៣០ វិនាទី)",
            font=ctk.CTkFont(family=FONT_FAMILY_UI, size=10),
            text_color=TEXT_MUTED
        )
        lbl_dz_2.pack(pady=(0, 10))

        btn_browse = ctk.CTkButton(
            dz_center,
            text=" ជ្រើសរើសឯកសារ (Browse Audio)",
            image=IconRegistry.get_image("upload", size=14),
            compound="left",
            font=ctk.CTkFont(family=FONT_FAMILY_KM, size=11, weight="bold"),
            fg_color=BTN_DARK,
            hover_color=BTN_DARK_HOVER,
            height=34,
            corner_radius=8,
            command=self._browse_audio
        )
        btn_browse.pack()

        for clickable in (self.dropzone, dz_center, lbl_dz_1, lbl_dz_2):
            clickable.bind("<Button-1>", lambda e: self._browse_audio())

        self.lbl_selected_file = ctk.CTkLabel(
            self,
            text="មិនទាន់ជ្រើសរើសឯកសារ",
            font=ctk.CTkFont(family=FONT_FAMILY_KM, size=11),
            text_color=TEXT_MUTED
        )
        self.lbl_selected_file.pack(padx=24, pady=(0, 8))

        # Footer Actions
        footer_row = ctk.CTkFrame(self, fg_color="transparent")
        footer_row.pack(fill="x", padx=24, pady=(0, 18), side="bottom")

        ctk.CTkButton(
            footer_row,
            text="បោះបង់ (Cancel)",
            font=ctk.CTkFont(family=FONT_FAMILY_KM, size=12),
            fg_color=BTN_DARK,
            hover_color=BTN_DARK_HOVER,
            text_color=TEXT_BODY,
            width=120,
            height=38,
            corner_radius=8,
            command=self.destroy
        ).pack(side="left")

        ctk.CTkButton(
            footer_row,
            text=" រក្សាទុកសំឡេង (Add Voice)",
            image=IconRegistry.get_image("check", size=14),
            compound="left",
            font=ctk.CTkFont(family=FONT_FAMILY_KM, size=12, weight="bold"),
            fg_color=COLOR_BLUE_BTN,
            hover_color=COLOR_BLUE_BTN_HOVER,
            text_color="#ffffff",
            width=190,
            height=38,
            corner_radius=8,
            command=self._save_voice
        ).pack(side="right")

    def _browse_audio(self):
        f = filedialog.askopenfilename(
            title="ជ្រើសរើសឯកសារសំឡេងគំរូ",
            filetypes=[("Audio Files", "*.wav;*.mp3;*.m4a;*.ogg;*.flac"), ("All Files", "*.*")]
        )
        if f:
            self.selected_file_path = f
            self.lbl_selected_file.configure(
                text=f"បានជ្រើសរើស: {Path(f).name}",
                text_color=SUCCESS
            )
            if not self.entry_name.get().strip():
                self.entry_name.insert(0, Path(f).stem)

    def _save_voice(self):
        name = self.entry_name.get().strip()
        if not name:
            messagebox.showwarning("បញ្ជាក់", "សូមបញ្ចូលឈ្មោះសំឡេង!")
            return
        if not self.selected_file_path or not os.path.exists(self.selected_file_path):
            messagebox.showwarning("បញ្ជាក់", "សូម Upload ឯកសារសំឡេងជាមុនសិន!")
            return

        gender = self.combo_gender.get()
        prompt_txt = self.entry_prompt_text.get().strip()

        try:
            profile = voice_manager.add_voice(name, self.selected_file_path, gender, prompt_text=prompt_txt)
            self.on_added_callback(profile)
            self.destroy()
        except Exception as e:
            messagebox.showerror("កំហុស", f"មិនអាចបន្ថែមសំឡេងបានទេ: {e}")


class CloneTab(ctk.CTkFrame):
    """
    Modern Voice Clone Library & Live VoxCPM Test Sandbox:
    - Pure vector icons (zero emojis)
    - Working search & sort ('Recently Added', 'Name (A-Z)', 'Default First')
    - Seekable playback with AudioPreviewPlayer + temp cleanup
    - Live Clone Synthesis & Play sandbox card
    """

    def __init__(self, master, on_voice_cloned=None, on_voices_changed=None, **kwargs):
        super().__init__(master, fg_color=BG_ROOT, **kwargs)
        self.on_voice_cloned = on_voice_cloned
        self.on_voices_changed = on_voices_changed
        self._player = AudioPreviewPlayer()
        self._active_voice_id = None
        self._is_playing = False
        self._play_start_time = 0.0
        self._play_offset = 0.0
        self._card_players = {}
        self._test_synth_running = False
        self._rendered_sig = None
        self._search_debounce_id = None

        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(2, weight=1)

        self._build_top_header()
        self._build_search_filter_bar()
        self._build_voice_list_scroll()
        self._build_sandbox_bar()

    def _build_top_header(self):
        self.head_frame = ctk.CTkFrame(self, fg_color="transparent")
        self.head_frame.grid(row=0, column=0, sticky="ew", padx=6, pady=(6, 8))
        self.head_frame.grid_columnconfigure(0, weight=1)

        title_row = ctk.CTkFrame(self.head_frame, fg_color="transparent")
        title_row.grid(row=0, column=0, sticky="ew")
        title_row.grid_columnconfigure(0, weight=1)

        left_box = ctk.CTkFrame(title_row, fg_color="transparent")
        left_box.grid(row=0, column=0, sticky="w")

        hdr_line = ctk.CTkFrame(left_box, fg_color="transparent")
        hdr_line.pack(anchor="w")

        ctk.CTkLabel(
            hdr_line,
            text="",
            image=get_glass_orb("clone", size=38, tint="indigo", icon_size=19)
        ).pack(side="left", padx=(0, 10))

        ctk.CTkLabel(
            hdr_line,
            text="ស្ទូឌីយោសំឡេងផ្ទាល់ខ្លួន (Voice Clone Library)",
            font=ctk.CTkFont(family=FONT_FAMILY_KM, size=20, weight="bold"),
            text_color=TEXT_TITLE
        ).pack(side="left", padx=(0, 10))

        self.lbl_voice_count = ctk.CTkLabel(
            hdr_line,
            text="0 សំឡេង",
            font=ctk.CTkFont(family=FONT_FAMILY_KM, size=11, weight="bold"),
            fg_color=COLOR_BADGE_GREEN_BG,
            text_color=COLOR_BADGE_GREEN_TXT,
            corner_radius=10,
            padx=8,
            pady=2
        )
        self.lbl_voice_count.pack(side="left")

        ctk.CTkLabel(
            left_box,
            text="គ្រប់គ្រងសំឡេងគំរូ VoxCPM AI (ដាច់ដោយឡែកពីសំឡេងស្តង់ដារ ពិសិដ្ឋ/ស្រីមុំ)",
            font=ctk.CTkFont(family=FONT_FAMILY_KM, size=11),
            text_color=TEXT_MUTED,
            wraplength=680,
            justify="left"
        ).pack(anchor="w", pady=(4, 0))

        self.btn_add_voice = ctk.CTkButton(
            title_row,
            text=" បញ្ចូលសំឡេងថ្មី (Add Voice)",
            image=IconRegistry.get_image("plus", size=14),
            compound="left",
            font=ctk.CTkFont(family=FONT_FAMILY_KM, size=12, weight="bold"),
            fg_color=COLOR_BLUE_BTN,
            hover_color=COLOR_BLUE_BTN_HOVER,
            border_width=1,
            border_color=BORDER_ACTIVE,
            text_color="#ffffff",
            height=40,
            width=220,
            corner_radius=14,
            command=self._open_add_voice_modal
        )
        self.btn_add_voice.grid(row=0, column=1, sticky="e")

    def _build_search_filter_bar(self):
        bar = ctk.CTkFrame(self, fg_color="transparent")
        bar.grid(row=1, column=0, sticky="ew", padx=6, pady=(4, 10))
        bar.grid_columnconfigure(0, weight=1)

        search_wrap = ctk.CTkFrame(bar, fg_color=BG_CARD, border_width=1, border_color=BORDER_DEFAULT, corner_radius=14)
        search_wrap.grid(row=0, column=0, sticky="ew", padx=(0, 10))
        search_wrap.grid_columnconfigure(1, weight=1)

        ctk.CTkLabel(
            search_wrap, text="", image=IconRegistry.get_image("search", size=15)
        ).grid(row=0, column=0, padx=(10, 4))

        self.entry_search = ctk.CTkEntry(
            search_wrap,
            placeholder_text="ស្វែងរកសំឡេងតាមឈ្មោះ...",
            fg_color="transparent",
            border_width=0,
            text_color=TEXT_TITLE,
            font=ctk.CTkFont(family=FONT_FAMILY_KM, size=12),
            height=36
        )
        self.entry_search.grid(row=0, column=1, sticky="ew", padx=(0, 8))
        self.entry_search.bind("<KeyRelease>", self._on_search_key)
        self.after(50, lambda: enable_khmer_typing(self.entry_search))

        filter_box = ctk.CTkFrame(bar, fg_color="transparent")
        filter_box.grid(row=0, column=1)

        ctk.CTkLabel(
            filter_box, text="តម្រៀបតាម:", font=ctk.CTkFont(family=FONT_FAMILY_KM, size=11), text_color=TEXT_MUTED
        ).pack(side="left", padx=(0, 6))

        self.combo_sort = ctk.CTkComboBox(
            filter_box,
            values=["Recently Added", "Name (A-Z)", "Default First"],
            fg_color=BG_CARD,
            border_color=BORDER_DEFAULT,
            button_color=BTN_DARK,
            button_hover_color=BTN_DARK_HOVER,
            text_color=TEXT_TITLE,
            state="readonly",
            width=155,
            height=36,
            command=lambda _: self._render_voice_cards()
        )
        self.combo_sort.set("Recently Added")
        self.combo_sort.pack(side="left")

    def _on_search_key(self, _event=None):
        if self._search_debounce_id is not None:
            try:
                self.after_cancel(self._search_debounce_id)
            except Exception:
                pass
        self._search_debounce_id = self.after(110, self._render_voice_cards)

    def _build_voice_list_scroll(self):
        self.list_container = ctk.CTkScrollableFrame(self, fg_color=BG_ROOT)
        self.list_container.grid(row=2, column=0, sticky="nsew", padx=4, pady=(0, 8))
        self.list_container.grid_columnconfigure(0, weight=1)

        self._render_voice_cards()
        self.after(60, lambda: enable_smooth_scroll(self.list_container))

    def _build_sandbox_bar(self):
        """Interactive VoxCPM Voice Clone Liquid Glass test dock."""
        box = ctk.CTkFrame(self, fg_color=BG_TOPBAR, border_width=1, border_color=BORDER_DEFAULT, corner_radius=16)
        box.grid(row=3, column=0, sticky="ew", padx=6, pady=(0, 6))
        box.grid_columnconfigure(1, weight=1)
        add_glass_sheen(box, relwidth=0.92)
        bind_glass_hover(box, normal_border=BORDER_DEFAULT, hover_border=BORDER_ACTIVE)

        top = ctk.CTkFrame(box, fg_color="transparent")
        top.grid(row=0, column=0, columnspan=3, sticky="ew", padx=14, pady=(10, 4))

        ctk.CTkLabel(
            top,
            text=" តេស្តសំឡេង Clone ផ្ទាល់ (Voice Clone Quick Test - VoxCPM)",
            image=IconRegistry.get_image("waveform", size=14),
            compound="left",
            font=ctk.CTkFont(family=FONT_FAMILY_KM, size=12, weight="bold"),
            text_color="#38bdf8"
        ).pack(side="left")

        self.lbl_sandbox_status = ctk.CTkLabel(
            top,
            text="ជ្រើសសំឡេងគំរូ និងវាយអត្ថបទដើម្បីសាកល្បង",
            font=ctk.CTkFont(family=FONT_FAMILY_KM, size=10),
            text_color=TEXT_MUTED
        )
        self.lbl_sandbox_status.pack(side="right", padx=(0, 8))

        self.btn_prewarm_gpu = ctk.CTkButton(
            top,
            text=" រៀបចំ GPU",
            image=IconRegistry.get_image("sparkles", size=12),
            compound="left",
            font=ctk.CTkFont(family=FONT_FAMILY_KM, size=10, weight="bold"),
            fg_color=BTN_DARK,
            hover_color=BTN_DARK_HOVER,
            text_color="#34d399" if VoCPMTTSService().is_clone_daemon_ready() else ACCENT_CYAN,
            text_color_disabled=TEXT_DISABLED,
            width=108,
            height=26,
            corner_radius=6,
            command=self._prewarm_gpu_daemon
        )
        self.btn_prewarm_gpu.pack(side="right", padx=(0, 8))

        self.combo_test_voice = ctk.CTkComboBox(
            box,
            values=self._get_test_voice_names(),
            fg_color=BG_INPUT,
            border_color=BORDER_DEFAULT,
            button_color=BTN_DARK,
            button_hover_color=BTN_DARK_HOVER,
            text_color=TEXT_TITLE,
            font=ctk.CTkFont(family=FONT_FAMILY_KM, size=12),
            state="readonly",
            width=185,
            height=38
        )
        self.combo_test_voice.grid(row=1, column=0, padx=(14, 8), pady=(2, 12))
        self._sync_sandbox_dropdown()

        self.entry_test_text = ctk.CTkEntry(
            box,
            placeholder_text="សរសេរប្រយោគខ្មែរសម្រាប់តេស្តសំឡេង Clone...",
            fg_color=BG_INPUT,
            border_color=BORDER_DEFAULT,
            text_color=TEXT_TITLE,
            font=ctk.CTkFont(family=FONT_FAMILY_KM, size=12),
            height=38
        )
        self.entry_test_text.insert(0, "សួស្ដីអ្នកទាំងអស់គ្នា នេះជាការសាកល្បងសំឡេង Clone ផ្ទាល់ខ្លួនរបស់ខ្ញុំ។")
        self.entry_test_text.grid(row=1, column=1, sticky="ew", padx=(0, 8), pady=(2, 12))
        self.after(60, lambda: enable_khmer_typing(self.entry_test_text))

        self.btn_test_synth = ctk.CTkButton(
            box,
            text=" បង្កើត & ស្តាប់",
            image=IconRegistry.get_image("sparkles_light", size=14),
            compound="left",
            font=ctk.CTkFont(family=FONT_FAMILY_KM, size=12, weight="bold"),
            fg_color=ACCENT_PRIMARY,
            hover_color=ACCENT_HOVER,
            border_width=1,
            border_color=BORDER_ACTIVE,
            text_color="#ffffff",
            text_color_disabled=TEXT_DISABLED,
            width=152,
            height=38,
            corner_radius=12,
            command=self._run_sandbox_clone_test
        )
        self.btn_test_synth.grid(row=1, column=2, padx=(0, 14), pady=(2, 12))

    def _prewarm_gpu_daemon(self):
        svc = VoCPMTTSService()
        if not svc.has_local_voxcpm():
            messagebox.showinfo("ព័ត៌មាន", "ម៉ាស៊ីននេះមិនទាន់ដំឡើង Voice Clone Engine (VoxCPM) ទេ។\n\nសូមចូលទៅកាន់ ការកំណត់ (Settings) → សំឡេង & ល្បឿន → ម៉ាស៊ីន Voice Clone ដើម្បីដំឡើង។")
            return
        if svc.is_clone_daemon_ready():
            self.btn_prewarm_gpu.configure(text=" GPU Ready", text_color="#34d399")
            self.lbl_sandbox_status.configure(text="GPU VoxCPM រួចរាល់ក្នុង Memory!", text_color=SUCCESS)
            return
        self.btn_prewarm_gpu.configure(state="disabled", text=" កំពុងផ្ទុក GPU...")
        self.lbl_sandbox_status.configure(text="កំពុងផ្ទុក VoxCPM2 ចូល VRAM...", text_color="#38bdf8")

        def _worker():
            ok = svc.prewarm_clone_daemon(
                progress_cb=lambda m: self.after(0, lambda msg=m: self.lbl_sandbox_status.configure(text=msg[:60]) if self.lbl_sandbox_status.winfo_exists() else None)
            )
            def _done():
                if not hasattr(self, "btn_prewarm_gpu") or not self.btn_prewarm_gpu.winfo_exists():
                    return
                if ok or svc.is_clone_daemon_ready():
                    self.btn_prewarm_gpu.configure(state="normal", text=" GPU Ready", text_color="#34d399")
                    self.lbl_sandbox_status.configure(text="GPU VoxCPM រួចរាល់ (Clone លឿន)!", text_color=SUCCESS)
                else:
                    self.btn_prewarm_gpu.configure(state="normal", text=" រៀបចំ GPU", text_color="#38bdf8")
            self.after(0, _done)

        threading.Thread(target=_worker, daemon=True).start()

    def _get_test_voice_names(self):
        names = [p.get("name", "Voice") for p in voice_manager.get_all()]
        return names if names else ["មិនទាន់មានសំឡេង"]

    def _sync_sandbox_dropdown(self):
        if not hasattr(self, "combo_test_voice"):
            return
        names = self._get_test_voice_names()
        self.combo_test_voice.configure(values=names)
        def_p = voice_manager.get_default()
        if def_p and def_p.get("name") in names:
            self.combo_test_voice.set(def_p.get("name"))
        else:
            self.combo_test_voice.set(names[0])

    def _run_sandbox_clone_test(self):
        if self._test_synth_running:
            return
        txt = self.entry_test_text.get().strip()
        if not txt:
            messagebox.showwarning("បញ្ជាក់", "សូមបញ្ចូលអត្ថបទសម្រាប់តេស្តជាមុនសិន!")
            return
        v_name = self.combo_test_voice.get()
        profile = next((p for p in voice_manager.get_all() if p.get("name") == v_name), None)
        if not profile or not os.path.exists(profile.get("file_path", "")):
            messagebox.showwarning("បញ្ជាក់", "សូមបញ្ចូលឯកសារសំឡេងគំរូ (+ Add Voice) ជាមុនសិន!")
            return

        self._stop_voice_playback()
        self._test_synth_running = True
        self.btn_test_synth.configure(state="disabled", text=" កំពុងបង្កើត...")
        self.lbl_sandbox_status.configure(text="កំពុងដំណើរការ VoxCPM AI Voice Cloning...", text_color="#38bdf8")

        def _worker():
            err_msg = None
            from src.core.constants import APP_CACHE_DIR
            thumbs_dir = APP_CACHE_DIR / "thumbs"
            thumbs_dir.mkdir(parents=True, exist_ok=True)
            out_wav = str(thumbs_dir / "clone_sandbox_test.wav")
            try:
                svc = VoCPMTTSService()
                res = svc.synthesize(
                    text=txt,
                    output_file_path=out_wav,
                    voice="custom",
                    speed=float(config_manager.get("speech_speed", 1.0)),
                    reference_audio=profile.get("file_path"),
                    prompt_text=profile.get("prompt_text", "") or config_manager.get("cloned_voice_prompt", ""),
                )
                self._player.play(res, start_sec=0.0)
            except Exception as exc:
                err_msg = str(exc)

            def _done():
                self._test_synth_running = False
                if hasattr(self, "btn_test_synth") and self.btn_test_synth.winfo_exists():
                    self.btn_test_synth.configure(state="normal", text=" បង្កើត & ស្តាប់")
                if err_msg:
                    self.lbl_sandbox_status.configure(text="បរាជ័យក្នុងការសំយោគ", text_color=DANGER)
                    messagebox.showerror("កំហុស Voice Clone", err_msg)
                else:
                    self.lbl_sandbox_status.configure(text=f"បានបង្កើត និងចាក់សំឡេង '{v_name}' ជោគជ័យ!", text_color=SUCCESS)

            self.after(0, _done)

        threading.Thread(target=_worker, daemon=True).start()

    def _render_voice_cards(self, force: bool = False):
        query = self.entry_search.get().strip() if hasattr(self, "entry_search") else ""
        sort_by = self.combo_sort.get() if hasattr(self, "combo_sort") else "Recently Added"
        sig = (voice_manager.version, query, sort_by)
        if not force and self._rendered_sig == sig:
            return
        self._rendered_sig = sig

        for widget in self.list_container.winfo_children():
            widget.destroy()

        self._card_players = {}
        profiles = voice_manager.get_all(query=query, sort_by=sort_by)

        if hasattr(self, "lbl_voice_count"):
            total = len(voice_manager.get_all())
            self.lbl_voice_count.configure(text=f"{total} សំឡេង")
        self._sync_sandbox_dropdown()

        if not profiles:
            empty_box = ctk.CTkFrame(self.list_container, fg_color=BG_CARD, border_width=1, border_color=BORDER_DEFAULT, corner_radius=16)
            empty_box.pack(fill="x", padx=6, pady=24)
            add_glass_sheen(empty_box, relwidth=0.88)
            ctk.CTkLabel(empty_box, text="", image=get_glass_orb("clone", size=50, tint="indigo", icon_size=24)).pack(pady=(28, 8))
            ctk.CTkLabel(
                empty_box,
                text="មិនទាន់មានសំឡេង Clone ផ្ទាល់ខ្លួននៅឡើយទេ",
                font=ctk.CTkFont(family=FONT_FAMILY_KM, size=14, weight="bold"),
                text_color=TEXT_TITLE
            ).pack(pady=(0, 4))
            ctk.CTkLabel(
                empty_box,
                text="ចុច [ បញ្ចូលសំឡេងថ្មី (Add Voice) ] ខាងលើ ដើម្បីបន្ថែមសំឡេងគំរូរបស់អ្នក។",
                font=ctk.CTkFont(family=FONT_FAMILY_KM, size=11),
                text_color=TEXT_MUTED
            ).pack(pady=(0, 28))
            return

        for p in profiles:
            self._create_voice_card(p)
        self.after(40, lambda: enable_smooth_scroll(self.list_container))

    def _create_voice_card(self, profile: dict):
        is_def = bool(profile.get("is_default", False))
        card_border = "#34d399" if is_def else BORDER_DEFAULT
        card = ctk.CTkFrame(
            self.list_container,
            fg_color=BG_CARD,
            border_width=1,
            border_color=card_border,
            corner_radius=16
        )
        card.pack(fill="x", pady=5, padx=4)
        card.grid_columnconfigure(1, weight=1)
        add_glass_sheen(card, relwidth=0.90)
        if not is_def:
            bind_glass_hover(card, normal_border=BORDER_DEFAULT, hover_border=BORDER_ACTIVE)

        icon_box = ctk.CTkFrame(card, width=46, height=46, corner_radius=14, fg_color="transparent")
        icon_box.grid(row=0, column=0, rowspan=2, padx=(14, 12), pady=12)
        icon_box.pack_propagate(False)
        ctk.CTkLabel(
            icon_box,
            image=get_glass_orb("clone", size=42, tint="emerald" if is_def else "cyan", icon_size=20),
            text=""
        ).place(relx=0.5, rely=0.5, anchor="center")

        info_col = ctk.CTkFrame(card, fg_color="transparent")
        info_col.grid(row=0, column=1, rowspan=2, sticky="ew", padx=(0, 12), pady=10)
        info_col.grid_columnconfigure(0, weight=1)

        title_line = ctk.CTkFrame(info_col, fg_color="transparent")
        title_line.pack(fill="x")

        name_txt = profile.get("name", "Voice")
        if is_def:
            name_txt += " (សំឡេងដើម)"

        ctk.CTkLabel(
            title_line,
            text=name_txt,
            font=ctk.CTkFont(family=FONT_FAMILY_KM, size=13, weight="bold"),
            text_color=SUCCESS if is_def else TEXT_TITLE
        ).pack(side="left")

        ctk.CTkLabel(
            title_line,
            text=f"  |  {profile.get('meta', 'Khmer Voice')}  |  {profile.get('date_added', '')}",
            font=ctk.CTkFont(family=FONT_FAMILY_UI, size=11),
            text_color=TEXT_MUTED
        ).pack(side="left")

        player_row = ctk.CTkFrame(info_col, fg_color="transparent")
        player_row.pack(fill="x", pady=(6, 0))
        player_row.grid_columnconfigure(1, weight=1)

        v_id = profile.get("id")
        dur_str = profile.get("duration", "30.0s")
        dur_sec = self._parse_duration_sec(dur_str)

        btn_play = ctk.CTkButton(
            player_row,
            text="",
            image=IconRegistry.get_image("play", size=13),
            width=30,
            height=30,
            fg_color=BTN_DARK,
            hover_color=BTN_DARK_HOVER,
            corner_radius=7,
            command=lambda vid=v_id: self._toggle_voice_playback(vid)
        )
        btn_play.grid(row=0, column=0, padx=(0, 8))

        slider = ctk.CTkSlider(
            player_row,
            from_=0.0,
            to=dur_sec,
            height=14,
            progress_color="#38bdf8",
            fg_color="#11284a",
            command=lambda val, vid=v_id: self._on_voice_slider_scrub(val, vid)
        )
        slider.set(0.0)
        slider.grid(row=0, column=1, sticky="ew", padx=(0, 8))

        lbl_time = ctk.CTkLabel(
            player_row,
            text=f"00:00 / {dur_str}",
            font=ctk.CTkFont(family=FONT_FAMILY_MONO, size=10, weight="bold"),
            text_color=TEXT_MUTED,
            width=92
        )
        lbl_time.grid(row=0, column=2)

        self._card_players[v_id] = {
            "btn_play": btn_play,
            "slider": slider,
            "lbl_time": lbl_time,
            "file_path": profile.get("file_path"),
            "dur_sec": dur_sec,
            "dur_str": dur_str
        }

        action_col = ctk.CTkFrame(card, fg_color="transparent")
        action_col.grid(row=0, column=2, rowspan=2, padx=14, pady=10, sticky="e")

        badge_row = ctk.CTkFrame(action_col, fg_color="transparent")
        badge_row.pack(anchor="e", pady=(0, 8))

        ctk.CTkLabel(
            badge_row,
            text=profile.get("gender", "ប្រុស (Male)"),
            font=ctk.CTkFont(family=FONT_FAMILY_KM, size=10, weight="bold"),
            fg_color=COLOR_BADGE_CYAN_BG,
            text_color=COLOR_BADGE_CYAN_TXT,
            corner_radius=5,
            padx=8,
            pady=2
        ).pack(side="left", padx=(0, 6))

        ctk.CTkLabel(
            badge_row,
            text="រួចរាល់",
            font=ctk.CTkFont(family=FONT_FAMILY_KM, size=10, weight="bold"),
            fg_color=COLOR_BADGE_GREEN_BG,
            text_color=COLOR_BADGE_GREEN_TXT,
            corner_radius=5,
            padx=8,
            pady=2
        ).pack(side="left")

        btn_row = ctk.CTkFrame(action_col, fg_color="transparent")
        btn_row.pack(anchor="e")

        ctk.CTkButton(
            btn_row,
            text=" កំណត់សំឡេងដើម",
            image=IconRegistry.get_image("check_light" if is_def else "check", size=12),
            compound="left",
            font=ctk.CTkFont(family=FONT_FAMILY_KM, size=11),
            fg_color="#15803d" if is_def else BTN_DARK,
            hover_color="#166534" if is_def else BTN_DARK_HOVER,
            height=30,
            width=136,
            corner_radius=7,
            command=lambda v=profile: self._set_default_voice(v)
        ).pack(side="left", padx=3)

        ctk.CTkButton(
            btn_row,
            text=" ប្តូរឈ្មោះ",
            image=IconRegistry.get_image("edit", size=12),
            compound="left",
            font=ctk.CTkFont(family=FONT_FAMILY_KM, size=11),
            fg_color=BTN_DARK,
            hover_color=BTN_DARK_HOVER,
            height=30,
            width=86,
            corner_radius=7,
            command=lambda vid=v_id, cur=profile.get("name"): self._rename_dialog(vid, cur)
        ).pack(side="left", padx=3)

        ctk.CTkButton(
            btn_row,
            text="",
            image=IconRegistry.get_image("trash", size=13),
            fg_color=BTN_DARK,
            hover_color=COLOR_DELETE_HOVER,
            height=30,
            width=34,
            corner_radius=7,
            command=lambda vid=v_id: self._delete_voice(vid)
        ).pack(side="left", padx=(3, 0))

    def _open_add_voice_modal(self):
        AddVoiceModal(self, on_added_callback=self._on_voice_added)

    def _on_voice_added(self, new_profile: dict):
        self._render_voice_cards()
        if self.on_voices_changed:
            self.on_voices_changed()
        if self.on_voice_cloned:
            self.on_voice_cloned(new_profile.get("file_path"))
        messagebox.showinfo("ជោគជ័យ", f"សំឡេង '{new_profile.get('name')}' ត្រូវបានបន្ថែមដោយជោគជ័យ!")

    def _parse_duration_sec(self, dur_val) -> float:
        if isinstance(dur_val, (int, float)):
            return max(1.0, float(dur_val))
        if isinstance(dur_val, str):
            s = dur_val.replace("s", "").strip()
            if ":" in s:
                parts = s.split(":")
                if len(parts) == 2:
                    return max(1.0, float(parts[0]) * 60 + float(parts[1]))
            try:
                return max(1.0, float(s))
            except Exception:
                pass
        return 30.0

    def _format_mmss(self, sec: float) -> str:
        s = max(0, int(round(sec)))
        return f"{s // 60:02d}:{s % 60:02d}"

    def _toggle_voice_playback(self, voice_id: str):
        if self._active_voice_id == voice_id and self._is_playing:
            self._stop_voice_playback()
            return

        if self._active_voice_id and self._active_voice_id != voice_id:
            self._stop_voice_playback(reset_slider=True)

        pdata = self._card_players.get(voice_id)
        if not pdata or not pdata["file_path"] or not os.path.exists(pdata["file_path"]):
            messagebox.showwarning("បញ្ជាក់", "រកមិនឃើញឯកសារសំឡេងឡើយ!")
            return

        cur_val = pdata["slider"].get()
        if cur_val >= pdata["dur_sec"] - 0.5:
            cur_val = 0.0
            pdata["slider"].set(0.0)

        fpath = pdata["file_path"]
        self._active_voice_id = voice_id
        self._is_playing = True
        self._play_start_time = time.time()
        self._play_offset = cur_val
        pdata["btn_play"].configure(image=IconRegistry.get_image("pause", size=13), fg_color=COLOR_BLUE_BTN)
        threading.Thread(target=lambda: self._player.play(fpath, start_sec=cur_val), daemon=True).start()
        self._audio_player_loop()

    def _audio_player_loop(self):
        if not self._is_playing or not self._active_voice_id:
            return
        pdata = self._card_players.get(self._active_voice_id)
        if not pdata:
            return

        elapsed = self._play_offset + (time.time() - self._play_start_time)
        if elapsed >= pdata["dur_sec"]:
            self._stop_voice_playback(reset_slider=True)
            return

        pdata["slider"].set(elapsed)
        pdata["lbl_time"].configure(text=f"{self._format_mmss(elapsed)} / {pdata['dur_str']}")
        self.after(100, self._audio_player_loop)

    def _on_voice_slider_scrub(self, val: float, voice_id: str):
        pdata = self._card_players.get(voice_id)
        if not pdata:
            return
        pdata["lbl_time"].configure(text=f"{self._format_mmss(val)} / {pdata['dur_str']}")

        if self._active_voice_id == voice_id and self._is_playing:
            fpath = pdata["file_path"]
            self._play_start_time = time.time()
            self._play_offset = val
            threading.Thread(target=lambda: self._player.play(fpath, start_sec=val), daemon=True).start()

    def _stop_voice_playback(self, reset_slider: bool = False):
        self._player.stop()
        if self._active_voice_id:
            pdata = self._card_players.get(self._active_voice_id)
            if pdata:
                pdata["btn_play"].configure(image=IconRegistry.get_image("play", size=13), fg_color=BTN_DARK)
                if reset_slider:
                    pdata["slider"].set(0.0)
                    pdata["lbl_time"].configure(text=f"00:00 / {pdata['dur_str']}")
        self._is_playing = False
        self._active_voice_id = None

    def _set_default_voice(self, profile: dict):
        voice_manager.set_default(profile.get("id"))
        config_manager.set("cloned_voice_path", profile.get("file_path"))
        config_manager.set("cloned_voice_name", profile.get("name"))
        config_manager.set("cloned_voice_prompt", profile.get("prompt_text", ""))
        config_manager.set("default_voice", "cloned")
        config_manager.save()
        self._render_voice_cards()
        if self.on_voices_changed:
            self.on_voices_changed()
        if self.on_voice_cloned:
            self.on_voice_cloned(profile.get("file_path"))
        messagebox.showinfo("ជោគជ័យ", f"បានកំណត់សំឡេង '{profile.get('name')}' ជាសំឡេងផ្លូវការក្នុង Studio!")

    def _rename_dialog(self, voice_id: str, current_name: str):
        dialog = ctk.CTkInputDialog(text="បញ្ចូលឈ្មោះសំឡេងថ្មី:", title="ប្តូរឈ្មោះសំឡេង")
        new_name = dialog.get_input()
        if new_name and new_name.strip():
            voice_manager.rename_voice(voice_id, new_name.strip())
            self._render_voice_cards()
            if self.on_voices_changed:
                self.on_voices_changed()

    def _delete_voice(self, voice_id: str):
        if messagebox.askyesno("បញ្ជាក់", "តើអ្នកពិតជាចង់លុបសំឡេងនេះមែនទេ?"):
            if self._active_voice_id == voice_id:
                self._stop_voice_playback()
            voice_manager.delete_voice(voice_id)
            self._render_voice_cards()
            if self.on_voices_changed:
                self.on_voices_changed()
