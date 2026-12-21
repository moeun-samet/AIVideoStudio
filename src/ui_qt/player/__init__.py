"""The preview player (P1-5): libmpv behind PlayerController, drawn by MpvView."""
from typing import Optional, Tuple

from PySide6.QtGui import QGuiApplication

MISSING_TEXT = "Preview មិនដំណើរការ · libmpv មិនអាចផ្ទុកបាន"
GL_FAILED_TEXT = "Preview មិនដំណើរការ · OpenGL មិនអាចប្រើបាន"
HEADLESS = ("offscreen", "minimal")


def create(parent=None) -> Tuple[Optional[object], Optional[object], str]:
    """(controller, view, problem). Headless platforms have no OpenGL: no player, no problem
    to report. Prefers libmpv when available, and falls back to native QtMultimedia so
    preview playback works out of the box on Windows."""
    if QGuiApplication.platformName() in HEADLESS:
        return None, None, ""
    from src.ui_qt.player.controller import PlayerController, create_mpv
    from src.ui_qt.player.view import MpvView
    from src.utils.libmpv import LibmpvMissing
    try:
        mpv = create_mpv()
        mpv.pause = True             # mpv starts unpaused: a project must not play by itself on open
        controller, view = PlayerController(mpv, parent), MpvView(mpv)
        controller.wait_for_output()
        view.ready.connect(controller.output_ready)
        view.failed.connect(lambda _reason: controller.output_ready())
        return controller, view, ""
    except (LibmpvMissing, OSError):
        pass
    try:
        from src.ui_qt.player.qt_player import QtPlayerController, QtVideoView
        view = QtVideoView()
        controller = QtPlayerController(view, parent)
        return controller, view, ""
    except Exception:
        return None, None, MISSING_TEXT
