"""
Export dialog (editor-07a, plan P5-2): file name, quality, aspect, burn-in and SRT, range,
then the progress of the export in its footer: "កំពុង Render… ជំហាន n/3 <step>", percent and
time left, a 6 px bar, Cancel, and the Export button that reads "កំពុងនាំចេញ…" while it runs.

The dialog does not export: `exportRequested(ExportOptions)` asks the editor, which reports
back with `set_step` / `set_progress` and closes it (or `set_error`). While an export runs,
closing the dialog asks to cancel it instead.
"""
import os
import time
from dataclasses import dataclass
from typing import Optional, Tuple

from PySide6.QtCore import QEvent, Qt, Signal
from PySide6.QtGui import QPainter
from PySide6.QtWidgets import (QButtonGroup, QCheckBox, QComboBox, QDialog, QFileDialog, QFrame,
                               QGridLayout, QHBoxLayout, QLineEdit, QProgressBar, QPushButton,
                               QRadioButton, QVBoxLayout, QWidget)

from src.core import timecode
from src.ui_qt import widgets as W
from src.ui_qt.theme import fonts, tokens
from src.ui_qt.theme.qss import qcolor

C = tokens.color
WIDTH = 560
TITLE = "នាំចេញវីដេអូ (Export)"
NAME_LABEL = "ឈ្មោះឯកសារ"
FOLDER_TIP = "ជ្រើស Folder (Choose folder)"
QUALITY_LABEL = "គុណភាព (Quality)"
ASPECT_LABEL = "ទម្រង់ (Aspect)"
BURN_TEXT = "ដុតអក្សររត់ (Burn subtitles)"
SRT_TEXT = "រក្សាទុក SRT ផងដែរ"
RANGE_LABEL = "ចន្លោះ (Range)"
RANGE_ALL = "ទាំងមូល"
RANGE_IO = "In / Out"
CANCEL_TEXT = "បោះបង់ (Cancel)"
EXPORT_TEXT = "នាំចេញ (Export)"
RUNNING_TEXT = "កំពុងនាំចេញ…"
RENDER_PREFIX = "កំពុង Render…"
LEFT_TEXT = "នៅសល់"
CANCELLING_TEXT = "កំពុងបោះបង់…"
ENCODER_PREFIX = "Encoder:"
STEPS = 3

QUALITIES = (
    ("original", "Original · គុណភាពដើម (H.264)"),
    ("1080p", "1080p · High (H.264)"),
    ("720p", "720p · Fast (H.264)"),
    ("540p", "540p · Quick preview (ultrafast)"),
)
ASPECTS = (("original", "Original"), ("16:9", "16:9"), ("9:16", "9:16"))

_FIELD_QSS = (f"background: {C('bg.input')}; border: 1px solid {C('border.default')};"
              f" border-radius: {tokens.RADIUS['control']}px; color: {C('text.primary')};")


@dataclass
class ExportOptions:
    path: str
    quality: str
    aspect: str
    burn_subs: bool
    srt: bool
    use_range: bool = False


def clock(seconds: float) -> str:
    """mm:ss (h:mm:ss past an hour)."""
    s = max(0, int(round(seconds)))
    h, rest = divmod(s, 3600)
    return f"{h}:{rest // 60:02d}:{rest % 60:02d}" if h else f"{rest // 60:02d}:{rest % 60:02d}"


def remaining_s(elapsed_s: float, percent: float) -> Optional[float]:
    """Time left at the rate so far; None until there is enough to go on."""
    if percent < 3 or elapsed_s < 1:
        return None
    return elapsed_s * (100.0 - percent) / percent


def progress_meta(percent: float, left_s: Optional[float]) -> str:
    text = f"{int(percent)}%"
    return text if left_s is None else f"{text} · {LEFT_TEXT} {clock(left_s)}"


def step_text(n: int, label: str) -> str:
    return f"{RENDER_PREFIX} ជំហាន {n}/{STEPS} {label}".rstrip()


def range_text(rng: Optional[Tuple[int, int]]) -> str:
    if not rng:
        return f"{RANGE_IO} —"
    a, b = rng
    return f"{RANGE_IO} {timecode.format_cc(a)[:5]}–{timecode.format_cc(b)[:5]}"


class Scrim(QWidget):
    """The rgba(8,8,10,0.72) veil over the editor while a modal export dialog is up."""

    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, False)
        parent.installEventFilter(self)
        self.hide()

    def open(self) -> None:
        self.setGeometry(self.parentWidget().rect())
        self.raise_()
        self.show()

    def eventFilter(self, obj, event) -> bool:
        if obj is self.parentWidget() and event.type() == QEvent.Type.Resize:
            self.setGeometry(self.parentWidget().rect())
        return False

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.fillRect(self.rect(), qcolor("scrim"))
        p.end()


class ExportDialog(QDialog):
    exportRequested = Signal(object)     # ExportOptions
    cancelRequested = Signal()

    def __init__(self, folder: str, stem: str, quality: str = "original", aspect: str = "original",
                 burn_subs: bool = True, srt: bool = False, length_us: int = 0,
                 io_range: Optional[Tuple[int, int]] = None, encoder: str = "",
                 parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setObjectName("ExportDialog")
        self.setWindowTitle(TITLE)
        self.setModal(True)
        self.setFixedWidth(WIDTH)
        self.setStyleSheet(f"#ExportDialog {{ background: {C('bg.surface')}; }}")
        self.folder = folder
        self.running = False
        self._started = 0.0
        self._percent = 0.0

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)

        header = QFrame()
        header.setObjectName("ExportHeader")
        header.setFixedHeight(52)
        header.setStyleSheet(f"#ExportHeader {{ border-bottom: 1px solid {C('border.default')}; }}")
        h = QHBoxLayout(header)
        h.setContentsMargins(20, 0, 12, 0)
        h.addWidget(W.label(TITLE, 16, 700))
        h.addStretch(1)
        self.close_btn = QPushButton("×")
        self.close_btn.setFixedSize(30, 30)
        self.close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.close_btn.setStyleSheet(f"QPushButton {{ border: none; border-radius: 6px; background: transparent;"
                                     f" color: {C('text.secondary')}; font-size: 18px; }}"
                                     f"QPushButton:hover {{ background: {C('bg.hover')}; }}")
        self.close_btn.clicked.connect(self.reject)
        h.addWidget(self.close_btn)
        lay.addWidget(header)

        body = QWidget()
        grid = QGridLayout(body)
        grid.setContentsMargins(20, 18, 20, 18)
        grid.setHorizontalSpacing(16)
        grid.setVerticalSpacing(14)

        name_box = QVBoxLayout()
        name_box.setSpacing(6)
        name_box.addWidget(W.label(NAME_LABEL, tokens.TYPE_SIZE["meta"], 400, "text.secondary"))
        row = QHBoxLayout()
        row.setSpacing(6)
        self.name_edit = QLineEdit(stem if stem.lower().endswith(".mp4") else f"{stem}.mp4")
        self.name_edit.setFixedHeight(34)
        self.name_edit.setFont(fonts.ui_font(tokens.TYPE_SIZE["body"]))
        self.name_edit.setStyleSheet(f"QLineEdit {{ {_FIELD_QSS} padding: 0 10px; }}")
        row.addWidget(self.name_edit, 1)
        self.folder_btn = QPushButton("…")
        self.folder_btn.setFixedSize(34, 34)
        self.folder_btn.setToolTip(FOLDER_TIP)
        self.folder_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.folder_btn.setStyleSheet(f"QPushButton {{ {_FIELD_QSS} }} QPushButton:hover {{ border-color: {C('border.strong')}; }}")
        self.folder_btn.clicked.connect(self._choose_folder)
        row.addWidget(self.folder_btn)
        name_box.addLayout(row)
        self.folder_label = W.elided_label(folder, tokens.TYPE_SIZE["meta"], 400, "text.tertiary")
        name_box.addWidget(self.folder_label)
        grid.addLayout(name_box, 0, 0, 1, 2)

        q_box = QVBoxLayout()
        q_box.setSpacing(6)
        q_box.addWidget(W.label(QUALITY_LABEL, tokens.TYPE_SIZE["meta"], 400, "text.secondary"))
        self.quality_combo = QComboBox()
        self.quality_combo.setFixedHeight(34)
        self.quality_combo.setFont(fonts.ui_font(tokens.TYPE_SIZE["body"]))
        self.quality_combo.setStyleSheet(f"QComboBox {{ {_FIELD_QSS} padding: 0 8px; }}"
                                         f"QComboBox::drop-down {{ border: none; width: 22px; }}")
        for key, text in QUALITIES:
            self.quality_combo.addItem(text, key)
        self.quality_combo.setCurrentIndex(max(0, self.quality_combo.findData(quality)))
        q_box.addWidget(self.quality_combo)
        grid.addLayout(q_box, 1, 0)

        a_box = QVBoxLayout()
        a_box.setSpacing(6)
        a_box.addWidget(W.label(ASPECT_LABEL, tokens.TYPE_SIZE["meta"], 400, "text.secondary"))
        self.aspect_seg = W.Segmented(ASPECTS, value=aspect if aspect in dict(ASPECTS) else "original", height=34)
        a_box.addWidget(self.aspect_seg)
        grid.addLayout(a_box, 1, 1)

        self.burn_chk = QCheckBox(BURN_TEXT)
        self.burn_chk.setChecked(burn_subs)
        self.srt_chk = QCheckBox(SRT_TEXT)
        self.srt_chk.setChecked(srt)
        for chk in (self.burn_chk, self.srt_chk):
            chk.setFont(fonts.ui_font(tokens.TYPE_SIZE["body"]))
            chk.setStyleSheet(f"color: {C('text.primary')};")
        grid.addWidget(self.burn_chk, 2, 0)
        grid.addWidget(self.srt_chk, 2, 1)

        rng = QHBoxLayout()
        rng.setSpacing(16)
        rng.addWidget(W.label(RANGE_LABEL, tokens.TYPE_SIZE["meta"], 400, "text.secondary"))
        self.range_all = QRadioButton(f"{RANGE_ALL} {timecode.format_cc(int(length_us), True)}")
        self.range_io = QRadioButton(range_text(io_range))
        self.range_io.setEnabled(io_range is not None)
        self.range_all.setChecked(True)
        self._range_group = QButtonGroup(self)
        for rb in (self.range_all, self.range_io):
            rb.setFont(fonts.ui_font(tokens.TYPE_SIZE["body"]))
            rb.setStyleSheet(f"color: {C('text.primary')};")
            self._range_group.addButton(rb)
            rng.addWidget(rb)
        rng.addStretch(1)
        grid.addLayout(rng, 3, 0, 1, 2)
        lay.addWidget(body)

        footer = QFrame()
        footer.setObjectName("ExportFooter")
        footer.setStyleSheet(f"#ExportFooter {{ border-top: 1px solid {C('border.default')}; }}")
        f = QVBoxLayout(footer)
        f.setContentsMargins(20, 14, 20, 14)
        f.setSpacing(10)
        status = QHBoxLayout()
        status.setSpacing(10)
        self.status_label = W.label(f"{ENCODER_PREFIX} {encoder}" if encoder else "", tokens.TYPE_SIZE["body"])
        self.status_label.setWordWrap(True)
        status.addWidget(self.status_label, 1)
        self.meta_label = W.label("", tokens.TYPE_SIZE["body"], 400, "text.secondary", mono=True)
        status.addWidget(self.meta_label)
        f.addLayout(status)
        self.bar = QProgressBar()
        self.bar.setRange(0, 100)
        self.bar.setFixedHeight(6)
        self.bar.setTextVisible(False)
        self.bar.setStyleSheet(f"QProgressBar {{ background: {C('border.default')}; border: none; border-radius: 3px; }}"
                               f"QProgressBar::chunk {{ background: {C('accent')}; border-radius: 3px; }}")
        self.bar.hide()
        f.addWidget(self.bar)
        buttons = QHBoxLayout()
        buttons.setContentsMargins(0, 4, 0, 0)
        buttons.addStretch(1)
        self.cancel_btn = W.secondary_button(CANCEL_TEXT, height=34)
        self.cancel_btn.clicked.connect(self.reject)
        buttons.addWidget(self.cancel_btn)
        self.export_btn = W.primary_button(EXPORT_TEXT, height=34)
        self.export_btn.clicked.connect(self._request)
        buttons.addWidget(self.export_btn)
        f.addLayout(buttons)
        lay.addWidget(footer)

    # ---------------------------------------------------------------- choices
    def options(self) -> ExportOptions:
        name = self.name_edit.text().strip() or "export.mp4"
        if not name.lower().endswith(".mp4"):
            name += ".mp4"
        return ExportOptions(os.path.join(self.folder, name), str(self.quality_combo.currentData()),
                             self.aspect_seg.value(), self.burn_chk.isChecked(), self.srt_chk.isChecked(),
                             self.range_io.isChecked() and self.range_io.isEnabled())

    def _choose_folder(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, TITLE, os.path.join(self.folder, self.name_edit.text()),
                                              "MP4 Video (*.mp4)")
        if path:
            self.folder = os.path.dirname(path)
            self.folder_label.set_full_text(self.folder)
            self.name_edit.setText(os.path.basename(path))

    def _request(self) -> None:
        if not self.running:
            self.exportRequested.emit(self.options())

    # ---------------------------------------------------------------- progress
    def set_running(self, running: bool) -> None:
        self.running = running
        for w in (self.name_edit, self.folder_btn, self.quality_combo, self.aspect_seg, self.burn_chk,
                  self.srt_chk, self.range_all, self.range_io):
            w.setEnabled(not running if w is not self.range_io else (not running and self._io_ok()))
        self.export_btn.setEnabled(not running)
        self.export_btn.setText(RUNNING_TEXT if running else EXPORT_TEXT)
        self.cancel_btn.setEnabled(True)
        self.bar.setVisible(running)
        if running:
            self._started = time.monotonic()
            self._percent = 0.0
            self.bar.setValue(0)
            self.meta_label.setText("0%")

    def _io_ok(self) -> bool:
        return not self.range_io.text().endswith("—")

    def set_step(self, n: int, label: str) -> None:
        self.status_label.setText(step_text(n, label))

    def set_progress(self, percent: float, now: Optional[float] = None) -> None:
        self._percent = max(self._percent, float(percent))
        self.bar.setValue(int(self._percent))
        elapsed = (time.monotonic() if now is None else now) - self._started
        self.meta_label.setText(progress_meta(self._percent, remaining_s(elapsed, self._percent)))

    def set_error(self, message: str) -> None:
        self.set_running(False)
        self.status_label.setText(message)
        self.status_label.setStyleSheet(f"color: {C('danger.fg')};")
        self.meta_label.setText("")

    # ---------------------------------------------------------------- closing
    def reject(self) -> None:
        if self.running:              # Cancel / × / Esc while exporting: ask the editor to stop
            self.cancel_btn.setEnabled(False)
            self.status_label.setText(CANCELLING_TEXT)
            self.cancelRequested.emit()
            return
        super().reject()

    def closeEvent(self, event) -> None:
        if self.running:
            event.ignore()
            self.reject()
            return
        super().closeEvent(event)
