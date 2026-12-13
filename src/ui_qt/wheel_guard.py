"""Global mouse/trackpad scroll-wheel guard for Qt editor panels.

Prevents QSlider, closed QComboBox, and QAbstractSpinBox controls inside scrollable sidebars
from hijacking wheel events and accidentally changing Speed (e.g. jumping to 1.50x), Voice,
Tone, or Volume while the user scrolls through a panel. Wheel deltas are forwarded smoothly
to the enclosing QAbstractScrollArea (QScrollArea) instead.
"""
from __future__ import annotations

from typing import Optional

from PySide6.QtCore import QEvent, QObject
from PySide6.QtWidgets import (
    QAbstractScrollArea,
    QAbstractSpinBox,
    QApplication,
    QComboBox,
    QPlainTextEdit,
    QScrollArea,
    QSlider,
    QWidget,
)


def _find_scroll_area(widget: QWidget) -> Optional[QAbstractScrollArea]:
    """Walk up parents to locate the nearest enclosing QScrollArea (ignoring the widget itself)."""
    cur = widget.parentWidget()
    while cur is not None:
        if isinstance(cur, QScrollArea):
            return cur
        cur = cur.parentWidget()
    return None


def _scroll_area_by_wheel(area: QAbstractScrollArea, wheel_event) -> None:
    """Apply a QWheelEvent's vertical or horizontal delta smoothly to `area`'s scrollbars."""
    pix = wheel_event.pixelDelta()
    ang = wheel_event.angleDelta()

    vsb = area.verticalScrollBar()
    if vsb is not None and vsb.maximum() > vsb.minimum():
        if not pix.isNull() and pix.y() != 0:
            vsb.setValue(vsb.value() - pix.y())
            return
        if ang.y() != 0:
            step = max(20, vsb.singleStep() * 3)
            delta = int(round((ang.y() / 120.0) * step))
            if delta == 0:
                delta = 1 if ang.y() > 0 else -1
            vsb.setValue(vsb.value() - delta)
            return

    hsb = area.horizontalScrollBar()
    if hsb is not None and hsb.maximum() > hsb.minimum():
        if not pix.isNull() and pix.x() != 0:
            hsb.setValue(hsb.value() - pix.x())
        elif ang.x() != 0:
            step = max(20, hsb.singleStep() * 3)
            delta = int(round((ang.x() / 120.0) * step))
            if delta == 0:
                delta = 1 if ang.x() > 0 else -1
            hsb.setValue(hsb.value() - delta)


class WheelScrollGuard(QObject):
    """Application-level event filter blocking accidental wheel-mutates on sliders & combos."""

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:
        if event.type() != QEvent.Type.Wheel:
            return False

        # If scrolling over a nested QPlainTextEdit whose content doesn't overflow (no scrollbar),
        # pass the wheel smoothly to the enclosing panel QScrollArea instead of getting stuck.
        parent_w = obj.parentWidget() if isinstance(obj, QWidget) else None
        if isinstance(parent_w, QPlainTextEdit) and obj is parent_w.viewport():
            psb = parent_w.verticalScrollBar()
            if psb is None or psb.maximum() <= psb.minimum():
                area = _find_scroll_area(parent_w)
                if area is not None:
                    _scroll_area_by_wheel(area, event)
                    event.accept()
                    return True
            return False

        # Only guard interactive value controls that routinely hijack sidebar scrolling.
        # QScrollBar, TimelineLanes, PreviewFrame, and open QComboBox dropdowns are unaffected.
        if not isinstance(obj, (QSlider, QComboBox, QAbstractSpinBox)):
            return False

        if isinstance(obj, QComboBox):
            # Allow normal wheel scrolling when the user explicitly opened the dropdown popup.
            view = obj.view()
            if view is not None and view.isVisible():
                return False

        area = _find_scroll_area(obj)
        if area is not None:
            _scroll_area_by_wheel(area, event)
        event.accept()
        return True


def install_wheel_guard(app: Optional[QApplication] = None) -> Optional[WheelScrollGuard]:
    """Install the global WheelScrollGuard once on the active QApplication (idempotent)."""
    target = app or QApplication.instance()
    if target is None:
        return None
    existing = getattr(target, "_aivs_wheel_guard", None)
    if isinstance(existing, WheelScrollGuard):
        return existing
    guard = WheelScrollGuard(target)
    target.installEventFilter(guard)
    setattr(target, "_aivs_wheel_guard", guard)
    return guard
