"""The Home window's guide (P6a-4; the CTk Guide tab): how to make a video, in steps, with a button
to the page each part is about, and every keyboard shortcut.

Text inside «» names a button or tab exactly as the app shows it (tests/test_qt_guide.py checks
this). The shortcuts come from the registry that binds them, so neither list can go out of date.
"""
from dataclasses import dataclass
from typing import List, Optional, Sequence, Tuple

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QFrame, QGridLayout, QHBoxLayout, QScrollArea, QVBoxLayout, QWidget

from src.ui_qt import shortcuts
from src.ui_qt import widgets as W
from src.ui_qt.dialogs.shortcuts_overlay import ShortcutRow
from src.ui_qt.theme import icons, tokens

C = tokens.color
MARGIN = 24
MAX_W = 960
TITLE = "មគ្គុទ្ទេសក៍ (Guide)"
SUBTITLE = "ពីវីដេអូថតអេក្រង់ ទៅជាវីដេអូអត្ថាធិប្បាយភាសាខ្មែរ។"
SHORTCUTS_TITLE = "ផ្លូវកាត់ក្តារចុច (Shortcuts)"
SHORTCUTS_NOTE = "ក្នុង Editor ចុច ? ដើម្បីមើលបញ្ជីនេះ។ ផ្លូវកាត់អក្សរទោលមិនដំណើរការទេ ពេលកំពុងវាយអក្សរ។"
HOME_GROUP = "ទំព័រដើម (Home)"
API, NEW = "api", "new"                      # targets that are not a page of Home
KHMER_DIGITS = "០១២៣៤៥៦៧៨៩"


@dataclass(frozen=True)
class Topic:
    icon: str
    title: str
    steps: Tuple[str, ...]
    button: str
    target: str                              # API, NEW or a page of the Home window


TOPICS: Tuple[Topic, ...] = (
    Topic("settings", "រៀបចំ API Key ជាលើកដំបូង", (
        "បើក «ការកំណត់ (Settings)» រួចជ្រើស «API Keys && VoxCPM»។",
        "បញ្ចូល Gemini API Key (យកពី Google AI Studio)។ Gemini មើលវីដេអូ ហើយសរសេរស្គ្រីប។",
        "អាចបន្ថែម Groq API Key ដែលត្រូវប្រើជំនួស ពេល Gemini មិនដំណើរការ។",
        "ចុច «សាកល្បង» ដើម្បីពិនិត្យ Key រួចចុច «រក្សាទុក API Keys (Save)»។",
    ), "បើក API Keys", API),
    Topic("ai", "បង្កើតវីដេអូ", (
        "ចុច «គម្រោងថ្មី (New)» រួចនាំចូលវីដេអូក្នុងផ្ទាំង «មេឌៀ»។ ក៏អាចអូសវីដេអូដាក់លើទំព័រដើមបានដែរ។",
        "ក្នុងផ្ទាំង «សំឡេង» ជ្រើសសំឡេងអ្នកអាន។",
        "ក្នុងផ្ទាំង «AI» សរសេរគោលបំណងវីដេអូ ជ្រើសទម្រង់សំឡេង រួចចុច «បង្កើតស្គ្រីប AI (Generate Script)»។ "
        "ឃ្លា និងសំឡេងបង្កើតម្តងមួយៗលើ Timeline។",
        "កែឃ្លាក្នុងផ្ទាំង «ស្គ្រីប»។ បើឃ្លាខ្លះត្រូវការសំឡេងថ្មី ចុច «ផលិតទាំងអស់ (Generate all)»។",
    ), "គម្រោងថ្មី", NEW),
    Topic("subtitle", "អក្សររត់ និងនាំចេញ", (
        "ក្នុងផ្ទាំង «អក្សររត់» ជ្រើសរចនាបថគំរូ។ អូសអក្សររត់លើ Preview ដើម្បីប្តូរទីតាំង។",
        "បិទ «ដុតអក្សររត់ចូលវីដេអូ (Burn subtitles)» បើមិនចង់ឱ្យអក្សរនៅក្នុងវីដេអូ។ "
        "«នាំចេញ .SRT (Export)» រក្សាទុកអក្សររត់ជាឯកសារដាច់ដោយឡែក។",
        "ក្នុងផ្ទាំង «នាំចេញ» ជ្រើសខ្នាតអេក្រង់ និងគុណភាព រួចចុច «នាំចេញវីដេអូ MP4 (Export)»។",
        "គម្រោងរក្សាទុកដោយស្វ័យប្រវត្តិ។ បើកវាវិញពី «គម្រោង (Projects)»។",
    ), "មើលគម្រោង", "library"),
    Topic("voice", "ប្រើសំឡេង Clone", (
        "ដំឡើង VoxCPM Engine ក្នុង «ការកំណត់ (Settings)» ដោយចុច «ដំឡើង VoxCPM (Install)»។",
        "ក្នុង «សំឡេង Clone (Voices)» ចុច «+ បន្ថែមសំឡេង (Add)» "
        "រួចជ្រើសសំឡេងច្បាស់ ៥ ទៅ ២០ វិនាទី គ្មានភ្លេង ឬសំឡេងរំខាន។",
        "ចុច «បង្កើត && ស្តាប់» ដើម្បីសាកសំឡេង។ «ប្រើក្នុងគម្រោងថ្មី» ធ្វើឱ្យវាជាសំឡេងរបស់គម្រោងថ្មីៗ។",
        "សម្រាប់គម្រោងដែលមានស្រាប់ ជ្រើសវានៅផ្ទាំង «សំឡេង» ក្រោម «សំឡេង Clone»។",
    ), "បើកសំឡេង Clone", "voices"),
)


def plain(text: str) -> str:
    """Topics write button names as the buttons do ("&&"); a label shows a single "&"."""
    return text.replace("&&", "&")


def khmer_number(n: int) -> str:
    return "".join(KHMER_DIGITS[int(d)] for d in str(n))


class GuideCard(QFrame):
    def __init__(self, icon: str, title: str, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setObjectName("GuideCard")
        self._icon_name = icon
        self.icon = W.label("")
        self.icon.setFixedSize(20, 20)
        self.title = W.label(title, tokens.TYPE_SIZE["inspector"], 700)
        self.title.setObjectName("GuideCardTitle")
        self.head = W.hbox(self.icon, self.title, None, spacing=10)
        self.body = QVBoxLayout(self)
        self.body.setContentsMargins(20, 16, 20, 18)
        self.body.setSpacing(10)
        self.body.addLayout(self.head)
        self.retheme()

    def retheme(self) -> None:
        self.icon.setPixmap(icons.pixmap(self._icon_name, C("accent.link"), 18))
        self.setStyleSheet(f"#GuideCard {{ background: {C('bg.surface')}; border: 1px solid {C('border.default')};"
                           f" border-radius: {tokens.RADIUS['card']}px; }}"
                           f"#GuideCardTitle {{ font-size: {tokens.TYPE_SIZE['inspector']}px; }}")


class TopicCard(GuideCard):
    chosen = Signal(str)

    def __init__(self, topic: Topic, parent: Optional[QWidget] = None):
        super().__init__(topic.icon, topic.title, parent)
        self.topic = topic
        self.button = W.secondary_button(topic.button, height=30)
        self.button.clicked.connect(lambda: self.chosen.emit(topic.target))
        self.head.addWidget(self.button)
        for i, text in enumerate(topic.steps, start=1):
            number = W.label(khmer_number(i), tokens.TYPE_SIZE["body"], 700, "accent.link")
            number.setFixedWidth(20)
            step = W.label(plain(text), tokens.TYPE_SIZE["body"], 400, "text.secondary")
            step.setWordWrap(True)
            row = QHBoxLayout()
            row.setSpacing(10)
            row.addWidget(number, 0, Qt.AlignmentFlag.AlignTop)
            row.addWidget(step, 1, Qt.AlignmentFlag.AlignTop)
            self.body.addLayout(row)


def shortcut_groups(home: Sequence[shortcuts.Shortcut]) -> List[Tuple[str, List[shortcuts.Shortcut]]]:
    """Home's shortcuts, then every shortcut of the editor (the overlay leaves some out)."""
    return [(HOME_GROUP, list(home))] + [(title, [s for s in shortcuts.REGISTRY if s.group == key])
                                         for key, title in shortcuts.GROUPS]


class ShortcutsGuide(GuideCard):
    def __init__(self, home: Sequence[shortcuts.Shortcut], parent: Optional[QWidget] = None):
        super().__init__("keyboard", SHORTCUTS_TITLE, parent)
        note = W.label(SHORTCUTS_NOTE, tokens.TYPE_SIZE["body"], 400, "text.secondary")
        note.setWordWrap(True)
        self.body.addWidget(note)
        self.rows: List[ShortcutRow] = []
        # Two columns, each filled from the top: the shorter one takes the next group.
        columns, heights = [QVBoxLayout(), QVBoxLayout()], [0, 0]
        for title, items in shortcut_groups(home):
            i = heights.index(min(heights))
            if heights[i]:
                columns[i].addSpacing(14)
            columns[i].addWidget(W.label(title, tokens.TYPE_SIZE["meta"], 700, "text.secondary"))
            for s in items:
                row = ShortcutRow(s)
                self.rows.append(row)
                columns[i].addWidget(row)
            heights[i] += len(items) + 2
        grid = QGridLayout()
        grid.setHorizontalSpacing(40)
        for i, col in enumerate(columns):
            col.setSpacing(4)
            col.addStretch(1)
            grid.addLayout(col, 0, i)
            grid.setColumnStretch(i, 1)
        self.body.addLayout(grid)


class GuidePage(QWidget):
    targetRequested = Signal(str)

    def __init__(self, home_shortcuts: Sequence[shortcuts.Shortcut] = (), parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setObjectName("GuidePage")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        title = W.label(TITLE, tokens.TYPE_SIZE["success_title"], 700)
        title.setObjectName("PageTitle")
        lay.addLayout(W.hbox(title, W.label(SUBTITLE, tokens.TYPE_SIZE["body"], 400, "text.secondary"), None,
                             spacing=12, margins=(MARGIN, 20, MARGIN, 12)))
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        self.scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }")
        body = QWidget()
        body.setObjectName("GuideBody")
        body.setStyleSheet("#GuideBody { background: transparent; }")
        outer = QHBoxLayout(body)
        outer.setContentsMargins(MARGIN, 4, MARGIN, MARGIN)
        column = QWidget()
        column.setMaximumWidth(MAX_W)
        outer.addWidget(column, 1)
        outer.addStretch(0)
        cards = QVBoxLayout(column)
        cards.setContentsMargins(0, 0, 0, 0)
        cards.setSpacing(12)
        self.cards: List[TopicCard] = []
        for topic in TOPICS:
            card = TopicCard(topic)
            card.chosen.connect(self.targetRequested)
            self.cards.append(card)
            cards.addWidget(card)
        self.shortcuts = ShortcutsGuide(home_shortcuts)
        cards.addWidget(self.shortcuts)
        cards.addStretch(1)
        self.scroll.setWidget(body)
        lay.addWidget(self.scroll, 1)
        self.retheme()

    def retheme(self) -> None:
        self.setStyleSheet(f"#PageTitle {{ font-size: {tokens.TYPE_SIZE['success_title']}px; }}")
