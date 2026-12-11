from PIL import Image, ImageDraw
import customtkinter as ctk
from src.core.constants import ICONS_DIR

ICONS_DIR.mkdir(parents=True, exist_ok=True)


def _render_supersampled(name: str, draw_func, base_size: int = 160) -> Image.Image:
    """Render high-DPI geometric vector icon in memory (and persist PNG once) for razor-sharp UI."""
    path = ICONS_DIR / f"{name}.png"
    img = Image.new("RGBA", (base_size, base_size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    draw_func(draw, base_size)
    try:
        if not path.exists():
            img.save(path, "PNG")
    except Exception:
        pass
    return img


def _draw_studio(draw: ImageDraw.ImageDraw, s: int):
    color = (248, 250, 252, 255)
    accent = (129, 140, 248, 255)
    m = s // 8
    draw.rounded_rectangle([m, int(s * 0.20), s - m, s - int(s * 0.16)], radius=s // 10, outline=color, width=max(6, s // 18))
    y_bar = int(s * 0.40)
    draw.line([(m, y_bar), (s - m, y_bar)], fill=color, width=max(5, s // 20))
    for frac in (0.34, 0.58, 0.82):
        xTop = int(s * frac)
        draw.line([(xTop, int(s * 0.20)), (xTop - s // 16, y_bar)], fill=color, width=max(5, s // 20))
    cx, cy = s // 2, int(s * 0.63)
    draw.polygon([(cx - s // 12, cy - s // 9), (cx + s // 8, cy), (cx - s // 12, cy + s // 9)], fill=accent)


def _draw_settings(draw: ImageDraw.ImageDraw, s: int):
    color = (241, 245, 249, 255)
    accent = (99, 102, 241, 255)
    w = max(6, s // 20)
    r = s // 10
    for y_frac, x_frac in ((0.28, 0.38), (0.52, 0.66), (0.76, 0.46)):
        y = int(s * y_frac)
        cx = int(s * x_frac)
        draw.line([(int(s * 0.18), y), (int(s * 0.82), y)], fill=color, width=w)
        draw.ellipse([cx - r, y - r, cx + r, y + r], fill=accent, outline=color, width=max(4, s // 30))


def _draw_guide(draw: ImageDraw.ImageDraw, s: int):
    color = (241, 245, 249, 255)
    accent = (56, 189, 248, 255)
    w = max(6, s // 18)
    draw.rounded_rectangle([int(s * 0.19), int(s * 0.14), int(s * 0.81), int(s * 0.86)], radius=s // 12, outline=color, width=w)
    draw.line([(int(s * 0.32), int(s * 0.34)), (int(s * 0.68), int(s * 0.34))], fill=color, width=w)
    draw.line([(int(s * 0.32), int(s * 0.51)), (int(s * 0.68), int(s * 0.51))], fill=color, width=w)
    draw.line([(int(s * 0.32), int(s * 0.68)), (int(s * 0.56), int(s * 0.68))], fill=accent, width=w)


def _draw_video(draw: ImageDraw.ImageDraw, s: int):
    color = (241, 245, 249, 255)
    accent = (99, 102, 241, 255)
    w = max(6, s // 18)
    draw.rounded_rectangle([int(s * 0.13), int(s * 0.26), int(s * 0.66), int(s * 0.74)], radius=s // 11, fill=(24, 30, 46, 255), outline=color, width=w)
    draw.polygon([(int(s * 0.68), int(s * 0.41)), (int(s * 0.89), int(s * 0.27)), (int(s * 0.89), int(s * 0.73)), (int(s * 0.68), int(s * 0.59))], fill=accent, outline=color)
    draw.ellipse([int(s * 0.25), int(s * 0.36), int(s * 0.35), int(s * 0.46)], fill=(239, 68, 68, 255))


def _draw_folder(draw: ImageDraw.ImageDraw, s: int):
    color = (241, 245, 249, 255)
    w = max(6, s // 18)
    draw.polygon([
        (int(s * 0.15), int(s * 0.26)), (int(s * 0.42), int(s * 0.26)),
        (int(s * 0.51), int(s * 0.37)), (int(s * 0.85), int(s * 0.37)),
        (int(s * 0.85), int(s * 0.78)), (int(s * 0.15), int(s * 0.78))
    ], fill=(28, 35, 52, 255), outline=color)
    draw.rounded_rectangle([int(s * 0.15), int(s * 0.37), int(s * 0.85), int(s * 0.78)], radius=s // 14, outline=color, width=w)


def _draw_play(draw: ImageDraw.ImageDraw, s: int, color=(248, 250, 252, 255), ring=(99, 102, 241, 255)):
    m = int(s * 0.11)
    draw.ellipse([m, m, s - m, s - m], fill=(24, 30, 46, 255), outline=ring, width=max(6, s // 18))
    draw.polygon([(int(s * 0.41), int(s * 0.32)), (int(s * 0.68), s // 2), (int(s * 0.41), int(s * 0.68))], fill=color)


def _draw_play_clean(draw: ImageDraw.ImageDraw, s: int, color=(248, 250, 252, 255)):
    draw.polygon([(int(s * 0.28), int(s * 0.20)), (int(s * 0.78), s // 2), (int(s * 0.28), int(s * 0.80))], fill=color)


def _draw_pause(draw: ImageDraw.ImageDraw, s: int):
    accent = (99, 102, 241, 255)
    color = (248, 250, 252, 255)
    m = int(s * 0.11)
    draw.ellipse([m, m, s - m, s - m], fill=(24, 30, 46, 255), outline=accent, width=max(6, s // 18))
    draw.rounded_rectangle([int(s * 0.35), int(s * 0.31), int(s * 0.45), int(s * 0.69)], radius=4, fill=color)
    draw.rounded_rectangle([int(s * 0.55), int(s * 0.31), int(s * 0.65), int(s * 0.69)], radius=4, fill=color)


def _draw_stop(draw: ImageDraw.ImageDraw, s: int):
    color = (248, 113, 113, 255)
    m = int(s * 0.11)
    draw.ellipse([m, m, s - m, s - m], fill=(24, 30, 46, 255), outline=color, width=max(6, s // 18))
    draw.rounded_rectangle([int(s * 0.34), int(s * 0.34), int(s * 0.66), int(s * 0.66)], radius=6, fill=color)


def _draw_clone(draw: ImageDraw.ImageDraw, s: int):
    color = (241, 245, 249, 255)
    accent = (168, 85, 247, 255)
    w = max(6, s // 19)
    draw.rounded_rectangle([s // 2 - int(s * 0.13), int(s * 0.15), s // 2 + int(s * 0.13), int(s * 0.53)], radius=int(s * 0.12), fill=accent, outline=color, width=w)
    draw.arc([s // 2 - int(s * 0.23), int(s * 0.26), s // 2 + int(s * 0.23), int(s * 0.67)], start=0, end=180, fill=color, width=w)
    draw.line([(s // 2, int(s * 0.67)), (s // 2, int(s * 0.82))], fill=color, width=w)
    draw.line([(s // 2 - int(s * 0.18), int(s * 0.82)), (s // 2 + int(s * 0.18), int(s * 0.82))], fill=color, width=w)


def _draw_sparkles(draw: ImageDraw.ImageDraw, s: int, color=(250, 204, 21, 255)):
    cx, cy = int(s * 0.46), int(s * 0.52)
    r_out = int(s * 0.34)
    r_in = int(s * 0.09)
    draw.polygon([
        (cx, cy - r_out), (cx + r_in, cy - r_in), (cx + r_out, cy),
        (cx + r_in, cy + r_in), (cx, cy + r_out), (cx - r_in, cy + r_in),
        (cx - r_out, cy), (cx - r_in, cy - r_in)
    ], fill=color)
    sx, sy, sr = int(s * 0.76), int(s * 0.24), int(s * 0.13)
    si = int(s * 0.04)
    draw.polygon([
        (sx, sy - sr), (sx + si, sy - si), (sx + sr, sy),
        (sx + si, sy + si), (sx, sy + sr), (sx - si, sy + si),
        (sx - sr, sy), (sx - si, sy - si)
    ], fill=(254, 240, 138, 255))


def _draw_bolt(draw: ImageDraw.ImageDraw, s: int, color=(250, 204, 21, 255)):
    draw.polygon([
        (int(s * 0.56), int(s * 0.12)),
        (int(s * 0.24), int(s * 0.54)),
        (int(s * 0.48), int(s * 0.54)),
        (int(s * 0.42), int(s * 0.88)),
        (int(s * 0.76), int(s * 0.44)),
        (int(s * 0.52), int(s * 0.44)),
    ], fill=color)


def _draw_download(draw: ImageDraw.ImageDraw, s: int, color=(16, 185, 129, 255)):
    w = max(7, s // 17)
    draw.line([(int(s * 0.19), int(s * 0.74)), (int(s * 0.19), int(s * 0.84))], fill=color, width=w)
    draw.line([(int(s * 0.19), int(s * 0.84)), (int(s * 0.81), int(s * 0.84))], fill=color, width=w)
    draw.line([(int(s * 0.81), int(s * 0.74)), (int(s * 0.81), int(s * 0.84))], fill=color, width=w)
    draw.line([(s // 2, int(s * 0.16)), (s // 2, int(s * 0.64))], fill=color, width=w + 1)
    draw.polygon([(s // 2 - int(s * 0.18), int(s * 0.54)), (s // 2, int(s * 0.72)), (s // 2 + int(s * 0.18), int(s * 0.54))], fill=color)


def _draw_sound(draw: ImageDraw.ImageDraw, s: int, color=(56, 189, 248, 255)):
    w = max(6, s // 20)
    draw.polygon([
        (int(s * 0.18), int(s * 0.37)), (int(s * 0.35), int(s * 0.37)),
        (int(s * 0.56), int(s * 0.20)), (int(s * 0.56), int(s * 0.80)),
        (int(s * 0.35), int(s * 0.63)), (int(s * 0.18), int(s * 0.63))
    ], fill=color)
    draw.arc([int(s * 0.44), int(s * 0.28), int(s * 0.75), int(s * 0.72)], start=-50, end=50, fill=color, width=w)
    draw.arc([int(s * 0.52), int(s * 0.16), int(s * 0.90), int(s * 0.84)], start=-50, end=50, fill=color, width=w)


def _draw_trash(draw: ImageDraw.ImageDraw, s: int, color=(239, 68, 68, 255)):
    w = max(6, s // 19)
    draw.rounded_rectangle([int(s * 0.25), int(s * 0.32), int(s * 0.75), int(s * 0.84)], radius=s // 16, outline=color, width=w)
    draw.line([(int(s * 0.19), int(s * 0.26)), (int(s * 0.81), int(s * 0.26))], fill=color, width=w)
    draw.line([(int(s * 0.38), int(s * 0.17)), (int(s * 0.62), int(s * 0.17))], fill=color, width=w)
    for xf in (0.39, 0.50, 0.61):
        draw.line([(int(s * xf), int(s * 0.43)), (int(s * xf), int(s * 0.72))], fill=color, width=max(5, s // 22))


def _draw_upload(draw: ImageDraw.ImageDraw, s: int, color=(99, 102, 241, 255)):
    w = max(7, s // 17)
    draw.line([(int(s * 0.19), int(s * 0.82)), (int(s * 0.81), int(s * 0.82))], fill=color, width=w)
    draw.line([(s // 2, int(s * 0.24)), (s // 2, int(s * 0.70))], fill=color, width=w + 1)
    draw.polygon([(s // 2 - int(s * 0.17), int(s * 0.38)), (s // 2, int(s * 0.18)), (s // 2 + int(s * 0.17), int(s * 0.38))], fill=color)


def _draw_edit(draw: ImageDraw.ImageDraw, s: int, color=(56, 189, 248, 255)):
    w = max(7, s // 16)
    draw.line([(int(s * 0.25), int(s * 0.75)), (int(s * 0.73), int(s * 0.27))], fill=color, width=w)
    draw.polygon([(int(s * 0.18), int(s * 0.82)), (int(s * 0.33), int(s * 0.79)), (int(s * 0.21), int(s * 0.67))], fill=color)
    draw.line([(int(s * 0.66), int(s * 0.21)), (int(s * 0.79), int(s * 0.34))], fill=color, width=w)


def _draw_star(draw: ImageDraw.ImageDraw, s: int, color=(250, 204, 21, 255)):
    draw.polygon([
        (s // 2, int(s * 0.14)), (int(s * 0.59), int(s * 0.36)), (int(s * 0.84), int(s * 0.38)),
        (int(s * 0.64), int(s * 0.54)), (int(s * 0.70), int(s * 0.78)), (s // 2, int(s * 0.64)),
        (int(s * 0.30), int(s * 0.78)), (int(s * 0.36), int(s * 0.54)), (int(s * 0.16), int(s * 0.38)),
        (int(s * 0.41), int(s * 0.36))
    ], fill=color)


def _draw_eye(draw: ImageDraw.ImageDraw, s: int):
    color = (241, 245, 249, 255)
    iris = (56, 189, 248, 255)
    w = max(6, s // 20)
    draw.arc([int(s * 0.12), int(s * 0.25), int(s * 0.88), int(s * 0.75)], start=0, end=180, fill=color, width=w)
    draw.arc([int(s * 0.12), int(s * 0.25), int(s * 0.88), int(s * 0.75)], start=180, end=360, fill=color, width=w)
    r = int(s * 0.13)
    draw.ellipse([s // 2 - r, s // 2 - r, s // 2 + r, s // 2 + r], fill=iris, outline=color, width=max(4, s // 32))
    pr = int(s * 0.05)
    draw.ellipse([s // 2 - pr, s // 2 - pr, s // 2 + pr, s // 2 + pr], fill=(255, 255, 255, 255))


def _draw_link(draw: ImageDraw.ImageDraw, s: int):
    color = (56, 189, 248, 255)
    w = max(6, s // 19)
    draw.line([(int(s * 0.25), int(s * 0.36)), (int(s * 0.25), int(s * 0.78)), (int(s * 0.78), int(s * 0.78)), (int(s * 0.78), int(s * 0.50))], fill=color, width=w)
    draw.line([(int(s * 0.42), int(s * 0.58)), (int(s * 0.81), int(s * 0.19))], fill=color, width=w + 1)
    draw.polygon([(int(s * 0.62), int(s * 0.19)), (int(s * 0.81), int(s * 0.19)), (int(s * 0.81), int(s * 0.38))], fill=color)


def _draw_copy(draw: ImageDraw.ImageDraw, s: int):
    color = (241, 245, 249, 255)
    accent = (99, 102, 241, 255)
    draw.rounded_rectangle([int(s * 0.33), int(s * 0.16), int(s * 0.84), int(s * 0.72)], radius=s // 20, outline=accent, width=max(5, s // 22))
    draw.rounded_rectangle([int(s * 0.16), int(s * 0.28), int(s * 0.67), int(s * 0.84)], radius=s // 20, fill=(18, 22, 32, 255), outline=color, width=max(6, s // 20))


def _draw_check(draw: ImageDraw.ImageDraw, s: int, color=(16, 185, 129, 255)):
    draw.line([(int(s * 0.19), int(s * 0.52)), (int(s * 0.43), int(s * 0.75)), (int(s * 0.82), int(s * 0.26))], fill=color, width=max(8, s // 14))


def _draw_key(draw: ImageDraw.ImageDraw, s: int):
    color = (250, 204, 21, 255)
    w = max(6, s // 18)
    draw.ellipse([int(s * 0.15), int(s * 0.28), int(s * 0.52), int(s * 0.66)], outline=color, width=w)
    draw.line([(int(s * 0.51), int(s * 0.47)), (int(s * 0.84), int(s * 0.47))], fill=color, width=w)
    draw.line([(int(s * 0.70), int(s * 0.47)), (int(s * 0.70), int(s * 0.63))], fill=color, width=w)
    draw.line([(int(s * 0.82), int(s * 0.47)), (int(s * 0.82), int(s * 0.60))], fill=color, width=w)


def _draw_chevron_left(draw: ImageDraw.ImageDraw, s: int):
    color = (241, 245, 249, 255)
    w = max(7, s // 15)
    draw.line([(int(s * 0.66), int(s * 0.22)), (int(s * 0.32), s // 2), (int(s * 0.66), int(s * 0.78))], fill=color, width=w)


def _draw_chevron_right(draw: ImageDraw.ImageDraw, s: int):
    color = (241, 245, 249, 255)
    w = max(7, s // 15)
    draw.line([(int(s * 0.34), int(s * 0.22)), (int(s * 0.68), s // 2), (int(s * 0.34), int(s * 0.78))], fill=color, width=w)


def _draw_refresh(draw: ImageDraw.ImageDraw, s: int, color=(56, 189, 248, 255)):
    w = max(7, s // 16)
    m = int(s * 0.16)
    draw.arc([m, m, s - m, s - m], start=35, end=315, fill=color, width=w)
    draw.polygon([(int(s * 0.67), int(s * 0.14)), (int(s * 0.86), int(s * 0.22)), (int(s * 0.75), int(s * 0.38))], fill=color)


def _draw_plus(draw: ImageDraw.ImageDraw, s: int, color=(248, 250, 252, 255)):
    w = max(8, s // 14)
    m = int(s * 0.20)
    draw.line([(s // 2, m), (s // 2, s - m)], fill=color, width=w)
    draw.line([(m, s // 2), (s - m, s // 2)], fill=color, width=w)


def _draw_search(draw: ImageDraw.ImageDraw, s: int):
    color = (148, 163, 184, 255)
    w = max(7, s // 16)
    draw.ellipse([int(s * 0.17), int(s * 0.17), int(s * 0.68), int(s * 0.68)], outline=color, width=w)
    draw.line([(int(s * 0.63), int(s * 0.63)), (int(s * 0.84), int(s * 0.84))], fill=color, width=w + 1)


def _draw_waveform(draw: ImageDraw.ImageDraw, s: int):
    color = (56, 189, 248, 255)
    accent = (129, 140, 248, 255)
    w = max(7, s // 16)
    bars = [
        (0.20, 0.40, 0.60, color),
        (0.35, 0.26, 0.74, accent),
        (0.50, 0.15, 0.85, color),
        (0.65, 0.30, 0.70, accent),
        (0.80, 0.38, 0.62, color),
    ]
    for xf, y1f, y2f, c in bars:
        draw.line([(int(s * xf), int(s * y1f)), (int(s * xf), int(s * y2f))], fill=c, width=w)


def _draw_database(draw: ImageDraw.ImageDraw, s: int):
    color = (56, 189, 248, 255)
    w = max(6, s // 19)
    draw.ellipse([int(s * 0.20), int(s * 0.15), int(s * 0.80), int(s * 0.35)], outline=color, width=w)
    draw.arc([int(s * 0.20), int(s * 0.38), int(s * 0.80), int(s * 0.58)], start=0, end=180, fill=color, width=w)
    draw.arc([int(s * 0.20), int(s * 0.61), int(s * 0.80), int(s * 0.83)], start=0, end=180, fill=color, width=w)
    draw.line([(int(s * 0.20), int(s * 0.25)), (int(s * 0.20), int(s * 0.72))], fill=color, width=w)
    draw.line([(int(s * 0.80), int(s * 0.25)), (int(s * 0.80), int(s * 0.72))], fill=color, width=w)


def _draw_info(draw: ImageDraw.ImageDraw, s: int):
    color = (56, 189, 248, 255)
    w = max(6, s // 19)
    m = int(s * 0.14)
    draw.ellipse([m, m, s - m, s - m], outline=color, width=w)
    r = max(4, s // 24)
    draw.ellipse([s // 2 - r, int(s * 0.28), s // 2 + r, int(s * 0.28) + 2 * r], fill=color)
    draw.line([(s // 2, int(s * 0.45)), (s // 2, int(s * 0.73))], fill=color, width=w + 1)


def _draw_subtitles(draw: ImageDraw.ImageDraw, s: int):
    color = (241, 245, 249, 255)
    accent = (250, 204, 21, 255)
    w = max(6, s // 18)
    draw.rounded_rectangle([int(s * 0.14), int(s * 0.22), int(s * 0.86), int(s * 0.78)], radius=s // 11, outline=color, width=w)
    draw.line([(int(s * 0.26), int(s * 0.48)), (int(s * 0.54), int(s * 0.48))], fill=accent, width=w)
    draw.line([(int(s * 0.62), int(s * 0.48)), (int(s * 0.75), int(s * 0.48))], fill=color, width=w)
    draw.line([(int(s * 0.26), int(s * 0.64)), (int(s * 0.74), int(s * 0.64))], fill=accent, width=w)


class IconRegistry:
    """High-DPI Lanczos-cached vector icon registry (zero emojis, instant lookup)."""
    _master_cache = {}
    _sized_pil_cache = {}

    @classmethod
    def get_image(cls, name: str, size: int = 18) -> ctk.CTkImage:
        draw_map = {
            "studio": _draw_studio,
            "settings": _draw_settings,
            "guide": _draw_guide,
            "video": _draw_video,
            "folder": _draw_folder,
            "play": _draw_play,
            "play_light": _draw_play_clean,
            "pause": _draw_pause,
            "stop": _draw_stop,
            "clone": _draw_clone,
            "sparkles": _draw_sparkles,
            "sparkles_light": lambda d, s: _draw_sparkles(d, s, (254, 249, 195, 255)),
            "bolt": _draw_bolt,
            "download": _draw_download,
            "download_light": lambda d, s: _draw_download(d, s, (248, 250, 252, 255)),
            "sound": _draw_sound,
            "sound_light": lambda d, s: _draw_sound(d, s, (248, 250, 252, 255)),
            "trash": _draw_trash,
            "trash_light": lambda d, s: _draw_trash(d, s, (248, 250, 252, 255)),
            "upload": _draw_upload,
            "upload_light": lambda d, s: _draw_upload(d, s, (248, 250, 252, 255)),
            "edit": _draw_edit,
            "edit_light": lambda d, s: _draw_edit(d, s, (248, 250, 252, 255)),
            "star": _draw_star,
            "star_muted": lambda d, s: _draw_star(d, s, (100, 116, 139, 255)),
            "eye": _draw_eye,
            "link": _draw_link,
            "copy": _draw_copy,
            "check": _draw_check,
            "check_light": lambda d, s: _draw_check(d, s, (248, 250, 252, 255)),
            "key": _draw_key,
            "chevron_left": _draw_chevron_left,
            "chevron_right": _draw_chevron_right,
            "refresh": _draw_refresh,
            "refresh_light": lambda d, s: _draw_refresh(d, s, (248, 250, 252, 255)),
            "plus": _draw_plus,
            "search": _draw_search,
            "waveform": _draw_waveform,
            "database": _draw_database,
            "info": _draw_info,
            "subtitles": _draw_subtitles,
        }

        if name not in draw_map:
            return None

        if name not in cls._master_cache:
            cls._master_cache[name] = _render_supersampled(name, draw_map[name], base_size=160)

        target_px = max(12, int(size) * 2)
        key = (name, target_px)
        if key not in cls._sized_pil_cache:
            cls._sized_pil_cache[key] = cls._master_cache[name].resize((target_px, target_px), Image.Resampling.LANCZOS)

        pil_img = cls._sized_pil_cache[key]
        return ctk.CTkImage(light_image=pil_img, dark_image=pil_img, size=(size, size))

    @classmethod
    def get_pil_master(cls, name: str) -> Image.Image:
        """Return 160x160 RGBA master PIL icon for compositing onto 3D Liquid Glass badges."""
        cls.get_image(name, size=18)
        return cls._master_cache.get(name) or Image.new("RGBA", (160, 160), (0, 0, 0, 0))
