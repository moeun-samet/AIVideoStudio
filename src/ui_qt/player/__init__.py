"""The preview player (P1-5): libmpv behind PlayerController, drawn by MpvView."""
from typing import Optional, Tuple

from PySide6.QtGui import QGuiApplication

MISSING_TEXT = "Preview មិនដំណើរការ · libmpv មិនអាចផ្ទុកបាន"
GL_FAILED_TEXT = "Preview មិនដំណើរការ · OpenGL មិនអាចប្រើបាន"
HEADLESS = ("offscreen", "minimal")


def create(parent=None) -> Tuple[Optional[object], Optional[object], str]:
    """(controller, view, problem). Headless platforms have no OpenGL: no player, no problem
    to report. A libmpv that cannot be loaded gives the banner text."""
    if QGuiApplication.platformName() in HEADLESS:
        return None, None, ""
    from src.ui_qt.player.controller import PlayerController, create_mpv
    from src.ui_qt.player.view import MpvView
    from src.utils.libmpv import LibmpvMissing
    try:
        mpv = create_mpv()
    except (LibmpvMissing, OSError):
        return None, None, MISSING_TEXT
    controller = PlayerController(mpv, parent)
    return controller, MpvView(mpv), ""
