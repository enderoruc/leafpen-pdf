"""Color themes: one small set of named colors drives the palette, the style sheet and the icons."""
from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QApplication


@dataclass(frozen=True)
class Theme:
    name: str
    dark: bool
    window: str  # behind the pages
    panel: str  # toolbars, side panels, menus
    card: str  # raised or hovered surfaces, input fields
    text: str
    muted: str  # secondary text
    accent: str
    on_accent: str  # text and icons on the accent color
    line: str  # borders


THEMES = {t.name: t for t in (
    Theme("forest", True, "#14201a", "#1b2a22", "#24382d", "#e8f3ec", "#9fb8a9", "#4ade80", "#06301a", "#2f4739"),
    Theme("paper", False, "#eeebdf", "#fbfaf5", "#ece9dc", "#22302a", "#5d6b63", "#15803d", "#ffffff", "#d3cebb"),
    Theme("night", True, "#15161c", "#1d1f28", "#292c38", "#eceef6", "#a3a8ba", "#a5b4fc", "#1e1b4b", "#353947"),
)}
DEFAULT = "system"  # follows the light or dark setting of Windows


def resolve(preference: str, system_dark: bool) -> Theme:
    """The theme for a stored preference; anything unknown follows the system."""
    return THEMES.get(preference) or THEMES["forest" if system_dark else "paper"]


class _Notifier(QObject):
    changed = Signal()


_notifier = _Notifier()
changed = _notifier.changed  # emitted after the theme changed; widgets then renew icons and custom colors
_current = THEMES["forest"]
_preference = DEFAULT


def current() -> Theme:
    return _current


def _palette(t: Theme) -> QPalette:
    pal = QPalette()
    R = QPalette.ColorRole
    for role, color in ((R.Window, t.panel), (R.WindowText, t.text), (R.Base, t.card), (R.AlternateBase, t.panel),
                        (R.Text, t.text), (R.Button, t.card), (R.ButtonText, t.text), (R.BrightText, "#ffffff"),
                        (R.ToolTipBase, t.card), (R.ToolTipText, t.text), (R.PlaceholderText, t.muted),
                        (R.Highlight, t.accent), (R.HighlightedText, t.on_accent), (R.Link, t.accent),
                        (R.Accent, t.accent), (R.Mid, t.line)):
        pal.setColor(role, QColor(color))
    faded = QColor(t.muted)
    faded.setAlpha(130)
    for role in (R.WindowText, R.Text, R.ButtonText):
        pal.setColor(QPalette.ColorGroup.Disabled, role, faded)
    return pal


def stylesheet(t: Theme) -> str:
    return f"""
QToolTip {{ background: {t.card}; color: {t.text}; border: 1px solid {t.line}; padding: 4px 6px; }}
QMenuBar {{ background: {t.panel}; padding: 2px 6px; }}
QMenuBar::item {{ padding: 5px 10px; border-radius: 6px; background: transparent; }}
QMenuBar::item:selected {{ background: {t.card}; }}
QMenu {{ background: {t.panel}; border: 1px solid {t.line}; padding: 5px; }}
QMenu::item {{ padding: 6px 26px 6px 12px; border-radius: 6px; }}
QMenu::item:selected {{ background: {t.card}; }}
QMenu::item:disabled {{ color: {t.muted}; }}
QMenu::icon {{ padding-left: 8px; }}
QMenu::separator {{ height: 1px; background: {t.line}; margin: 5px 8px; }}
QToolBar {{ background: {t.panel}; border: none; border-bottom: 1px solid {t.line}; padding: 4px 8px; spacing: 2px; }}
QToolBar::separator {{ width: 1px; background: {t.line}; margin: 8px 6px; }}
QToolButton {{ background: transparent; border: none; border-radius: 8px; padding: 5px 7px; }}
QToolButton:hover {{ background: {t.card}; }}
QToolButton:pressed {{ background: {t.line}; }}
QToolButton:checked {{ background: {t.accent}; color: {t.on_accent}; }}
QToolButton[popupMode="1"] {{ padding-right: 17px; }}
QToolButton::menu-indicator {{ image: none; }}
QToolButton::menu-button {{ border: none; width: 15px; border-radius: 8px; }}
QToolButton::menu-button:hover {{ background: {t.line}; }}
#toolsToolbar QToolButton {{ font-size: 11px; }}
#primaryButton {{ background: {t.accent}; color: {t.on_accent}; font-weight: 600; border: none;
    border-radius: 8px; padding: 8px 14px; }}
#primaryButton:hover {{ background: {QColor(t.accent).lighter(108).name()}; }}
#primaryButton:disabled {{ background: {t.card}; color: {t.muted}; }}
QPushButton {{ background: {t.card}; border: 1px solid {t.line}; border-radius: 7px; padding: 6px 14px; }}
QPushButton:hover {{ border-color: {t.accent}; }}
QPushButton:default {{ border-color: {t.accent}; }}
QPushButton:disabled {{ color: {t.muted}; }}
QLineEdit {{ background: {t.card}; border: 1px solid {t.line};
    border-radius: 6px; padding: 4px 6px; selection-background-color: {t.accent};
    selection-color: {t.on_accent}; }}
QLineEdit:focus {{ border-color: {t.accent}; }}
QDockWidget::title {{ background: {t.panel}; padding: 8px 10px; }}
QStatusBar {{ background: {t.panel}; border-top: 1px solid {t.line}; }}
QStatusBar::item {{ border: none; }}
QScrollArea, #pageContainer, #startPage {{ background: {t.window}; border: none; }}
QDialog QScrollArea, QDockWidget QScrollArea {{ background: transparent; }}
QListWidget, QTreeWidget {{ background: {t.panel}; border: 1px solid {t.line}; border-radius: 8px; outline: 0; }}
#pageThumbnails {{ border: none; }}
QListWidget::item, QTreeWidget::item {{ border-radius: 6px; }}
QListWidget::item:selected, QTreeWidget::item:selected {{ background: {t.accent}; color: {t.on_accent}; }}
QTabBar::tab {{ background: transparent; padding: 7px 12px; border-top: 2px solid transparent; color: {t.muted}; }}
QTabBar::tab:selected {{ color: {t.text}; border-top-color: {t.accent}; }}
QScrollBar:vertical {{ background: transparent; width: 11px; margin: 0; }}
QScrollBar:horizontal {{ background: transparent; height: 11px; margin: 0; }}
QScrollBar::handle {{ background: {t.line}; border-radius: 4px; margin: 2px; }}
QScrollBar::handle:vertical {{ min-height: 32px; }}
QScrollBar::handle:horizontal {{ min-width: 32px; }}
QScrollBar::handle:hover {{ background: {t.muted}; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}
"""


def _system_dark(app: QApplication) -> bool:
    return app.styleHints().colorScheme() == Qt.ColorScheme.Dark


def apply(app: QApplication, preference: str) -> Theme:
    """Switch the whole application to a theme (a name in `THEMES`, or "system")."""
    global _current, _preference
    first = app.style().objectName().lower() != "fusion"
    if first:  # the native style ignores parts of a palette and a style sheet
        app.setStyle("Fusion")
        app.styleHints().colorSchemeChanged.connect(lambda _s: _follow_system(app))
    _preference = preference if preference in THEMES else DEFAULT
    hints = app.styleHints()
    if _preference == DEFAULT:
        hints.unsetColorScheme()
    _current = resolve(_preference, _system_dark(app))
    if _preference != DEFAULT:  # also colors the title bar
        hints.setColorScheme(Qt.ColorScheme.Dark if _current.dark else Qt.ColorScheme.Light)
    app.setPalette(_palette(_current))
    app.setStyleSheet(stylesheet(_current))
    changed.emit()
    return _current


def _follow_system(app: QApplication) -> None:
    """Windows switched between light and dark while the app is open."""
    if _preference == DEFAULT and resolve(DEFAULT, _system_dark(app)) is not _current:
        apply(app, DEFAULT)
