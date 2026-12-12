"""
Help > About & Licences (plan 6.4, P1-10; T-L6): the app's name, version and copyright, then
every third-party component from notices.json in a searchable list beside its full licence
text, with buttons for the upstream page, the exact source and the licences folder. A fixed
section explains how to replace the LGPL libraries (Qt for Python, libmpv) with your own
builds, as the LGPL requires.
"""
from pathlib import Path
from typing import List, Optional

from PySide6.QtCore import QUrl, Qt
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QDialog, QFrame, QHBoxLayout, QLineEdit, QListWidget, QListWidgetItem,
                               QSplitter, QTextBrowser, QVBoxLayout, QWidget)

from src.__version__ import APP_NAME, COPYRIGHT_HOLDER, __version__
from src.core import licences, paths
from src.ui_qt import widgets as W
from src.ui_qt.theme import fonts, tokens

C = tokens.color

TITLE = "អំពីកម្មវិធី និងអាជ្ញាប័ណ្ណ (About & Licences)"
INTRO = ("កម្មវិធីនេះប្រើសមាសធាតុរបស់ភាគីទីបី ដែលមានអាជ្ញាប័ណ្ណ (Licence) ផ្ទាល់ខ្លួន។ "
         "ជ្រើសសមាសធាតុមួយ ដើម្បីមើលអាជ្ញាប័ណ្ណពេញ និងតំណទៅកូដប្រភព (Source)។")
SEARCH = "ស្វែងរក (Search)"
UPSTREAM = "គេហទំព័រ (Upstream)"
SOURCE = "កូដប្រភពពិតប្រាកដ (Exact source)"
FOLDER = "ថតអាជ្ញាប័ណ្ណ (Licences folder)"
MISSING = ("រកមិនឃើញឯកសារអាជ្ញាប័ណ្ណ (notices) ក្នុង {dir}។ "
           "ពេលដំណើរការពីកូដប្រភព សូមរត់ពាក្យបញ្ជា: {hint}")
NO_TEXT = "(licence text not found)"
REPLACE_TITLE = "ការជំនួស Qt និង libmpv (Replacing the LGPL libraries)"
REPLACE_TEXT = (
    "Qt for Python (PySide6, Qt 6) and libmpv are used under the GNU LGPL v3 / LGPL v2.1+. "
    "They are loaded as separate shared libraries, so you may replace them with your own builds "
    "of a compatible version:\n"
    "• Qt: replace the PySide6 and shiboken6 folders and the Qt libraries next to them in {bundle}.\n"
    "• libmpv: replace {mpv} with your build (configured without GPL-only parts to keep the LGPL).\n"
    "Then start the app again. The exact sources of the versions we ship are linked from each "
    "component (Exact source), and our build scripts are published with every release."
)


def component_label(c: dict) -> str:
    return f"{c.get('name', '?')}  {c.get('version', '')}  —  {c.get('license', '')}".strip()


def matches(c: dict, query: str) -> bool:
    """Case-insensitive substring over name, version, licence and kind."""
    q = query.strip().casefold()
    if not q:
        return True
    hay = " ".join(str(c.get(k, "")) for k in ("name", "version", "license", "kind")).casefold()
    return q in hay


def is_web_url(url: str) -> bool:
    return isinstance(url, str) and url.startswith(("https://", "http://"))


def libmpv_name() -> str:
    import sys
    if sys.platform == "win32":
        return "libmpv-2.dll"
    if sys.platform == "darwin":
        return "libmpv.2.dylib"
    return "libmpv.so.2"


class AboutDialog(QDialog):
    def __init__(self, parent: Optional[QWidget] = None, licence_dir: Optional[Path] = None,
                 open_url=None, open_folder=None):
        super().__init__(parent)
        self.setWindowTitle(TITLE)
        self.setModal(True)
        self.resize(900, 680)
        self.setObjectName("AboutDialog")
        self.setStyleSheet(f"#AboutDialog {{ background: {C('bg.surface')}; }}")
        self._open_url = open_url or (lambda url: QDesktopServices.openUrl(QUrl(url)))
        self._open_folder = open_folder or self._default_open_folder
        self.licence_dir = Path(licence_dir) if licence_dir else licences.licences_dir()
        notices = licences.load_notices(self.licence_dir)
        self.components: List[dict] = list(notices["components"]) if notices else []

        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 16, 20, 16)
        lay.setSpacing(10)
        head = QHBoxLayout()
        self.app_line = W.label(f"{APP_NAME} {__version__}", tokens.TYPE_SIZE["dialog_title"], 700)
        head.addWidget(self.app_line)
        head.addStretch(1)
        self.count = W.label("", tokens.TYPE_SIZE["meta"], 400, "text.secondary", mono=True)
        head.addWidget(self.count)
        lay.addLayout(head)
        self.copyright = W.label(f"© 2026 {COPYRIGHT_HOLDER}. All rights reserved.", tokens.TYPE_SIZE["body"], 400,
                                 "text.secondary")
        lay.addWidget(self.copyright)
        intro = W.label(INTRO, tokens.TYPE_SIZE["body"], 400, "text.secondary")
        intro.setWordWrap(True)
        lay.addWidget(intro)

        self.missing = W.label(MISSING.format(dir=self.licence_dir, hint=licences.GENERATE_HINT),
                               tokens.TYPE_SIZE["body"], 400, "status.error.fg")
        self.missing.setWordWrap(True)
        self.missing.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        lay.addWidget(self.missing)

        split = QSplitter(Qt.Orientation.Horizontal)
        split.setChildrenCollapsible(False)
        left = QWidget()
        lv = QVBoxLayout(left)
        lv.setContentsMargins(0, 0, 0, 0)
        lv.setSpacing(8)
        self.search = QLineEdit()
        self.search.setPlaceholderText(SEARCH)
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self._filter)
        lv.addWidget(self.search)
        self.list = QListWidget()
        self.list.setFont(fonts.ui_font(tokens.TYPE_SIZE["body"]))
        self.list.setStyleSheet(f"QListWidget {{ background: {C('bg.input')}; border: 1px solid {C('border.default')};"
                                f" border-radius: {tokens.RADIUS['control']}px; color: {C('text.primary')}; }}"
                                f"QListWidget::item {{ padding: 5px 8px; }}"
                                f"QListWidget::item:selected {{ background: {C('accent.soft.bg')};"
                                f" color: {C('accent.soft.fg')}; }}")
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.list.currentItemChanged.connect(lambda cur, _prev: self._show(cur))
        lv.addWidget(self.list, 1)
        split.addWidget(left)

        right = QWidget()
        rv = QVBoxLayout(right)
        rv.setContentsMargins(0, 0, 0, 0)
        rv.setSpacing(8)
        self.heading = W.label("", tokens.TYPE_SIZE["list"], 600)
        rv.addWidget(self.heading)
        self.details = W.label("", tokens.TYPE_SIZE["meta"], 400, "text.secondary")
        self.details.setWordWrap(True)
        self.details.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        rv.addWidget(self.details)
        self.text = QTextBrowser()
        self.text.setOpenExternalLinks(False)
        self.text.setFont(fonts.mono_font(tokens.TYPE_SIZE["meta"]))
        self.text.setStyleSheet(f"QTextBrowser {{ background: {C('bg.input')}; border: 1px solid {C('border.default')};"
                                f" border-radius: {tokens.RADIUS['control']}px; color: {C('text.icon')};"
                                f" padding: 8px 10px; }}")
        rv.addWidget(self.text, 1)
        buttons = QHBoxLayout()
        buttons.setSpacing(8)
        self.upstream = W.secondary_button(UPSTREAM)
        self.upstream.clicked.connect(lambda: self._open(self.current, "homepage"))
        self.source = W.secondary_button(SOURCE)
        self.source.clicked.connect(lambda: self._open(self.current, "source_url"))
        self.folder = W.ghost_button(FOLDER)
        self.folder.clicked.connect(lambda: self._open_folder(self.licence_dir))
        for b in (self.upstream, self.source):
            buttons.addWidget(b)
        buttons.addStretch(1)
        buttons.addWidget(self.folder)
        rv.addLayout(buttons)
        split.addWidget(right)
        split.setSizes([300, 560])
        lay.addWidget(split, 1)

        box = QFrame()
        box.setObjectName("ReplaceBox")
        box.setStyleSheet(f"#ReplaceBox {{ border: 1px solid {C('border.default')}; border-radius:"
                          f" {tokens.RADIUS['control']}px; background: {C('bg.panel')}; }}")
        bv = QVBoxLayout(box)
        bv.setContentsMargins(12, 10, 12, 10)
        bv.setSpacing(4)
        bv.addWidget(W.label(REPLACE_TITLE, tokens.TYPE_SIZE["body"], 600))
        bundle = paths.BUNDLE_DIR if paths.IS_FROZEN else "the app folder"
        self.replace_text = W.label(REPLACE_TEXT.format(bundle=bundle, mpv=libmpv_name()),
                                    tokens.TYPE_SIZE["meta"], 400, "text.secondary")
        self.replace_text.setWordWrap(True)
        self.replace_text.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        bv.addWidget(self.replace_text)
        lay.addWidget(box)

        footer = QHBoxLayout()
        footer.addStretch(1)
        self.close_button = W.primary_button("បិទ (Close)")
        self.close_button.clicked.connect(self.accept)
        footer.addWidget(self.close_button)
        lay.addLayout(footer)

        self.current: Optional[dict] = None
        self.missing.setVisible(not self.components)
        split.setVisible(bool(self.components))
        self._filter("")

    # ------------------------------------------------------------------
    def visible_components(self) -> List[dict]:
        return [self.list.item(i).data(Qt.ItemDataRole.UserRole) for i in range(self.list.count())]

    def select(self, name: str) -> bool:
        for i in range(self.list.count()):
            if self.list.item(i).data(Qt.ItemDataRole.UserRole).get("name") == name:
                self.list.setCurrentRow(i)
                return True
        return False

    def _filter(self, query: str) -> None:
        keep = self.current
        self.list.blockSignals(True)
        self.list.clear()
        shown = [c for c in self.components if matches(c, query)]
        for c in shown:
            item = QListWidgetItem(component_label(c))
            item.setData(Qt.ItemDataRole.UserRole, c)
            item.setToolTip(c.get("notes") or component_label(c))
            self.list.addItem(item)
        self.list.blockSignals(False)
        total = len(self.components)
        self.count.setText(f"{len(shown)}/{total} components" if query.strip() else f"{total} components")
        row = shown.index(keep) if keep in shown else 0
        if shown:
            self.list.setCurrentRow(row)
            self._show(self.list.item(row))
        else:
            self._show(None)

    def _show(self, item: Optional[QListWidgetItem]) -> None:
        c = item.data(Qt.ItemDataRole.UserRole) if item is not None else None
        self.current = c
        if c is None:
            self.heading.setText("")
            self.details.setText("")
            self.text.setPlainText("")
        else:
            self.heading.setText(f"{c.get('name', '?')} {c.get('version', '')}".strip())
            lines = [f"Licence: {c.get('license', '')}"]
            for key in ("copyright", "notes"):
                if c.get(key):
                    lines.append(c[key])
            self.details.setText("\n".join(lines))
            text = licences.read_component_text(c, self.licence_dir) or NO_TEXT
            if c.get("build_configuration"):
                text += "\n\n--- build configuration ---\n" + c["build_configuration"]
            self.text.setPlainText(text)
        self.upstream.setEnabled(bool(c) and is_web_url(c.get("homepage", "")))
        self.source.setEnabled(bool(c) and is_web_url(c.get("source_url", "")))

    def _open(self, c: Optional[dict], key: str) -> None:
        url = (c or {}).get(key, "")
        if is_web_url(url):
            self._open_url(url)

    @staticmethod
    def _default_open_folder(path) -> None:
        from src.utils.platform_utils import open_path
        open_path(path)


def show_about(parent: Optional[QWidget] = None, licence_dir: Optional[Path] = None) -> AboutDialog:
    dlg = AboutDialog(parent, licence_dir)
    dlg.open()
    return dlg

