"""Script panel (left rail 'script' tab): view, add, edit, seek, and delete Khmer narration
segments synced directly with the Timeline VOICE & SUB lanes."""
from typing import Dict, Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QListWidget,
    QListWidgetItem,
    QVBoxLayout,
    QWidget,
)

from src.core import timecode
from src.core.timeline import Project
from src.ui_qt import widgets as W
from src.ui_qt.khmer_text import KhmerTextEdit
from src.ui_qt.panels.base import Panel
from src.ui_qt.theme import fonts, tokens

C = tokens.color


class ScriptPanel(Panel):
    segmentSelected = Signal(str, int)        # (segment_id, start_us)
    segmentTextChanged = Signal(str, str)     # (segment_id, new_text)
    addSegmentRequested = Signal()
    deleteSegmentRequested = Signal(str)      # segment_id
    previewSegmentRequested = Signal(str)     # segment_id

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__("ស្គ្រីប (Script)", "0 ឃ្លា", parent)
        self._syncing = False
        self._selected_id: Optional[str] = None
        self._start_by_id: Dict[str, int] = {}
        self._text_by_id: Dict[str, str] = {}

        lay = QVBoxLayout(self.body)
        lay.setContentsMargins(12, 12, 12, 12)
        lay.setSpacing(8)

        # Action row: + Add Segment | Delete
        top_row = QHBoxLayout()
        top_row.setContentsMargins(0, 0, 0, 0)
        top_row.setSpacing(6)
        self.add_btn = W.primary_button("+ បន្ថែមឃ្លា (Add)", height=30)
        self.add_btn.clicked.connect(self.addSegmentRequested)
        top_row.addWidget(self.add_btn, 1)

        self.del_btn = W.secondary_button("លុប", height=30)
        self.del_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.del_btn.setEnabled(False)
        self.del_btn.clicked.connect(self._on_delete)
        top_row.addWidget(self.del_btn)
        lay.addLayout(top_row)

        # Segment list
        self.list_widget = QListWidget()
        self.list_widget.setObjectName("ScriptList")
        self.list_widget.setFont(fonts.ui_font(tokens.TYPE_SIZE["body"]))
        self.list_widget.setStyleSheet(
            f"#ScriptList {{ background: {C('bg.input')}; color: {C('text.primary')};"
            f" border: 1px solid {C('border.default')}; border-radius: {tokens.RADIUS['card']}px;"
            f" padding: 4px; outline: none; }}"
            f"#ScriptList::item {{ padding: 7px 8px; border-radius: {tokens.RADIUS['control']}px; }}"
            f"#ScriptList::item:hover {{ background: {C('bg.hover')}; }}"
            f"#ScriptList::item:selected {{ background: {C('accent.soft.bg')}; color: {C('text.primary')}; }}"
        )
        self.list_widget.currentItemChanged.connect(self._on_item_changed)
        lay.addWidget(self.list_widget, 1)

        # Inline Khmer editor for the selected segment
        editor_box = QFrame()
        editor_box.setStyleSheet("background: transparent;")
        ed_lay = QVBoxLayout(editor_box)
        ed_lay.setContentsMargins(0, 4, 0, 0)
        ed_lay.setSpacing(6)

        hdr = QHBoxLayout()
        hdr.setContentsMargins(0, 0, 0, 0)
        self.edit_caption = W.label("កែអត្ថបទឃ្លាដែលបានជ្រើស", tokens.TYPE_SIZE["meta"], 600, "text.secondary")
        hdr.addWidget(self.edit_caption)
        hdr.addStretch(1)
        self.preview_btn = W.ghost_button("ស្តាប់ឃ្លានេះ", height=24)
        self.preview_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.preview_btn.setEnabled(False)
        self.preview_btn.clicked.connect(self._on_preview)
        hdr.addWidget(self.preview_btn)
        ed_lay.addLayout(hdr)

        self.text_edit = KhmerTextEdit("", px=tokens.TYPE_SIZE["body"])
        self.text_edit.setPlaceholderText("ជ្រើសរើសឃ្លាខាងលើ ឬចុច + បន្ថែមឃ្លា ដើម្បីកែអត្ថបទខ្មែរ...")
        self.text_edit.setMinimumHeight(86)
        self.text_edit.setMaximumHeight(130)
        self.text_edit.setEnabled(False)
        self.text_edit.edited.connect(self._on_text_edited)
        ed_lay.addWidget(self.text_edit)

        lay.addWidget(editor_box)

    def retheme(self) -> None:
        self.list_widget.setStyleSheet(
            f"#ScriptList {{ background: {C('bg.input')}; color: {C('text.primary')};"
            f" border: 1px solid {C('border.default')}; border-radius: {tokens.RADIUS['card']}px;"
            f" padding: 4px; outline: none; }}"
            f"#ScriptList::item {{ padding: 7px 8px; border-radius: {tokens.RADIUS['control']}px; }}"
            f"#ScriptList::item:hover {{ background: {C('bg.hover')}; }}"
            f"#ScriptList::item:selected {{ background: {C('accent.soft.bg')}; color: {C('text.primary')}; }}"
        )

    def update_project(self, p: Project) -> None:
        self.header.set_meta(f"{len(p.segments)} ឃ្លា")
        vc_by_seg = {vc.segment: vc for vc in p.timeline.voice.clips}
        self._start_by_id.clear()
        self._text_by_id.clear()

        prev_id = self._selected_id
        self._syncing = True
        try:
            self.list_widget.clear()
            selected_row = -1
            for idx, seg in enumerate(p.segments):
                vc = vc_by_seg.get(seg.id)
                start_us = vc.start_us if vc else 0
                self._start_by_id[seg.id] = start_us
                self._text_by_id[seg.id] = seg.text
                tc_str = timecode.format_cc(start_us)
                snippet = (seg.text or "(ទទេ)").replace("\n", " ")
                if len(snippet) > 46:
                    snippet = snippet[:46] + "…"
                item = QListWidgetItem(f"#{idx + 1}  [{tc_str}]  {snippet}")
                item.setData(Qt.ItemDataRole.UserRole, seg.id)
                self.list_widget.addItem(item)
                if seg.id == prev_id:
                    selected_row = idx

            if selected_row >= 0:
                self.list_widget.setCurrentRow(selected_row)
                self._sync_editor_to(prev_id)
            elif p.segments:
                self.list_widget.setCurrentRow(0)
                self._sync_editor_to(p.segments[0].id)
            else:
                self._selected_id = None
                self.text_edit.set_text("")
                self.text_edit.setEnabled(False)
                self.del_btn.setEnabled(False)
                self.preview_btn.setEnabled(False)
        finally:
            self._syncing = False

    def _sync_editor_to(self, seg_id: Optional[str]) -> None:
        self._selected_id = seg_id
        has_sel = seg_id is not None and seg_id in self._text_by_id
        self.text_edit.setEnabled(has_sel)
        self.del_btn.setEnabled(has_sel)
        self.preview_btn.setEnabled(has_sel)
        if has_sel:
            txt = self._text_by_id[seg_id]
            if self.text_edit.text() != txt:
                self.text_edit.set_text(txt)

    def _on_item_changed(self, cur: Optional[QListWidgetItem], _prev: Optional[QListWidgetItem]) -> None:
        if cur is None:
            self._sync_editor_to(None)
            return
        seg_id = cur.data(Qt.ItemDataRole.UserRole)
        self._sync_editor_to(seg_id)
        if not self._syncing and seg_id:
            self.segmentSelected.emit(seg_id, self._start_by_id.get(seg_id, 0))

    def _on_text_edited(self, text: str) -> None:
        if not self._syncing and self._selected_id:
            self._text_by_id[self._selected_id] = text
            self.segmentTextChanged.emit(self._selected_id, text)

    def _on_delete(self) -> None:
        if self._selected_id:
            self.deleteSegmentRequested.emit(self._selected_id)

    def _on_preview(self) -> None:
        if self._selected_id:
            self.previewSegmentRequested.emit(self._selected_id)
