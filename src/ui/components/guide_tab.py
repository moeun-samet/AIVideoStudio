import customtkinter as ctk
from typing import Callable, Optional
from src.ui.theme import (
    BG_ROOT, BG_CARD, BORDER_DEFAULT, BORDER_SUBTLE, BORDER_ACTIVE,
    TEXT_TITLE, TEXT_BODY, TEXT_MUTED, ACCENT_PRIMARY, ACCENT_HOVER, ACCENT_CYAN,
    BTN_DARK, BTN_DARK_HOVER, FONT_FAMILY_KM
)
from src.ui.liquid_glass import add_glass_sheen, bind_glass_hover, get_glass_orb
from src.ui.ui_utils import enable_smooth_scroll


class GuideTab(ctk.CTkScrollableFrame):
    """Liquid Glass User Guide & Productivity Shortcuts tab (pure vector icons, zero emojis)."""

    def __init__(self, master, on_navigate: Optional[Callable[[str], None]] = None, **kwargs):
        super().__init__(master, fg_color=BG_ROOT, **kwargs)
        self.on_navigate = on_navigate
        self.grid_columnconfigure(0, weight=1)

        # Page Header
        hdr = ctk.CTkFrame(self, fg_color="transparent")
        hdr.grid(row=0, column=0, sticky="ew", padx=6, pady=(6, 14))
        hdr.grid_columnconfigure(0, weight=1)

        title_row = ctk.CTkFrame(hdr, fg_color="transparent")
        title_row.grid(row=0, column=0, sticky="w")

        ctk.CTkLabel(
            title_row,
            text="",
            image=get_glass_orb("guide", size=38, tint="cyan", icon_size=19)
        ).pack(side="left", padx=(0, 10))

        ctk.CTkLabel(
            title_row,
            text="មគ្គុទ្ទេសក៍ប្រើប្រាស់ & ផ្លូវកាត់ (Workflow & Shortcuts)",
            font=ctk.CTkFont(family=FONT_FAMILY_KM, size=20, weight="bold"),
            text_color=TEXT_TITLE
        ).pack(side="left")

        ctk.CTkLabel(
            hdr,
            text="សេចក្ដីណែនាំលម្អិតជាជំហានៗ ដើម្បីផលិតវីដេអូអត្ថាធិប្បាយភាសាខ្មែរបានលឿន រលូន ច្បាស់ និងត្រូវតាមទម្រង់សំឡេង",
            font=ctk.CTkFont(family=FONT_FAMILY_KM, size=11),
            text_color=TEXT_MUTED
        ).grid(row=1, column=0, sticky="w", pady=(4, 0))

        cards = [
            (
                "key",
                "cyan",
                "១. ការរៀបចំ API Keys ជាលើកដំបូង (Settings)",
                ACCENT_CYAN,
                (
                    "1) ចូលទៅកាន់ផ្ទាំង Settings រួចបញ្ចូល Gemini API Key (ពី Google AI Studio) ដើម្បីឱ្យ AI មើលសកម្មភាពក្នុងវីដេអូផ្ទាល់។\n"
                    "2) អាចបន្ថែម Groq API Key ជាជំនួយការបម្រុងល្បឿនលឿន (Fallback LLM) ប្រសិនបើ Gemini ជាប់រវល់។\n"
                    "3) ចុច 'សាកល្បង' និង 'រក្សាទុកការកំណត់ទាំងអស់' នៅរបារខាងក្រោមដើម្បីប្រាកដថា Key ដំណើរការល្អ។"
                ),
                "បើក Settings",
                "settings",
            ),
            (
                "studio",
                "indigo",
                "២. ដំណើរការផលិតវីដេអូក្នុង Studio (រហ័ស & រលូន)",
                "#93c5fd",
                (
                    "1) ឆាកវីដេអូ (01): ចុចបញ្ចូលវីដេអូ (.mp4, .mov, .mkv, .avi, .webm) — អេក្រង់វីដេអូនៅជាប់ខាងលើជានិច្ចងាយស្រួលផ្ទៀងផ្ទាត់។\n"
                    "2) គោលបំណង (02): សរសេរប្រធានបទ ឬចុច Chip គំរូរហ័ស (បង្រៀន Step-by-Step, សម្រាយរឿង, Review ផលិតផល)។\n"
                    "3) សំឡេង & ទម្រង់ (03): ជ្រើស 'ពិសិដ្ឋ / ស្រីមុំ' (អាចចុច 'ស្តាប់គំរូ' ភ្លាមៗ) ឬ 'សំឡេង Clone' រួចរើសទម្រង់និយាយ។\n"
                    "4) ចុច '1. បង្កើត Script' -> កែសម្រួលឃ្លា -> ចុច '2. ផលិតសំឡេង & ទាញយក Video' (ឬចុច 'អូតូ 1-Click' ខាងលើ)។"
                ),
                "ចូលទៅកាន់ Studio",
                "studio",
            ),
            (
                "clone",
                "indigo",
                "៣. ការប្រើប្រាស់សំឡេង Clone ផ្ទាល់ខ្លួន (VoxCPM Engine)",
                "#c4b5fd",
                (
                    "1) សំឡេងស្តង់ដារ (ពិសិដ្ឋ/ស្រីមុំ) និងសំឡេង Clone (VoxCPM) ត្រូវបានបំបែកដាច់ពីគ្នា ១០០%។\n"
                    "2) ចូលផ្ទាំង 'សំឡេង Clone ផ្ទាល់ខ្លួន' -> ចុច 'បញ្ចូលសំឡេងថ្មី' រួចជ្រើសសំឡេងគំរូច្បាស់ល្អ (៥ ទៅ ២០ វិនាទី គ្មានសំឡេងរំខាន)។\n"
                    "3) អាចចុច 'រៀបចំ GPU' និងសាកល្បងបង្កើតសំឡេងខ្មែរស្តាប់ផ្ទាល់នៅប្រអប់ខាងក្រោម មុនពេលយកទៅប្រើក្នុង Studio។"
                ),
                "បើក Voice Clone",
                "clone",
            ),
            (
                "subtitles",
                "emerald",
                "៤. កាត់តវីដេអូ, Subtitle ខ្មែរ និងបណ្ណាល័យគម្រោង",
                "#6ee7b7",
                (
                    "1) បើក/បិទ Hardsub ភ្លាមៗលើកាត 04 ឬចុច 'សារ៉េលម្អិត' ដើម្បីប្ដូរទម្រង់ 9:16 TikTok / 16:9 YouTube, ពណ៌ Karaoke និងកម្រិតសំឡេងដើម។\n"
                    "2) រាល់គម្រោងទាំងអស់ត្រូវបានរក្សាទុកស្វ័យប្រវត្តិក្នុង 'បណ្ណាល័យគម្រោង' ដើម្បីបើកកែសម្រួល ឬទាញយកសាជាថ្មីបានគ្រប់ពេល។"
                ),
                "បើកបណ្ណាល័យ",
                "library",
            ),
            (
                "bolt",
                "amber",
                "៥. ផ្លូវកាត់ក្ដារចុចរហ័ស (Studio Keyboard Shortcuts)",
                "#fcd34d",
                (
                    "• Space  —  ចាក់ ឬផ្អាកវីដេអូក្នុង Studio (នៅពេលមិនស្ថិតក្នុងប្រអប់វាយអក្សរ)\n"
                    "• Ctrl + Enter  —  ចាប់ផ្ដើមបង្កើត Script ឬ Export Video ភ្លាមៗ\n"
                    "• Ctrl + P  —  ស្តាប់សំឡេងឃ្លាដែលកំពុងជ្រើសរើស\n"
                    "• Alt + Up / Alt + Down  —  ផ្លាស់ប្តូរទៅឃ្លាមុន ឬឃ្លាបន្ទាប់យ៉ាងរហ័ស\n"
                    "• Ctrl + 1 .. 5  —  ប្ដូរផ្ទាំង Studio / Clone / Library / Guide / Settings  |  Ctrl + N  —  គម្រោងថ្មី"
                ),
                "",
                "",
            ),
        ]

        for idx, (icon_name, tint, title, accent, body_txt, btn_txt, target_tab) in enumerate(cards, start=1):
            self._build_guide_card(idx, icon_name, tint, title, accent, body_txt, btn_txt, target_tab)

        self.after(60, lambda: enable_smooth_scroll(self))

    def _build_guide_card(
        self,
        row_idx: int,
        icon_name: str,
        tint: str,
        title: str,
        accent: str,
        body_txt: str,
        btn_txt: str,
        target_tab: str
    ):
        card = ctk.CTkFrame(
            self,
            fg_color=BG_CARD,
            border_width=1,
            border_color=BORDER_DEFAULT,
            corner_radius=16
        )
        card.grid(row=row_idx, column=0, sticky="ew", padx=6, pady=(0, 12))
        card.grid_columnconfigure(0, weight=1)
        add_glass_sheen(card, relwidth=0.90)
        bind_glass_hover(card, normal_border=BORDER_DEFAULT, hover_border=BORDER_ACTIVE)

        top = ctk.CTkFrame(card, fg_color="transparent")
        top.pack(fill="x", padx=18, pady=(12, 8))

        ctk.CTkLabel(
            top,
            text="",
            image=get_glass_orb(icon_name, size=36, tint=tint, icon_size=18)
        ).pack(side="left", padx=(0, 10))

        ctk.CTkLabel(
            top,
            text=title,
            font=ctk.CTkFont(family=FONT_FAMILY_KM, size=13, weight="bold"),
            text_color=accent
        ).pack(side="left")

        if self.on_navigate and btn_txt and target_tab:
            is_primary = (target_tab == "studio")
            ctk.CTkButton(
                top,
                text=btn_txt,
                font=ctk.CTkFont(family=FONT_FAMILY_KM, size=11, weight="bold"),
                fg_color=ACCENT_PRIMARY if is_primary else BTN_DARK,
                hover_color=ACCENT_HOVER if is_primary else BTN_DARK_HOVER,
                border_width=1,
                border_color=BORDER_ACTIVE if is_primary else BORDER_DEFAULT,
                text_color="#ffffff" if is_primary else TEXT_TITLE,
                height=32,
                width=136,
                corner_radius=12,
                command=lambda t=target_tab: self.on_navigate(t)
            ).pack(side="right")

        ctk.CTkFrame(card, height=1, fg_color=BORDER_SUBTLE).pack(fill="x", padx=18, pady=(0, 10))

        ctk.CTkLabel(
            card,
            text=body_txt,
            font=ctk.CTkFont(family=FONT_FAMILY_KM, size=12),
            text_color=TEXT_BODY,
            justify="left",
            anchor="w",
            wraplength=920
        ).pack(fill="x", padx=18, pady=(0, 14))
