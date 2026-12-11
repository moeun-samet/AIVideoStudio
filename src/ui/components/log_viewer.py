import customtkinter as ctk
from datetime import datetime
from src.ui.theme import (
    BG_CARD, BG_INPUT, BORDER_DEFAULT, BORDER_SUBTLE, BORDER_ACTIVE, TEXT_TITLE,
    TEXT_MUTED, TEXT_CONSOLE, TEXT_DISABLED, BTN_DARK, BTN_DARK_HOVER,
    FONT_FAMILY_KM, FONT_FAMILY_MONO
)
from src.ui.icons import IconRegistry
from src.ui.liquid_glass import add_glass_sheen, bind_glass_hover


class LogViewer(ctk.CTkFrame):
    """Sleek studio activity console drawer with bounded ring-buffer and pure vector icons."""

    MAX_LINES = 240

    def __init__(self, master, height: int = 92, **kwargs):
        super().__init__(
            master,
            fg_color=BG_CARD,
            border_width=1,
            border_color=BORDER_DEFAULT,
            corner_radius=16,
            **kwargs
        )
        add_glass_sheen(self, relwidth=0.90)
        bind_glass_hover(self, normal_border=BORDER_DEFAULT, hover_border=BORDER_ACTIVE)
        self._line_count = 0

        header_frame = ctk.CTkFrame(self, fg_color="transparent")
        header_frame.pack(fill="x", padx=14, pady=(7, 4))

        ctk.CTkLabel(
            header_frame,
            text=" កំណត់ត្រាប្រព័ន្ធ (Studio Console)",
            image=IconRegistry.get_image("waveform", size=14),
            compound="left",
            font=ctk.CTkFont(family=FONT_FAMILY_KM, size=11, weight="bold"),
            text_color=TEXT_TITLE
        ).pack(side="left")

        self.lbl_count = ctk.CTkLabel(
            header_frame,
            text="Ready",
            font=ctk.CTkFont(family=FONT_FAMILY_MONO, size=10),
            text_color=TEXT_MUTED
        )
        self.lbl_count.pack(side="left", padx=(10, 0))

        btn_box = ctk.CTkFrame(header_frame, fg_color="transparent")
        btn_box.pack(side="right")

        self.btn_copy = ctk.CTkButton(
            btn_box,
            text=" ចម្លង",
            image=IconRegistry.get_image("copy", size=12),
            compound="left",
            font=ctk.CTkFont(family=FONT_FAMILY_KM, size=10, weight="bold"),
            fg_color=BTN_DARK,
            hover_color=BTN_DARK_HOVER,
            text_color=TEXT_TITLE,
            text_color_disabled=TEXT_DISABLED,
            height=26,
            width=76,
            border_width=1,
            border_color=BORDER_DEFAULT,
            corner_radius=10,
            command=self._copy_logs
        )
        self.btn_copy.pack(side="left", padx=(0, 6))

        self.btn_clear = ctk.CTkButton(
            btn_box,
            text=" សម្អាត",
            image=IconRegistry.get_image("trash", size=12),
            compound="left",
            font=ctk.CTkFont(family=FONT_FAMILY_KM, size=10, weight="bold"),
            fg_color=BTN_DARK,
            hover_color="#7f1d1d",
            text_color=TEXT_TITLE,
            text_color_disabled=TEXT_DISABLED,
            height=26,
            width=78,
            border_width=1,
            border_color=BORDER_DEFAULT,
            corner_radius=10,
            command=self.clear
        )
        self.btn_clear.pack(side="left")

        self.txt_logs = ctk.CTkTextbox(
            self,
            height=height,
            fg_color=BG_INPUT,
            border_width=1,
            border_color=BORDER_SUBTLE,
            text_color=TEXT_CONSOLE,
            font=ctk.CTkFont(family=FONT_FAMILY_KM, size=11),
            corner_radius=12
        )
        self.txt_logs.pack(fill="both", expand=True, padx=12, pady=(0, 10))

    def _copy_logs(self):
        if self.txt_logs.winfo_exists():
            txt = self.txt_logs.get("1.0", "end-1c").strip()
            if txt:
                self.clipboard_clear()
                self.clipboard_append(txt)
                self.btn_copy.configure(text=" បានចម្លង!", fg_color="#064e3b")
                self.after(
                    1300,
                    lambda: self.btn_copy.configure(text=" ចម្លង", fg_color=BTN_DARK)
                    if self.btn_copy.winfo_exists() else None
                )

    def append_log(self, message: str, level: str = "INFO"):
        import threading
        if threading.current_thread() is not threading.main_thread():
            try:
                self.after(0, lambda m=message, lv=level: self.append_log(m, lv))
            except Exception:
                pass
            return
        time_str = datetime.now().strftime("%H:%M:%S")
        formatted = f"[{time_str}] [{level}] {message}\n"
        if self.txt_logs.winfo_exists():
            self.txt_logs.insert("end", formatted)
            self._line_count += 1
            if self._line_count > self.MAX_LINES:
                self.txt_logs.delete("1.0", "41.0")
                self._line_count -= 40
            self.txt_logs.see("end")
            if hasattr(self, "lbl_count") and self.lbl_count.winfo_exists():
                self.lbl_count.configure(text=f"{self._line_count} events")

    def clear(self):
        if self.txt_logs.winfo_exists():
            self.txt_logs.delete("1.0", "end")
            self._line_count = 0
            if hasattr(self, "lbl_count") and self.lbl_count.winfo_exists():
                self.lbl_count.configure(text="Cleared")
