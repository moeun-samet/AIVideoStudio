"""
Relink dialog (plan 3.6, 4.3): a media file the project uses is gone. Shows the old path, the
file size and the duration, and offers "Choose file..." and "Search folder...". Candidates
are scored by `media_indexer.score_candidate`:

- the same file (name, size and head/tail hash) is accepted at once;
- a different file of the same length and size is accepted only after the user confirms;
- anything else is refused, with the reason shown.

The dialog does not edit the project: `relinked(media_id, path)` tells the editor, which
applies the relink as one undoable edit and tries the other missing media next to it.
"""
import os
from typing import Callable, List, Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QDialog, QFileDialog, QFrame, QHBoxLayout, QVBoxLayout, QWidget

from src.core import timecode
from src.core.timeline import Media
from src.services import media_indexer as mi
from src.ui_qt.theme import tokens
from src.ui_qt import widgets as W

C = tokens.color
WIDTH = 520
TITLE = "រកឯកសារវិញ (Relink)"
CHOOSE_TEXT = "ជ្រើសឯកសារ... (Choose file...)"
SEARCH_TEXT = "ស្វែងរកក្នុង Folder... (Search folder...)"
USE_TEXT = "ប្រើឯកសារនេះ (Use this file)"
CANCEL_TEXT = "បោះបង់ (Cancel)"
NOT_FOUND_TEXT = "រកមិនឃើញឯកសារដែលត្រូវគ្នាក្នុង Folder នេះទេ (nothing in this folder matches)"
VIDEO_EXTS = (".mp4", ".mov", ".m4v", ".mkv", ".avi", ".webm", ".mts", ".m2ts", ".wmv", ".flv")
MAX_WALK = 5000          # files looked at in a folder search
MAX_PROBES = 20          # other video files probed when no file has the same name


def size_text(n: int) -> str:
    if n <= 0:
        return "—"
    if n >= 1 << 30:
        return f"{n / (1 << 30):.2f} GB"
    return f"{n / (1 << 20):.1f} MB"


def info_rows(media: Media):
    """(label, value) rows: old path, size, duration."""
    return (("ទីតាំងចាស់ (Old path)", media.path or "—"),
            ("ទំហំ (Size)", size_text(int(media.fingerprint.size or 0))),
            ("រយៈពេល (Duration)", timecode.format_cc(int(media.duration_us or 0), True)))


def folder_candidates(media: Media, folder: str) -> List[str]:
    """Files worth scoring in `folder` (and below): the same name first, then other videos,
    the nearest in size first."""
    want = os.path.basename(media.path or "").casefold()
    same, others = [], []
    seen = 0
    for root, _dirs, files in os.walk(folder):
        for name in files:
            seen += 1
            if seen > MAX_WALK:
                break
            path = os.path.join(root, name)
            if want and name.casefold() == want:
                same.append(path)
            elif name.lower().endswith(VIDEO_EXTS):
                others.append(path)
        if seen > MAX_WALK:
            break
    size = int(media.fingerprint.size or 0)

    def nearness(path: str) -> int:
        try:
            return abs(os.path.getsize(path) - size)
        except OSError:
            return 1 << 62
    others.sort(key=nearness)
    return same + others[:MAX_PROBES]


class RelinkMediaDialog(QDialog):
    relinked = Signal(str, str)           # media id, new path

    def __init__(self, media: Media, probe: Callable[[str], object], parent: Optional[QWidget] = None,
                 pick_file: Optional[Callable[[], str]] = None,
                 pick_folder: Optional[Callable[[], str]] = None):
        super().__init__(parent)
        self.media = media
        self.probe = probe
        self.match: Optional[mi.RelinkMatch] = None
        self._pick_file = pick_file or self._ask_file
        self._pick_folder = pick_folder or self._ask_folder
        self.setWindowTitle(TITLE)
        self.setModal(True)
        self.setFixedWidth(WIDTH)
        self.setObjectName("RelinkDialog")
        self.setStyleSheet(f"#RelinkDialog {{ background: {C('bg.surface')}; }}")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)

        header = QFrame()
        header.setFixedHeight(52)
        header.setObjectName("RelinkHeader")
        header.setStyleSheet(f"#RelinkHeader {{ border-bottom: 1px solid {C('border.default')}; }}")
        hl = QHBoxLayout(header)
        hl.setContentsMargins(20, 0, 20, 0)
        hl.addWidget(W.label(TITLE, 16, 700))
        lay.addWidget(header)

        body = QVBoxLayout()
        body.setContentsMargins(20, 16, 20, 16)
        body.setSpacing(10)
        intro = W.label("រកមិនឃើញវីដេអូដើមនេះទេ។ ជ្រើសឯកសារដែលបានផ្លាស់ទី ឬស្វែងរកក្នុង Folder។",
                        tokens.TYPE_SIZE["body"], 400, "text.secondary")
        intro.setWordWrap(True)
        body.addWidget(intro)
        self.values = {}
        for key, value in info_rows(media):
            row = QHBoxLayout()
            row.setSpacing(12)
            name = W.label(key, tokens.TYPE_SIZE["meta"], 400, "text.tertiary")
            name.setFixedWidth(130)
            val = W.label(value, tokens.TYPE_SIZE["body"], 400, "text.primary", mono=True)
            val.setWordWrap(True)
            val.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            row.addWidget(name, 0, Qt.AlignmentFlag.AlignTop)
            row.addWidget(val, 1)
            body.addLayout(row)
            self.values[key] = val
        pick = QHBoxLayout()
        pick.setSpacing(8)
        self.choose = W.secondary_button(CHOOSE_TEXT)
        self.search = W.secondary_button(SEARCH_TEXT)
        pick.addWidget(self.choose)
        pick.addWidget(self.search)
        pick.addStretch(1)
        body.addLayout(pick)
        self.result = W.label("", tokens.TYPE_SIZE["body"], 400, "text.secondary")
        self.result.setWordWrap(True)
        self.result.hide()
        body.addWidget(self.result)
        lay.addLayout(body)

        footer = QFrame()
        footer.setObjectName("RelinkFooter")
        footer.setStyleSheet(f"#RelinkFooter {{ border-top: 1px solid {C('border.default')}; }}")
        fl = QHBoxLayout(footer)
        fl.setContentsMargins(20, 12, 20, 12)
        fl.setSpacing(8)
        fl.addStretch(1)
        self.cancel = W.secondary_button(CANCEL_TEXT)
        self.use = W.primary_button(USE_TEXT)
        self.use.setEnabled(False)
        fl.addWidget(self.cancel)
        fl.addWidget(self.use)
        lay.addWidget(footer)

        self.choose.clicked.connect(self._choose)
        self.search.clicked.connect(self._search)
        self.cancel.clicked.connect(self.reject)
        self.use.clicked.connect(self.confirm)

    # ------------------------------------------------------------------ pickers
    def _ask_file(self) -> str:
        start = os.path.dirname(self.media.path or "") or os.path.expanduser("~")
        path, _ = QFileDialog.getOpenFileName(self, CHOOSE_TEXT, start)
        return path

    def _ask_folder(self) -> str:
        return QFileDialog.getExistingDirectory(self, SEARCH_TEXT, os.path.expanduser("~"))

    def _choose(self) -> None:
        path = self._pick_file()
        if path:
            self.try_path(path)

    def _search(self) -> None:
        folder = self._pick_folder()
        if folder:
            self.search_folder(folder)

    # ------------------------------------------------------------------ matching
    def try_path(self, path: str) -> mi.RelinkMatch:
        """Score one file. The same file is taken at once; the same length waits for Use."""
        match = mi.score_candidate(self.media, path, self.probe)
        self._show(match)
        if match.kind == mi.EXACT:
            self.confirm()
        return match

    def search_folder(self, folder: str) -> Optional[mi.RelinkMatch]:
        """The best file in `folder`: the same file, else one of the same length, else the
        first refusal (or "nothing matches")."""
        best: Optional[mi.RelinkMatch] = None
        for path in folder_candidates(self.media, folder):
            match = mi.score_candidate(self.media, path, self.probe)
            if match.kind == mi.EXACT:
                best = match
                break
            if match.kind == mi.SAME_LENGTH and (best is None or best.kind == mi.REFUSED):
                best = match
            elif best is None:
                best = match
        if best is None:
            best = mi.RelinkMatch(mi.REFUSED, folder, NOT_FOUND_TEXT)
        self._show(best)
        if best.kind == mi.EXACT:
            self.confirm()
        return best

    def _show(self, match: mi.RelinkMatch) -> None:
        self.match = match
        name = os.path.basename(match.path) or match.path
        if match.kind == mi.EXACT:
            text, colour = f"{name} · ឯកសារដដែល (same file)", "status.ready.fg"
        elif match.kind == mi.SAME_LENGTH:
            text, colour = f"{name} · {match.reason}", "status.stale.fg"
        else:
            text, colour = f"{name} · {match.reason}", "danger.fg"
        self.result.setText(text)
        self.result.setStyleSheet(f"color: {C(colour)}; background: transparent;")
        self.result.show()
        self.use.setEnabled(match.accepted)

    def confirm(self) -> None:
        """Use the current match (the same file, or the same length once the user agrees)."""
        if self.match is None or not self.match.accepted:
            return
        self.accept()
        self.relinked.emit(self.media.id, self.match.path)
