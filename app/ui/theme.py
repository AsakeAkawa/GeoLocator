"""Light, Apple-inspired visual system for GeoLocator.

Design tokens follow DESIGN-apple.md: one Action Blue, ink/parchment/white surfaces,
hairline borders, restrained radii (18px cards / 11px capsules / pill CTAs), no gradients
and no shadows on chrome.  The whole Qt palette is set explicitly so the app stays
readable even when Windows itself is in dark mode.
"""
from __future__ import annotations

from pathlib import Path

from PySide6.QtGui import QColor, QFont, QFontDatabase, QIcon, QPalette
from PySide6.QtWidgets import QApplication

ROOT = Path(__file__).resolve().parents[2]
FONT_DIR = ROOT / "assets" / "fonts"

T = {
    "primary": "#0066cc",
    "primary_focus": "#0071e3",
    "primary_on_dark": "#2997ff",
    "ink": "#1d1d1f",
    "muted": "#7a7a7a",
    "muted_soft": "#6e6e73",
    "hairline": "#e0e0e0",
    "divider": "#f0f0f0",
    "canvas": "#ffffff",
    "parchment": "#f5f5f7",
    "pearl": "#fafafc",
    "tile_dark": "#1d1d1f",
    "chip": "#d2d2d7",
    "disabled": "#a0a0a5",
}

FONT_FAMILIES = ["Inter", "Microsoft YaHei UI", "Microsoft YaHei", "Segoe UI", "sans-serif"]

QSS = """
/* ---------------------------------------------------------------- base */
QWidget { color: #1d1d1f; font-size: 13px; }
QLabel { background: transparent; color: #1d1d1f; }
QMainWindow { background: #f5f5f7; }
QDialog { background: #ffffff; }
QToolTip { background: #1d1d1f; color: #ffffff; border: none; padding: 6px 10px; }

/* menu + toolbar */
QMenuBar { background: #ffffff; color: #1d1d1f; padding: 2px 10px; border-bottom: 1px solid #f0f0f0; }
QMenuBar::item { background: transparent; color: #1d1d1f; padding: 7px 11px; border-radius: 999px; }
QMenuBar::item:selected { background: #f5f5f7; }
QMenuBar::item:pressed { background: #e8e8ed; }
QMenu { background: #ffffff; color: #1d1d1f; border: 1px solid #e0e0e0; padding: 6px; }
QMenu::item { color: #1d1d1f; padding: 7px 26px 7px 12px; border-radius: 8px; background: transparent; }
QMenu::item:selected { background: #e8f2fc; color: #0066cc; }
QMenu::item:disabled { color: #a0a0a5; }
QMenu::separator { height: 1px; background: #e0e0e0; margin: 6px 8px; }
QToolBar { background: #ffffff; border: none; border-bottom: 1px solid #e0e0e0; spacing: 4px; padding: 7px 16px; }
QToolBar::separator { background: #e0e0e0; width: 1px; margin: 6px 8px; }
QToolBar QToolButton { color: #1d1d1f; background: transparent; border: none; border-radius: 999px;
    padding: 7px 12px; font-size: 13px; }
QToolBar QToolButton:hover { background: #f5f5f7; }
QToolBar QToolButton:pressed { background: #e8e8ed; }
QToolBar QToolButton:disabled { color: #b3b3b8; }
QToolBar QToolButton#primaryToolButton { background: #0066cc; color: #ffffff; font-weight: 600; padding: 7px 16px; }
QToolBar QToolButton#primaryToolButton:hover { background: #0071e3; color: #ffffff; }
QToolBar QToolButton#primaryToolButton:pressed { background: #0055aa; color: #ffffff; }
QToolBar QToolButton#primaryToolButton:disabled { background: #d2d2d7; color: #ffffff; }
QToolBar QLabel#brandLabel { color: #1d1d1f; font-size: 17px; font-weight: 600; padding: 0 10px 0 2px; }

/* status bar */
QStatusBar { background: #f5f5f7; color: #7a7a7a; border-top: 1px solid #e0e0e0; }
QStatusBar QLabel { color: #7a7a7a; font-size: 12px; }
QStatusBar::item { border: none; }

/* docks: native title bars are hidden; panels draw their own headers */
QDockWidget { color: #1d1d1f; border: none; }
QWidget#leftPanel { background: #f5f5f7; }
QWidget#rightPanel { background: #ffffff; }
QWidget#leftPanel QLabel, QWidget#rightPanel QLabel { color: #1d1d1f; }
QLabel#panelTitle { font-size: 21px; font-weight: 600; color: #1d1d1f; }
QLabel#panelSubtitle { font-size: 12px; color: #7a7a7a; }
QLabel#stepTitle { font-size: 14px; font-weight: 600; color: #1d1d1f; }
QLabel#fieldCaption { font-size: 12px; font-weight: 600; color: #6e6e73; padding-top: 14px; padding-bottom: 3px; }
QLabel#hintLabel { font-size: 12px; color: #7a7a7a; }
QLabel#infoLabel { font-size: 12px; color: #1d1d1f; }
QLabel#mutedField { font-size: 12px; color: #6e6e73; }

/* cards */
QFrame#card { background: #ffffff; border: 1px solid #e0e0e0; border-radius: 18px; }
QFrame#hairline { background: #e0e0e0; border: none; min-height: 1px; max-height: 1px; }

/* inputs */
QLineEdit, QComboBox, QAbstractSpinBox, QPlainTextEdit {
    background: #ffffff; color: #1d1d1f;
    border: 1px solid #d2d2d7; border-radius: 8px;
    padding: 6px 9px; min-height: 18px;
    selection-background-color: #0066cc; selection-color: #ffffff;
    font-size: 13px;
}
QLineEdit:hover, QComboBox:hover, QAbstractSpinBox:hover, QPlainTextEdit:hover { border-color: #b8b8bf; }
QLineEdit:focus, QComboBox:focus, QAbstractSpinBox:focus, QPlainTextEdit:focus {
    border: 2px solid #0066cc; padding: 5px 8px;
}
QLineEdit:disabled, QComboBox:disabled, QAbstractSpinBox:disabled, QPlainTextEdit:disabled {
    color: #a0a0a5; background: #f5f5f7; border-color: #e0e0e0;
}
QLineEdit#searchEdit { border-radius: 999px; padding: 10px 15px; font-size: 14px; min-height: 20px; }
QLineEdit#searchEdit:focus { border: 2px solid #0066cc; padding: 9px 14px; }
QComboBox { padding-right: 22px; }
QComboBox::drop-down { subcontrol-origin: padding; subcontrol-position: top right; border: none; width: 22px; background: transparent; }
QComboBox::down-arrow { image: url(__CHEVRON_DOWN__); width: 12px; height: 12px; }
QComboBox QAbstractItemView { background: #ffffff; color: #1d1d1f; border: 1px solid #e0e0e0; outline: 0;
    selection-background-color: #e8f2fc; selection-color: #0066cc; padding: 4px; }
QAbstractSpinBox::up-button, QAbstractSpinBox::down-button {
    subcontrol-origin: border; width: 18px; background: #fafafc; border-left: 1px solid #e0e0e0;
}
QAbstractSpinBox::up-button { subcontrol-position: top right; border-top-right-radius: 8px; }
QAbstractSpinBox::down-button { subcontrol-position: bottom right; border-bottom-right-radius: 8px; }
QAbstractSpinBox::up-button:hover, QAbstractSpinBox::down-button:hover { background: #f0f0f4; }
QAbstractSpinBox::up-arrow { image: url(__CHEVRON_UP__); width: 10px; height: 10px; }
QAbstractSpinBox::down-arrow { image: url(__CHEVRON_DOWN__); width: 10px; height: 10px; }
QPlainTextEdit { padding: 8px 10px; }

/* checkboxes: explicit light-mode-friendly indicators (generated PNGs in assets/icons) */
QCheckBox { color: #1d1d1f; spacing: 8px; background: transparent; }
QCheckBox:disabled { color: #a0a0a5; }
QCheckBox::indicator { width: 18px; height: 18px; }
QCheckBox::indicator:unchecked { image: url(__CHECK_OFF__); }
QCheckBox::indicator:checked { image: url(__CHECK_ON__); }
QCheckBox::indicator:unchecked:disabled { image: url(__CHECK_OFF_DISABLED__); }
QCheckBox::indicator:checked:disabled { image: url(__CHECK_ON_DISABLED__); }

/* lists */
QListWidget { background: #ffffff; color: #1d1d1f; border: 1px solid #e0e0e0; border-radius: 11px; outline: 0; padding: 4px; }
QListWidget::item { color: #1d1d1f; padding: 6px 7px; border-radius: 7px; }
QListWidget::item:hover { background: #f5f5f7; }
QListWidget::item:selected { background: #e8f2fc; color: #1d1d1f; }
QListWidget::item:disabled { color: #a0a0a5; }
QListWidget::indicator { width: 16px; height: 16px; }
QListWidget::indicator:unchecked { image: url(__CHECK_OFF__); }
QListWidget::indicator:checked { image: url(__CHECK_ON__); }
QListWidget::indicator:unchecked:disabled { image: url(__CHECK_OFF_DISABLED__); }
QListWidget::indicator:checked:disabled { image: url(__CHECK_ON_DISABLED__); }
QAbstractScrollArea { background: transparent; }

/* buttons: primary blue pill / ghost secondary pill / pearl utility capsule / dark utility */
QPushButton {
    background: #ffffff; color: #0066cc; border: 1px solid #0066cc; border-radius: 999px;
    padding: 7px 14px; font-size: 13px; min-height: 16px;
}
QPushButton:hover { background: #f2f8ff; }
QPushButton:pressed { background: #e1efff; }
QPushButton:disabled { color: #a0a0a5; border-color: #e0e0e0; background: #fafafc; }
QPushButton#primaryButton { background: #0066cc; color: #ffffff; border: 1px solid #0066cc;
    font-weight: 600; font-size: 14px; padding: 10px 18px; }
QPushButton#primaryButton:hover { background: #0071e3; border-color: #0071e3; }
QPushButton#primaryButton:pressed { background: #0055aa; border-color: #0055aa; }
QPushButton#pearlButton { background: #fafafc; color: #1d1d1f; border: 1px solid #e0e0e0; border-radius: 11px; padding: 9px 14px; }
QPushButton#pearlButton:hover { background: #f0f0f2; }
QPushButton#dangerButton { background: #1d1d1f; color: #ffffff; border: 1px solid #1d1d1f; border-radius: 8px; padding: 8px 14px; }
QPushButton#dangerButton:hover { background: #333336; border-color: #333336; }

/* scrollbars */
QScrollBar:vertical { background: transparent; width: 10px; margin: 4px 2px 4px 0; }
QScrollBar::handle:vertical { background: #c7c7cc; min-height: 32px; border-radius: 4px; }
QScrollBar::handle:vertical:hover { background: #a8a8ae; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background: transparent; }
QScrollBar:horizontal { background: transparent; height: 10px; margin: 0 4px 2px 4px; }
QScrollBar::handle:horizontal { background: #c7c7cc; min-width: 32px; border-radius: 4px; }
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal { width: 0; }
QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal { background: transparent; }

/* misc */
QFrame#card QScrollArea { background: transparent; }
QDialogButtonBox QPushButton { min-width: 84px; }
"""


def apply_theme(app: QApplication | None = None):
    """Install the light theme once. Safe to call after a dark system palette exists."""
    app = app or QApplication.instance()
    if app is None:
        return None
    if getattr(app, "_geolocator_theme_applied", False):
        return app
    app.setStyle("Fusion")

    # Bundle Inter (SIL OFL) for Latin/numerals; Chinese glyphs fall back to Microsoft YaHei UI.
    for f in ("Inter[opsz,wght].ttf", "InterVariable.ttf"):
        fp = FONT_DIR / f
        if fp.exists():
            try:
                QFontDatabase.addApplicationFont(str(fp))
            except Exception:
                pass
    family = ["Inter", "Microsoft YaHei UI", "Microsoft YaHei", "Segoe UI"]
    try:
        available = set(QFontDatabase.families())
        family = [x for x in family if x in available] or ["Segoe UI"]
    except Exception:
        pass
    font = QFont()
    try:
        font.setFamilies(family)
    except Exception:
        font.setFamily(family[0])
    font.setPointSizeF(10.0)
    app.setFont(font)

    c = T
    p = QPalette()
    roles = [
        (QPalette.ColorRole.Window, c["parchment"]),
        (QPalette.ColorRole.WindowText, c["ink"]),
        (QPalette.ColorRole.Base, c["canvas"]),
        (QPalette.ColorRole.AlternateBase, c["pearl"]),
        (QPalette.ColorRole.ToolTipBase, c["ink"]),
        (QPalette.ColorRole.ToolTipText, "#ffffff"),
        (QPalette.ColorRole.Text, c["ink"]),
        (QPalette.ColorRole.Button, c["canvas"]),
        (QPalette.ColorRole.ButtonText, c["ink"]),
        (QPalette.ColorRole.BrightText, "#ffffff"),
        (QPalette.ColorRole.Highlight, c["primary"]),
        (QPalette.ColorRole.HighlightedText, "#ffffff"),
        (QPalette.ColorRole.Link, c["primary"]),
        (QPalette.ColorRole.LinkVisited, c["primary"]),
        (QPalette.ColorRole.PlaceholderText, c["muted"]),
        (QPalette.ColorRole.Light, "#ffffff"),
        (QPalette.ColorRole.Midlight, c["divider"]),
        (QPalette.ColorRole.Mid, c["chip"]),
        (QPalette.ColorRole.Dark, c["muted"]),
        (QPalette.ColorRole.Shadow, c["ink"]),
    ]
    for role, col in roles:
        p.setColor(QPalette.ColorGroup.Active, role, QColor(col))
        p.setColor(QPalette.ColorGroup.Inactive, role, QColor(col))
        p.setColor(QPalette.ColorGroup.Disabled, role, QColor(col))
    # disabled foregrounds / highlights
    for role, col in [(QPalette.ColorRole.WindowText, c["disabled"]), (QPalette.ColorRole.Text, c["disabled"]),
                      (QPalette.ColorRole.ButtonText, c["disabled"]), (QPalette.ColorRole.Highlight, c["chip"]),
                      (QPalette.ColorRole.HighlightedText, c["muted"])]:
        p.setColor(QPalette.ColorGroup.Disabled, role, QColor(col))
    app.setPalette(p)
    ico = ROOT / "assets" / "icons"
    qss = (QSS.replace("__CHECK_OFF__", (ico / "check_off.png").as_posix())
              .replace("__CHECK_ON__", (ico / "check_on.png").as_posix())
              .replace("__CHECK_OFF_DISABLED__", (ico / "check_off_disabled.png").as_posix())
              .replace("__CHECK_ON_DISABLED__", (ico / "check_on_disabled.png").as_posix())
              .replace("__CHEVRON_DOWN__", (ico / "chevron_down.png").as_posix())
              .replace("__CHEVRON_UP__", (ico / "chevron_up.png").as_posix()))
    app.setStyleSheet(qss)
    _app_icon = ROOT / "assets" / "geolocator.ico"
    if _app_icon.exists():
        app.setWindowIcon(QIcon(str(_app_icon)))
    app._geolocator_theme_applied = True
    return app


# convenience for hand-drawn widgets (canvas, previews)
CANVAS_BG = "#f5f5f7"
PAGE_BG = "#ffffff"
INK = "#1d1d1f"
MUTED = "#7a7a7a"
HAIRLINE = "#e0e0e0"
PRIMARY = "#0066cc"
