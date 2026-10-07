"""Design system: colour tokens (light + dark), type scale, spacing, and the app stylesheet.

Everything visual reads from here so the whole app stays consistent. The palette follows the system
appearance (or the user's choice in Settings) and switches live.
"""

from __future__ import annotations

import sys
from dataclasses import dataclass, replace

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QFont, QGuiApplication, QPalette

IS_MAC = sys.platform == "darwin"


@dataclass(frozen=True)
class Palette:
    dark: bool
    bg: str            # window background
    sidebar: str
    surface: str       # cards
    surface2: str      # inputs, hover rows
    surface3: str      # pressed / selected
    border: str
    border_strong: str
    text: str
    text2: str         # secondary
    text3: str         # tertiary / placeholders
    accent: str        # parrot green
    accent_hover: str
    accent_soft: str   # tinted backgrounds
    accent_text: str   # text on accent
    listen: str        # recording (coral red)
    command: str       # command mode (violet)
    handsfree: str     # hands-free (teal)
    warn: str
    danger: str
    info: str
    float_bg: str      # floating cards / bubbles (RGBA)
    float_border: str
    shadow: str


LIGHT = Palette(
    dark=False, bg="#F6F7F9", sidebar="#EEF0F3", surface="#FFFFFF", surface2="#F3F4F6", surface3="#E9EBEF",
    border="#E3E6EA", border_strong="#CDD2D9", text="#0E1116", text2="#4F5663", text3="#8A909B",
    accent="#11A660", accent_hover="#0E9154", accent_soft="#E5F6ED", accent_text="#FFFFFF",
    listen="#F0445C", command="#7C5CF2", handsfree="#0EA5A4", warn="#E8A013", danger="#E5484D", info="#3478F6",
    float_bg="rgba(255,255,255,0.94)", float_border="rgba(14,17,22,0.10)", shadow="rgba(16,24,40,0.18)")

DARK = Palette(
    dark=True, bg="#0F1013", sidebar="#141519", surface="#17191E", surface2="#1F2228", surface3="#272B33",
    border="#262A31", border_strong="#353A44", text="#F3F4F6", text2="#AAB0BC", text3="#6F7682",
    accent="#22C27A", accent_hover="#2DD487", accent_soft="#0F2A1E", accent_text="#05130C",
    listen="#FF5A70", command="#9B7BFF", handsfree="#2DD4BF", warn="#F5B83D", danger="#FF6369", info="#5B9BFF",
    float_bg="rgba(24,26,31,0.94)", float_border="rgba(255,255,255,0.08)", shadow="rgba(0,0,0,0.45)")

# Spacing (4 px grid) and radii
S1, S2, S3, S4, S5, S6, S8 = 4, 8, 12, 16, 20, 24, 32
R_SM, R_MD, R_LG, R_XL = 8, 12, 16, 20

_current: Palette = LIGHT
_override: str = "system"


def system_is_dark() -> bool:
    try:
        hints = QGuiApplication.styleHints()
        return hints.colorScheme() == Qt.ColorScheme.Dark
    except Exception:
        return False


def set_mode(mode: str) -> Palette:
    """mode: "system" | "light" | "dark"."""
    global _current, _override
    _override = mode if mode in ("system", "light", "dark") else "system"
    dark = system_is_dark() if _override == "system" else _override == "dark"
    _current = DARK if dark else LIGHT
    return _current


def p() -> Palette:
    return _current


def mode() -> str:
    return _override


def qcolor(value: str, alpha: float | None = None) -> QColor:
    """'#RRGGBB' or 'rgba(r,g,b,a)' -> QColor (optionally overriding alpha 0..1)."""
    v = value.strip()
    if v.startswith("rgba"):
        r, g, b, a = [x.strip() for x in v[v.index("(") + 1:v.index(")")].split(",")]
        c = QColor(int(r), int(g), int(b))
        c.setAlphaF(float(a))
    else:
        c = QColor(v)
    if alpha is not None:
        c.setAlphaF(max(0.0, min(1.0, alpha)))
    return c


# --------------------------------------------------------------------------- type
def ui_font_family() -> str:
    if IS_MAC:
        return ".AppleSystemUIFont"
    return "Segoe UI Variable Text" if _has_family("Segoe UI Variable Text") else "Segoe UI"


def _has_family(name: str) -> bool:
    try:
        from PySide6.QtGui import QFontDatabase
        return name in QFontDatabase.families()
    except Exception:
        return False


def font(size: float = 13, weight: QFont.Weight = QFont.Weight.Normal, family: str | None = None) -> QFont:
    f = QFont(family or ui_font_family())
    f.setPointSizeF(size if IS_MAC else size * 0.75)    # macOS points ≈ px; Windows needs px→pt
    f.setWeight(weight)
    f.setHintingPreference(QFont.HintingPreference.PreferNoHinting)
    return f


TYPE = {
    "display": (26, QFont.Weight.Bold), "title": (20, QFont.Weight.DemiBold), "headline": (15, QFont.Weight.DemiBold),
    "body": (13, QFont.Weight.Normal), "body_strong": (13, QFont.Weight.DemiBold), "callout": (12, QFont.Weight.Normal),
    "caption": (11, QFont.Weight.Normal), "overline": (10.5, QFont.Weight.DemiBold),
}


def tfont(role: str) -> QFont:
    size, weight = TYPE[role]
    return font(size, weight)


def px(size: float) -> str:
    """CSS font size: QSS uses px on both systems."""
    return f"{size:.1f}px"


# --------------------------------------------------------------------------- application palette / stylesheet
def apply_palette(app) -> None:
    c = p()
    pal = QPalette()
    for role, val in ((QPalette.ColorRole.Window, c.bg), (QPalette.ColorRole.Base, c.surface),
                      (QPalette.ColorRole.AlternateBase, c.surface2), (QPalette.ColorRole.Text, c.text),
                      (QPalette.ColorRole.WindowText, c.text), (QPalette.ColorRole.Button, c.surface),
                      (QPalette.ColorRole.ButtonText, c.text), (QPalette.ColorRole.Highlight, c.accent),
                      (QPalette.ColorRole.HighlightedText, c.accent_text), (QPalette.ColorRole.ToolTipBase, c.surface),
                      (QPalette.ColorRole.ToolTipText, c.text), (QPalette.ColorRole.PlaceholderText, c.text3),
                      (QPalette.ColorRole.Link, c.accent)):
        pal.setColor(role, qcolor(val))
    app.setPalette(pal)
    app.setStyleSheet(stylesheet())


def _chevron_file(color: str) -> str:
    """A small down-chevron image for dropdowns (Qt style sheets need a file), in the given colour."""
    import tempfile
    from pathlib import Path
    folder = Path(tempfile.gettempdir()) / "parrot-ui"
    f = folder / f"chevron-{color.lstrip('#').lower()}.svg"
    try:
        if not f.exists():
            folder.mkdir(parents=True, exist_ok=True)
            f.write_text('<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24" '
                         f'fill="none" stroke="{color}" stroke-width="2.4" stroke-linecap="round" '
                         'stroke-linejoin="round"><path d="m6 9 6 6 6-6"/></svg>', encoding="utf-8")
    except OSError:
        return ""
    return f.as_posix()


def stylesheet() -> str:
    c = p()
    fam = ui_font_family()
    return f"""
* {{ font-family: "{fam}"; font-size: 13px; color: {c.text}; outline: none; }}
QWidget#Root, QWidget#Page, QStackedWidget#Pages {{ background: {c.bg}; }}
QWidget#Sidebar {{ background: {c.sidebar}; border-right: 1px solid {c.border}; }}
QToolTip {{ background: {c.surface}; color: {c.text}; border: 1px solid {c.border}; border-radius: 8px;
            padding: 6px 8px; }}
QLabel {{ background: transparent; }}
QLabel[role="display"] {{ font-size: 26px; font-weight: 700; letter-spacing: -0.4px; }}
QLabel[role="title"] {{ font-size: 20px; font-weight: 600; letter-spacing: -0.2px; }}
QLabel[role="headline"] {{ font-size: 15px; font-weight: 600; }}
QLabel[role="body2"] {{ color: {c.text2}; }}
QLabel[role="callout"] {{ font-size: 12px; color: {c.text2}; }}
QLabel[role="caption"] {{ font-size: 11px; color: {c.text3}; }}
QLabel[role="overline"] {{ font-size: 10.5px; font-weight: 600; color: {c.text3}; letter-spacing: 0.6px; }}
QLabel[role="link"] {{ color: {c.accent}; }}
QFrame#Card {{ background: {c.surface}; border: 1px solid {c.border}; border-radius: {R_LG}px; }}
QFrame#Divider {{ background: {c.border}; max-height: 1px; min-height: 1px; border: none; }}
QFrame#Callout {{ background: {c.accent_soft}; border: 1px solid transparent; border-radius: {R_MD}px; }}
QFrame#Warning {{ background: {"#2A2210" if c.dark else "#FFF6E0"}; border-radius: {R_MD}px; }}

QPushButton {{ border-radius: 9px; padding: 0 14px; min-height: 32px; font-weight: 500; }}
QPushButton[kind="primary"] {{ background: {c.accent}; color: {c.accent_text}; border: none; font-weight: 600; }}
QPushButton[kind="primary"]:hover {{ background: {c.accent_hover}; }}
QPushButton[kind="primary"]:pressed {{ background: {c.accent}; padding-top: 1px; }}
QPushButton[kind="primary"]:disabled {{ background: {c.surface3}; color: {c.text3}; }}
QPushButton[kind="secondary"] {{ background: {c.surface}; color: {c.text}; border: 1px solid {c.border_strong}; }}
QPushButton[kind="secondary"]:hover {{ background: {c.surface2}; }}
QPushButton[kind="secondary"]:pressed {{ background: {c.surface3}; }}
QPushButton[kind="secondary"]:disabled {{ color: {c.text3}; }}
QPushButton[kind="ghost"] {{ background: transparent; color: {c.text2}; border: none; }}
QPushButton[kind="ghost"]:hover {{ background: {c.surface2}; color: {c.text}; }}
QPushButton[kind="danger"] {{ background: transparent; color: {c.danger}; border: 1px solid {c.border_strong}; }}
QPushButton[kind="danger"]:hover {{ background: {"#2B1416" if c.dark else "#FDECEC"}; }}
QPushButton[kind="nav"] {{ background: transparent; border: none; border-radius: 8px; text-align: left;
                           padding: 0 10px; min-height: 34px; color: {c.text2}; font-weight: 500; }}
QPushButton[kind="nav"]:hover {{ background: {c.surface2}; color: {c.text}; }}
QPushButton[kind="nav"]:checked {{ background: {c.surface}; color: {c.text}; font-weight: 600;
                                   border: 1px solid {c.border}; }}

QLineEdit, QPlainTextEdit, QTextEdit, QSpinBox, QDoubleSpinBox {{
    background: {c.surface}; border: 1px solid {c.border_strong}; border-radius: 9px; padding: 7px 10px;
    selection-background-color: {c.accent}; selection-color: {c.accent_text}; }}
QLineEdit:focus, QPlainTextEdit:focus, QTextEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus {{
    border: 1.5px solid {c.accent}; }}
QLineEdit:disabled {{ color: {c.text3}; background: {c.surface2}; }}
QLineEdit[state="error"] {{ border: 1.5px solid {c.danger}; }}
QLineEdit[state="ok"] {{ border: 1.5px solid {c.accent}; }}

QComboBox {{ background: {c.surface}; border: 1px solid {c.border_strong}; border-radius: 9px; padding: 6px 10px;
             min-height: 20px; }}
QComboBox:hover {{ border-color: {c.text3}; }}
QComboBox::drop-down {{ border: none; width: 28px; subcontrol-origin: padding; subcontrol-position: center right; }}
QComboBox::down-arrow {{ image: url("{_chevron_file(c.text2)}"); width: 14px; height: 14px; margin-right: 8px; }}
QComboBox:disabled {{ color: {c.text3}; background: {c.surface2}; }}
QComboBox QAbstractItemView {{ background: {c.surface}; border: 1px solid {c.border}; border-radius: 10px;
                               padding: 4px; selection-background-color: {c.surface2}; selection-color: {c.text}; }}

QScrollArea, QScrollArea > QWidget > QWidget {{ background: transparent; border: none; }}
QScrollBar:vertical {{ background: transparent; width: 10px; margin: 4px 2px; }}
QScrollBar::handle:vertical {{ background: {c.border_strong}; border-radius: 3px; min-height: 36px; }}
QScrollBar::handle:vertical:hover {{ background: {c.text3}; }}
QScrollBar::add-line, QScrollBar::sub-line, QScrollBar::add-page, QScrollBar::sub-page {{ height: 0; background: none; }}
QScrollBar:horizontal {{ height: 0; }}

QSlider::groove:horizontal {{ height: 4px; background: {c.surface3}; border-radius: 2px; }}
QSlider::sub-page:horizontal {{ background: {c.accent}; border-radius: 2px; }}
QSlider::handle:horizontal {{ background: #FFFFFF; border: 1px solid {c.border_strong}; width: 18px; height: 18px;
                              margin: -8px 0; border-radius: 9px; }}

QListWidget {{ background: transparent; border: none; }}
QListWidget::item {{ border-radius: 8px; padding: 8px 10px; margin: 1px 0; }}
QListWidget::item:hover {{ background: {c.surface2}; }}
QListWidget::item:selected {{ background: {c.surface3}; color: {c.text}; }}

QMenu {{ background: {c.surface}; border: 1px solid {c.border}; border-radius: 10px; padding: 5px; }}
QMenu::item {{ padding: 6px 22px 6px 12px; border-radius: 6px; }}
QMenu::item:selected {{ background: {c.surface2}; }}
QMenu::separator {{ height: 1px; background: {c.border}; margin: 4px 6px; }}
"""


def with_alpha(color: str, alpha: float) -> str:
    q = qcolor(color, alpha)
    return f"rgba({q.red()},{q.green()},{q.blue()},{q.alphaF():.3f})"


def lighten(color: str, amount: float) -> str:
    q = qcolor(color)
    h, s, l_, a = q.getHslF()
    q.setHslF(h, s, max(0.0, min(1.0, l_ + amount)), a)
    return q.name()


__all__ = ["Palette", "LIGHT", "DARK", "p", "set_mode", "qcolor", "font", "tfont", "apply_palette", "replace"]
