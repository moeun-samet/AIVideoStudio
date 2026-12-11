"""
Theme definitions: Liquid Glass Pro Studio Design System with Full User Color Customization.
Supports built-in curated presets + per-role custom hex overrides persisted in config.json.
"""

import os
import sys
from pathlib import Path
from typing import Dict, Optional

# Editable Color Roles exposed to user in Settings -> Appearance
CUSTOM_COLOR_ROLES = (
    "bg_root",
    "bg_card",
    "border_default",
    "accent_primary",
    "accent_cyan",
    "success",
    "text_title",
)

THEME_PRESETS: Dict[str, Dict[str, str]] = {
    "Liquid Glass Sapphire": {
        "bg_root": "#071120",
        "bg_card": "#0f213d",
        "border_default": "#315b96",
        "accent_primary": "#1d63dc",
        "accent_cyan": "#67e8f9",
        "success": "#0ea57a",
        "text_title": "#f4f9ff",
    },
    "Aurora Obsidian Indigo": {
        "bg_root": "#090b10",
        "bg_card": "#121620",
        "border_default": "#28324a",
        "accent_primary": "#4f46e5",
        "accent_cyan": "#38bdf8",
        "success": "#10b981",
        "text_title": "#f8fafc",
    },
    "Emerald Forest Glass": {
        "bg_root": "#051411",
        "bg_card": "#0b241e",
        "border_default": "#1f5e4e",
        "accent_primary": "#059669",
        "accent_cyan": "#34d399",
        "success": "#10b981",
        "text_title": "#ecfdf5",
    },
    "Royal Amethyst Glass": {
        "bg_root": "#0d081a",
        "bg_card": "#191130",
        "border_default": "#4c3575",
        "accent_primary": "#7c3aed",
        "accent_cyan": "#c084fc",
        "success": "#10b981",
        "text_title": "#f5f3ff",
    },
    "Crimson Ruby Pro": {
        "bg_root": "#14080c",
        "bg_card": "#231018",
        "border_default": "#6e263d",
        "accent_primary": "#e11d48",
        "accent_cyan": "#fb7185",
        "success": "#10b981",
        "text_title": "#fff1f2",
    },
    "Midnight Gold Luxury": {
        "bg_root": "#0d0b07",
        "bg_card": "#1b1710",
        "border_default": "#665024",
        "accent_primary": "#d97706",
        "accent_cyan": "#fbbf24",
        "success": "#10b981",
        "text_title": "#fffbeb",
    },
    "Pure Black OLED": {
        "bg_root": "#000000",
        "bg_card": "#0b0b0e",
        "border_default": "#2a2a32",
        "accent_primary": "#2563eb",
        "accent_cyan": "#38bdf8",
        "success": "#10b981",
        "text_title": "#ffffff",
    },
    "Frosted White Glass": {
        "bg_root": "#eef2f7",
        "bg_card": "#ffffff",
        "border_default": "#cbd5e1",
        "accent_primary": "#2563eb",
        "accent_cyan": "#0284c7",
        "success": "#059669",
        "text_title": "#0f172a",
    },
}


def _clamp_byte(v: float) -> int:
    return max(0, min(255, int(round(v))))


def _hex_to_rgb(hex_color: str) -> tuple[int, int, int]:
    h = str(hex_color or "").strip().lstrip("#")
    if len(h) != 6:
        return (15, 33, 61)
    try:
        return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))
    except Exception:
        return (15, 33, 61)


def _rgb_to_hex(r: int, g: int, b: int) -> str:
    return f"#{_clamp_byte(r):02x}{_clamp_byte(g):02x}{_clamp_byte(b):02x}"


def _mix_hex(hex_a: str, hex_b: str, t: float) -> str:
    """Linearly blend hex_a -> hex_b by factor t in [0, 1]."""
    r1, g1, b1 = _hex_to_rgb(hex_a)
    r2, g2, b2 = _hex_to_rgb(hex_b)
    return _rgb_to_hex(r1 + (r2 - r1) * t, g1 + (g2 - g1) * t, b1 + (b2 - b1) * t)


def is_valid_hex(val: str) -> bool:
    s = str(val or "").strip()
    if not s.startswith("#") or len(s) != 7:
        return False
    try:
        int(s[1:], 16)
        return True
    except Exception:
        return False


def is_light_hex(hex_color: str) -> bool:
    r, g, b = _hex_to_rgb(hex_color)
    luminance = (0.299 * r + 0.587 * g + 0.114 * b) / 255.0
    return luminance >= 0.55


def compute_theme_tokens(preset_name: str, custom_colors: Optional[Dict[str, str]] = None) -> Dict[str, str]:
    base = dict(THEME_PRESETS.get(preset_name, THEME_PRESETS["Liquid Glass Sapphire"]))
    if isinstance(custom_colors, dict):
        for role in CUSTOM_COLOR_ROLES:
            val = custom_colors.get(role)
            if val and is_valid_hex(val):
                base[role] = val.lower()

    bg_root = base["bg_root"]
    bg_card = base["bg_card"]
    border_default = base["border_default"]
    accent_primary = base["accent_primary"]
    accent_cyan = base["accent_cyan"]
    success = base["success"]
    text_title = base["text_title"]

    if is_light_hex(bg_root):
        return {
            "BG_ROOT": bg_root,
            "BG_SIDEBAR": _mix_hex(bg_root, bg_card, 0.70),
            "BG_TOPBAR": bg_card,
            "BG_CARD": bg_card,
            "BG_CARD_ELEVATED": _mix_hex(bg_card, bg_root, 0.55),
            "BG_CARD_HOVER": _mix_hex(bg_card, border_default, 0.40),
            "BG_INPUT": _mix_hex(bg_card, bg_root, 0.45),
            "BORDER_SUBTLE": _mix_hex(bg_card, border_default, 0.55),
            "BORDER_DEFAULT": border_default,
            "BORDER_GLASS_BRIGHT": _mix_hex(border_default, "#0f172a", 0.25),
            "BORDER_ACTIVE": accent_primary,
            "GLASS_SPECULAR_TOP": "#ffffff",
            "GLASS_SPECULAR_SOFT": border_default,
            "ACCENT_PRIMARY": accent_primary,
            "ACCENT_HOVER": _mix_hex(accent_primary, "#000000", 0.14),
            "COLOR_CAPCUT_PURPLE": accent_primary,
            "COLOR_CAPCUT_PURPLE_HOVER": _mix_hex(accent_primary, "#000000", 0.14),
            "ACCENT_CYAN": accent_cyan,
            "ACCENT_CYAN_BG": _mix_hex("#ffffff", accent_cyan, 0.14),
            "BTN_DARK": _mix_hex(bg_root, border_default, 0.55),
            "BTN_DARK_HOVER": _mix_hex(bg_root, border_default, 0.90),
            "SUCCESS": success,
            "SUCCESS_HOVER": _mix_hex(success, "#000000", 0.14),
            "SUCCESS_BG": _mix_hex("#ffffff", success, 0.16),
            "DANGER": "#dc2626",
            "DANGER_HOVER": "#b91c1c",
            "DANGER_BG": "#fee2e2",
            "WARNING": "#d97706",
            "WARNING_BG": "#fef3c7",
            "TEXT_CONSOLE": _mix_hex(success, "#000000", 0.25),
            "TEXT_TITLE": text_title,
            "TEXT_BODY": _mix_hex(text_title, bg_card, 0.14),
            "TEXT_MUTED": _mix_hex(text_title, bg_card, 0.38),
            "TEXT_CAPTION": _mix_hex(text_title, bg_card, 0.52),
            "TEXT_DISABLED": "#cbd5e1",
        }

    return {
        "BG_ROOT": bg_root,
        "BG_SIDEBAR": _mix_hex(bg_root, bg_card, 0.55),
        "BG_TOPBAR": _mix_hex(bg_card, "#ffffff", 0.04),
        "BG_CARD": bg_card,
        "BG_CARD_ELEVATED": _mix_hex(bg_card, border_default, 0.28),
        "BG_CARD_HOVER": _mix_hex(bg_card, border_default, 0.45),
        "BG_INPUT": _mix_hex(bg_root, bg_card, 0.25),
        "BORDER_SUBTLE": _mix_hex(bg_card, border_default, 0.45),
        "BORDER_DEFAULT": border_default,
        "BORDER_GLASS_BRIGHT": _mix_hex(border_default, "#ffffff", 0.30),
        "BORDER_ACTIVE": accent_cyan,
        "GLASS_SPECULAR_TOP": _mix_hex(accent_cyan, "#ffffff", 0.35),
        "GLASS_SPECULAR_SOFT": _mix_hex(border_default, accent_cyan, 0.30),
        "ACCENT_PRIMARY": accent_primary,
        "ACCENT_HOVER": _mix_hex(accent_primary, "#ffffff", 0.16),
        "COLOR_CAPCUT_PURPLE": accent_cyan,
        "COLOR_CAPCUT_PURPLE_HOVER": _mix_hex(accent_cyan, "#000000", 0.15),
        "ACCENT_CYAN": accent_cyan,
        "ACCENT_CYAN_BG": _mix_hex(bg_root, accent_cyan, 0.22),
        "BTN_DARK": _mix_hex(bg_card, border_default, 0.34),
        "BTN_DARK_HOVER": _mix_hex(bg_card, border_default, 0.54),
        "SUCCESS": success,
        "SUCCESS_HOVER": _mix_hex(success, "#ffffff", 0.15),
        "SUCCESS_BG": _mix_hex(bg_root, success, 0.22),
        "DANGER": "#e11d48",
        "DANGER_HOVER": "#f43f5e",
        "DANGER_BG": "#3f1326",
        "WARNING": "#f59e0b",
        "WARNING_BG": "#3d290d",
        "TEXT_CONSOLE": _mix_hex(success, "#ffffff", 0.38),
        "TEXT_TITLE": text_title,
        "TEXT_BODY": _mix_hex(text_title, bg_card, 0.12),
        "TEXT_MUTED": _mix_hex(text_title, bg_card, 0.38),
        "TEXT_CAPTION": _mix_hex(text_title, bg_card, 0.55),
        "TEXT_DISABLED": _mix_hex(text_title, bg_card, 0.18),
    }


def get_active_theme_config() -> tuple[str, Dict[str, str]]:
    try:
        from src.core.config import config_manager
        preset = config_manager.get("ui_theme_preset", "Liquid Glass Sapphire")
        if preset not in THEME_PRESETS:
            preset = "Liquid Glass Sapphire"
        custom = config_manager.get("ui_custom_colors", {})
        if not isinstance(custom, dict):
            custom = {}
        return preset, dict(custom)
    except Exception:
        return "Liquid Glass Sapphire", {}


def get_resolved_role_colors(preset_name: Optional[str] = None, custom_colors: Optional[Dict[str, str]] = None) -> Dict[str, str]:
    p_name, c_map = get_active_theme_config()
    if preset_name is not None:
        p_name = preset_name
    if custom_colors is not None:
        c_map = custom_colors
    base = dict(THEME_PRESETS.get(p_name, THEME_PRESETS["Liquid Glass Sapphire"]))
    for role in CUSTOM_COLOR_ROLES:
        val = c_map.get(role)
        if val and is_valid_hex(val):
            base[role] = val.lower()
    return base


def apply_theme_tokens(
    preset_name: Optional[str] = None,
    custom_colors: Optional[Dict[str, str]] = None,
    save: bool = False,
) -> Dict[str, str]:
    """
    Recompute all UI theme tokens, propagate them to all loaded `src.ui.*` modules,
    and optionally persist to `config.json`.
    """
    cur_preset, cur_custom = get_active_theme_config()
    p_name = preset_name if preset_name is not None else cur_preset
    if p_name not in THEME_PRESETS:
        p_name = "Liquid Glass Sapphire"
    c_map = custom_colors if custom_colors is not None else cur_custom

    tokens = compute_theme_tokens(p_name, c_map)
    g = globals()
    for k, v in tokens.items():
        g[k] = v

    # Propagate updated color tokens to any already-imported src.ui.* modules
    for mod_name, mod in list(sys.modules.items()):
        if not mod_name.startswith("src.ui.") or mod is None:
            continue
        mod_dict = getattr(mod, "__dict__", None)
        if not isinstance(mod_dict, dict):
            continue
        for k, v in tokens.items():
            if k in mod_dict:
                mod_dict[k] = v

    if save:
        try:
            from src.core.config import config_manager
            config_manager.set("ui_theme_preset", p_name)
            config_manager.set("ui_custom_colors", dict(c_map))
            config_manager.save()
        except Exception:
            pass

    return tokens


# Initialize module-level color constants immediately on import from saved config.json
_init_preset, _init_custom = get_active_theme_config()
_init_tokens = compute_theme_tokens(_init_preset, _init_custom)
globals().update(_init_tokens)

_loaded_font_handle = None


def _ensure_khmer_os_battambang():
    global _loaded_font_handle
    if _loaded_font_handle is not None:
        return
    try:
        font_dir = Path(__file__).resolve().parent.parent.parent / "assets" / "fonts"
        font_path = font_dir / "KhmerOSBattambang.ttf"
        if font_path.exists() and os.name == "nt":
            import ctypes
            with open(font_path, "rb") as f:
                data = f.read()
            num_fonts = ctypes.c_uint(0)
            _loaded_font_handle = ctypes.windll.gdi32.AddFontMemResourceEx(
                data,
                len(data),
                0,
                ctypes.byref(num_fonts)
            )
            ctypes.windll.gdi32.AddFontResourceExW(str(font_path.resolve()), 0x10, 0)
    except Exception:
        pass


def _ensure_ctk_shapes_font():
    """Load CustomTkinter shapes font into memory for smooth rounded glass corners."""
    if os.name != "nt":
        return
    try:
        import ctypes
        import customtkinter as ctk
        pkg = Path(ctk.__file__).parent
        font_path = pkg / "assets" / "fonts" / "CustomTkinter_shapes_font.otf"
        if font_path.exists():
            data = font_path.read_bytes()
            num = ctypes.c_uint(0)
            ctypes.windll.gdi32.AddFontMemResourceEx(data, len(data), 0, ctypes.byref(num))
            ctk.windows.widgets.core_rendering.draw_engine.DrawEngine.preferred_drawing_method = "font_shapes"
    except Exception:
        pass


def _detect_best_font() -> str:
    _ensure_khmer_os_battambang()
    _ensure_ctk_shapes_font()
    return "Khmer OS Battambang"


FONT_FAMILY_UI = _detect_best_font()
FONT_FAMILY_KM = FONT_FAMILY_UI
FONT_FAMILY_TITLE = FONT_FAMILY_UI
FONT_FAMILY_MONO = "Consolas"

try:
    from customtkinter import ThemeManager
    ThemeManager.theme["CTkFont"]["family"] = FONT_FAMILY_UI
except Exception:
    pass
