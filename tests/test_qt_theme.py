"""T-Q2 and T-K1: theme tokens match plan 4.4 and the design files, text/background pairs
meet WCAG AA, the theme applies (fonts, palette, QSS), and Khmer shapes with the bundled
fonts (glyph-id golden)."""
import json
import re

import pytest

from src.ui_qt.theme import tokens
from tests.conftest import GOLDEN, ROOT, UPDATE_GOLDEN

PLAN = ROOT / "docs" / "editor-redesign" / "IMPLEMENTATION_PLAN.md"
DESIGN = ROOT / "docs" / "editor-redesign" / "design"


# ------------------------------------------------------------------ tokens (no Qt)


def plan_table():
    """(colours, other rows) from the plan's 4.4 table."""
    sec = PLAN.read_text("utf-8").split("### 4.4 Theme tokens")[1].split("**Qt notes.**")[0]
    colours, other = {}, {}
    for row in sec.splitlines():
        if not row.startswith("| `"):
            continue
        name_cell, value_cell = [c.strip() for c in row.strip("|").split("|")][:2]
        names = re.findall(r"`([^`]+)`", name_cell)
        values = re.findall(r"`([^`]+)`", value_cell)
        parts = re.search(r"\(([^)]*)\)", name_cell)
        if names[0].startswith("status."):
            kind = names[0].split(".")[1]
            for part, val in re.findall(r"([a-z]+) `([^`]+)`", value_cell):
                colours[f"status.{kind}.{part}"] = val
            if kind == "overflow":          # "tail stripes 135° `#EF4444` / `#4A1515`"
                colours["status.overflow.stripe"], colours["status.overflow.stripe.alt"] = values[1:3]
        elif parts and len(names) == 1:     # `sub.clip` (bg / border / fg)
            for part, val in zip([p.strip() for p in parts.group(1).split("/")], values):
                colours[f"{names[0]}.{part}"] = val
        elif names[0] == "playhead":        # `#EF4444` (label `#FCA5A5`)
            colours["playhead"], colours["playhead.label"] = values
        elif values and len(names) == len(values):
            colours.update(zip(names, values))
        else:
            other[names[0]] = value_cell
    return colours, other


def test_colour_tokens_are_exactly_the_plan_table():
    colours, _ = plan_table()
    assert set(tokens.COLORS) == {k for k in colours if not k.startswith("status.")}
    for name, value in colours.items():
        assert tokens.color(name).upper() == value.upper(), name
    status = {f"status.{k}.{p}" for k, parts in tokens.STATUS.items() for p in parts}
    assert {k for k in colours if k.startswith("status.")} <= status


def numbers(text):
    return [int(n) for n in re.findall(r"\b(\d+)\b(?!%)", text)]


def test_space_radius_type_and_fonts_match_the_plan():
    _, other = plan_table()
    assert tuple(numbers(other["space"])) == tokens.SPACE
    assert numbers(other["radius"]) == sorted(tokens.RADIUS.values())
    assert numbers(other["type.size"]) == sorted(tokens.TYPE_SIZE.values())
    assert tuple(numbers(other["type.weight"])) == tokens.WEIGHTS
    assert "1.75" in other["type.leading"] and tokens.LEADING_KM == 1.75
    assert other["font.ui"].startswith("Inter") and "Hanuman" in other["font.ui"]
    assert tokens.FONT_UI == ("Inter", "Hanuman")
    assert other["font.km"].startswith("Hanuman") and tokens.FONT_KM == ("Hanuman",)
    assert other["font.mono"].startswith("JetBrains Mono") and tokens.FONT_MONO == ("JetBrains Mono",)


def _norm(v):
    return v.replace(" ", "").upper()


def test_every_colour_appears_in_the_design_files():
    html = _norm("".join(p.read_text("utf-8") for p in DESIGN.glob("editor-*.html")))
    values = list(tokens.COLORS.values()) + list(tokens.COMPONENT.values())
    values += [v for parts in tokens.STATUS.values() for v in parts.values()]
    values += [v for _, v in tokens.SWATCH_TEXT] + list(tokens.SWATCH_HIGHLIGHT)
    missing = sorted({v for v in values if _norm(v) not in html})
    assert missing == []


def test_layout_matches_plan_section_4_2():
    sec = PLAN.read_text("utf-8").split("### 4.2 Layout")[1].split("### 4.3")[0]
    L = tokens.LAYOUT
    assert "| Top bar | height 48" in sec and L["topbar.h"] == 48
    assert "| Rail | width 56" in sec and L["rail.w"] == 56 and "`IconTab` 48x52" in sec
    assert "| Left panel | width 300" in sec and L["left.w"] == 300
    assert "| Inspector | width 320" in sec and L["inspector.w"] == 320
    assert "| Timeline | height 316" in sec and L["timeline.h"] == 316
    assert "Transport bar 48" in sec and "Toolbar 40" in sec and "Header column 140" in sec
    assert "Ruler 28" in sec
    assert "SUB 44 · VOICE 64 · VIDEO 68 · ORIGINAL AUDIO 44" in sec
    assert (L["track.sub.h"], L["track.voice.h"], L["track.video.h"], L["track.orig.h"]) == (44, 64, 68, 44)
    assert "left 260, inspector 300, preview 480, timeline 220" in sec
    assert (L["min.left.w"], L["min.inspector.w"], L["min.preview.w"], L["min.timeline.h"]) == (260, 300, 480, 220)


def contrast(fg, bg):
    def lum(h):
        c = [int(h.lstrip("#")[i:i + 2], 16) / 255 for i in (0, 2, 4)]
        c = [x / 12.92 if x <= 0.04045 else ((x + 0.055) / 1.055) ** 2.4 for x in c]
        return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]
    a, b = sorted((lum(fg), lum(bg)), reverse=True)
    return (a + 0.05) / (b + 0.05)


# Text on the backgrounds the design puts it on (plan 4.3 / 4.4).
AA_PAIRS = [
    *[("text.primary", bg) for bg in ("bg.app", "bg.surface", "bg.panel", "bg.timeline", "bg.input",
                                      "bg.hover", "bg.active", "accent.row", "accent.soft.bg")],
    *[("text.secondary", bg) for bg in ("bg.app", "bg.surface", "bg.panel", "bg.timeline", "bg.hover",
                                        "bg.active")],
    *[("text.tertiary", bg) for bg in ("bg.app", "bg.surface", "bg.panel", "bg.timeline", "bg.input")],
    *[("text.icon", bg) for bg in ("bg.surface", "bg.hover", "bg.active")],
    ("accent.soft.fg", "accent.soft.bg"), ("accent.link", "bg.hover"), ("#FFFFFF", "accent"),
    *[(f"status.{k}.fg", f"status.{k}.bg") for k in ("draft", "stale", "generating", "ready", "error")],
    ("status.stale.fg", "bg.surface"), ("sub.clip.fg", "sub.clip.bg"),
    ("danger.fg", "bg.surface"), ("danger.hover.fg", "danger.hover.bg"),
    ("playhead.label", "bg.timeline"), ("track.chip.muted.fg", "track.chip.muted.bg"),
]
# Below 4.5 by design: a transient hover state (kept at 3:1, the non-text minimum).
HOVER_PAIRS = [("#FFFFFF", "accent.hover")]
# Exempt (WCAG 1.4.3 excludes inactive components): text.disabled, tool.disabled, and
# text.tertiary on bg.disabled (disabled primary button).


def _hex(v):
    return v if v.startswith("#") else tokens.color(v)


@pytest.mark.parametrize("fg,bg", AA_PAIRS)
def test_text_contrast_meets_wcag_aa(fg, bg):
    assert contrast(_hex(fg), _hex(bg)) >= 4.5


@pytest.mark.parametrize("fg,bg", HOVER_PAIRS)
def test_hover_contrast_stays_above_3(fg, bg):
    assert contrast(_hex(fg), _hex(bg)) >= 3.0


# ------------------------------------------------------------------ Qt

QtWidgets = pytest.importorskip("PySide6.QtWidgets")


@pytest.fixture
def themed(qapp):
    from src.ui_qt.theme import qss
    report = qss.apply_theme(qapp)
    yield qapp, report
    qapp.setStyleSheet("")


def test_fonts_register_with_the_expected_families(themed):
    from PySide6.QtGui import QFontDatabase
    from src.ui_qt.theme import fonts
    _, report = themed
    assert report.ok, report.errors
    assert set(report.families) == set(fonts.FONT_FILES)
    assert {"Regular", "SemiBold", "Bold"} <= set(QFontDatabase.styles("Inter"))
    assert {"Regular", "Bold"} <= set(QFontDatabase.styles("Hanuman"))
    assert {"Regular", "Medium"} <= set(QFontDatabase.styles("JetBrains Mono"))
    assert {"Regular", "Bold"} <= set(QFontDatabase.styles("Kantumruy Pro"))


@pytest.mark.parametrize("maker,family,weight", [
    ("ui_font", "Inter", 400), ("ui_font", "Inter", 600), ("ui_font", "Inter", 700),
    ("km_font", "Hanuman", 400), ("km_font", "Hanuman", 700),
    ("mono_font", "JetBrains Mono", 400), ("mono_font", "JetBrains Mono", 500),
])
def test_fonts_resolve_to_the_bundled_faces(themed, maker, family, weight):
    from PySide6.QtGui import QFontInfo
    from src.ui_qt.theme import fonts
    info = QFontInfo(getattr(fonts, maker)(13, weight))
    assert info.family() == family and int(info.weight()) == weight


def test_missing_font_files_are_reported(themed, tmp_path):
    from src.ui_qt.theme import fonts
    report = fonts.register_fonts(tmp_path, force=True)
    fonts.register_fonts(force=True)            # restore the real registration
    assert not report.ok and len(report.errors) == len(fonts.FONT_FILES)


def test_palette_and_app_font_come_from_the_tokens(themed):
    from PySide6.QtGui import QPalette
    app, _ = themed
    pal = app.palette()
    assert pal.color(QPalette.ColorRole.Window).name().upper() == tokens.COLORS["bg.app"]
    assert pal.color(QPalette.ColorRole.Text).name().upper() == tokens.COLORS["text.primary"]
    assert pal.color(QPalette.ColorRole.Highlight).name().upper() == tokens.COLORS["accent"]
    assert pal.color(QPalette.ColorGroup.Disabled, QPalette.ColorRole.Text).name().upper() == \
        tokens.COLORS["text.disabled"]
    assert app.font().families()[:2] == ["Inter", "Hanuman"]
    from src.ui_qt.theme import qss
    assert app.styleSheet() == qss.stylesheet()
    app.setStyleSheet("")                     # under a stylesheet, style() is Qt's wrapper
    app.setStyle("Windows")                   # offscreen already defaults to Fusion
    qss.apply_theme(app)
    app.setStyleSheet("")
    assert app.style().name().lower() == "fusion"


def test_stylesheet_has_no_unfilled_placeholders():
    from src.ui_qt.theme import qss
    css = qss.stylesheet()
    assert "$" not in css
    assert tokens.COLORS["accent"] in css and tokens.COMPONENT["danger.border"] in css


def test_qcolor_reads_tokens_and_rgba():
    from src.ui_qt.theme.qss import qcolor
    assert qcolor("accent").name().upper() == "#6D5DFC"
    scrim = qcolor("scrim")
    assert (scrim.red(), scrim.green(), scrim.blue(), scrim.alpha()) == (8, 8, 10, 184)
    assert qcolor("status.ready.dot").name().upper() == "#22C55E"


def _bg_pixel(widget):
    widget.resize(120, 32)
    img = widget.grab().toImage()
    return img.pixelColor(8, img.height() // 2).name().upper()


@pytest.mark.parametrize("variant,enabled,expected", [
    ("primary", True, "accent"), ("primary", False, "bg.disabled"), ("danger", True, "bg.app"),
])
def test_button_variants_paint_their_token_colours(themed, qtbot, variant, enabled, expected):
    from PySide6.QtWidgets import QPushButton, QWidget, QVBoxLayout
    host = QWidget()
    host.setAutoFillBackground(True)
    lay = QVBoxLayout(host)
    lay.setContentsMargins(0, 0, 0, 0)
    b = QPushButton("")
    b.setProperty("variant", variant)
    b.setEnabled(enabled)
    lay.addWidget(b)
    qtbot.addWidget(host)
    host.resize(120, 32)
    host.show()
    img = host.grab().toImage()
    assert img.pixelColor(8, img.height() // 2).name().upper() == tokens.color(expected)


# ------------------------------------------------------------------ T-K1 Khmer shaping

SHAPING_SAMPLES = ["coeng_double", "coeng_ro", "vowels_split", "vowels_above_below", "robat",
                   "repeat_sign"]
SHAPING_FONTS = {"Hanuman 400": ("Hanuman", 400), "Hanuman 700": ("Hanuman", 700),
                 "Kantumruy Pro 400": ("Kantumruy Pro", 400)}
SHAPING_GOLDEN = GOLDEN / "qt_khmer_shaping.json"


def shape(text, family, weight):
    from PySide6.QtGui import QFont, QTextLayout
    f = QFont()
    f.setFamilies([family])
    f.setPixelSize(32)
    f.setWeight(QFont.Weight(weight))
    layout = QTextLayout(text, f)
    layout.beginLayout()
    line = layout.createLine()
    line.setLineWidth(100000)
    layout.endLayout()
    runs = layout.glyphRuns()
    return [(r.rawFont().familyName(), list(r.glyphIndexes())) for r in runs]


def test_khmer_shapes_with_the_bundled_fonts(themed, khmer_corpus):
    result = {}
    for font_key, (family, weight) in SHAPING_FONTS.items():
        for sample in SHAPING_SAMPLES:
            text = khmer_corpus[sample]["text"]
            runs = shape(text, family, weight)
            assert {fam for fam, _ in runs} == {family}, (font_key, sample, runs)   # no fallback
            glyphs = [g for _, ids in runs for g in ids]
            assert 0 not in glyphs, (font_key, sample)                               # no .notdef
            result[f"{font_key} | {sample}"] = glyphs
    if UPDATE_GOLDEN or not SHAPING_GOLDEN.exists():
        body = ",\n".join(f" {json.dumps(k, ensure_ascii=False)}: {json.dumps(v)}" for k, v in result.items())
        SHAPING_GOLDEN.write_text("{\n" + body + "\n}\n", "utf-8")
    golden = json.loads(SHAPING_GOLDEN.read_text("utf-8"))
    assert result == golden


def test_coeng_stacks_are_substituted_not_spelled_out(themed):
    # ស្ត្រី is 6 code points; shaped, the coeng signs become subscript forms, so the run
    # must not be one glyph per code point with a visible coeng (U+17D2) glyph.
    from PySide6.QtGui import QFont, QRawFont
    text = "ស្ត្រី"
    runs = shape(text, "Hanuman", 400)
    glyphs = [g for _, ids in runs for g in ids]
    f = QFont()
    f.setFamilies(["Hanuman"])
    f.setPixelSize(32)
    raw = QRawFont.fromFont(f)
    coeng = raw.glyphIndexesForString("្")
    assert coeng and coeng[0] not in glyphs
    assert len(glyphs) <= len(text)
