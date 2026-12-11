"""
Liquid Glass Visual & Native Windows 11 DWM Engine.
Provides:
- Native Win11 DWM frosted dark caption, rounded window corners, and luminous icy glass window borders
- Zero-layout-impact specular top-edge glass sheen highlights (`add_glass_sheen`)
- O(1) interactive glass refraction hover borders (`bind_glass_hover`)
- Cached 3D refractive Liquid Glass squircle badges & hero glass pills via PIL (`get_glass_orb`)
"""

import os
from typing import Dict, Optional, Tuple
from PIL import Image, ImageDraw, ImageFilter
import customtkinter as ctk

from src.ui.theme import (
    BORDER_DEFAULT,
    BORDER_GLASS_BRIGHT,
    GLASS_SPECULAR_TOP,
)

_ORB_CACHE: Dict[Tuple[str, int, str], ctk.CTkImage] = {}


def _hex_to_colorref(hex_color: str) -> int:
    """Convert '#RRGGBB' to Win32 COLORREF (0x00BBGGRR)."""
    h = hex_color.lstrip("#")
    if len(h) != 6:
        return 0x002B1609
    r = int(h[0:2], 16)
    g = int(h[2:4], 16)
    b = int(h[4:6], 16)
    return (b << 16) | (g << 8) | r


def apply_win11_liquid_window(
    window,
    border_hex: str = "#4d8fd6",
    caption_hex: str = "#081428",
    text_hex: str = "#f4f9ff",
) -> None:
    """
    Apply Windows 11 DWM dark frosted titlebar, rounded glass corners, and glowing ice-blue border
    to MainWindow or any CTkToplevel modal with zero CPU/GPU overhead.
    """
    if os.name != "nt" or window is None:
        return
    try:
        import ctypes
        window.update_idletasks()
        hwnd = ctypes.windll.user32.GetParent(window.winfo_id()) or window.winfo_id()
        dwmapi = ctypes.windll.dwmapi

        # DWMWA_USE_IMMERSIVE_DARK_MODE = 20 (auto-detect light vs dark from caption color)
        from src.ui.theme import is_light_hex
        dark_val = ctypes.c_int(0 if is_light_hex(caption_hex) else 1)
        dwmapi.DwmSetWindowAttribute(hwnd, 20, ctypes.byref(dark_val), ctypes.sizeof(dark_val))

        # DWMWA_WINDOW_CORNER_PREFERENCE = 33 (DWMWCP_ROUND = 2)
        round_val = ctypes.c_int(2)
        dwmapi.DwmSetWindowAttribute(hwnd, 33, ctypes.byref(round_val), ctypes.sizeof(round_val))

        # DWMWA_BORDER_COLOR = 34
        border_ref = ctypes.c_uint(_hex_to_colorref(border_hex))
        dwmapi.DwmSetWindowAttribute(hwnd, 34, ctypes.byref(border_ref), ctypes.sizeof(border_ref))

        # DWMWA_CAPTION_COLOR = 35
        cap_ref = ctypes.c_uint(_hex_to_colorref(caption_hex))
        dwmapi.DwmSetWindowAttribute(hwnd, 35, ctypes.byref(cap_ref), ctypes.sizeof(cap_ref))

        # DWMWA_TEXT_COLOR = 36
        txt_ref = ctypes.c_uint(_hex_to_colorref(text_hex))
        dwmapi.DwmSetWindowAttribute(hwnd, 36, ctypes.byref(txt_ref), ctypes.sizeof(txt_ref))
    except Exception:
        pass


def force_clean_repaint(widget) -> None:
    """
    Ask Windows to atomically repaint all child HWNDs (RDW_INVALIDATE | RDW_ALLCHILDREN | RDW_UPDATENOW)
    so Tk 9.0 / CustomTkinter 6 never leaves partially-clipped frames after a resize.
    """
    if os.name != "nt" or widget is None:
        return
    try:
        import ctypes
        top = widget.winfo_toplevel()
        if not top.winfo_exists():
            return
        hwnd = ctypes.windll.user32.GetParent(top.winfo_id()) or top.winfo_id()
        # RDW_INVALIDATE (0x0001) | RDW_ALLCHILDREN (0x0080) | RDW_UPDATENOW (0x0100)
        ctypes.windll.user32.RedrawWindow(hwnd, None, None, 0x0181)
    except Exception:
        pass


def atomic_ui_update(widget, callback) -> None:
    """
    Execute a multi-widget layout mutation (sidebar collapse, pane ratio switch, splitter drag)
    inside Win32 WM_SETREDRAW=0 -> update_idletasks() -> WM_SETREDRAW=1 -> RedrawWindow
    so Windows never paints a torn intermediate frame.
    """
    if os.name != "nt" or widget is None:
        callback()
        return
    try:
        import ctypes
        top = widget.winfo_toplevel()
        if not top.winfo_exists():
            callback()
            return
        user32 = ctypes.windll.user32
        hwnd = user32.GetParent(top.winfo_id()) or top.winfo_id()
        WM_SETREDRAW = 0x000B
        user32.SendMessageW(hwnd, WM_SETREDRAW, 0, 0)
        try:
            callback()
            top.update_idletasks()
        finally:
            user32.SendMessageW(hwnd, WM_SETREDRAW, 1, 0)
            # RDW_INVALIDATE (0x0001) | RDW_ERASE (0x0004) | RDW_ALLCHILDREN (0x0080)
            # Avoid synchronous RDW_UPDATENOW stall so Windows composites cleanly on next frame
            user32.RedrawWindow(hwnd, None, None, 0x0085)
    except Exception:
        callback()


def add_glass_sheen(
    frame: ctk.CTkFrame,
    color: str = GLASS_SPECULAR_TOP,
    relwidth: float = 0.86,
    height: int = 1,
) -> Optional[ctk.CTkFrame]:
    """
    No-op on Tk 9.0 / CustomTkinter 6: placing a child CTkFrame on top of a parent
    CTkFrame's DrawEngine canvas triggers partial WM_PAINT clipping during layout resizes.
    Refractive glass edges are rendered cleanly via native CTkFrame border_color instead.
    """
    return None


def bind_glass_hover(
    card: ctk.CTkFrame,
    normal_border: str = BORDER_DEFAULT,
    hover_border: str = BORDER_GLASS_BRIGHT,
    normal_fg: Optional[str] = None,
    hover_fg: Optional[str] = None,
) -> None:
    """
    No-op on Tk 9.0 / CustomTkinter 6 container cards: reconfiguring border_color
    on <Enter>/<Leave> forces full-card CTkCanvas redraws underneath child widgets,
    causing visible tearing during mouse movement and pane resizing.
    """
    return None


def get_glass_orb(
    icon_name: str,
    size: int = 38,
    tint: str = "cyan",
    icon_size: Optional[int] = None,
) -> ctk.CTkImage:
    """
    Render and cache a genuine 3D Water-Droplet Liquid Glass Lens containing a crisp vector icon:
    - Plump translucent water-droplet dome with soft bottom refraction shadow
    - Bright upper-left crescent specular highlight + pinpoint dewdrop catchlight
    - Lower-right internal water-caustic glow arc
    - Crisp luminous liquid-surface meniscus rim
    """
    key = (icon_name, size, tint)
    if key in _ORB_CACHE:
        return _ORB_CACHE[key]

    from src.ui.icons import IconRegistry

    # Supersample at 2x for ultra-smooth curved water-droplet edges
    ss = size * 2
    img = Image.new("RGBA", (ss, ss), (0, 0, 0, 0))

    palettes = {
        "cyan": ((14, 48, 92, 225), (56, 189, 248, 165), (186, 230, 253, 235)),
        "indigo": ((26, 42, 102, 228), (129, 140, 248, 170), (199, 210, 254, 235)),
        "emerald": ((10, 62, 58, 225), (52, 211, 153, 165), (167, 243, 208, 235)),
        "amber": ((68, 40, 12, 225), (251, 191, 36, 165), (253, 230, 138, 230)),
    }
    base_rgba, glow_rgba, rim_rgba = palettes.get(tint, palettes["cyan"])

    # Water-droplet squircle-orb radius (plump organic droplet shape)
    rad = max(12, int(ss * 0.40))
    pad = max(3, ss // 24)

    # 0. Soft ambient droplet shadow below
    shadow = Image.new("RGBA", (ss, ss), (0, 0, 0, 0))
    sh_draw = ImageDraw.Draw(shadow)
    sh_draw.rounded_rectangle([pad + 1, pad + 3, ss - pad, ss - pad + 1], radius=rad, fill=(2, 8, 24, 110))
    shadow = shadow.filter(ImageFilter.GaussianBlur(radius=max(2, ss // 18)))
    img = Image.alpha_composite(img, shadow)

    # 1. Base translucent water-droplet mask & body
    mask = Image.new("L", (ss, ss), 0)
    mdraw = ImageDraw.Draw(mask)
    mdraw.rounded_rectangle([pad, pad, ss - pad - 1, ss - pad - 1], radius=rad, fill=255)

    body = Image.new("RGBA", (ss, ss), base_rgba)
    img.paste(body, (0, 0), mask)

    # 2. Internal bottom-right water-caustic refraction glow + soft upper dome light
    caustic = Image.new("RGBA", (ss, ss), (0, 0, 0, 0))
    cdraw = ImageDraw.Draw(caustic)
    cdraw.ellipse([int(ss * 0.18), int(ss * 0.36), int(ss * 1.06), int(ss * 1.10)], fill=glow_rgba)
    cdraw.ellipse([-int(ss * 0.10), -int(ss * 0.18), int(ss * 0.72), int(ss * 0.44)], fill=(255, 255, 255, 115))
    caustic = caustic.filter(ImageFilter.GaussianBlur(radius=max(4, ss // 7)))

    clipped_caustic = Image.new("RGBA", (ss, ss), (0, 0, 0, 0))
    clipped_caustic.paste(caustic, (0, 0), mask)
    img = Image.alpha_composite(img, clipped_caustic)

    # 3. Signature Water-Droplet Glossy Specular Crescent & Catchlight Dot
    spec = Image.new("RGBA", (ss, ss), (0, 0, 0, 0))
    sp_draw = ImageDraw.Draw(spec)
    sp_draw.ellipse(
        [int(ss * 0.16), int(ss * 0.10), int(ss * 0.68), int(ss * 0.36)],
        fill=(255, 255, 255, 92),
    )
    sp_draw.ellipse(
        [int(ss * 0.22), int(ss * 0.14), int(ss * 0.34), int(ss * 0.24)],
        fill=(255, 255, 255, 210),
    )
    # Bottom-right subtle caustic meniscus arc
    sp_draw.arc(
        [pad + 4, pad + 4, ss - pad - 5, ss - pad - 5],
        start=18,
        end=82,
        fill=(255, 255, 255, 165),
        width=max(2, ss // 26),
    )
    spec = spec.filter(ImageFilter.GaussianBlur(radius=max(1, ss // 40)))
    clipped_spec = Image.new("RGBA", (ss, ss), (0, 0, 0, 0))
    clipped_spec.paste(spec, (0, 0), mask)
    img = Image.alpha_composite(img, clipped_spec)

    # 4. Crisp outer refractive water-meniscus rim + bright top-left highlight arc
    bdraw = ImageDraw.Draw(img)
    bdraw.rounded_rectangle(
        [pad, pad, ss - pad - 1, ss - pad - 1],
        radius=rad,
        outline=rim_rgba,
        width=2,
    )
    bdraw.arc(
        [pad + 1, pad + 1, ss - pad - 2, ss - pad - 2],
        start=195,
        end=315,
        fill=(255, 255, 255, 225),
        width=2,
    )

    # 5. Composite crisp vector icon inside the droplet
    ico_px = (icon_size or max(14, int(size * 0.48))) * 2
    raw_ico = IconRegistry.get_pil_master(icon_name).resize((ico_px, ico_px), Image.Resampling.LANCZOS)
    ox = (ss - ico_px) // 2
    oy = (ss - ico_px) // 2
    img.alpha_composite(raw_ico, (ox, oy))

    final_pil = img.resize((size * 2, size * 2), Image.Resampling.LANCZOS)
    ctk_img = ctk.CTkImage(light_image=final_pil, dark_image=final_pil, size=(size, size))
    _ORB_CACHE[key] = ctk_img
    return ctk_img
