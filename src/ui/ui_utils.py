import os
import shutil
import subprocess
import sys
import tempfile
import threading
from pathlib import Path
from typing import Optional

from src.core.logger import app_logger
from src.utils.ffmpeg_utils import get_ffmpeg_binary


def _widget_in_subtree(widget, ancestor_set: tuple) -> bool:
    """Return True if widget or any ancestor (via master / winfo_parent) belongs to ancestor_set."""
    w = widget
    visited = set()
    while w is not None and id(w) not in visited:
        visited.add(id(w))
        if w in ancestor_set:
            return True
        nxt = getattr(w, "master", None)
        if nxt is None:
            try:
                p_name = w.winfo_parent()
                if p_name:
                    nxt = w.nametowidget(p_name)
            except Exception:
                nxt = None
        w = nxt
    return False


def _textbox_can_scroll(widget, delta: float) -> bool:
    """Only let an inner tkinter.Text consume wheel events if it actually overflows vertically."""
    w = widget
    while w is not None:
        if w.winfo_class() == "Text":
            try:
                top_f, bot_f = w.yview()
                if top_f <= 0.001 and bot_f >= 0.999:
                    return False
                if delta > 0 and top_f <= 0.001:
                    return False
                if delta < 0 and bot_f >= 0.999:
                    return False
                return True
            except Exception:
                return False
        w = getattr(w, "master", None)
    return False


def refresh_scroll_region(scroll_frame) -> None:
    """Force CTkScrollableFrame canvas scrollregion to match full inner content height."""
    if not scroll_frame:
        return
    try:
        canvas = getattr(scroll_frame, "_parent_canvas", None)
        if canvas and canvas.winfo_exists():
            scroll_frame.update_idletasks()
            bbox = canvas.bbox("all")
            if bbox:
                canvas.configure(scrollregion=bbox)
    except Exception:
        pass


_SCROLL_REGISTRY = []
_SCROLL_ROUTER_ROOTS = set()


def _extract_touchpad_dy(canvas, event) -> float:
    """Extract vertical scroll delta from Tk 9.0 <TouchpadScroll> events on Windows."""
    raw_d = getattr(event, "delta", 0)
    try:
        parts = canvas.tk.splitlist(canvas.tk.call("tk::PreciseScrollDeltas", raw_d))
        if len(parts) >= 2:
            return float(parts[1])
    except Exception:
        pass
    try:
        val = int(raw_d) & 0xFFFF
        if val >= 0x8000:
            val -= 0x10000
        return float(val)
    except Exception:
        return 0.0


def _route_global_wheel(event, is_touchpad: bool = False):
    """Single global wheel router: finds the active hovered CTkScrollableFrame in O(active)."""
    import time as _t
    w_under = None
    try:
        x_root = event.x_root
        y_root = event.y_root
        # Walk backwards so most recently registered / inner scroll frames check first
        alive = []
        target_entry = None
        for entry in reversed(_SCROLL_REGISTRY):
            sf, canvas, pf, sb, ancestors = entry
            try:
                if not sf.winfo_exists():
                    continue
            except Exception:
                continue
            alive.append(entry)
            if target_entry is not None:
                continue
            try:
                if not pf.winfo_ismapped():
                    continue
                my_top = pf.winfo_toplevel()
                grab = my_top.grab_current()
                if grab is not None and grab.winfo_toplevel() != my_top:
                    continue
                rx = pf.winfo_rootx()
                ry = pf.winfo_rooty()
                rw = pf.winfo_width()
                rh = pf.winfo_height()
                if rw <= 10 or rh <= 10:
                    continue
                if not (rx <= x_root <= rx + rw and ry <= y_root <= ry + rh):
                    continue
                if w_under is None:
                    w_under = pf.winfo_containing(x_root, y_root)
                if w_under is not None:
                    if w_under.winfo_toplevel() != my_top:
                        continue
                    if _textbox_can_scroll(w_under, getattr(event, "delta", 0)):
                        return
                    if not _widget_in_subtree(w_under, ancestors):
                        continue
                target_entry = entry
            except Exception:
                continue

        if len(alive) != len(_SCROLL_REGISTRY):
            _SCROLL_REGISTRY[:] = list(reversed(alive))

        if target_entry is None:
            return
        sf, canvas, _pf, _sb, _anc = target_entry
        now_ts = _t.perf_counter()
        if now_ts - getattr(sf, "_last_bbox_ts", 0.0) > 0.35:
            sf._last_bbox_ts = now_ts
            try:
                bbox = canvas.bbox("all")
                if bbox:
                    canvas.configure(scrollregion=bbox)
            except Exception:
                pass
        if canvas.yview() == (0.0, 1.0):
            return

        num = getattr(event, "num", None)
        if num == 4:
            step_px = -54
        elif num == 5:
            step_px = 54
        elif is_touchpad:
            dy = _extract_touchpad_dy(canvas, event)
            if dy == 0:
                return
            sf._scroll_accum += (-dy * 0.95)
            step_px = int(sf._scroll_accum)
            if step_px == 0:
                return
            sf._scroll_accum -= step_px
            canvas.yview_scroll(step_px, "units")
            return
        else:
            delta = float(getattr(event, "delta", 0))
            if delta == 0:
                return
            sf._scroll_accum += (-delta * 0.58)
            step_px = int(sf._scroll_accum)
            if step_px == 0:
                return
            sf._scroll_accum -= step_px

        sf._scroll_pending_px += step_px
        if sf._scroll_anim_job is None:
            sf._animate_glide()
    except Exception:
        pass


def enable_smooth_scroll(scroll_frame) -> None:
    """
    Make CTkScrollableFrame scroll reliably under the mouse cursor across all child widgets,
    using a single global router (no duplicate bind_all overhead), zero-lag Precision Touchpad
    pass-through, and crisp mouse-wheel glide.
    """
    if not scroll_frame:
        return
    try:
        canvas = getattr(scroll_frame, "_parent_canvas", None)
        parent_frame = getattr(scroll_frame, "_parent_frame", scroll_frame)
        scrollbar = getattr(scroll_frame, "_scrollbar", None)
        if not canvas:
            return

        # Clear visible thumb (12px for effortless manual dragging) & 1px smooth step increments
        canvas.configure(yscrollincrement=1)
        if scrollbar is not None:
            try:
                from src.ui.theme import BORDER_DEFAULT, BORDER_ACTIVE
                scrollbar.configure(
                    width=12,
                    button_color=BORDER_DEFAULT,
                    button_hover_color=BORDER_ACTIVE,
                )
            except Exception:
                pass

        # Disable CTk's legacy wheel check so it exits immediately
        scroll_frame._check_if_valid_scroll = lambda _w: False
        if getattr(scroll_frame, "_smooth_scroll_bound", False):
            refresh_scroll_region(scroll_frame)
            return
        scroll_frame._smooth_scroll_bound = True
        scroll_frame._scroll_accum = 0.0
        scroll_frame._scroll_pending_px = 0.0
        scroll_frame._scroll_anim_job = None
        scroll_frame._last_bbox_ts = 0.0

        ancestors = tuple(x for x in (parent_frame, scroll_frame, canvas, scrollbar) if x is not None)

        def _animate_glide():
            scroll_frame._scroll_anim_job = None
            try:
                if not canvas.winfo_exists():
                    return
                rem = scroll_frame._scroll_pending_px
                if abs(rem) < 2.0:
                    if abs(rem) >= 0.5:
                        canvas.yview_scroll(int(round(rem)), "units")
                    scroll_frame._scroll_pending_px = 0.0
                    return
                step = rem * 0.65
                if abs(step) < 1.0:
                    step = 1.0 if rem > 0 else -1.0
                step_int = int(round(step))
                canvas.yview_scroll(step_int, "units")
                scroll_frame._scroll_pending_px -= step_int
                if abs(scroll_frame._scroll_pending_px) >= 2.0:
                    scroll_frame._scroll_anim_job = scroll_frame.after(12, _animate_glide)
                else:
                    scroll_frame._scroll_pending_px = 0.0
            except Exception:
                scroll_frame._scroll_pending_px = 0.0

        scroll_frame._animate_glide = _animate_glide
        _SCROLL_REGISTRY.append((scroll_frame, canvas, parent_frame, scrollbar, ancestors))

        top = scroll_frame.winfo_toplevel()
        top_key = top.winfo_id()
        if top_key not in _SCROLL_ROUTER_ROOTS:
            _SCROLL_ROUTER_ROOTS.add(top_key)
            if sys.platform.startswith("linux"):
                top.bind_all("<Button-4>", _route_global_wheel, add="+")
                top.bind_all("<Button-5>", _route_global_wheel, add="+")
            else:
                top.bind_all("<MouseWheel>", _route_global_wheel, add="+")
                try:
                    top.bind_all("<TouchpadScroll>", lambda ev: _route_global_wheel(ev, is_touchpad=True), add="+")
                except Exception:
                    pass
    except Exception:
        pass


class AudioPreviewPlayer:
    """Cross-platform seekable audio playback helper using winsound/ffmpeg on Windows."""

    def __init__(self):
        self._lock = threading.Lock()
        self._proc: Optional[subprocess.Popen] = None
        self._temp_wav: Optional[str] = None
        self._token = 0

    def stop(self) -> None:
        with self._lock:
            self._token += 1
            if sys.platform == "win32":
                try:
                    import winsound
                    winsound.PlaySound(None, winsound.SND_PURGE)
                except Exception:
                    pass
            if self._proc is not None:
                try:
                    self._proc.terminate()
                except Exception:
                    pass
                self._proc = None
            self._cleanup_temp()

    def _cleanup_temp(self) -> None:
        if self._temp_wav and os.path.exists(self._temp_wav):
            try:
                os.remove(self._temp_wav)
            except Exception:
                pass
        self._temp_wav = None

    def play(self, media_path: str, start_sec: float = 0.0) -> bool:
        """Start asynchronous playback of an audio/video file from start_sec."""
        if not media_path or not os.path.exists(media_path):
            return False

        self.stop()
        with self._lock:
            my_token = self._token

        try:
            if sys.platform == "win32":
                import winsound

                play_path = media_path
                needs_trim = start_sec > 0.05 or not media_path.lower().endswith(".wav")
                if needs_trim:
                    fd, tmp_wav = tempfile.mkstemp(suffix=".wav", prefix="prev_aud_")
                    os.close(fd)
                    ff = get_ffmpeg_binary()
                    flags = subprocess.CREATE_NO_WINDOW
                    cmd = [ff, "-y"]
                    if start_sec > 0.05:
                        cmd.extend(["-ss", f"{start_sec:.2f}"])
                    cmd.extend(["-i", media_path, "-vn", "-ac", "1", "-ar", "24000", tmp_wav])
                    res = subprocess.run(
                        cmd,
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                        creationflags=flags,
                    )
                    if res.returncode != 0 or not os.path.exists(tmp_wav) or os.path.getsize(tmp_wav) <= 44:
                        try:
                            os.remove(tmp_wav)
                        except Exception:
                            pass
                        return False
                    play_path = tmp_wav
                    with self._lock:
                        if my_token != self._token:
                            try:
                                os.remove(tmp_wav)
                            except Exception:
                                pass
                            return False
                        self._temp_wav = tmp_wav

                winsound.PlaySound(play_path, winsound.SND_FILENAME | winsound.SND_ASYNC)
                return True

            ffplay_bin = shutil.which("ffplay")
            if not ffplay_bin:
                return False
            proc = subprocess.Popen(
                [ffplay_bin, "-nodisp", "-autoexit", "-loglevel", "quiet", "-ss", f"{start_sec:.2f}", media_path],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            with self._lock:
                self._proc = proc
            return True
        except Exception as exc:
            app_logger.debug(f"Audio preview note: {exc}")
            return False
