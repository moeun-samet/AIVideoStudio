"""
Keyboard shortcuts of the editor (plan 4.1 editor-08, 4.3): one registry that both binds
the keys and builds the shortcut overlay, so the two cannot drift apart.

Single-key shortcuts (Space, S, Delete, arrows...) never fire while a text field has focus:
the TextFocusGuard accepts Qt's ShortcutOverride there, so the key reaches the field
(Space types a space). Ctrl/⌘ shortcuts still work. "Ctrl" in a key sequence is ⌘ on macOS.
"""
from dataclasses import dataclass
from typing import Callable, Dict, List, Optional, Tuple

from PySide6.QtCore import QEvent, QObject, Qt
from PySide6.QtGui import QAction, QKeySequence
from PySide6.QtWidgets import (QAbstractSpinBox, QApplication, QComboBox, QLineEdit, QPlainTextEdit,
                               QTextEdit, QWidget)

GROUPS = (("playback", "ចាក់ (Playback)"),
          ("editing", "កែ (Editing)"),
          ("timeline", "Timeline"),
          ("app", "កម្មវិធី (App)"))


@dataclass(frozen=True)
class Shortcut:
    id: str
    group: str
    label: str
    keys: Tuple[str, ...]          # keycaps shown in the overlay
    sequences: Tuple[str, ...]     # QKeySequence strings that trigger it
    overlay: bool = True           # listed in the overlay (the design's rows)


REGISTRY: Tuple[Shortcut, ...] = (
    Shortcut("play_pause", "playback", "ចាក់ / ផ្អាក", ("Space",), ("Space",)),
    Shortcut("shuttle", "playback", "ថយ / ផ្អាក / ទៅមុខ", ("J", "K", "L"), ("J", "K", "L")),
    Shortcut("frame_step", "playback", "មួយ Frame ថយ / មុខ", ("←", "→"), ("Left", "Right")),
    Shortcut("in_out", "playback", "កំណត់ In / Out", ("I", "O"), ("I", "O")),
    Shortcut("split", "editing", "បំបែក (Split)", ("S",), ("S", "Ctrl+B")),
    Shortcut("delete", "editing", "លុប (Delete)", ("Delete",), ("Delete", "Backspace")),
    Shortcut("ripple_delete", "editing", "Ripple delete", ("Shift", "Delete"),
             ("Shift+Delete", "Shift+Backspace")),
    Shortcut("regenerate", "editing", "ផលិតសំឡេងឡើងវិញ", ("R",), ("R",)),
    Shortcut("marker", "editing", "ដាក់ Marker", ("M",), ("M",)),
    Shortcut("zoom", "timeline", "ពង្រីក / បង្រួម", ("+", "−"), ("+", "=", "-")),
    Shortcut("fit", "timeline", "មើលទាំងមូល (Fit)", ("Shift", "Z"), ("Shift+Z",)),
    Shortcut("snap", "timeline", "បើក / បិទ Snap", ("N",), ("N",)),
    Shortcut("undo", "app", "មិនធ្វើវិញ (Undo)", ("Ctrl/⌘", "Z"), ("Ctrl+Z",)),
    Shortcut("redo", "app", "ធ្វើវិញ (Redo)", ("Ctrl/⌘", "Shift", "Z"), ("Ctrl+Shift+Z", "Ctrl+Y")),
    Shortcut("export", "app", "នាំចេញ (Export)", ("Ctrl/⌘", "E"), ("Ctrl+E",)),
    # Not in the overlay (the design lists only the rows above); described in the Guide.
    Shortcut("second_step", "playback", "មួយវិនាទី ថយ / មុខ", ("Shift", "←", "→"),
             ("Shift+Left", "Shift+Right"), overlay=False),
    Shortcut("save", "app", "រក្សាទុក (Save)", ("Ctrl/⌘", "S"), ("Ctrl+S",), overlay=False),
    Shortcut("search", "app", "ស្វែងរក (Search)", ("Ctrl/⌘", "F"), ("Ctrl+F",), overlay=False),
    Shortcut("shortcuts", "app", "ផ្លូវកាត់ក្តារចុច (Shortcuts)", ("?",), ("?",), overlay=False),
    Shortcut("copy", "editing", "ចម្លង (Copy)", ("Ctrl/⌘", "C"), ("Ctrl+C",), overlay=False),
    Shortcut("paste", "editing", "បិទភ្ជាប់ (Paste)", ("Ctrl/⌘", "V"), ("Ctrl+V",), overlay=False),
)

# Edit keys that belong to a focused text field even though they use Ctrl/⌘: copying text
# must not copy timeline clips.
TEXT_EDIT_KEYS = (QKeySequence.StandardKey.Copy, QKeySequence.StandardKey.Paste,
                  QKeySequence.StandardKey.Cut, QKeySequence.StandardKey.SelectAll)


def by_id(shortcut_id: str) -> Shortcut:
    for s in REGISTRY:
        if s.id == shortcut_id:
            return s
    raise KeyError(shortcut_id)


def overlay_groups() -> List[Tuple[str, List[Shortcut]]]:
    """(group title, rows) in design order, for the overlay."""
    return [(title, [s for s in REGISTRY if s.group == key and s.overlay]) for key, title in GROUPS]


def uses_command_key(sequence: str) -> bool:
    return any(m in sequence for m in ("Ctrl+", "Meta+", "Alt+"))


# Ctrl (⌘ on macOS), Meta (Ctrl on macOS) and Alt: shortcuts with these still fire in text fields.
COMMAND_MASK = int((Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.MetaModifier
                    | Qt.KeyboardModifier.AltModifier).value)

TEXT_INPUTS = (QLineEdit, QTextEdit, QPlainTextEdit, QAbstractSpinBox)


def is_text_input(widget: Optional[QWidget]) -> bool:
    if widget is None:
        return False
    if isinstance(widget, QComboBox):
        return widget.isEditable()
    if isinstance(widget, (QTextEdit, QPlainTextEdit)) and widget.isReadOnly():
        return False
    return isinstance(widget, TEXT_INPUTS)


class TextFocusGuard(QObject):
    """While a text field has focus, keys without Ctrl/⌘/Alt go to the field, not to a
    shortcut (accepting ShortcutOverride tells Qt the widget wants the key)."""

    def eventFilter(self, obj, event) -> bool:
        if event.type() == QEvent.Type.ShortcutOverride and is_text_input(QApplication.focusWidget()):
            if not int(event.modifiers().value) & COMMAND_MASK or any(event.matches(k) for k in TEXT_EDIT_KEYS):
                event.accept()
        return False


class ShortcutManager(QObject):
    """Creates one QAction per key sequence on the window. Handlers are set by id; an id
    without a handler stays registered (its keys are reserved) but does nothing."""

    def __init__(self, window: QWidget, parent: Optional[QObject] = None,
                 blocked: Callable[[], bool] = lambda: False):
        super().__init__(parent or window)
        self.window = window
        self.blocked = blocked          # e.g. the overlay is open: only `?` works
        self.handlers: Dict[str, Callable[[str], None]] = {}
        self.actions: Dict[str, List[QAction]] = {}
        self.guard = TextFocusGuard(self)
        QApplication.instance().installEventFilter(self.guard)
        for s in REGISTRY:
            acts = []
            for seq in s.sequences:
                a = QAction(s.label, window)
                a.setShortcut(QKeySequence(seq))
                a.setShortcutContext(Qt.ShortcutContext.WindowShortcut)
                a.setAutoRepeat(s.id in ("frame_step", "second_step", "zoom"))
                a.triggered.connect(lambda _=False, sid=s.id, q=seq: self.trigger(sid, q))
                window.addAction(a)
                acts.append(a)
            self.actions[s.id] = acts

    def on(self, shortcut_id: str, handler: Callable[[str], None]) -> None:
        """handler(sequence) runs when any of the shortcut's keys is pressed."""
        by_id(shortcut_id)
        self.handlers[shortcut_id] = handler

    def trigger(self, shortcut_id: str, sequence: str = "") -> bool:
        handler = self.handlers.get(shortcut_id)
        if handler is None or (shortcut_id != "shortcuts" and self.blocked()):
            return False
        handler(sequence)
        return True

    def remove(self) -> None:
        app = QApplication.instance()
        if app is not None:
            app.removeEventFilter(self.guard)
