import threading
import customtkinter as ctk
from typing import Callable, Optional
from src.ui.theme import (
    BG_SIDEBAR, BG_CARD, BG_CARD_ELEVATED, BORDER_DEFAULT, BORDER_SUBTLE,
    BORDER_ACTIVE, BORDER_GLASS_BRIGHT, TEXT_TITLE, TEXT_BODY, TEXT_MUTED, TEXT_CAPTION,
    ACCENT_PRIMARY, ACCENT_HOVER, ACCENT_CYAN, BTN_DARK, BTN_DARK_HOVER, SUCCESS_BG,
    FONT_FAMILY_UI, FONT_FAMILY_KM, FONT_FAMILY_MONO
)
from src.ui.icons import IconRegistry
from src.ui.liquid_glass import add_glass_sheen, atomic_ui_update, bind_glass_hover, get_glass_orb
from src.utils.ffmpeg_utils import detect_hardware_encoder


class Sidebar(ctk.CTkFrame):
    """
    Aurora Obsidian Studio Navigation Rail (zero emojis, pure high-DPI vector icons):
    - Smooth expand (250px) / collapse (68px) rail
    - Prominent '+ គម្រោងថ្មី' button
    - 5 unified navigation views with active state styling
    - Live hardware & Khmer Neural TTS readiness card
    """

    def __init__(
        self,
        master,
        on_navigate: Callable[[str], None],
        on_new_project: Optional[Callable[[], None]] = None,
        on_toggle_collapse: Optional[Callable[[bool], None]] = None,
        **kwargs
    ):
        super().__init__(
            master,
            width=250,
            corner_radius=18,
            fg_color=BG_SIDEBAR,
            border_width=1,
            border_color=BORDER_DEFAULT,
            **kwargs
        )
        add_glass_sheen(self, relwidth=0.82)
        self.grid_propagate(False)
        self.on_navigate = on_navigate
        self.on_new_project = on_new_project
        self.on_toggle_collapse = on_toggle_collapse
        self.is_collapsed = False
        self.active_tab_id = "studio"

        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(8, weight=1)

        # 1. Brand Header + Collapse Button
        self.brand_frame = ctk.CTkFrame(self, fg_color="transparent")
        self.brand_frame.grid(row=0, column=0, padx=14, pady=(16, 8), sticky="ew")
        self.brand_frame.grid_columnconfigure(1, weight=1)

        self.brand_icon_box = ctk.CTkFrame(
            self.brand_frame,
            width=40,
            height=40,
            corner_radius=12,
            fg_color="transparent",
            border_width=0,
        )
        self.brand_icon_box.grid(row=0, column=0, padx=(0, 10), sticky="w")
        self.brand_icon_box.pack_propagate(False)

        self.brand_icon = ctk.CTkLabel(
            self.brand_icon_box,
            image=get_glass_orb("studio", size=38, tint="cyan", icon_size=19),
            text=""
        )
        self.brand_icon.place(relx=0.5, rely=0.5, anchor="center")

        self.brand_text_box = ctk.CTkFrame(self.brand_frame, fg_color="transparent")
        self.brand_text_box.grid(row=0, column=1, sticky="w")

        self.lbl_brand_title = ctk.CTkLabel(
            self.brand_text_box,
            text="AI VIDEO STUDIO",
            font=ctk.CTkFont(family=FONT_FAMILY_UI, size=13, weight="bold"),
            text_color=TEXT_TITLE
        )
        self.lbl_brand_title.pack(anchor="w")

        self.lbl_brand_sub = ctk.CTkLabel(
            self.brand_text_box,
            text="Liquid Glass • Khmer AI",
            font=ctk.CTkFont(family=FONT_FAMILY_UI, size=10, weight="bold"),
            text_color=ACCENT_CYAN
        )
        self.lbl_brand_sub.pack(anchor="w")

        self.btn_toggle = ctk.CTkButton(
            self.brand_frame,
            text="",
            image=IconRegistry.get_image("chevron_left", size=14),
            width=30,
            height=30,
            fg_color=BTN_DARK,
            hover_color=BTN_DARK_HOVER,
            border_width=1,
            border_color=BORDER_DEFAULT,
            corner_radius=10,
            cursor="hand2",
            command=self.toggle_collapse
        )
        self.btn_toggle.grid(row=0, column=2, padx=(4, 0), sticky="e")

        for w in (self.brand_frame, self.brand_icon_box, self.brand_icon, self.lbl_brand_title, self.lbl_brand_sub):
            w.bind("<Button-1>", lambda e=None: self.toggle_collapse() if self.is_collapsed else None)

        # 2. Primary "+ New Project" Liquid Glass Capsule
        self.btn_new_project = ctk.CTkButton(
            self,
            text=" គម្រោងថ្មី (New Project)",
            image=IconRegistry.get_image("plus", size=15),
            compound="left",
            font=ctk.CTkFont(family=FONT_FAMILY_KM, size=12, weight="bold"),
            fg_color=BTN_DARK,
            hover_color=BTN_DARK_HOVER,
            border_width=1,
            border_color=BORDER_ACTIVE,
            text_color=TEXT_TITLE,
            height=40,
            corner_radius=14,
            command=self._handle_new_project
        )
        self.btn_new_project.grid(row=1, column=0, padx=14, pady=(6, 10), sticky="ew")

        # 3. Section Divider & Header
        self.sec_divider = ctk.CTkFrame(self, height=1, fg_color=BORDER_SUBTLE)
        self.sec_divider.grid(row=2, column=0, padx=14, pady=(0, 4), sticky="ew")

        self.sec_label = ctk.CTkLabel(
            self,
            text="មុខងារចម្បង (WORKSPACE)",
            font=ctk.CTkFont(family=FONT_FAMILY_KM, size=10, weight="bold"),
            text_color=TEXT_CAPTION
        )
        self.sec_label.grid(row=2, column=0, padx=16, pady=(10, 4), sticky="w")

        # 4. Navigation Tabs
        self.nav_items_data = [
            ("studio", "ស្ទូឌីយោផលិតវីដេអូ", "studio", 3),
            ("clone", "សំឡេង Clone ផ្ទាល់ខ្លួន", "clone", 4),
            ("library", "បណ្ណាល័យគម្រោង", "folder", 5),
            ("guide", "មគ្គុទ្ទេសក៍ប្រើប្រាស់", "guide", 6),
            ("settings", "ការកំណត់ប្រព័ន្ធ", "settings", 7),
        ]
        self.nav_buttons = {}
        for view_id, label, icon_name, row in self.nav_items_data:
            btn = self._create_nav_item(view_id, label, icon_name, row)
            self.nav_buttons[view_id] = (btn, label, icon_name)

        # 5. Bottom Engine Status Liquid Glass Capsule
        self.status_pill = ctk.CTkFrame(
            self,
            corner_radius=14,
            fg_color=BG_CARD_ELEVATED,
            border_width=1,
            border_color=BORDER_DEFAULT
        )
        self.status_pill.grid(row=9, column=0, padx=14, pady=(8, 6), sticky="ew")
        add_glass_sheen(self.status_pill, relwidth=0.80)
        bind_glass_hover(self.status_pill, normal_border=BORDER_DEFAULT, hover_border=BORDER_ACTIVE)

        self.pill_center = ctk.CTkFrame(self.status_pill, fg_color="transparent")
        self.pill_center.pack(fill="x", padx=10, pady=8)

        self.lbl_pill_icon = ctk.CTkLabel(
            self.pill_center,
            text="",
            image=IconRegistry.get_image("check", size=14)
        )
        self.lbl_pill_icon.pack(side="left", padx=(2, 8))

        self.pill_info_col = ctk.CTkFrame(self.pill_center, fg_color="transparent")
        self.pill_info_col.pack(side="left", fill="x", expand=True)

        self.lbl_pill_text = ctk.CTkLabel(
            self.pill_info_col,
            text="ពិសិដ្ឋ & ស្រីមុំ Neural Ready",
            font=ctk.CTkFont(family=FONT_FAMILY_KM, size=11, weight="bold"),
            text_color="#34d399",
            anchor="w"
        )
        self.lbl_pill_text.pack(fill="x")

        self.lbl_hw_sub = ctk.CTkLabel(
            self.pill_info_col,
            text="ពិនិត្យប្រព័ន្ធ GPU...",
            font=ctk.CTkFont(family=FONT_FAMILY_MONO, size=9),
            text_color=TEXT_MUTED,
            anchor="w"
        )
        self.lbl_hw_sub.pack(fill="x")

        # 6. Version & Shortcut Hint
        self.lbl_ver = ctk.CTkLabel(
            self,
            text="Liquid Glass UI • Ctrl+1..5",
            font=ctk.CTkFont(family=FONT_FAMILY_UI, size=10),
            text_color=TEXT_CAPTION
        )
        self.lbl_ver.grid(row=10, column=0, padx=16, pady=(0, 12), sticky="s")

        self.set_active("studio")
        threading.Thread(target=self._probe_hw_badge, daemon=True).start()

    def _probe_hw_badge(self):
        try:
            hw = detect_hardware_encoder()
            lbl = hw.get("label", "CPU Render")
            def _apply():
                if hasattr(self, "lbl_hw_sub") and self.lbl_hw_sub.winfo_exists():
                    self.lbl_hw_sub.configure(
                        text=f"Render: {lbl}",
                        text_color="#38bdf8" if hw.get("is_hw") else TEXT_MUTED
                    )
            self.after(0, _apply)
        except Exception:
            pass

    def _create_nav_item(self, view_id: str, label: str, icon_name: str, row: int) -> ctk.CTkButton:
        icon_img = IconRegistry.get_image(icon_name, size=17)
        btn = ctk.CTkButton(
            self,
            text=f"  {label}",
            image=icon_img,
            compound="left",
            anchor="w",
            font=ctk.CTkFont(family=FONT_FAMILY_KM, size=12),
            fg_color="transparent",
            hover_color=BG_CARD_ELEVATED,
            text_color=TEXT_MUTED,
            height=42,
            corner_radius=14,
            border_width=0,
            command=lambda: self._handle_click(view_id)
        )
        btn.grid(row=row, column=0, padx=12, pady=2, sticky="ew")
        return btn

    def toggle_collapse(self):
        self.is_collapsed = not self.is_collapsed

        def _mutate():
            if self.is_collapsed:
                self.configure(width=68)
                self.brand_frame.grid(row=0, column=0, padx=8, pady=(14, 6), sticky="ew")
                self.brand_icon_box.grid_remove()
                self.brand_text_box.grid_remove()
                self.btn_toggle.grid(row=0, column=0, columnspan=3, padx=2, pady=0, sticky="")
                self.btn_toggle.configure(
                    text="",
                    image=IconRegistry.get_image("chevron_right", size=14),
                    width=46,
                    height=36,
                    fg_color=BTN_DARK,
                    hover_color=BTN_DARK_HOVER
                )

                self.btn_new_project.configure(text="", width=48, compound="left", anchor="center")
                self.btn_new_project.grid(row=1, column=0, padx=10, pady=(6, 10), sticky="n")

                self.sec_divider.grid_remove()
                self.sec_label.grid_remove()

                for vid, (btn, lbl, ico) in self.nav_buttons.items():
                    row_idx = [x[3] for x in self.nav_items_data if x[0] == vid][0]
                    btn.configure(text="", width=48, compound="left", anchor="center")
                    btn.grid(row=row_idx, column=0, padx=10, pady=2, sticky="n")

                self.status_pill.configure(width=48)
                self.status_pill.grid(row=9, column=0, padx=10, pady=(8, 6), sticky="n")
                self.pill_info_col.pack_forget()
                self.lbl_pill_icon.pack_configure(padx=4)
                self.lbl_ver.grid_remove()
            else:
                self.configure(width=250)
                self.brand_frame.grid(row=0, column=0, padx=14, pady=(16, 8), sticky="ew")
                self.brand_icon_box.grid(row=0, column=0, padx=(0, 10), sticky="w")
                self.brand_text_box.grid(row=0, column=1, sticky="w")
                self.btn_toggle.grid(row=0, column=2, padx=(4, 0), sticky="e")
                self.btn_toggle.configure(
                    text="",
                    image=IconRegistry.get_image("chevron_left", size=14),
                    width=30,
                    height=30,
                    fg_color=BTN_DARK,
                    hover_color=BTN_DARK_HOVER
                )

                self.btn_new_project.configure(text=" គម្រោងថ្មី (New Project)", compound="left", anchor="center", width=222)
                self.btn_new_project.grid(row=1, column=0, padx=14, pady=(6, 10), sticky="ew")

                self.sec_divider.grid(row=2, column=0, padx=14, pady=(0, 4), sticky="ew")
                self.sec_label.grid(row=2, column=0, padx=16, pady=(10, 4), sticky="w")

                for vid, (btn, lbl, ico) in self.nav_buttons.items():
                    row_idx = [x[3] for x in self.nav_items_data if x[0] == vid][0]
                    btn.configure(text=f"  {lbl}", compound="left", anchor="w", width=226)
                    btn.grid(row=row_idx, column=0, padx=12, pady=2, sticky="ew")

                self.status_pill.configure(width=222)
                self.status_pill.grid(row=9, column=0, padx=14, pady=(8, 6), sticky="ew")
                self.lbl_pill_icon.pack_configure(padx=(2, 8))
                self.pill_info_col.pack(side="left", fill="x", expand=True)
                self.lbl_ver.grid(row=10, column=0, padx=16, pady=(0, 12), sticky="s")

            if self.on_toggle_collapse:
                self.on_toggle_collapse(self.is_collapsed)

        atomic_ui_update(self, _mutate)

    def _handle_click(self, view_id: str):
        self.set_active(view_id)
        self.on_navigate(view_id)

    def _handle_new_project(self):
        self.set_active("studio")
        self.on_navigate("studio")
        if self.on_new_project:
            self.on_new_project()

    def set_active(self, view_id: str):
        self.active_tab_id = view_id
        for vid, (btn, label, icon) in self.nav_buttons.items():
            if vid == view_id:
                btn.configure(
                    fg_color=ACCENT_PRIMARY,
                    hover_color=ACCENT_HOVER,
                    text_color="#ffffff",
                    border_width=1,
                    border_color=BORDER_ACTIVE,
                    font=ctk.CTkFont(family=FONT_FAMILY_KM, size=12, weight="bold")
                )
            else:
                btn.configure(
                    fg_color="transparent",
                    hover_color=BG_CARD_ELEVATED,
                    text_color=TEXT_BODY,
                    border_width=0,
                    font=ctk.CTkFont(family=FONT_FAMILY_KM, size=12)
                )
