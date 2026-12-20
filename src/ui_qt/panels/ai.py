"""AI Script panel (left rail 'ai' tab): Video Goal + quick chips, Narration Tone selector
with all presets (including Sharing & Tips), and AI Script Generation trigger."""
from typing import Optional

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from src.core.constants import NARRATION_STYLES
from src.core.timeline import Project
from src.ui_qt import widgets as W
from src.ui_qt.panels.generation_card import GenerationProgressCard
from src.ui_qt.khmer_text import KhmerTextEdit
from src.ui_qt.panels.base import Panel
from src.ui_qt.theme import fonts, tokens
from src.utils.script_utils import get_tone_preset

C = tokens.color

GOAL_CHIPS = (
    (
        "បង្រៀន Step-by-Step",
        "បង្រៀនរបៀបប្រើប្រាស់ជំហានម្តងៗឱ្យច្បាស់លាស់ និងងាយយល់សម្រាប់អ្នកចាប់ផ្តើមដំបូង។",
        "បង្រៀន / អប់រំ (Educational & Step-by-Step)",
    ),
    (
        "ចែករំលែក / គន្លឹះ",
        "ចែករំលែកបទពិសោធន៍ និងគន្លឹះល្អៗដែលមានប្រយោជន៍សម្រាប់ការងារប្រចាំថ្ងៃ។",
        "ចែករំលែក / ចំណេះដឹង (Sharing & Tips)",
    ),
    (
        "សម្រាយរឿង",
        "សម្រាយសាច់រឿងឱ្យមានភាពទាក់ទាញ ជក់ចិត្ត និងមានអារម្មណ៍តាមសាច់រឿង។",
        "សម្រាយរឿង / និទាន (Storytelling & Dramatic)",
    ),
    (
        "Review ផលិតផល",
        "ណែនាំលក្ខណៈពិសេស ចំណុចខ្លាំង និងអត្ថប្រយោជន៍សំខាន់ៗនៃផលិតផល ឬសេវាកម្ម។",
        "ផ្សព្វផ្សាយ / ទាក់ទាញ (Marketing & Engaging)",
    ),
    (
        "ផ្លូវការ / ព័ត៌មាន",
        "រាយការណ៍ និងបង្ហាញព័ត៌មានសំខាន់ៗដោយភាពច្បាស់លាស់ ត្រឹមត្រូវ និងផ្លូវការ។",
        "ធម្មជាតិ / ផ្លូវការ (Formal & Professional)",
    ),
    (
        "សប្បាយ / កំប្លែង",
        "អត្ថាធិប្បាយបែបសប្បាយរីករាយ រស់រវើក ទាក់ទាញអ្នកមើលតាំងពីវិនាទីដំបូង។",
        "សប្បាយរីករាយ / កំប្លែង (Fun & Energetic)",
    ),
)

_COMBO_QSS = (
    f"QComboBox {{ background: {C('bg.input')}; color: {C('text.primary')};"
    f" border: 1px solid {C('border.default')}; border-radius: {tokens.RADIUS['control']}px;"
    f" padding: 6px 10px; min-height: 22px; }}"
    f"QComboBox:hover {{ border-color: {C('border.strong')}; }}"
    f"QComboBox:focus {{ border-color: {C('accent')}; }}"
    f"QComboBox::drop-down {{ border: none; width: 22px; }}"
    f"QComboBox QAbstractItemView {{ background: {C('bg.surface')}; color: {C('text.primary')};"
    f" border: 1px solid {C('border.default')}; selection-background-color: {C('accent.soft.bg')};"
    f" selection-color: {C('text.primary')}; outline: none; }}"
)

_CHIP_QSS = (
    f"QPushButton {{ background: {C('bg.input')}; color: {C('text.secondary')};"
    f" border: 1px solid {C('border.default')}; border-radius: {tokens.RADIUS['control']}px;"
    f" padding: 5px 8px; text-align: center; }}"
    f"QPushButton:hover {{ background: {C('bg.hover')}; color: {C('text.primary')};"
    f" border-color: {C('accent')}; }}"
)


class AiPanel(Panel):
    goalChanged = Signal(str)
    toneChanged = Signal(str)
    previewPlanRequested = Signal(str, str)   # (goal, tone) -> Stage 1 Pre-Parser preview
    generateRequested = Signal(str, str)      # (goal, tone)
    cancelRequested = Signal()

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__("AI ស្គ្រីប", "0 ឃ្លា", parent)
        self._syncing = False
        self._busy = False

        outer = QVBoxLayout(self.body)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        self.scroll = QScrollArea()
        scroll = self.scroll
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }")
        content = QWidget()
        content.setObjectName("ScrollBody")
        content.setStyleSheet("#ScrollBody { background: transparent; }")
        lay = QVBoxLayout(content)
        lay.setContentsMargins(16, 14, 16, 16)
        lay.setSpacing(10)

        # 1. Video Goal section
        lay.addWidget(W.label("គោលបំណងនៃវីដេអូ (Video Goal)", tokens.TYPE_SIZE["meta"], 600, "text.secondary"))

        chip_grid = QGridLayout()
        chip_grid.setContentsMargins(0, 0, 0, 0)
        chip_grid.setSpacing(6)
        self.chip_buttons: list[QPushButton] = []
        for idx, (label_text, prompt_text, tone_name) in enumerate(GOAL_CHIPS):
            btn = QPushButton(label_text)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setFont(fonts.ui_font(tokens.TYPE_SIZE["meta"], 500))
            btn.setStyleSheet(_CHIP_QSS)
            btn.clicked.connect(
                lambda _checked=False, p=prompt_text, t=tone_name: self._apply_chip(p, t)
            )
            chip_grid.addWidget(btn, idx // 2, idx % 2)
            self.chip_buttons.append(btn)
        lay.addLayout(chip_grid)

        self.goal_edit = KhmerTextEdit("", px=tokens.TYPE_SIZE["body"])
        self.goal_edit.setPlaceholderText("សរសេរគោលបំណងវីដេអូ ឬប្រធានបទដែលចង់ឱ្យ AI អត្ថាធិប្បាយ...")
        self.goal_edit.setMinimumHeight(68)
        self.goal_edit.setMaximumHeight(98)
        self.goal_edit.edited.connect(self._on_goal_edited)
        lay.addWidget(self.goal_edit)

        # Smart Prompt toggle + Preview Plan trigger (2-Stage Prompt Understanding)
        smart_bar = QHBoxLayout()
        smart_bar.setContentsMargins(0, 0, 0, 0)
        smart_bar.setSpacing(6)
        self.smart_prompt_chk = QCheckBox("Smart AI កែអក្ខរាវិរុទ្ធ && លំដាប់")
        self.smart_prompt_chk.setChecked(True)
        self.smart_prompt_chk.setCursor(Qt.CursorShape.PointingHandCursor)
        self.smart_prompt_chk.setFont(fonts.ui_font(tokens.TYPE_SIZE["meta"], 600))
        self.smart_prompt_chk.setToolTip(
            "កែពាក្យខុសអក្ខរាវិរុទ្ធខ្មែរ, លុបឃ្លាស្ទួន និងរៀបលំដាប់ (ដំបូង → បន្ទាប់ → ចប់) ស្វ័យប្រវត្តិមុនបង្កើតស្គ្រីប"
        )
        smart_bar.addWidget(self.smart_prompt_chk, 1)

        self.preview_plan_btn = W.ghost_button("ពិនិត្យលំដាប់", height=24)
        self.preview_plan_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.preview_plan_btn.setFont(fonts.ui_font(11, 600))
        self.preview_plan_btn.setToolTip("សាកល្បងមើលថា AI យល់ និងរៀបលំដាប់ Prompt របស់បងយ៉ាងដូចម្តេចមុនពេល Generate")
        self.preview_plan_btn.clicked.connect(self._on_preview_plan_clicked)
        smart_bar.addWidget(self.preview_plan_btn)
        lay.addLayout(smart_bar)

        # Stage-2 Live Preview Card showing cleaned/ordered steps
        self.smart_card = QFrame()
        self.smart_card.setObjectName("SmartPromptCard")
        sc_lay = QVBoxLayout(self.smart_card)
        sc_lay.setContentsMargins(10, 8, 10, 8)
        sc_lay.setSpacing(5)
        self.smart_card_title = W.label("AI យល់លំដាប់ Prompt រួចរាល់", tokens.TYPE_SIZE["meta"], 700, "accent.link")
        sc_lay.addWidget(self.smart_card_title)
        self.smart_fixes_lbl = W.label("", 11, 500, "status.ready.fg")
        self.smart_fixes_lbl.setWordWrap(True)
        sc_lay.addWidget(self.smart_fixes_lbl)
        self.smart_steps_lay = QVBoxLayout()
        self.smart_steps_lay.setContentsMargins(0, 2, 0, 0)
        self.smart_steps_lay.setSpacing(4)
        sc_lay.addLayout(self.smart_steps_lay)
        self.smart_step_labels: list[QLabel] = []
        self.smart_card.hide()
        self._style_smart_card()
        lay.addWidget(self.smart_card)

        # Progressive generation (editor-02): Analyze / Script / Voices with Stop
        self.gen_card = GenerationProgressCard()
        self.gen_card.stopRequested.connect(self.cancelRequested)
        self.gen_card.hide()
        lay.addWidget(self.gen_card)

        lay.addWidget(W.divider(False))

        # 2. Narration Tone section
        lay.addWidget(W.label("ទម្រង់សំឡេង (Narration Tone)", tokens.TYPE_SIZE["meta"], 600, "text.secondary"))

        self.tone_combo = QComboBox()
        self.tone_combo.setFont(fonts.ui_font(tokens.TYPE_SIZE["body"]))
        self.tone_combo.setStyleSheet(_COMBO_QSS)
        for style in NARRATION_STYLES:
            self.tone_combo.addItem(style, style)
        self.tone_combo.currentTextChanged.connect(self._on_tone_changed)
        lay.addWidget(self.tone_combo)

        self.tone_hint = W.label("", tokens.TYPE_SIZE["meta"], 400, "text.secondary")
        self.tone_hint.setWordWrap(True)
        lay.addWidget(self.tone_hint)
        lay.addStretch(1)

        scroll.setWidget(content)
        outer.addWidget(scroll, 1)

        # 3. Pinned footer with Generate button & status (always visible without scrolling)
        outer.addWidget(W.divider(False))
        footer = QWidget()
        footer.setObjectName("PanelFooter")
        footer.setStyleSheet("#PanelFooter { background: transparent; }")
        foot_lay = QVBoxLayout(footer)
        foot_lay.setContentsMargins(16, 10, 16, 12)
        foot_lay.setSpacing(6)

        btn_row = QHBoxLayout()
        btn_row.setContentsMargins(0, 0, 0, 0)
        btn_row.setSpacing(6)
        self.generate_btn = W.primary_button("បង្កើតស្គ្រីប AI (Generate Script)", height=36)
        self.generate_btn.clicked.connect(self._on_generate_clicked)
        btn_row.addWidget(self.generate_btn, 1)

        self.cancel_btn = QPushButton("បោះបង់")
        self.cancel_btn.setFixedHeight(36)
        self.cancel_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.cancel_btn.setStyleSheet(
            f"QPushButton {{ background: {C('toast.error.bg')}; color: {C('danger.fg')};"
            f" border: 1px solid {C('danger.border')}; border-radius: {tokens.RADIUS['control']}px;"
            f" padding: 0 12px; font-weight: 600; }}"
            f"QPushButton:hover {{ background: {C('danger.hover.bg')}; border-color: {C('danger.hover.border')}; }}"
        )
        self.cancel_btn.clicked.connect(self.cancelRequested)
        self.cancel_btn.hide()
        btn_row.addWidget(self.cancel_btn)
        foot_lay.addLayout(btn_row)

        self.prog_wrap = QWidget()
        self.prog_wrap.setObjectName("AiProgWrap")
        self.prog_wrap.setStyleSheet("#AiProgWrap { background: transparent; }")
        pw_lay = QHBoxLayout(self.prog_wrap)
        pw_lay.setContentsMargins(0, 2, 0, 0)
        pw_lay.setSpacing(8)
        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.progress_bar.setFixedHeight(6)
        self.progress_bar.setTextVisible(False)
        pw_lay.addWidget(self.progress_bar, 1)
        self.progress_pct = W.label("0%", tokens.TYPE_SIZE["meta"], 700, "accent.link", mono=True)
        self.progress_pct.setFixedWidth(38)
        self.progress_pct.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        pw_lay.addWidget(self.progress_pct)
        self.prog_wrap.hide()
        foot_lay.addWidget(self.prog_wrap)

        self.status_label = W.label(
            "កំណត់គោលបំណង និងទម្រង់សំឡេង រួចចុចបង្កើតស្គ្រីប។",
            tokens.TYPE_SIZE["meta"],
            400,
            "text.secondary",
        )
        self.status_label.setWordWrap(True)
        foot_lay.addWidget(self.status_label)
        outer.addWidget(footer)

        self._refresh_tone_hint(self.tone_combo.currentText())

    # getters ----------------------------------------------------------
    def current_goal(self) -> str:
        return self.goal_edit.text().strip()

    def current_tone(self) -> str:
        return self.tone_combo.currentText() or NARRATION_STYLES[0]

    def is_smart_prompt_enabled(self) -> bool:
        return bool(self.smart_prompt_chk.isChecked())

    def _style_smart_card(self) -> None:
        self.smart_card.setStyleSheet(
            f"#SmartPromptCard {{ background: {C('accent.soft.bg')};"
            f" border: 1px solid {C('accent')}; border-radius: {tokens.RADIUS['card']}px; }}"
        )

    def set_smart_plan(self, plan: Optional[dict]) -> None:
        """Display the Stage-1 cleaned & ordered Prompt steps inside the Preview Card."""
        while self.smart_steps_lay.count():
            item = self.smart_steps_lay.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()
        self.smart_step_labels.clear()

        if not isinstance(plan, dict) or not plan.get("sequence_steps"):
            self.smart_card.hide()
            return

        fixes = [str(f).strip() for f in (plan.get("detected_fixes") or []) if str(f).strip()]
        self.smart_fixes_lbl.setText("កែសម្រួល៖ " + " · ".join(fixes) if fixes else "រៀបលំដាប់ ១-២-៣ រួចរាល់")
        for st in plan["sequence_steps"][:4]:
            order = st.get("order", "")
            phase = str(st.get("phase") or "").strip()
            s_tc = str(st.get("start") or "00:00").strip()
            e_tc = str(st.get("end") or "").strip()
            instr = str(st.get("instruction") or "").strip()
            tc_span = f"{s_tc}–{e_tc}" if e_tc else s_tc
            lbl = W.label(f"{order}. {phase} [{tc_span}]: {instr}", 11, 500, "text.primary")
            lbl.setWordWrap(True)
            self.smart_steps_lay.addWidget(lbl)
            self.smart_step_labels.append(lbl)
        self.smart_card.show()
        QTimer.singleShot(0, lambda: self.scroll.ensureWidgetVisible(self.smart_card, 0, 12))

    def clear_smart_plan(self) -> None:
        self.set_smart_plan(None)

    # model -> UI ------------------------------------------------------
    def update_project(self, p: Project) -> None:
        self.header.set_meta(f"{len(p.segments)} ឃ្លា")
        gen = p.generation or {}
        goal = str(gen.get("goal") or "")
        tone = str(gen.get("tone") or NARRATION_STYLES[0])
        self._syncing = True
        try:
            if self.goal_edit.text() != goal:
                self.goal_edit.set_text(goal)
            idx = self.tone_combo.findText(tone)
            if idx >= 0 and self.tone_combo.currentIndex() != idx:
                self.tone_combo.setCurrentIndex(idx)
            self._refresh_tone_hint(self.current_tone())
        finally:
            self._syncing = False

    def set_busy(self, busy: bool, message: str = "") -> None:
        self._busy = busy
        self.generate_btn.setEnabled(not busy)
        self.cancel_btn.setVisible(busy)
        self.prog_wrap.setVisible(busy)
        if busy:
            self.set_progress(5)
        else:
            self.progress_bar.setValue(0)
            self.progress_pct.setText("0%")
        self.generate_btn.setText(
            "កំពុងបង្កើតស្គ្រីប AI..." if busy else "បង្កើតស្គ្រីប AI (Generate Script)"
        )
        if message:
            self.status_label.setText(message)

    # progressive generation (P3-1) -----------------------------------------
    def start_generation(self) -> None:
        """The progress card replaces the footer bar while a script is generated."""
        self.set_busy(True)
        self.cancel_btn.hide()
        self.prog_wrap.hide()
        self.gen_card.reset()
        self.gen_card.show()
        self.scroll.ensureWidgetVisible(self.gen_card)

    def show_generation(self, state: dict) -> None:
        self.gen_card.show_state(state)

    def end_generation(self, message: str = "") -> None:
        self.gen_card.hide()
        self.set_busy(False, message)

    def stopping(self) -> None:
        self.gen_card.stop.setEnabled(False)

    def set_progress(self, pct: int, message: str = "") -> None:
        if pct >= 0:
            v = max(0, min(100, int(pct)))
            self.progress_bar.setValue(v)
            self.progress_pct.setText(f"{v}%")
        if message:
            self.status_label.setText(message)

    # handlers ---------------------------------------------------------
    def _apply_chip(self, prompt_text: str, tone_name: str) -> None:
        self.goal_edit.set_text(prompt_text)
        self.goalChanged.emit(prompt_text)
        idx = self.tone_combo.findText(tone_name)
        if idx >= 0:
            self.tone_combo.setCurrentIndex(idx)

    def _on_goal_edited(self, text: str) -> None:
        if not self._syncing:
            self.goalChanged.emit(text)

    def _on_tone_changed(self, tone: str) -> None:
        self._refresh_tone_hint(tone)
        if not self._syncing:
            self.toneChanged.emit(tone)

    def _refresh_tone_hint(self, tone: str) -> None:
        preset = get_tone_preset(tone)
        hint = preset.get("hint_km") or ""
        rate = preset.get("rate_mult", 1.0)
        pitch = preset.get("pitch", "+0Hz")
        self.tone_hint.setText(f"{hint} ({rate:.2f}× · {pitch})" if hint else "")

    def _on_preview_plan_clicked(self) -> None:
        if self._busy:
            return
        self.previewPlanRequested.emit(self.current_goal(), self.current_tone())

    def _on_generate_clicked(self) -> None:
        if self._busy:
            return
        self.generateRequested.emit(self.current_goal(), self.current_tone())

    def retheme(self) -> None:
        self.gen_card.retheme()
        combo_qss = (
            f"QComboBox {{ background: {C('bg.input')}; color: {C('text.primary')};"
            f" border: 1px solid {C('border.default')}; border-radius: {tokens.RADIUS['control']}px;"
            f" padding: 6px 10px; min-height: 22px; }}"
            f"QComboBox:hover {{ border-color: {C('border.strong')}; }}"
            f"QComboBox:focus {{ border-color: {C('accent')}; }}"
            f"QComboBox::drop-down {{ border: none; width: 22px; }}"
            f"QComboBox QAbstractItemView {{ background: {C('bg.surface')}; color: {C('text.primary')};"
            f" border: 1px solid {C('border.default')}; selection-background-color: {C('accent.soft.bg')};"
            f" selection-color: {C('text.primary')}; outline: none; }}"
        )
        chip_qss = (
            f"QPushButton {{ background: {C('bg.input')}; color: {C('text.secondary')};"
            f" border: 1px solid {C('border.default')}; border-radius: {tokens.RADIUS['control']}px;"
            f" padding: 5px 8px; text-align: center; }}"
            f"QPushButton:hover {{ background: {C('bg.hover')}; color: {C('text.primary')};"
            f" border-color: {C('accent')}; }}"
        )
        self._style_smart_card()
        self.tone_combo.setStyleSheet(combo_qss)
        for btn in self.chip_buttons:
            btn.setStyleSheet(chip_qss)
        self.cancel_btn.setStyleSheet(
            f"QPushButton {{ background: {C('toast.error.bg')}; color: {C('danger.fg')};"
            f" border: 1px solid {C('danger.border')}; border-radius: {tokens.RADIUS['control']}px;"
            f" padding: 0 12px; font-weight: 600; }}"
            f"QPushButton:hover {{ background: {C('danger.hover.bg')}; border-color: {C('danger.hover.border')}; }}"
        )
