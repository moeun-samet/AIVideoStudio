"""Add a cloned voice on the Home window: a sample file, a name, the gender and what is said in
the sample (optional, it makes the clone clearer)."""
import os
from typing import Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QDialog, QFileDialog, QLineEdit, QVBoxLayout, QWidget

from src.services import clone_voices as cv
from src.ui_qt import widgets as W
from src.ui_qt.khmer_text import KhmerTextEdit
from src.ui_qt.theme import tokens

C = tokens.color
TITLE = "បន្ថែមសំឡេង Clone (Add Voice)"
HINT = "ជ្រើសសំឡេងច្បាស់ ៥ ទៅ ២០ វិនាទី គ្មានភ្លេង ឬសំឡេងរំខាន។ ប្រើតែសំឡេងរបស់អ្នក ឬដែលអ្នកមានការអនុញ្ញាត។"
NO_FILE = "មិនទាន់ជ្រើសឯកសារ (WAV, MP3, M4A, MP4...)"
SAVE_TEXT, SAVING_TEXT = "រក្សាទុក (Save)", "កំពុងរក្សាទុក..."
FILE_FILTER = "សំឡេង ឬវីដេអូ (" + " ".join(f"*{e}" for e in cv.AUDIO_EXTENSIONS + cv.VIDEO_EXTENSIONS) + ")"


class AddVoiceDialog(QDialog):
    """Stays open while the voice is saved, so an error does not lose what was typed."""
    submitted = Signal(str, str, str, str)       # name, path, gender, prompt text

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setWindowTitle(TITLE)
        self.setModal(True)
        self.setFixedWidth(480)
        self.setObjectName("AddVoiceDialog")
        self.setStyleSheet(f"#AddVoiceDialog {{ background: {C('bg.surface')}; }}")
        self.path = ""
        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 18, 20, 18)
        lay.setSpacing(8)
        lay.addWidget(W.label(TITLE, tokens.TYPE_SIZE["list"], 700))
        hint = W.label(HINT, tokens.TYPE_SIZE["meta"], 400, "text.secondary")
        hint.setWordWrap(True)
        lay.addWidget(hint)

        self.pick_btn = W.secondary_button("ជ្រើសឯកសារ...")
        self.pick_btn.clicked.connect(self._browse)
        self.file_lbl = W.elided_label(NO_FILE, tokens.TYPE_SIZE["meta"], 400, "text.secondary")
        row = W.hbox(self.pick_btn, self.file_lbl)
        row.setStretch(1, 1)
        lay.addLayout(row)

        lay.addWidget(self._caption("ឈ្មោះសំឡេង (Name)"))
        self.name = QLineEdit()
        self.name.setMaxLength(60)
        self.name.setFixedHeight(34)
        self.name.textChanged.connect(self._update)
        lay.addWidget(self.name)
        lay.addWidget(self._caption("ភេទសំឡេង (Gender)"))
        self.gender = W.Segmented(((cv.MALE, cv.MALE), (cv.FEMALE, cv.FEMALE)), value=cv.MALE)
        lay.addWidget(self.gender)
        lay.addWidget(self._caption("ពាក្យដែលនិយាយក្នុងសំឡេង (ស្រេចចិត្ត)"))
        self.prompt = KhmerTextEdit("", px=tokens.TYPE_SIZE["body"])
        self.prompt.setFixedHeight(68)
        lay.addWidget(self.prompt)
        self.error = W.label("", tokens.TYPE_SIZE["meta"], 500, "danger.fg")
        self.error.setWordWrap(True)
        self.error.hide()
        lay.addWidget(self.error)

        self.cancel_btn = W.ghost_button("បោះបង់ (Cancel)")
        self.cancel_btn.clicked.connect(self.reject)
        self.save_btn = W.primary_button(SAVE_TEXT)
        self.save_btn.setDefault(True)
        self.save_btn.clicked.connect(self._save)
        lay.addLayout(W.hbox(None, self.cancel_btn, self.save_btn))
        self._update()

    @staticmethod
    def _caption(text: str) -> QWidget:
        return W.label(text, tokens.TYPE_SIZE["meta"], 600, "text.secondary")

    def _browse(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, TITLE, os.path.expanduser("~"), FILE_FILTER)
        if path:
            self.set_file(path)

    def set_file(self, path: str) -> None:
        self.path = path
        self.file_lbl.set_full_text(os.path.basename(path))
        if not self.name.text().strip():
            self.name.setText(os.path.splitext(os.path.basename(path))[0])
        self._update()

    def _update(self) -> None:
        self.save_btn.setEnabled(bool(self.path and self.name.text().strip()))

    def _save(self) -> None:
        self.error.hide()
        self.set_saving(True)
        self.submitted.emit(self.name.text().strip(), self.path, self.gender.value() or cv.MALE,
                            self.prompt.text().strip())

    def set_saving(self, on: bool) -> None:
        for w in (self.pick_btn, self.name, self.cancel_btn):
            w.setEnabled(not on)
        self.save_btn.setText(SAVING_TEXT if on else SAVE_TEXT)
        if on:
            self.save_btn.setEnabled(False)
        else:
            self._update()

    def show_error(self, text: str) -> None:
        self.set_saving(False)
        self.error.setText(text)
        self.error.show()

    def reject(self) -> None:
        if self.cancel_btn.isEnabled():          # not while saving
            super().reject()

    def keyPressEvent(self, e) -> None:
        if e.key() == Qt.Key.Key_Escape:
            self.reject()
            return
        super().keyPressEvent(e)
