"""Subtitle styles of a v2 project (plan 3.2 "subtitle_styles", design editor-06a; Phase 4).

`project.subtitle_styles["default"]` is the one style the editor edits: font, size, characters
per line, colours, outline, box, position (a canvas fraction, `\\an2\\pos`), karaoke. The
preview and the export both render it through `subtitle_renderer`, so what is seen is what
is exported. Whether subtitles are burned in at all is `project.export["burn_subs"]`.

Projects saved by the develop editor kept the Subtitle panel's values as top-level keys
(`color: "yellow"`, `font_size`, `position`, `box`, `karaoke`, `enabled`); `normalize` folds
them into the default style once, and `updates_for` translates the same keys when they come
from older callers.
"""
import copy
from typing import Any, Dict, Mapping, Optional, Tuple

DEFAULT_NAME = "default"

# design 06a: Clean, Bold Yellow, Box Pill, TikTok Center, Karaoke
PRESET_ORDER = ("clean", "bold_yellow", "box_pill", "tiktok_center", "karaoke")
PRESET_LABELS = {"clean": "Clean", "bold_yellow": "Bold Yellow", "box_pill": "Box Pill",
                 "tiktok_center": "TikTok Center", "karaoke": "Karaoke"}
_BASE: Dict[str, Any] = {
    "font": "Kantumruy Pro", "size_px": 48, "max_chars": 32,
    "color": "#FFFFFF", "past_color": "#FFFFFFB0", "highlight": "#FFD60A",
    "outline": True, "outline_px": 3, "shadow_px": 2, "box": False, "box_opacity": 0.70,
    "pos": [0.50, 0.68], "karaoke": True, "bold_highlight": True,
}
PRESETS: Dict[str, Dict[str, Any]] = {
    "clean": {**_BASE, "color": "#FFFFFF", "highlight": "#FFFFFF", "karaoke": False, "bold_highlight": False,
              "outline_px": 2, "shadow_px": 2},
    "bold_yellow": dict(_BASE),          # plan 3.2's default: white text, the spoken word yellow and bold
    "box_pill": {**_BASE, "color": "#FFFFFF", "highlight": "#FFFFFF", "karaoke": False, "bold_highlight": False,
                 "outline": False, "box": True, "box_opacity": 0.80, "outline_px": 8, "shadow_px": 0},
    "tiktok_center": {**_BASE, "size_px": 56, "max_chars": 20, "color": "#FFFFFF", "highlight": "#FFFFFF",
                      "karaoke": False, "outline_px": 4, "pos": [0.50, 0.55]},
    "karaoke": {**_BASE, "color": "#FFFFFF", "past_color": "#FFFFFFB0", "highlight": "#22C55E",
                "karaoke": True, "outline_px": 3},
}
for _key, _st in PRESETS.items():
    _st["preset"] = _key
DEFAULT_PRESET = "bold_yellow"

# Style inspector swatches (design 06a)
TEXT_COLORS = (("white", "#FFFFFF"), ("yellow", "#FFD60A"), ("cyan", "#5EEAD4"), ("pink", "#F9A8D4"),
               ("black", "#111111"))
# the design's three, plus the default preset's yellow so its highlight is one of them
HIGHLIGHT_COLORS = (("yellow", "#FFD60A"), ("accent", "#6D5DFC"), ("green", "#22C55E"), ("orange", "#F97316"))

# position buttons (លើ / កណ្តាល / ក្រោម) put the bottom of the text at these heights
POSITION_Y = {"top": 0.20, "center": 0.55, "bottom": 0.88}
POSITION_LABELS = {"top": "លើ", "center": "កណ្តាល", "bottom": "ក្រោម"}

# the develop editor's top-level keys
LEGACY_KEYS = ("enabled", "color", "font_size", "position", "box", "karaoke")
_LEGACY_COLORS = {"yellow": "#FFD60A", "white": "#FFFFFF", "cyan": "#5EEAD4", "pink": "#F9A8D4",
                  "green": "#22C55E"}


def preset(key: str) -> Dict[str, Any]:
    return copy.deepcopy(PRESETS.get(key) or PRESETS[DEFAULT_PRESET])


def band(y: float) -> str:
    """The position a height falls in, by thirds of the canvas (design: "Y 68% · ក្រោម")."""
    return "top" if y < 1 / 3 else ("center" if y < 2 / 3 else "bottom")


def position_chip(pos) -> str:
    """'Y 68% · ក្រោម' for a [x, y] canvas fraction."""
    y = float(pos[1])
    return f"Y {round(y * 100)}% · {POSITION_LABELS[band(y)]}"


def default_style(styles: Optional[Mapping[str, Any]]) -> Dict[str, Any]:
    """The default style with every field filled in (a preset's for the missing ones)."""
    own = dict((styles or {}).get(DEFAULT_NAME) or {})
    base = PRESETS.get(own.get("preset")) or PRESETS[DEFAULT_PRESET]
    return {**copy.deepcopy(base), **copy.deepcopy(own)}


def updates_for(updates: Mapping[str, Any]) -> Tuple[Dict[str, Any], Optional[bool]]:
    """(style fields, burn_subs or None) for an update that may use the legacy keys."""
    style: Dict[str, Any] = {}
    burn = None
    for k, v in updates.items():
        if k == "enabled":
            burn = bool(v)
        elif k == "color" and isinstance(v, str) and not v.startswith("#"):
            style["highlight"] = _LEGACY_COLORS.get(v, "#FFD60A")    # v1: the colour was the highlight
        elif k == "font_size":
            style["size_px"] = int(v)
        elif k == "position":
            style["pos"] = [0.5, POSITION_Y.get(str(v), POSITION_Y["bottom"])]
        else:
            style[k] = copy.deepcopy(v)
    return style, burn


def normalize(styles: Mapping[str, Any], export: Mapping[str, Any]) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """(subtitle_styles, export) with the develop editor's top-level keys folded into the
    default style and `burn_subs`. Styles without such keys come back unchanged."""
    styles = copy.deepcopy(dict(styles or {}))
    export = copy.deepcopy(dict(export or {}))
    legacy = {k: styles.pop(k) for k in LEGACY_KEYS if k in styles and not isinstance(styles[k], dict)}
    if not legacy:
        return styles, export
    fields, burn = updates_for(legacy)
    own = dict(styles.get(DEFAULT_NAME) or {})
    if fields:
        own.pop("v1", None)
        own = {**default_style({DEFAULT_NAME: own}), **fields, "preset": "custom"}
    styles[DEFAULT_NAME] = own
    if burn is not None:
        export["burn_subs"] = burn
    return styles, export
