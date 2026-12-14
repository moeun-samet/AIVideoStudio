import os
import sys
import hashlib
import subprocess
import threading
try:
    import cv2
except ImportError:
    cv2 = None  # optional when bundled with PySide6 Qt editor
from pathlib import Path
from typing import Callable, Optional, List, Dict, Any
from PIL import Image
import customtkinter as ctk
from tkinter import filedialog, messagebox

from src.utils.platform_utils import open_path
from src.utils.editor_launch import editor_beta_enabled, launch_editor
from src.core.logger import app_logger
from src.ui.theme import (
    BG_ROOT, BG_CARD, BG_CARD_ELEVATED, BG_INPUT, BORDER_DEFAULT, BORDER_SUBTLE, BORDER_ACTIVE,
    TEXT_TITLE, TEXT_BODY, TEXT_MUTED, TEXT_CAPTION, TEXT_DISABLED,
    ACCENT_PRIMARY, ACCENT_HOVER, ACCENT_CYAN,
    BTN_DARK, BTN_DARK_HOVER, SUCCESS, SUCCESS_BG, DANGER, DANGER_HOVER,
    FONT_FAMILY_KM, FONT_FAMILY_UI, FONT_FAMILY_MONO
)
from src.ui.icons import IconRegistry
from src.ui.liquid_glass import add_glass_sheen, bind_glass_hover, get_glass_orb
from src.core.config import config_manager
from src.core.project_manager import project_manager
from src.utils.ffmpeg_utils import probe_video
from src.utils.file_utils import format_duration
from src.ui.khmer_ime import enable_khmer_typing
from src.ui.ui_utils import enable_smooth_scroll

LIBRARY_CATEGORIES = [
    "General",
    "Education",
    "Tutorial",
    "Technology",
    "Khmer",
    "Entertainment",
    "Work",
]


class LibraryTab(ctk.CTkFrame):
    """
    Modern Video Library & Project History Tab:
    - Pure vector icons (zero emojis)
    - Working Khmer search & working per-card Category tagging
    - Airy 3-column desktop card layout with thumbnail, output play/open, edit, star, delete
    """

    def __init__(self, master, on_edit_project: Callable[[Dict[str, Any]], None], **kwargs):
        super().__init__(master, fg_color=BG_ROOT, **kwargs)
        self.on_edit_project = on_edit_project
        self.active_category = "វីដេអូទាំងអស់"
        self.search_query = ""
        self.thumbnail_cache = {}
        self._rendered_sig = None
        self._placeholder_img = None
        self._search_job = None

        # 1. Top Header Bar
        header_bar = ctk.CTkFrame(self, fg_color="transparent")
        header_bar.pack(fill="x", padx=6, pady=(6, 12))

        title_wrap = ctk.CTkFrame(header_bar, fg_color="transparent")
        title_wrap.pack(side="left")

        ctk.CTkLabel(
            title_wrap,
            text="",
            image=get_glass_orb("folder", size=38, tint="cyan", icon_size=19)
        ).pack(side="left", padx=(0, 10))

        ctk.CTkLabel(
            title_wrap,
            text="បណ្ណាល័យវីដេអូ (Video Library & History)",
            font=ctk.CTkFont(family=FONT_FAMILY_KM, size=20, weight="bold"),
            text_color=TEXT_TITLE
        ).pack(side="left", padx=(0, 10))

        self.lbl_count_badge = ctk.CTkLabel(
            title_wrap,
            text="0 គម្រោង",
            font=ctk.CTkFont(family=FONT_FAMILY_KM, size=11, weight="bold"),
            fg_color="#064e3b",
            text_color="#34d399",
            corner_radius=10,
            padx=8,
            pady=2
        )
        self.lbl_count_badge.pack(side="left")

        right_actions = ctk.CTkFrame(header_bar, fg_color="transparent")
        right_actions.pack(side="right")

        # Search Box with icon (Liquid Glass capsule)
        search_wrap = ctk.CTkFrame(right_actions, fg_color=BG_CARD, border_width=1, border_color=BORDER_DEFAULT, corner_radius=14)
        search_wrap.pack(side="left", padx=(0, 10))

        ctk.CTkLabel(search_wrap, text="", image=IconRegistry.get_image("search", size=14)).pack(side="left", padx=(10, 4))

        self.search_entry = ctk.CTkEntry(
            search_wrap,
            placeholder_text="ស្វែងរកតាមចំណងជើង ឬប្រភេទ...",
            font=ctk.CTkFont(family=FONT_FAMILY_KM, size=11),
            fg_color="transparent",
            border_width=0,
            text_color=TEXT_TITLE,
            width=210,
            height=34
        )
        self.search_entry.pack(side="left", padx=(0, 6))
        self.search_entry.bind("<KeyRelease>", self._on_search_changed)
        self.after(60, lambda: enable_khmer_typing(self.search_entry))

        self.btn_clear_all = ctk.CTkButton(
            right_actions,
            text=" លុបទាំងអស់",
            image=IconRegistry.get_image("trash_light", size=14),
            compound="left",
            font=ctk.CTkFont(family=FONT_FAMILY_KM, size=11, weight="bold"),
            fg_color=DANGER,
            hover_color=DANGER_HOVER,
            width=114,
            height=36,
            corner_radius=12,
            command=self._on_clear_all
        )
        self.btn_clear_all.pack(side="left", padx=(0, 8))

        self.btn_import_vdo = ctk.CTkButton(
            right_actions,
            text=" នាំចូលវីដេអូ",
            image=IconRegistry.get_image("upload_light", size=14),
            compound="left",
            font=ctk.CTkFont(family=FONT_FAMILY_KM, size=11, weight="bold"),
            fg_color=ACCENT_PRIMARY,
            hover_color=ACCENT_HOVER,
            border_width=1,
            border_color=BORDER_ACTIVE,
            width=126,
            height=36,
            corner_radius=12,
            command=self._on_import_video
        )
        self.btn_import_vdo.pack(side="left")

        # 2. Filter Pills Row (clean compact flow without scrollbar)
        self.pills_container = ctk.CTkFrame(
            self,
            fg_color="transparent"
        )
        self.pills_container.pack(fill="x", padx=6, pady=(2, 10))

        self.categories = ["វីដេអូទាំងអស់", "វីដេអូពេញចិត្ត"] + LIBRARY_CATEGORIES
        pill_widths = {
            "វីដេអូទាំងអស់": 106,
            "វីដេអូពេញចិត្ត": 112,
            "General": 76,
            "Education": 88,
            "Tutorial": 80,
            "Technology": 96,
            "Khmer": 72,
            "Entertainment": 108,
            "Work": 68,
        }
        self.pill_buttons = {}
        for cat in self.categories:
            btn = ctk.CTkButton(
                self.pills_container,
                text=cat,
                font=ctk.CTkFont(family=FONT_FAMILY_KM, size=11, weight="bold" if cat == self.active_category else "normal"),
                fg_color=ACCENT_PRIMARY if cat == self.active_category else BG_CARD,
                hover_color=ACCENT_HOVER if cat == self.active_category else BTN_DARK_HOVER,
                text_color="#ffffff" if cat == self.active_category else TEXT_MUTED,
                width=pill_widths.get(cat, 88),
                height=32,
                corner_radius=16,
                border_width=1,
                border_color=BORDER_ACTIVE if cat == self.active_category else BORDER_DEFAULT,
                command=lambda c=cat: self._set_category(c)
            )
            btn.pack(side="left", padx=(0, 6))
            self.pill_buttons[cat] = btn

        # 3. Scrollable Cards Grid Container (3 airy columns)
        self.scroll_area = ctk.CTkScrollableFrame(self, fg_color="transparent")
        self.scroll_area.pack(fill="both", expand=True, padx=4, pady=(0, 8))
        for col in range(3):
            self.scroll_area.grid_columnconfigure(col, weight=1, uniform="lib_col")

        self.refresh_library()
        self.after(60, lambda: enable_smooth_scroll(self.scroll_area))

    def _on_search_changed(self, event=None):
        self.search_query = self.search_entry.get().strip().lower()
        if event is not None:
            if self._search_job is not None:
                try:
                    self.after_cancel(self._search_job)
                except Exception:
                    pass
            self._search_job = self.after(110, self.refresh_library)
        else:
            self.refresh_library()

    def _set_category(self, cat: str):
        self.active_category = cat
        for c, btn in self.pill_buttons.items():
            if c == cat:
                btn.configure(
                    fg_color=ACCENT_PRIMARY,
                    text_color="#ffffff",
                    border_color=BORDER_ACTIVE,
                    font=ctk.CTkFont(family=FONT_FAMILY_KM, size=11, weight="bold")
                )
            else:
                btn.configure(
                    fg_color=BG_CARD,
                    text_color=TEXT_MUTED,
                    border_color=BORDER_DEFAULT,
                    font=ctk.CTkFont(family=FONT_FAMILY_KM, size=11, weight="normal")
                )
        try:
            self.scroll_area._parent_canvas.yview_moveto(0.0)
        except Exception:
            pass
        self.refresh_library()

    def refresh_library(self, force: bool = False):
        sig = (project_manager.version, self.active_category, self.search_query)
        if not force and self._rendered_sig == sig:
            return
        self._rendered_sig = sig

        for child in self.scroll_area.winfo_children():
            child.destroy()

        all_projects = project_manager.get_all()
        if hasattr(self, "lbl_count_badge"):
            self.lbl_count_badge.configure(text=f"{len(all_projects)} គម្រោង")

        filtered = []
        for p in all_projects:
            if self.active_category == "វីដេអូពេញចិត្ត":
                if not p.get("is_favorite", False):
                    continue
            elif self.active_category != "វីដេអូទាំងអស់":
                if p.get("category", "General") != self.active_category:
                    continue

            if self.search_query:
                title = str(p.get("title", "")).lower()
                goal = str(p.get("goal", "")).lower()
                cat = str(p.get("category", "")).lower()
                if self.search_query not in title and self.search_query not in goal and self.search_query not in cat:
                    continue

            filtered.append(p)

        if not filtered:
            self._render_empty_state()
            return

        row = 0
        col = 0
        for proj in filtered:
            self._render_project_card(proj, row, col)
            col += 1
            if col >= 3:
                col = 0
                row += 1
        self.after(30, lambda: enable_smooth_scroll(self.scroll_area))

    def _render_empty_state(self):
        empty_box = ctk.CTkFrame(self.scroll_area, fg_color=BG_CARD, border_width=1, border_color=BORDER_DEFAULT, corner_radius=16)
        empty_box.grid(row=0, column=0, columnspan=3, sticky="ew", padx=10, pady=32)
        add_glass_sheen(empty_box, relwidth=0.88)

        ctk.CTkLabel(
            empty_box,
            image=get_glass_orb("folder", size=50, tint="cyan", icon_size=24),
            text=""
        ).pack(pady=(36, 10))

        ctk.CTkLabel(
            empty_box,
            text="មិនទាន់មានវីដេអូក្នុងបណ្ណាល័យនេះនៅឡើយទេ",
            font=ctk.CTkFont(family=FONT_FAMILY_KM, size=14, weight="bold"),
            text_color=TEXT_TITLE
        ).pack(pady=(0, 4))

        ctk.CTkLabel(
            empty_box,
            text="រាល់ពេលអ្នកបង្កើត Script ឬផលិតវីដេអូសម្រេច វានឹងរក្សាទុកទីនេះដោយស្វ័យប្រវត្តិ។\nឬចុច 'នាំចូលវីដេអូ' ខាងលើ ដើម្បីនាំចូលវីដេអូភ្លាមៗ។",
            font=ctk.CTkFont(family=FONT_FAMILY_KM, size=11),
            text_color=TEXT_MUTED
        ).pack(pady=(0, 34))

    def _build_thumb_from_source(self, video_path: str, thumb_path: Optional[str] = None) -> ctk.CTkImage:
        tw, th = 310, 168
        canvas_img = Image.new("RGB", (tw, th), (9, 22, 43))
        from src.core.constants import APP_CACHE_DIR
        thumbs_dir = APP_CACHE_DIR / "thumbs"
        thumbs_dir.mkdir(parents=True, exist_ok=True)
        disk_cache = thumbs_dir / f"lib_{hashlib.md5((video_path or '').encode('utf-8')).hexdigest()[:12]}.jpg"

        src_img = thumb_path if (thumb_path and os.path.exists(thumb_path)) else (str(disk_cache) if disk_cache.exists() else None)
        if src_img:
            try:
                pil_t = Image.open(src_img)
                pil_t.thumbnail((tw, th), Image.Resampling.BILINEAR)
                canvas_img.paste(pil_t, ((tw - pil_t.width) // 2, (th - pil_t.height) // 2))
                return ctk.CTkImage(light_image=canvas_img, dark_image=canvas_img, size=(tw, th))
            except Exception:
                pass

        frame = None
        if cv2 is not None and video_path and os.path.exists(video_path):
            try:
                cap = cv2.VideoCapture(video_path)
                total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
                cap.set(cv2.CAP_PROP_POS_FRAMES, max(0, int(total * 0.1)))
                ret, frame = cap.read()
                cap.release()
            except Exception:
                frame = None

        if frame is not None:
            try:
                h, w = frame.shape[:2]
                scale = min(tw / w, th / h)
                nw, nh = max(1, int(w * scale)), max(1, int(h * scale))
                resized = cv2.resize(frame, (nw, nh), interpolation=cv2.INTER_AREA)
                rgb = cv2.cvtColor(resized, cv2.COLOR_BGR2RGB)
                pil_f = Image.fromarray(rgb)
                canvas_img.paste(pil_f, ((tw - nw) // 2, (th - nh) // 2))
                try:
                    canvas_img.save(str(disk_cache), format="JPEG", quality=82)
                except Exception:
                    pass
            except Exception:
                pass

        return ctk.CTkImage(light_image=canvas_img, dark_image=canvas_img, size=(tw, th))

    def _get_placeholder_thumb(self) -> ctk.CTkImage:
        if self._placeholder_img is None:
            canvas_img = Image.new("RGB", (310, 168), (9, 22, 43))
            self._placeholder_img = ctk.CTkImage(light_image=canvas_img, dark_image=canvas_img, size=(310, 168))
        return self._placeholder_img

    def _get_thumbnail_image(self, video_path: str, thumb_path: Optional[str] = None) -> ctk.CTkImage:
        cache_key = video_path
        if cache_key in self.thumbnail_cache:
            return self.thumbnail_cache[cache_key]
        ctk_img = self._build_thumb_from_source(video_path, thumb_path)
        self.thumbnail_cache[cache_key] = ctk_img
        return ctk_img

    def _render_project_card(self, proj: Dict[str, Any], row: int, col: int):
        card = ctk.CTkFrame(
            self.scroll_area,
            fg_color=BG_CARD,
            border_width=1,
            border_color=BORDER_DEFAULT,
            corner_radius=16
        )
        card.grid(row=row, column=col, padx=8, pady=8, sticky="nsew")
        add_glass_sheen(card, relwidth=0.84)
        bind_glass_hover(card, normal_border=BORDER_DEFAULT, hover_border=BORDER_ACTIVE)

        v_path = proj.get("video_path", "")
        final_v = proj.get("final_video_path", "")
        has_final = bool(final_v and os.path.exists(final_v))
        media_src = final_v if has_final else v_path
        thumb_path = proj.get("thumbnail_path", "")
        dur_sec = proj.get("duration", 0.0)
        dur_str = format_duration(dur_sec) if dur_sec > 0 else "00:00"
        res_str = proj.get("resolution", "1080p")
        title_str = proj.get("title", "Untitled")

        thumb_box = ctk.CTkFrame(card, fg_color="#000000", corner_radius=10, height=168)
        thumb_box.pack(fill="x", padx=8, pady=(8, 6))
        thumb_box.pack_propagate(False)

        if media_src in self.thumbnail_cache:
            init_img = self.thumbnail_cache[media_src]
            needs_async = False
        else:
            init_img = self._get_placeholder_thumb()
            needs_async = True

        lbl_thumb = ctk.CTkLabel(thumb_box, image=init_img, text="", corner_radius=8)
        lbl_thumb.place(relx=0.5, rely=0.5, anchor="center")

        if needs_async and (media_src or thumb_path):
            def _async_thumb():
                img = self._get_thumbnail_image(media_src, thumb_path)
                def _apply():
                    try:
                        if lbl_thumb.winfo_exists():
                            lbl_thumb.configure(image=img)
                    except Exception:
                        pass
                try:
                    self.after(0, _apply)
                except Exception:
                    pass
            threading.Thread(target=_async_thumb, daemon=True).start()

        ctk.CTkLabel(
            thumb_box,
            text=f" {res_str} ",
            font=ctk.CTkFont(family=FONT_FAMILY_MONO, size=9, weight="bold"),
            fg_color="#111827",
            text_color="#93c5fd",
            corner_radius=5
        ).place(relx=0.04, rely=0.90, anchor="sw")

        ctk.CTkLabel(
            thumb_box,
            text=f" {dur_str} ",
            font=ctk.CTkFont(family=FONT_FAMILY_MONO, size=9, weight="bold"),
            fg_color="#000000",
            text_color="#ffffff",
            corner_radius=5
        ).place(relx=0.96, rely=0.90, anchor="se")

        if has_final:
            ctk.CTkLabel(
                thumb_box,
                text=" Exported ",
                font=ctk.CTkFont(family=FONT_FAMILY_UI, size=9, weight="bold"),
                fg_color=SUCCESS_BG,
                text_color="#34d399",
                corner_radius=5
            ).place(relx=0.04, rely=0.08, anchor="nw")
        else:
            ctk.CTkLabel(
                thumb_box,
                text=" Draft ",
                font=ctk.CTkFont(family=FONT_FAMILY_UI, size=9, weight="bold"),
                fg_color="#1e293b",
                text_color="#cbd5e1",
                corner_radius=5
            ).place(relx=0.04, rely=0.08, anchor="nw")

        content_box = ctk.CTkFrame(card, fg_color="transparent")
        content_box.pack(fill="x", padx=12, pady=(2, 6))

        ctk.CTkLabel(
            content_box,
            text=title_str if len(title_str) <= 30 else f"{title_str[:28]}...",
            font=ctk.CTkFont(family=FONT_FAMILY_KM, size=13, weight="bold"),
            text_color=TEXT_TITLE,
            anchor="w"
        ).pack(fill="x")

        seg_count = len(proj.get("segments", []))
        created_at = proj.get("created_at", "")
        info_txt = f"{created_at}  |  {seg_count} ឈុត" if seg_count > 0 else created_at
        ctk.CTkLabel(
            content_box,
            text=info_txt,
            font=ctk.CTkFont(family=FONT_FAMILY_KM, size=10),
            text_color=TEXT_CAPTION,
            anchor="w"
        ).pack(fill="x", pady=(2, 4))

        # Action Row 1: Category selector + Quick open output
        cat_row = ctk.CTkFrame(card, fg_color="transparent")
        cat_row.pack(fill="x", padx=12, pady=(0, 6))

        pid = proj.get("id", "")
        cur_cat = proj.get("category", "General")
        if cur_cat not in LIBRARY_CATEGORIES:
            cur_cat = "General"
        cat_combo = ctk.CTkComboBox(
            cat_row,
            values=LIBRARY_CATEGORIES,
            font=ctk.CTkFont(family=FONT_FAMILY_UI, size=10),
            fg_color=BG_INPUT,
            border_color=BORDER_DEFAULT,
            button_color=BTN_DARK,
            button_hover_color=BTN_DARK_HOVER,
            text_color="#38bdf8",
            state="readonly",
            width=116,
            height=26,
            command=lambda val, p_id=pid: self._on_card_category_changed(p_id, val)
        )
        cat_combo.set(cur_cat)
        cat_combo.pack(side="left")

        if has_final:
            ctk.CTkButton(
                cat_row,
                text=" បើកលទ្ធផល",
                image=IconRegistry.get_image("play", size=12),
                compound="left",
                font=ctk.CTkFont(family=FONT_FAMILY_KM, size=10, weight="bold"),
                fg_color="#064e3b",
                hover_color="#047857",
                text_color="#34d399",
                height=26,
                width=96,
                corner_radius=6,
                command=lambda fp=final_v: self._open_file_native(fp)
            ).pack(side="right")

        # Action Row 2: Favorite, Delete, Edit in Studio
        act_row = ctk.CTkFrame(card, fg_color="transparent")
        act_row.pack(fill="x", padx=12, pady=(0, 10))

        is_fav = proj.get("is_favorite", False)
        ctk.CTkButton(
            act_row,
            text="",
            image=IconRegistry.get_image("star" if is_fav else "star_muted", size=14),
            width=32,
            height=30,
            fg_color="#312e81" if is_fav else BTN_DARK,
            hover_color=BTN_DARK_HOVER,
            border_width=1 if is_fav else 0,
            border_color=BORDER_ACTIVE,
            corner_radius=7,
            command=lambda p_id=pid: self._on_toggle_fav(p_id)
        ).pack(side="left", padx=(0, 6))

        ctk.CTkButton(
            act_row,
            text="",
            image=IconRegistry.get_image("trash", size=14),
            width=32,
            height=30,
            fg_color=BTN_DARK,
            hover_color="#7f1d1d",
            corner_radius=7,
            command=lambda p_id=pid: self._on_delete_one(p_id)
        ).pack(side="left")

        ctk.CTkButton(
            act_row,
            text=" កែក្នុង Studio",
            image=IconRegistry.get_image("edit_light", size=13),
            compound="left",
            font=ctk.CTkFont(family=FONT_FAMILY_KM, size=11, weight="bold"),
            fg_color=ACCENT_PRIMARY,
            hover_color=ACCENT_HOVER,
            border_width=1,
            border_color=BORDER_ACTIVE,
            text_color="#ffffff",
            height=30,
            corner_radius=10,
            command=lambda p=proj: self._on_edit_click(p)
        ).pack(side="right", fill="x", expand=True, padx=(8, 0))

        if editor_beta_enabled(config_manager.config):
            ctk.CTkButton(
                card,
                text="បើកក្នុង Editor ថ្មី (Beta)",
                font=ctk.CTkFont(family=FONT_FAMILY_KM, size=11, weight="bold"),
                fg_color=BTN_DARK,
                hover_color=BTN_DARK_HOVER,
                border_width=1,
                border_color=BORDER_ACTIVE,
                text_color=TEXT_TITLE,
                height=28,
                corner_radius=8,
                command=lambda p_id=pid: self._on_open_in_editor(p_id)
            ).pack(fill="x", padx=12, pady=(0, 10))

    def _on_card_category_changed(self, proj_id: str, new_cat: str):
        project_manager.set_category(proj_id, new_cat)
        if self.active_category not in ("វីដេអូទាំងអស់", "វីដេអូពេញចិត្ត", new_cat):
            self.refresh_library()

    def _open_file_native(self, path: str):
        if path and os.path.exists(path):
            open_path(path)

    def _on_edit_click(self, proj_dict: Dict[str, Any]):
        if self.on_edit_project:
            self.on_edit_project(proj_dict)

    def _on_open_in_editor(self, proj_id: str):
        try:
            launch_editor(proj_id)
        except Exception as exc:
            app_logger.error(f"Could not start the editor (beta): {exc}")
            messagebox.showerror("កំហុស", f"មិនអាចបើក Editor ថ្មីបានទេ៖\n{exc}")

    def _on_toggle_fav(self, proj_id: str):
        project_manager.toggle_favorite(proj_id)
        self.refresh_library()

    def _on_delete_one(self, proj_id: str):
        if messagebox.askyesno("បញ្ជាក់", "តើអ្នកពិតជាចង់លុបវីដេអូនេះចេញពីបណ្ណាល័យមែនទេ?"):
            project_manager.delete_project(proj_id)
            self.refresh_library()

    def _on_clear_all(self):
        if messagebox.askyesno("បញ្ជាក់ការលុបទាំងអស់", "តើអ្នកពិតជាចង់លុបប្រវត្តិវីដេអូទាំងអស់ចេញពីបណ្ណាល័យមែនទេ?"):
            project_manager.clear_all()
            self.refresh_library()
            messagebox.showinfo("ជោគជ័យ", "បានសម្អាតបណ្ណាល័យវីដេអូដោយជោគជ័យ!")

    def _on_import_video(self):
        f = filedialog.askopenfilename(
            title="ជ្រើសរើសវីដេអូនាំចូល (Import Video)",
            filetypes=[("Video Files", "*.mp4;*.mov;*.mkv;*.avi;*.webm"), ("All Files", "*.*")]
        )
        if f and os.path.exists(f):
            meta = probe_video(f)
            cat = self.active_category if self.active_category in LIBRARY_CATEGORIES else "General"
            rec = project_manager.save_project(
                title=Path(f).stem,
                video_path=f,
                segments=[],
                category=cat,
                duration=meta.get("duration", 0.0),
                resolution=meta.get("resolution", "1080p")
            )
            self.refresh_library()
            if self.on_edit_project:
                self.on_edit_project(rec)
