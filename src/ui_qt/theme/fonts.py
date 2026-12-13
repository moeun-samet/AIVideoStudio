"""
Bundled fonts for the Qt editor (plan 4.5).

Inter (UI, Latin), Hanuman (UI, Khmer), JetBrains Mono (timecodes, counters, keycaps) and
Kantumruy Pro (subtitles, so the preview uses the export font) are registered with
QFontDatabase from assets/fonts. Fonts list a family stack, so Latin text uses Inter and
Khmer falls back to Hanuman.
"""
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Sequence

from PySide6.QtGui import QFont, QFontDatabase

from src.core.paths import ASSETS_DIR
from src.ui_qt.theme import tokens

FONTS_DIR = ASSETS_DIR / "fonts"

# file -> family it must register as
FONT_FILES: Dict[str, str] = {
    "Inter-Regular.ttf": "Inter",
    "Inter-SemiBold.ttf": "Inter",
    "Inter-Bold.ttf": "Inter",
    "Hanuman-Regular.ttf": "Hanuman",
    "Hanuman-Bold.ttf": "Hanuman",
    "JetBrainsMono-Regular.ttf": "JetBrains Mono",
    "JetBrainsMono-Medium.ttf": "JetBrains Mono",
    "KantumruyPro-Regular.ttf": "Kantumruy Pro",
    "KantumruyPro-Bold.ttf": "Kantumruy Pro",
}


@dataclass
class FontReport:
    families: Dict[str, List[str]] = field(default_factory=dict)   # file -> families Qt reports
    errors: List[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.errors


_registered: Optional[FontReport] = None


def register_fonts(fonts_dir: Path = FONTS_DIR, force: bool = False) -> FontReport:
    """Register every bundled font once per process. Needs a QGuiApplication."""
    global _registered
    if _registered is not None and not force:
        return _registered
    report = FontReport()
    for name, family in FONT_FILES.items():
        path = fonts_dir / name
        if not path.is_file():
            report.errors.append(f"missing font file: {name}")
            continue
        font_id = QFontDatabase.addApplicationFont(str(path))
        if font_id < 0:
            report.errors.append(f"Qt could not load font: {name}")
            continue
        fams = list(QFontDatabase.applicationFontFamilies(font_id))
        report.families[name] = fams
        if family not in fams:
            report.errors.append(f"{name} registered as {fams}, expected {family!r}")
    _registered = report
    return report


def _font(families: Sequence[str], px: int, weight: int) -> QFont:
    f = QFont()
    f.setFamilies(list(families))
    f.setPixelSize(px)
    f.setWeight(QFont.Weight(weight))
    f.setHintingPreference(QFont.HintingPreference.PreferNoHinting)
    return f


def ui_font(px: int = tokens.TYPE_SIZE["body"], weight: int = 400) -> QFont:
    return _font(tokens.FONT_UI, px, weight)


def km_font(px: int = tokens.TYPE_SIZE["inspector"], weight: int = 400) -> QFont:
    return _font(tokens.FONT_KM, px, weight)


def mono_font(px: int = tokens.TYPE_SIZE["body"], weight: int = 400) -> QFont:
    f = _font(tokens.FONT_MONO, px, weight)
    f.setStyleHint(QFont.StyleHint.Monospace)
    return f


def subtitle_font(px: int, bold: bool = False) -> QFont:
    return _font(tokens.FONT_SUBTITLE, px, 700 if bold else 400)
