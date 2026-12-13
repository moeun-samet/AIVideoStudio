"""
Design tokens of the editor (plan 4.4, from docs/editor-redesign/design/editor-*.html).

Plain data, no Qt: the QSS, the palette and QGraphicsItems all read these. Names are the
plan's token names. tests/test_qt_theme.py checks them against the plan's table and the
design files, so change a value there first.
"""
from typing import Any, Dict, Optional, Tuple

COLORS: Dict[str, str] = {
    # backgrounds
    "bg.app": "#0F0F11",
    "bg.surface": "#1B1B1F",
    "bg.panel": "#17171B",
    "bg.timeline": "#141417",
    "bg.input": "#0F0F11",
    "bg.hover": "#232329",
    "bg.active": "#2C2C33",
    "bg.disabled": "#3A3A44",
    # borders
    "border.default": "#2C2C33",
    "border.subtle": "#23232A",
    "border.strong": "#4A4A55",
    "border.hover": "#5F5F6A",
    # text
    "text.primary": "#EDEDF0",
    "text.secondary": "#A1A1AA",
    "text.tertiary": "#8E8E99",
    "text.icon": "#C8C8D0",
    "text.disabled": "#6B6B76",
    # accent
    "accent": "#6D5DFC",
    "accent.hover": "#8173FF",
    "accent.focus": "#A99FFF",
    "accent.soft.bg": "#2A2552",
    "accent.soft.fg": "#D9D4FF",
    "accent.row": "#221F3D",
    "accent.link": "#C9C2FF",
    # timeline lanes
    "sub.clip.bg": "#2A2552",
    "sub.clip.border": "#5144C9",
    "sub.clip.fg": "#E4E0FF",
    "orig.lane.bg": "#16302A",
    "orig.lane.border": "#2E6B5A",
    "orig.lane.wave": "#4FB39A",
    "playhead": "#EF4444",
    "playhead.label": "#FCA5A5",
    "scrim": "rgba(8,8,10,0.72)",
}

STATUS: Dict[str, Dict[str, str]] = {
    "draft": {"bg": "#26262C", "border": "#55555F", "dot": "#A1A1AA", "fg": "#C8C8D0"},
    "stale": {"bg": "#3A2C0C", "border": "#F59E0B", "fg": "#FCD34D", "wave": "#C9922A"},
    "generating": {"bg": "#16264A", "border": "#3B82F6", "fg": "#93B8FF",
                   "fill": "rgba(59,130,246,0.28)"},
    "ready": {"bg": "#15321F", "border": "#2F8F55", "dot": "#22C55E", "fg": "#86EFAC",
              "wave": "#4ADE80"},
    "error": {"bg": "#3A1515", "border": "#EF4444", "fg": "#FCA5A5"},
    # ready body with a red border; striped tail past the slot, dashed white boundary
    "overflow": {"border": "#EF4444", "stripe": "#EF4444", "stripe.alt": "#4A1515",
                 "boundary": "#FFFFFF"},
}

# Component colours that are not tokens of their own (plan 4.3).
COMPONENT: Dict[str, str] = {
    "tool.disabled": "#5F5F6A",
    "danger.border": "#5C2A2A",
    "danger.fg": "#FCA5A5",
    "danger.hover.border": "#EF4444",
    "danger.hover.bg": "#3A1515",
    "danger.hover.fg": "#FECACA",
    "toggle.off": "#3A3A44",
    "toggle.knob.on": "#FFFFFF",
    "toast.border": "#3A3A44",
    "toast.error.bg": "#2A1717",
    "toast.error.border": "#5C2A2A",
    "focus.ring": "rgba(109,93,252,0.25)",
    "progress.segment.groove": "#16264A",
    "progress.segment.fill": "#3B82F6",
    "track.chip.muted.bg": "#3A2C0C",
    "track.chip.muted.fg": "#FCD34D",
    "selection": "#FFFFFF",
    "preset.sample.bg": "#3A3F4A",
    "video.label.bg": "rgba(15,15,17,0.8)",
    "safe.action": "rgba(109,93,252,0.9)",
    "safe.title": "rgba(255,255,255,0.7)",
}

SWATCH_TEXT: Tuple[Tuple[str, str], ...] = (
    ("White", "#FFFFFF"), ("Yellow", "#FFD60A"), ("Cyan", "#5EEAD4"), ("Pink", "#F9A8D4"),
    ("Black", "#111111"),
)
SWATCH_HIGHLIGHT: Tuple[str, ...] = ("#6D5DFC", "#22C55E", "#F97316")

SPACE: Tuple[int, ...] = (2, 4, 6, 8, 10, 12, 16, 20, 24, 32)

RADIUS: Dict[str, int] = {
    "chip": 3,       # small chips
    "clip": 4,       # clips, inner segments
    "control": 6,    # buttons, inputs, tiles
    "card": 8,       # cards, dialogs, segmented
    "pill": 999,
}

TYPE_SIZE: Dict[str, int] = {
    "rail": 10,
    "clip_chip": 11,
    "meta": 12,          # meta, labels, timeline
    "body": 13,          # body, buttons
    "list": 14,          # list text, panel titles
    "inspector": 15,
    "dialog_title": 16,
    "drop_title": 18,
    "success_title": 20,
}
WEIGHTS: Tuple[int, ...] = (400, 600, 700)
LEADING_KM = 1.75            # Khmer body text (26 px at 14-15 px)
LEADING_UI = (1.2, 1.4)      # single-line UI

FONT_UI: Tuple[str, ...] = ("Inter", "Hanuman")   # Latin in Inter, Khmer falls back to Hanuman
FONT_KM: Tuple[str, ...] = ("Hanuman",)
FONT_MONO: Tuple[str, ...] = ("JetBrains Mono",)
FONT_SUBTITLE: Tuple[str, ...] = ("Kantumruy Pro",)   # exports; Hanuman is UI only (D11)

# Layout of the 1440x900 artboard (plan 4.2), in px.
LAYOUT: Dict[str, int] = {
    "topbar.h": 48,
    "rail.w": 56,
    "rail.tab.w": 48,
    "rail.tab.h": 52,
    "left.w": 300,
    "panel.header.h": 44,
    "inspector.w": 320,
    "transport.h": 48,
    "timeline.h": 316,
    "timeline.toolbar.h": 40,
    "timeline.header.w": 140,
    "ruler.h": 28,
    "track.sub.h": 44,
    "track.voice.h": 64,
    "track.video.h": 68,
    "track.orig.h": 44,
    "min.left.w": 260,
    "min.inspector.w": 300,
    "min.preview.w": 480,
    "min.timeline.h": 220,
}


# Runtime user-customized colour overrides (empty by default so COLORS stays immutable
# and tests/test_qt_theme.py continues to match IMPLEMENTATION_PLAN.md §4.4 verbatim).
CUSTOM_COLORS: Dict[str, str] = {}
CUSTOM_THEME_META: Dict[str, str] = {}

DEFAULT_THEME_BASE: Dict[str, str] = {
    "preset": "midnight",
    "accent": COLORS["accent"],
    "bg": COLORS["bg.app"],
    "panel": COLORS["bg.panel"],
    "surface": COLORS["bg.surface"],
    "text": COLORS["text.primary"],
}

THEME_PRESETS: Tuple[Dict[str, str], ...] = (
    {
        "id": "midnight",
        "label": "ពណ៌ដើម Studio",
        "accent": "#6D5DFC",
        "bg": "#0F0F11",
        "panel": "#17171B",
        "surface": "#1B1B1F",
        "text": "#EDEDF0",
    },
    {
        "id": "ocean",
        "label": "ខៀវមហាសមុទ្រ",
        "accent": "#0EA5E9",
        "bg": "#09101D",
        "panel": "#10192B",
        "surface": "#162238",
        "text": "#EFF6FF",
    },
    {
        "id": "emerald",
        "label": "បៃតងអេមើរ៉ាល់",
        "accent": "#10B981",
        "bg": "#091410",
        "panel": "#10201A",
        "surface": "#162B23",
        "text": "#ECFDF5",
    },
    {
        "id": "rose",
        "label": "ផ្កាឈូកទំនើប",
        "accent": "#EC4899",
        "bg": "#140B14",
        "panel": "#1F1220",
        "surface": "#29182B",
        "text": "#FDF2F8",
    },
    {
        "id": "amber",
        "label": "មាសកក់ក្តៅ",
        "accent": "#F59E0B",
        "bg": "#13100A",
        "panel": "#1F1910",
        "surface": "#292216",
        "text": "#FFFBEB",
    },
    {
        "id": "crimson",
        "label": "ក្រហមស៊ីណេម៉ា",
        "accent": "#EF4444",
        "bg": "#140B0D",
        "panel": "#201215",
        "surface": "#2B181C",
        "text": "#FEF2F2",
    },
    {
        "id": "slate",
        "label": "ប្រផេះទាន់សម័យ",
        "accent": "#38BDF8",
        "bg": "#111622",
        "panel": "#1A2130",
        "surface": "#232C3F",
        "text": "#F1F5F9",
    },
    {
        "id": "light",
        "label": "ពណ៌សភ្លឺ (Light)",
        "accent": "#5B4DF0",
        "bg": "#EEF1F6",
        "panel": "#FFFFFF",
        "surface": "#F7F8FB",
        "text": "#111827",
    },
)


def _norm_hex(val: Any, fallback: str) -> str:
    s = str(val or "").strip()
    if s.startswith("#") and len(s) == 7:
        try:
            int(s[1:], 16)
            return s.upper()
        except ValueError:
            pass
    return fallback.upper()


def _hex_to_rgb(h: str) -> Tuple[int, int, int]:
    s = h.lstrip("#")
    return int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16)


def _rgb_to_hex(r: int, g: int, b: int) -> str:
    clamp = lambda x: max(0, min(255, int(round(x))))
    return f"#{clamp(r):02X}{clamp(g):02X}{clamp(b):02X}"


def _mix_hex(a: str, b: str, t: float) -> str:
    t = max(0.0, min(1.0, float(t)))
    ar, ag, ab = _hex_to_rgb(a)
    br, bg_, bb = _hex_to_rgb(b)
    return _rgb_to_hex(ar + (br - ar) * t, ag + (bg_ - ag) * t, ab + (bb - ab) * t)


def _luminance(h: str) -> float:
    r, g, b = _hex_to_rgb(h)
    lin = []
    for ch in (r / 255.0, g / 255.0, b / 255.0):
        lin.append(ch / 12.92 if ch <= 0.04045 else ((ch + 0.055) / 1.055) ** 2.4)
    return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]


def is_light_hex(h: str) -> bool:
    return _luminance(_norm_hex(h, "#0F0F11")) > 0.42


def is_light_theme() -> bool:
    return is_light_hex(color("bg.panel"))


def accent_on_color() -> str:
    """High-contrast foreground on top of the active accent colour."""
    return "#0F172A" if _luminance(_norm_hex(color("accent"), "#6D5DFC")) > 0.56 else "#FFFFFF"


def get_theme_preset(preset_id: str) -> Optional[Dict[str, str]]:
    pid = str(preset_id or "").strip().lower()
    for p in THEME_PRESETS:
        if p["id"] == pid:
            return dict(p)
    return None


def derive_palette_tokens(
    accent: str,
    bg: str,
    panel: str,
    surface: str,
    text: str,
) -> Dict[str, str]:
    """Derive a complete cohesive set of UI colour tokens from 5 user-chosen base colours."""
    accent = _norm_hex(accent, DEFAULT_THEME_BASE["accent"])
    bg = _norm_hex(bg, DEFAULT_THEME_BASE["bg"])
    panel = _norm_hex(panel, DEFAULT_THEME_BASE["panel"])
    surface = _norm_hex(surface, DEFAULT_THEME_BASE["surface"])
    text = _norm_hex(text, DEFAULT_THEME_BASE["text"])

    if (
        accent == DEFAULT_THEME_BASE["accent"]
        and bg == DEFAULT_THEME_BASE["bg"]
        and panel == DEFAULT_THEME_BASE["panel"]
        and surface == DEFAULT_THEME_BASE["surface"]
        and text == DEFAULT_THEME_BASE["text"]
    ):
        return {}

    light = is_light_hex(panel)
    light_acc = _luminance(accent) > 0.56
    ar, ag, ab = _hex_to_rgb(accent)

    derived: Dict[str, str] = {
        "bg.app": bg,
        "bg.panel": panel,
        "bg.surface": surface,
        "bg.timeline": _mix_hex(bg, surface, 0.35),
        "bg.input": _mix_hex(panel, "#FFFFFF", 0.50) if light else _mix_hex(bg, "#000000", 0.08),
        "bg.hover": _mix_hex(surface, "#000000", 0.06) if light else _mix_hex(surface, "#FFFFFF", 0.07),
        "bg.active": _mix_hex(surface, "#000000", 0.12) if light else _mix_hex(surface, "#FFFFFF", 0.13),
        "bg.disabled": _mix_hex(surface, "#000000", 0.16) if light else _mix_hex(surface, "#FFFFFF", 0.19),
        "border.default": _mix_hex(surface, text, 0.16),
        "border.subtle": _mix_hex(surface, text, 0.09),
        "border.strong": _mix_hex(surface, text, 0.28),
        "border.hover": _mix_hex(surface, text, 0.40),
        "text.primary": text,
        "text.secondary": _mix_hex(text, panel, 0.32),
        "text.tertiary": _mix_hex(text, panel, 0.45),
        "text.icon": _mix_hex(text, surface, 0.16),
        "text.disabled": _mix_hex(text, panel, 0.58),
        "accent": accent,
        "accent.hover": _mix_hex(accent, "#000000", 0.12) if light_acc else _mix_hex(accent, "#FFFFFF", 0.14),
        "accent.focus": _mix_hex(accent, "#000000", 0.25) if light_acc else _mix_hex(accent, "#FFFFFF", 0.32),
        "accent.soft.bg": _mix_hex(surface, accent, 0.16 if light else 0.24),
        "accent.soft.fg": _mix_hex(accent, "#000000", 0.32) if light else _mix_hex(accent, "#FFFFFF", 0.66),
        "accent.row": _mix_hex(panel, accent, 0.11 if light else 0.17),
        "accent.link": _mix_hex(accent, "#000000", 0.22) if light else _mix_hex(accent, "#FFFFFF", 0.48),
        "sub.clip.bg": _mix_hex(bg, accent, 0.18 if light else 0.26),
        "sub.clip.border": _mix_hex(accent, bg, 0.15),
        "sub.clip.fg": _mix_hex(accent, "#000000", 0.38) if light else _mix_hex(accent, "#FFFFFF", 0.72),
        "focus.ring": f"rgba({ar},{ag},{ab},0.25)",
        "safe.action": f"rgba({ar},{ag},{ab},0.9)",
    }

    if light:
        derived.update({
            "toggle.off": _mix_hex(surface, text, 0.24),
            "toast.border": _mix_hex(surface, text, 0.22),
            "tool.disabled": _mix_hex(text, panel, 0.54),
            "selection": accent,
            "danger.fg": "#B91C1C",
            "danger.border": "#FCA5A5",
            "danger.hover.border": "#EF4444",
            "danger.hover.bg": "#FEE2E2",
            "danger.hover.fg": "#991B1B",
            "toast.error.bg": "#FEF2F2",
            "toast.error.border": "#FECACA",
            "status.draft.bg": "#E5E7EB",
            "status.draft.border": "#9CA3AF",
            "status.draft.fg": "#374151",
            "status.ready.bg": "#DCFCE7",
            "status.ready.border": "#22C55E",
            "status.ready.fg": "#15803D",
            "status.stale.bg": "#FEF3C7",
            "status.stale.border": "#F59E0B",
            "status.stale.fg": "#B45309",
            "status.error.bg": "#FEE2E2",
            "status.error.border": "#EF4444",
            "status.error.fg": "#B91C1C",
            "orig.lane.bg": "#D1FAE5",
            "orig.lane.border": "#10B981",
            "orig.lane.wave": "#047857",
        })
    return derived


def apply_custom_theme(cfg: Optional[Dict[str, Any]]) -> Dict[str, str]:
    """Apply a user-customized theme config (preset + 5 optional hex colours) at runtime."""
    if not isinstance(cfg, dict) or not cfg:
        return reset_custom_theme()

    preset_id = str(cfg.get("preset") or "custom").strip().lower()
    preset = get_theme_preset(preset_id)
    base = dict(preset) if preset else dict(DEFAULT_THEME_BASE)

    accent = _norm_hex(cfg.get("accent"), base["accent"])
    bg = _norm_hex(cfg.get("bg"), base["bg"])
    panel = _norm_hex(cfg.get("panel"), base["panel"])
    surface = _norm_hex(cfg.get("surface"), base["surface"])
    text = _norm_hex(cfg.get("text"), base["text"])

    # Detect whether the 5 colours match any named preset
    matched_preset = "custom"
    for p in THEME_PRESETS:
        if (
            accent == p["accent"].upper()
            and bg == p["bg"].upper()
            and panel == p["panel"].upper()
            and surface == p["surface"].upper()
            and text == p["text"].upper()
        ):
            matched_preset = p["id"]
            break

    derived = derive_palette_tokens(accent, bg, panel, surface, text)
    CUSTOM_COLORS.clear()
    CUSTOM_COLORS.update(derived)

    norm = {
        "preset": matched_preset,
        "accent": accent,
        "bg": bg,
        "panel": panel,
        "surface": surface,
        "text": text,
    }
    CUSTOM_THEME_META.clear()
    if derived:
        CUSTOM_THEME_META.update(norm)
    return norm


def reset_custom_theme() -> Dict[str, str]:
    """Clear all runtime colour overrides, restoring exact default studio tokens."""
    CUSTOM_COLORS.clear()
    CUSTOM_THEME_META.clear()
    return dict(DEFAULT_THEME_BASE)


def current_theme_config() -> Dict[str, str]:
    """Return the active theme's 5 base colours + preset id."""
    return dict(CUSTOM_THEME_META) if CUSTOM_THEME_META else dict(DEFAULT_THEME_BASE)


def color(name: str) -> str:
    """A colour token, a status colour ("status.ready.fg") or a component colour."""
    if name in CUSTOM_COLORS:
        return CUSTOM_COLORS[name]
    if name in COLORS:
        return COLORS[name]
    if name in COMPONENT:
        return COMPONENT[name]
    if name.startswith("status."):
        _, kind, part = name.split(".", 2)
        return STATUS[kind][part]
    raise KeyError(name)
