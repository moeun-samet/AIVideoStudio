"""
Line icons from the design files (docs/editor-redesign/design/editor-*.html), drawn with
QSvgRenderer in any colour. No emoji, no icon font.
"""
from typing import Dict, Tuple

from PySide6.QtCore import QByteArray, QRectF, QSize, Qt
from PySide6.QtGui import QIcon, QImage, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

STROKE = 'fill="none" stroke="{c}" stroke-width="{w}" stroke-linecap="round" stroke-linejoin="round"'

# name -> (inner SVG, stroke width; 0 means filled with the colour)
ICONS: Dict[str, Tuple[str, float]] = {
    "back": ('<path d="M15 18l-6-6 6-6"/>', 2),
    "check": ('<path d="M5 12l5 5 9-10"/>', 2.5),
    "undo": ('<path d="M9 14L4 9l5-5"/><path d="M4 9h11a5 5 0 0 1 0 10h-3"/>', 2),
    "redo": ('<path d="M15 14l5-5-5-5"/><path d="M20 9H9a5 5 0 0 0 0 10h3"/>', 2),
    "export": ('<path d="M12 4v11M7 10l5 5 5-5"/><path d="M4 20h16"/>', 2.2),
    "media": ('<path d="M3 5h18v14H3zM3 9h18M8 5v4M16 5v4"/>', 2),
    "script": ('<path d="M6 3h9l4 4v14H6zM9 11h7M9 15h7M9 7h3"/>', 2),
    "ai": ('<path d="M12 3l1.9 5.1L19 10l-5.1 1.9L12 17l-1.9-5.1L5 10l5.1-1.9z"/>', 2),
    "voice": ('<path d="M9 3h6v11H9zM5 11a7 7 0 0 0 14 0M12 18v3"/>', 2),
    "subtitle": ('<path d="M3 5h18v14H3zM7 14h4M13 14h4M7 10h10"/>', 2),
    "plus": ('<path d="M12 5v14M5 12h14"/>', 2),
    "search": ('<circle cx="11" cy="11" r="7"/><path d="M20 20l-4-4"/>', 2),
    "close": ('<path d="M6 6l12 12M18 6L6 18"/>', 2),
    "upload": ('<path d="M12 16V4M7 9l5-5 5 5"/><path d="M4 16v3a1 1 0 0 0 1 1h14a1 1 0 0 0 1-1v-3"/>', 2),
    "prev_frame": ('<path d="M6 5v14M18 6l-8 6 8 6z"/>', 2),
    "next_frame": ('<path d="M18 5v14M6 6l8 6-8 6z"/>', 2),
    "play": ('<path d="M7 4v16l13-8z"/>', 0),
    "pause": ('<path d="M7 4h4v16H7zM13 4h4v16h-4z"/>', 0),
    "safe_area": ('<rect x="3" y="5" width="18" height="14" rx="1"/>'
                  '<rect x="6" y="8" width="12" height="8" stroke-dasharray="2 2"/>', 2),
    "select": ('<path d="M5 3l14 8-6 2-2 6z"/>', 2),
    "split": ('<path d="M6 6l12 12M6 18L18 6M4 12h4M16 12h4"/>', 2),
    "delete": ('<path d="M4 7h16M10 11v6M14 11v6M6 7l1 13h10l1-13M9 7V4h6v3"/>', 2),
    "ripple": ('<path d="M4 7h10M6 7l1 13h6l1-13M17 10l3 3-3 3M14 13h6"/>', 2),
    "snap": ('<path d="M6 3v8a6 6 0 0 0 12 0V3M6 7h4M14 7h4"/>', 2),
    "zoom_out": ('<circle cx="11" cy="11" r="7"/><path d="M8 11h6M20 20l-4-4"/>', 2),
    "zoom_in": ('<circle cx="11" cy="11" r="7"/><path d="M8 11h6M11 8v6M20 20l-4-4"/>', 2),
    "lock": ('<rect x="5" y="11" width="14" height="9" rx="1"/><path d="M8 11V8a4 4 0 0 1 8 0"/>', 2),
    "mute": ('<path d="M4 9h4l5-4v14l-5-4H4z"/><path d="M17 9a4 4 0 0 1 0 6"/>', 2),
    "eye": ('<path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12z"/><circle cx="12" cy="12" r="3"/>', 2),
    "star": ('<path d="M12 3l2.7 5.6 6.1.8-4.5 4.2 1.1 6.1L12 16.8 6.6 19.7l1.1-6.1-4.5-4.2 6.1-.8z"/>', 2),
    "star_fill": ('<path d="M12 3l2.7 5.6 6.1.8-4.5 4.2 1.1 6.1L12 16.8 6.6 19.7l1.1-6.1-4.5-4.2 6.1-.8z"/>', 0),
    "more": ('<circle cx="5" cy="12" r="2"/><circle cx="12" cy="12" r="2"/><circle cx="19" cy="12" r="2"/>', 0),
    "guide": ('<path d="M12 6c-2-1.6-5-2-9-2v14c4 0 7 .4 9 2 2-1.6 5-2 9-2V4c-4 0-7 .4-9 2zM12 6v14"/>', 2),
    "keyboard": ('<path d="M2 6h20v12H2zM6 10h.01M10 10h.01M14 10h.01M18 10h.01M7 14h10"/>', 2),
    "film": ('<path d="M3 5h18v14H3zM7 5v14M17 5v14M3 9h4M3 15h4M17 9h4M17 15h4"/>', 2),
    "settings": (
        '<circle cx="12" cy="12" r="3"/>'
        '<path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06'
        'a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 1 1-4 0v-.09'
        'a1.65 1.65 0 0 0-1-1.51 1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06'
        'a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 1 1 0-4h.09'
        'a1.65 1.65 0 0 0 1.51-1 1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06'
        'a1.65 1.65 0 0 0 1.82.33h.08a1.65 1.65 0 0 0 1-1.51V3a2 2 0 1 1 4 0v.09'
        'a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06'
        'a1.65 1.65 0 0 0-.33 1.82v.08a1.65 1.65 0 0 0 1.51 1H21a2 2 0 1 1 0 4h-.09'
        'a1.65 1.65 0 0 0-1.51 1z"/>',
        1.8,
    ),
}


def svg(name: str, color: str) -> str:
    inner, width = ICONS[name]
    attrs = f'fill="{color}" stroke="none"' if width == 0 else STROKE.format(c=color, w=width)
    return f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" {attrs}>{inner}</svg>'


def pixmap(name: str, color: str, size: int, dpr: float = 2.0) -> QPixmap:
    renderer = QSvgRenderer(QByteArray(svg(name, color).encode("utf-8")))
    px = int(round(size * dpr))
    img = QImage(px, px, QImage.Format.Format_ARGB32_Premultiplied)
    img.fill(Qt.GlobalColor.transparent)
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    renderer.render(p, QRectF(0, 0, px, px))
    p.end()
    pm = QPixmap.fromImage(img)
    pm.setDevicePixelRatio(dpr)
    return pm


def icon(name: str, color: str, size: int = 16, disabled_color: str = "",
         active_color: str = "") -> QIcon:
    ic = QIcon()
    ic.addPixmap(pixmap(name, color, size), QIcon.Mode.Normal, QIcon.State.Off)
    if disabled_color:
        ic.addPixmap(pixmap(name, disabled_color, size), QIcon.Mode.Disabled, QIcon.State.Off)
    if active_color:
        ic.addPixmap(pixmap(name, active_color, size), QIcon.Mode.Normal, QIcon.State.On)
    return ic


def icon_size(size: int) -> QSize:
    return QSize(size, size)
