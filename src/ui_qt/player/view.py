"""
The preview picture (plan 5.1): mpv's OpenGL render API inside a QOpenGLWidget, so Qt
overlays (safe areas, the subtitle box) can be drawn on top and both OSes behave the same.

GlRenderer holds the render context and does not depend on a widget, so the GL test can
render into an offscreen framebuffer without opening a window.
"""
from typing import Callable, Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QOpenGLContext
from PySide6.QtOpenGLWidgets import QOpenGLWidget


class GlRenderer:
    """mpv's OpenGL render context. Every call needs the same GL context current."""

    def __init__(self, player):
        self.player = player
        self.ctx = None
        self._proc = None

    def init(self, get_proc_address: Callable[[bytes], int], on_update: Callable[[], None]) -> None:
        from src.utils.libmpv import import_mpv
        mpv = import_mpv()

        def proc(_ctx, name):
            try:
                return int(get_proc_address(name) or 0)
            except Exception:
                return 0

        self._proc = mpv.MpvGlGetProcAddressFn(proc)     # kept: mpv calls it later
        self.ctx = mpv.MpvRenderContext(self.player, "opengl",
                                        opengl_init_params={"get_proc_address": self._proc})
        self.ctx.update_cb = on_update                     # runs on mpv's thread

    def render(self, fbo: int, w: int, h: int, flip_y: bool = True) -> None:
        if self.ctx is not None and w > 0 and h > 0:
            self.ctx.render(flip_y=flip_y, opengl_fbo={"w": w, "h": h, "fbo": fbo})

    def free(self) -> None:
        if self.ctx is not None:
            ctx, self.ctx = self.ctx, None
            ctx.update_cb = None
            ctx.free()


def current_proc_address(name: bytes) -> int:
    ctx = QOpenGLContext.currentContext()
    return int(ctx.getProcAddress(name) or 0) if ctx is not None else 0


class MpvView(QOpenGLWidget):
    """Shows the controller's mpv. `failed(reason)` when OpenGL or the render API fails."""
    frameReady = Signal()            # emitted on mpv's thread, delivered queued
    failed = Signal(str)
    ready = Signal()                 # the render context exists: mpv may open its video output

    def __init__(self, player, parent=None):
        super().__init__(parent)
        self.renderer = GlRenderer(player)
        self.error: Optional[str] = None
        self.hidden = False              # the video track is hidden: black picture, sound on
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent)
        self.frameReady.connect(self.update, Qt.ConnectionType.QueuedConnection)

    def initializeGL(self) -> None:
        try:
            self.renderer.init(current_proc_address, self.frameReady.emit)
        except Exception as e:
            self.error = str(e) or type(e).__name__
            self.failed.emit(self.error)
            return
        ctx = self.context()
        if ctx is not None:
            ctx.aboutToBeDestroyed.connect(self.release)
        self.ready.emit()

    def set_hidden(self, hidden: bool) -> None:
        if bool(hidden) != self.hidden:
            self.hidden = bool(hidden)
            self.update()

    def paintGL(self) -> None:
        if self.hidden:
            ctx = self.context()
            if ctx is not None:
                gl = ctx.functions()
                gl.glClearColor(0.0, 0.0, 0.0, 1.0)
                gl.glClear(0x00004000)            # GL_COLOR_BUFFER_BIT
            return
        if self.renderer.ctx is None:
            return
        dpr = self.devicePixelRatioF()
        self.renderer.render(self.defaultFramebufferObject(),
                             int(round(self.width() * dpr)), int(round(self.height() * dpr)))

    def release(self) -> None:
        """Free the render context (before mpv ends or the GL context goes)."""
        if self.renderer.ctx is None:
            return
        self.makeCurrent()
        try:
            self.renderer.free()
        finally:
            self.doneCurrent()
