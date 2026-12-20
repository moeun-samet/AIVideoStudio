"""
QSS and QPalette built from the tokens (plan 4.3, 4.4).

Widgets pick a variant with a dynamic property, e.g. `button.setProperty("variant",
"primary")`: primary / secondary / danger buttons, "tool" tool buttons. QSS has no
box-shadow or line-height: focus rings are drawn as a 2 px accent border, and Khmer line
height is set by the text widgets themselves (QTextBlockFormat).
"""
from string import Template

from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QApplication, QToolTip

from src.ui_qt.theme import fonts, tokens


_PARSED: dict = {}       # literal colour -> QColor; the timeline asks thousands of times a frame


def qcolor(name_or_value: str) -> QColor:
    """QColor from a token name or a literal "#RRGGBB" / "rgba(r,g,b,a)"."""
    value = name_or_value
    if not value.startswith(("#", "rgba(")):
        value = tokens.color(value)          # looked up each time: themes change tokens
    parsed = _PARSED.get(value)
    if parsed is None:
        if value.startswith("rgba("):
            r, g, b, a = [p.strip() for p in value[5:-1].split(",")]
            parsed = QColor(int(r), int(g), int(b), round(float(a) * 255))
        else:
            parsed = QColor(value)
        _PARSED[value] = parsed
    return QColor(parsed)                    # a copy: callers may change alpha


def _vars() -> dict:
    v = {k.replace(".", "_"): tokens.color(k) for k in tokens.COLORS}
    v.update({k.replace(".", "_"): tokens.color(k) for k in tokens.COMPONENT})
    for kind, parts in tokens.STATUS.items():
        for part in parts:
            v[f"status_{kind}_{part.replace('.', '_')}"] = tokens.color(f"status.{kind}.{part}")
    v["accent_on"] = tokens.accent_on_color()
    v.update(r_control=tokens.RADIUS["control"], r_card=tokens.RADIUS["card"],
             r_clip=tokens.RADIUS["clip"], body=tokens.TYPE_SIZE["body"],
             list=tokens.TYPE_SIZE["list"], meta=tokens.TYPE_SIZE["meta"])
    return v


QSS_TEMPLATE = Template("""
QWidget { color: $text_primary; font-size: ${body}px; }
QMainWindow, QDialog, QMessageBox, QStatusBar { background: $bg_app; font-family: "Inter", "Hanuman", "Kantumruy Pro", sans-serif; }
QMessageBox QLabel { color: $text_primary; font-family: "Inter", "Hanuman", "Kantumruy Pro", sans-serif; font-size: 13px; }
QToolTip { background: $bg_hover; color: $text_primary; border: 1px solid $toast_border;
           border-radius: ${r_control}px; padding: 4px 8px;
           font-family: "Inter", "Hanuman", "Kantumruy Pro", sans-serif; font-size: ${meta}px; }

QPushButton { min-height: 30px; max-height: 32px; padding: 0 12px; border-radius: ${r_control}px;
              font-size: ${body}px; }
QPushButton[variant="primary"] { background: $accent; color: $accent_on; border: 1px solid $accent;
                                 font-weight: 600; }
QPushButton[variant="primary"]:hover { background: $accent_hover; border-color: $accent_hover; }
QPushButton[variant="primary"]:focus { border: 2px solid $accent_focus; }
QPushButton[variant="primary"]:disabled { background: $bg_disabled; border-color: $bg_disabled;
                                          color: $text_tertiary; }
QPushButton[variant="secondary"] { background: transparent; color: $text_primary;
                                   border: 1px solid $border_strong; }
QPushButton[variant="secondary"]:hover { background: $bg_hover; border-color: $border_hover; }
QPushButton[variant="secondary"]:focus { border: 2px solid $accent_focus; }
QPushButton[variant="secondary"]:disabled { border-color: $border_default; color: $text_disabled; }
QPushButton[variant="danger"] { background: transparent; color: $danger_fg;
                                border: 1px solid $danger_border; }
QPushButton[variant="danger"]:hover { background: $danger_hover_bg; color: $danger_hover_fg;
                                      border-color: $danger_hover_border; }
QPushButton[variant="ghost"] { background: transparent; color: $text_primary; border: none; }
QPushButton[variant="ghost"]:hover { background: $bg_hover; }

QToolButton { min-height: 28px; background: transparent; color: $text_icon; border: none;
              border-radius: ${r_control}px; padding: 0 6px; }
QToolButton:hover { background: $bg_hover; }
QToolButton:checked, QToolButton:pressed { background: $bg_active; border: 1px solid $accent; }
QToolButton:disabled { color: $tool_disabled; }

QLineEdit, QPlainTextEdit, QTextEdit, QComboBox, QSpinBox, QDoubleSpinBox {
    background: $bg_input; color: $text_primary; border: 1px solid $border_default;
    border-radius: ${r_control}px; selection-background-color: $accent;
    selection-color: $accent_on; }
QLineEdit { min-height: 32px; padding: 0 10px; font-size: ${list}px; }
QComboBox { min-height: 32px; padding: 0 10px; font-size: ${body}px; }
QPlainTextEdit, QTextEdit { padding: 8px 10px; }
QLineEdit:focus, QPlainTextEdit:focus, QTextEdit:focus, QComboBox:focus { border-color: $accent; }
QLineEdit:disabled, QPlainTextEdit:disabled, QComboBox:disabled {
    background: $bg_panel; border-color: $border_subtle; color: $text_disabled; }
QComboBox QAbstractItemView, QListWidget, QListView, QTreeWidget, QTableWidget {
    background: $bg_surface; color: $text_primary;
    border: 1px solid $border_default;
    selection-background-color: $bg_active;
    selection-color: $text_primary; outline: none;
    font-family: "Inter", "Hanuman", "Kantumruy Pro", sans-serif; }

QCheckBox { spacing: 8px; color: $text_primary; }
QCheckBox::indicator { width: 16px; height: 16px; border-radius: 4px;
                       border: 1px solid $border_strong; background: $bg_input; }
QCheckBox::indicator:checked { background: $accent; border-color: $accent; }
QCheckBox::indicator:disabled { border-color: $border_default; background: $bg_panel; }
QCheckBox::indicator:checked:disabled { background: $text_disabled; border-color: $text_disabled; }

QSlider::groove:horizontal { height: 4px; background: $bg_active; border-radius: 2px; }
QSlider::sub-page:horizontal { background: $accent; border-radius: 2px; }
QSlider::handle:horizontal { width: 14px; height: 14px; margin: -5px 0; border-radius: 7px;
                             background: $accent; }

QProgressBar { min-height: 6px; max-height: 6px; background: $bg_active; border: none;
               border-radius: 3px; text-align: center; color: transparent; }
QProgressBar::chunk { background: $accent; border-radius: 3px; }

QScrollBar:vertical { background: transparent; width: 10px; margin: 0; }
QScrollBar::handle:vertical { background: $border_strong; min-height: 24px; border-radius: 4px;
                              margin: 2px; }
QScrollBar:horizontal { background: transparent; height: 10px; margin: 0; }
QScrollBar::handle:horizontal { background: $border_strong; min-width: 24px; border-radius: 4px;
                                margin: 2px; }
QScrollBar::add-line, QScrollBar::sub-line, QScrollBar::add-page, QScrollBar::sub-page {
    background: none; border: none; width: 0; height: 0; }

QSplitter::handle { background: $border_default; }
QSplitter::handle:hover { background: $accent; }
QMenu { background: $bg_surface; color: $text_primary; border: 1px solid $border_default;
        padding: 4px; font-family: "Inter", "Hanuman", "Kantumruy Pro", sans-serif; }
QMenu::item { padding: 6px 12px; border-radius: 4px; }
QMenu::item:selected { background: $bg_hover; }
""")


def stylesheet() -> str:
    return QSS_TEMPLATE.substitute(_vars())


def palette() -> QPalette:
    p = QPalette()
    roles = {
        QPalette.ColorRole.Window: "bg.app",
        QPalette.ColorRole.WindowText: "text.primary",
        QPalette.ColorRole.Base: "bg.input",
        QPalette.ColorRole.AlternateBase: "bg.panel",
        QPalette.ColorRole.Text: "text.primary",
        QPalette.ColorRole.PlaceholderText: "text.tertiary",
        QPalette.ColorRole.Button: "bg.surface",
        QPalette.ColorRole.ButtonText: "text.primary",
        QPalette.ColorRole.BrightText: "#FFFFFF",
        QPalette.ColorRole.Highlight: "accent",
        QPalette.ColorRole.HighlightedText: "#FFFFFF",
        QPalette.ColorRole.ToolTipBase: "bg.hover",
        QPalette.ColorRole.ToolTipText: "text.primary",
        QPalette.ColorRole.Link: "accent.link",
        QPalette.ColorRole.Mid: "border.default",
        QPalette.ColorRole.Dark: "bg.timeline",
        QPalette.ColorRole.Light: "bg.hover",
    }
    for role, name in roles.items():
        p.setColor(role, qcolor(name))
    for role in (QPalette.ColorRole.WindowText, QPalette.ColorRole.Text,
                 QPalette.ColorRole.ButtonText):
        p.setColor(QPalette.ColorGroup.Disabled, role, qcolor("text.disabled"))
    return p


def _apply_app_fonts(app: QApplication) -> None:
    """Bind the bundled Inter + Hanuman Khmer font stack to every Qt widget/popup class so
    Windows never falls back to Segoe UI -> MS Sans Serif (garbled Khmer glyphs) on tooltips,
    context menus, combo popups, or dialogs."""
    ui_f = fonts.ui_font()
    tip_f = fonts.ui_font(tokens.TYPE_SIZE["meta"])
    app.setFont(ui_f)
    for cls_name in (
        "QWidget",
        "QMenu",
        "QMenuBar",
        "QAbstractItemView",
        "QListView",
        "QListWidget",
        "QTreeView",
        "QTreeWidget",
        "QTableView",
        "QTableWidget",
        "QComboBox",
        "QMessageBox",
        "QDialog",
        "QTipLabel",
        "QLabel",
        "QPushButton",
        "QToolButton",
        "QCheckBox",
        "QRadioButton",
        "QLineEdit",
        "QTextEdit",
        "QPlainTextEdit",
        "QTabBar",
        "QGroupBox",
        "QStatusBar",
    ):
        app.setFont(ui_f, cls_name)
    QToolTip.setFont(tip_f)


def apply_theme(app: QApplication) -> fonts.FontReport:
    """Register the fonts and set the app font, palette and stylesheet."""
    report = fonts.register_fonts()
    app.setStyle("Fusion")          # same widget metrics under the QSS on Windows and macOS
    _apply_app_fonts(app)
    app.setPalette(palette())
    app.setStyleSheet(stylesheet())
    return report


def refresh_app_theme(app: QApplication | None = None) -> None:
    """Re-apply palette and stylesheet to the running QApplication after token customisation."""
    inst = app if app is not None else QApplication.instance()
    if isinstance(inst, QApplication):
        _apply_app_fonts(inst)
        inst.setPalette(palette())
        inst.setStyleSheet(stylesheet())
