import threading
import customtkinter as ctk
from src.core.config import config_manager
from src.ui.theme import BG_ROOT, BORDER_DEFAULT, TEXT_TITLE, FONT_FAMILY_UI, is_light_hex
from src.ui.liquid_glass import apply_win11_liquid_window, atomic_ui_update, force_clean_repaint
from src.ui.components.sidebar import Sidebar
from src.ui.components.studio_tab import StudioTab
from src.ui.khmer_ime import enable_khmer_typing_on_root, attach_khmer_typing_recursive
from src.utils.ffmpeg_utils import detect_hardware_encoder
from src.services.vocpm_service import shutdown_clone_daemon
from src.utils.platform_utils import install_quit_handler, set_window_icon
from src.__version__ import __version__
from src.utils import editor_launch


class MainWindow(ctk.CTk):
    """Root Application Window with Aurora Obsidian Dark UI, zero-lag tab switching, and global shortcuts."""

    def __init__(self):
        super().__init__()

        self.title(f"AI Video Studio — Khmer Narration & Voiceover Suite  ·  v{__version__}")
        self.geometry("1360x820")
        self.minsize(1080, 680)
        self.configure(fg_color=BG_ROOT)
        from src.core.constants import ICONS_DIR
        set_window_icon(self, ICONS_DIR)

        ctk.set_appearance_mode("Light" if is_light_hex(BG_ROOT) else "Dark")
        ctk.set_default_color_theme("dark-blue")
        try:
            self.option_add("*Font", (FONT_FAMILY_UI, 11))
        except Exception:
            pass

        # Root Grid
        self.grid_rowconfigure(0, weight=1)
        self.grid_columnconfigure(0, weight=0, minsize=250)
        self.grid_columnconfigure(1, weight=1)

        # Floating Liquid Glass Navigation Dock
        self.sidebar = Sidebar(
            self,
            on_navigate=self._navigate,
            on_new_project=self._handle_new_project,
            on_toggle_collapse=self._handle_sidebar_toggle
        )
        self.sidebar.grid(row=0, column=0, sticky="nsew", padx=(10, 2), pady=10)
        if config_manager.get("sidebar_collapsed", False):
            self.sidebar.toggle_collapse()

        # Main Workspace Host
        self.container = ctk.CTkFrame(self, fg_color=BG_ROOT, corner_radius=0)
        self.container.grid(row=0, column=1, sticky="nsew", padx=(8, 12), pady=10)
        self.container.grid_rowconfigure(0, weight=1)
        self.container.grid_columnconfigure(0, weight=1)

        # Fast startup: construct primary Studio tab first, prewarm secondary tabs during idle slices
        self.tab_studio = StudioTab(self.container)
        self._tab_clone = None
        self._tab_library = None
        self._tab_guide = None
        self._tab_settings = None

        self.current_tab = None
        if self._qt_studio():                 # Studio lives in the Qt editor: start on the Library
            self.sidebar.set_active("library")
            self._switch_tab("library")
        else:
            self._switch_tab("studio")

        # Enable Win11 DWM Liquid Glass frame, Khmer Unicode typing, shortcuts, and background prewarm
        self._last_win_size = (0, 0)
        self._resize_repaint_job = None
        self.bind("<Configure>", self._on_root_configure, add="+")
        self.after(20, lambda: apply_win11_liquid_window(self, border_hex=BORDER_DEFAULT, caption_hex=BG_ROOT, text_hex=TEXT_TITLE))
        self.after(40, lambda: enable_khmer_typing_on_root(self))
        self.after(60, self._bind_global_shortcuts)
        self.after(70, lambda: self._prewarm_idle_tab(0))
        threading.Thread(target=detect_hardware_encoder, daemon=True).start()

        self.protocol("WM_DELETE_WINDOW", self._on_close)
        install_quit_handler(self, self._on_close)

    def _bind_global_shortcuts(self):
        """Bind Ctrl+1..5 tab switching and Ctrl+N new project without interfering with text inputs."""
        tab_map = {
            "1": "studio",
            "2": "clone",
            "3": "library",
            "4": "guide",
            "5": "settings",
        }
        for key_digit, tab_id in tab_map.items():
            self.bind(f"<Control-Key-{key_digit}>", lambda _e, tid=tab_id: self._activate_tab_shortcut(tid), add="+")
        self.bind("<Control-n>", lambda _e: self.sidebar._handle_new_project(), add="+")

    def _activate_tab_shortcut(self, tab_id: str):
        self._navigate(tab_id)
        return "break"

    # Studio in the Qt editor (P5-5 cut-over) -------------------------------------------
    @staticmethod
    def _qt_studio() -> bool:
        return editor_launch.editor_beta_enabled(config_manager.config)

    def _current_tab_id(self) -> str:
        for tid, tab in (("studio", self.tab_studio), ("clone", self._tab_clone), ("library", self._tab_library),
                         ("guide", self._tab_guide), ("settings", self._tab_settings)):
            if tab is not None and tab is self.current_tab:
                return tid
        return "library"

    def _open_qt_studio(self, project_id=None) -> bool:
        """Start the Qt editor; on failure say so and fall back to Classic Studio."""
        try:
            editor_launch.open_studio(project_id)
            return True
        except Exception as exc:
            from tkinter import messagebox
            messagebox.showerror("កំហុស", f"មិនអាចបើក Editor ថ្មីបានទេ — បើក Studio ចាស់ជំនួស៖\n{exc}")
            return False

    def _navigate(self, tab_id: str):
        """Sidebar, Ctrl+1..5 and Guide links. Studio opens the Qt editor when it is on; the
        CTk window then stays on the tab it showed."""
        self._qt_opened = False
        if tab_id == "studio" and self._qt_studio() and self._open_qt_studio():
            self._qt_opened = True
            self.sidebar.set_active(self._current_tab_id())
            return
        self.sidebar.set_active(tab_id)
        self._switch_tab(tab_id)

    @property
    def tab_clone(self):
        if self._tab_clone is None:
            from src.ui.components.clone_tab import CloneTab
            self._tab_clone = CloneTab(
                self.container,
                on_voice_cloned=self._on_voice_cloned,
                on_voices_changed=self._on_voices_changed,
            )
        return self._tab_clone

    @property
    def tab_library(self):
        if self._tab_library is None:
            from src.ui.components.library_tab import LibraryTab
            self._tab_library = LibraryTab(self.container, on_edit_project=self._handle_edit_project,
                                           on_edit_classic=self._open_classic_studio)
        return self._tab_library

    @property
    def tab_guide(self):
        if self._tab_guide is None:
            from src.ui.components.guide_tab import GuideTab
            self._tab_guide = GuideTab(self.container, on_navigate=self._navigate_from_guide)
        return self._tab_guide

    @property
    def tab_settings(self):
        if self._tab_settings is None:
            from src.ui.components.settings_tab import SettingsTab
            self._tab_settings = SettingsTab(
                self.container,
                on_log=self._on_settings_log,
                on_db_cleared=self._on_db_cleared,
                on_theme_changed=self._on_theme_changed,
            )
        return self._tab_settings

    def _prewarm_idle_tab(self, step: int):
        """Stagger secondary tab initialization during idle time so switching tabs is instantaneous."""
        try:
            if not self.winfo_exists():
                return
            getters = (
                lambda: self.tab_clone,
                lambda: self.tab_library,
                lambda: self.tab_settings,
                lambda: self.tab_guide,
            )
            if 0 <= step < len(getters):
                tab = getters[step]()
                if tab and not getattr(tab, "_ime_attached", False):
                    tab._ime_attached = True
                    attach_khmer_typing_recursive(tab)
                if step + 1 < len(getters):
                    self.after(45, lambda s=step + 1: self._prewarm_idle_tab(s))
        except Exception:
            pass

    def _on_close(self):
        try:
            if hasattr(self, "tab_studio") and self.tab_studio:
                self.tab_studio.stop_all_media()
            if self._tab_clone is not None:
                self._tab_clone._stop_voice_playback()
        except Exception:
            pass
        # Hide the window first: stopping the clone daemon can take a few seconds.
        try:
            self.withdraw()
        except Exception:
            pass
        try:
            shutdown_clone_daemon()
        except Exception:
            pass
        self.destroy()

    def _on_root_configure(self, event):
        if event.widget is not self:
            return
        sz = (event.width, event.height)
        if sz == getattr(self, "_last_win_size", (0, 0)):
            return
        self._last_win_size = sz
        job = getattr(self, "_resize_repaint_job", None)
        if job is not None:
            try:
                self.after_cancel(job)
            except Exception:
                pass
        self._resize_repaint_job = self.after(110, lambda: force_clean_repaint(self))

    def _handle_sidebar_toggle(self, is_collapsed: bool):
        width = 68 if is_collapsed else 250
        self.grid_columnconfigure(0, weight=0, minsize=width)
        self.sidebar.configure(width=width)
        def _persist():
            try:
                config_manager.set("sidebar_collapsed", bool(is_collapsed))
                config_manager.save()
            except Exception:
                pass
        self.after(10, _persist)

    def _handle_new_project(self):
        if getattr(self, "_qt_opened", False):
            self._qt_opened = False
            return                            # the sidebar's navigate opened a new project in the editor
        self._switch_tab("studio")
        if hasattr(self.tab_studio, "reset_project"):
            self.tab_studio.reset_project()
        if hasattr(self.tab_studio, "log_viewer"):
            self.tab_studio.log_viewer.append_log("បានបង្កើតគម្រោងថ្មីរួចរាល់ (Project Cleared & Ready)", "SUCCESS")

    def _handle_edit_project(self, proj_dict: dict):
        if self._qt_studio() and proj_dict.get("id") and self._open_qt_studio(proj_dict["id"]):
            return
        self._open_classic_studio(proj_dict)

    def _open_classic_studio(self, proj_dict: dict):
        """Classic Studio stays for one release after the cut-over (Library: Classic)."""
        self.sidebar.set_active("studio")
        self._switch_tab("studio")
        if hasattr(self.tab_studio, "load_project_data"):
            self.tab_studio.load_project_data(proj_dict)

    def _navigate_from_guide(self, tab_id: str):
        self._navigate(tab_id)

    def _switch_tab(self, tab_id: str):
        target_map = {
            "studio": lambda: self.tab_studio,
            "clone": lambda: self.tab_clone,
            "library": lambda: self.tab_library,
            "guide": lambda: self.tab_guide,
            "settings": lambda: self.tab_settings,
        }
        if tab_id not in target_map:
            return

        next_tab = target_map[tab_id]()
        if self.current_tab is next_tab:
            return

        # Stop active preview audio cleanly when leaving media views
        try:
            if self.current_tab is self.tab_studio:
                self.tab_studio.stop_all_media()
            elif self._tab_clone is not None and self.current_tab is self._tab_clone:
                self._tab_clone._stop_voice_playback()
        except Exception:
            pass

        if self.current_tab is not None:
            self.current_tab.grid_remove()

        next_tab.grid(row=0, column=0, sticky="nsew")
        self.current_tab = next_tab

        if tab_id == "clone":
            next_tab._render_voice_cards()
        elif tab_id == "library":
            next_tab.refresh_library()
        elif tab_id == "settings":
            next_tab.refresh_storage_info()

        if not getattr(next_tab, "_ime_attached", False):
            next_tab._ime_attached = True
            self.after(25, lambda t=next_tab: attach_khmer_typing_recursive(t) if t and t.winfo_exists() else None)

    def _on_voice_cloned(self, ref_path: str):
        if hasattr(self.tab_studio, "refresh_voice_options"):
            self.tab_studio.refresh_voice_options(ref_path)
        if hasattr(self.tab_studio, "log_viewer"):
            self.tab_studio.log_viewer.append_log(f"បានកំណត់សំឡេង Clone ផ្ទាល់ខ្លួនជាផ្លូវការ: {ref_path}", "SUCCESS")

    def _on_voices_changed(self):
        if hasattr(self.tab_studio, "sync_clone_voice_dropdown"):
            self.tab_studio.sync_clone_voice_dropdown()

    def _on_db_cleared(self):
        if self._tab_library is not None:
            self._tab_library.refresh_library()

    def _on_theme_changed(self):
        self.reload_theme(stay_on_settings=True)

    def reload_theme(self, stay_on_settings: bool = False):
        """
        Live-apply updated Liquid Glass / custom colors across the ENTIRE app (DWM frame,
        Sidebar, Studio, Clone, Library, Guide, Settings) while preserving active Studio project state.
        """
        st = getattr(self, "tab_studio", None)
        saved_studio = None
        if st is not None:
            try:
                st.stop_all_media()
                v_label, _ = st._get_active_voice_context()
                saved_studio = {
                    "title": st.entry_video_title.get().strip(),
                    "video_path": st.selected_video_path,
                    "goal": st.txt_goal.get("1.0", "end-1c").strip(),
                    "tone": st.combo_tone.get() if hasattr(st, "combo_tone") else "",
                    "voice": v_label,
                    "category": st.combo_category.get() if hasattr(st, "combo_category") else "General",
                    "segments": [dict(s) for s in st.segments_data],
                    "final_video_path": st.final_video_path,
                }
            except Exception:
                saved_studio = None

        was_collapsed = bool(getattr(self.sidebar, "is_collapsed", False))
        prev_tab_id = "settings" if stay_on_settings else getattr(self.sidebar, "active_tab_id", "studio")
        prev_settings_cat = (
            getattr(self._tab_settings, "active_category", "appearance")
            if self._tab_settings is not None else "appearance"
        )

        def _rebuild():
            ctk.set_appearance_mode("Light" if is_light_hex(BG_ROOT) else "Dark")
            self.configure(fg_color=BG_ROOT)
            self.container.configure(fg_color=BG_ROOT)

            for attr in ("_tab_clone", "_tab_library", "_tab_guide", "_tab_settings"):
                w = getattr(self, attr, None)
                if w is not None:
                    try:
                        w.destroy()
                    except Exception:
                        pass
                    setattr(self, attr, None)

            if self.tab_studio is not None:
                try:
                    self.tab_studio.destroy()
                except Exception:
                    pass
            if self.sidebar is not None:
                try:
                    self.sidebar.destroy()
                except Exception:
                    pass

            self.sidebar = Sidebar(
                self,
                on_navigate=self._navigate,
                on_new_project=self._handle_new_project,
                on_toggle_collapse=self._handle_sidebar_toggle,
            )
            self.sidebar.grid(row=0, column=0, sticky="nsew", padx=(10, 2), pady=10)
            if was_collapsed:
                self.sidebar.toggle_collapse()

            self.tab_studio = StudioTab(self.container)
            if saved_studio and any([saved_studio["title"], saved_studio["video_path"], saved_studio["segments"], saved_studio["goal"]]):
                self.tab_studio.load_project_data(saved_studio)

            self.current_tab = None
            self.sidebar.set_active(prev_tab_id)
            self._switch_tab(prev_tab_id)
            if prev_tab_id == "settings" and self._tab_settings is not None:
                self._tab_settings._select_category(prev_settings_cat)

        atomic_ui_update(self, _rebuild)
        apply_win11_liquid_window(self, border_hex=BORDER_DEFAULT, caption_hex=BG_ROOT, text_hex=TEXT_TITLE)
        self.after(140, lambda: self._prewarm_idle_tab(0))

    def _on_settings_log(self, msg: str, level: str = "INFO"):
        if hasattr(self.tab_studio, "log_viewer"):
            self.tab_studio.log_viewer.append_log(msg, level)


def launch_app():
    app = MainWindow()
    app.mainloop()
