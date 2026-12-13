"""
Design tokens of the editor (plan 4.4, from docs/editor-redesign/design/editor-*.html).

Plain data, no Qt: the QSS, the palette and QGraphicsItems all read these. Names are the
plan's token names. tests/test_qt_theme.py checks them against the plan's table and the
design files, so change a value there first.
"""
from typing import Dict, Tuple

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


def color(name: str) -> str:
    """A colour token, a status colour ("status.ready.fg") or a component colour."""
    if name in COLORS:
        return COLORS[name]
    if name in COMPONENT:
        return COMPONENT[name]
    if name.startswith("status."):
        _, kind, part = name.split(".", 2)
        return STATUS[kind][part]
    raise KeyError(name)
