"""Document tabs: several PDFs open in one window.

The window has one page view and one set of panels; a tab holds everything that belongs to its document
(undo history, page, zoom, search) while another one is shown. `MainWindow.doc` is always the shown document.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QColor, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import QHBoxLayout, QTabBar, QToolButton, QWidget

from ..core.document import PdfDocument
from ..i18n import tr
from . import icons, theme


def same_file(a: str | None, b: str | None) -> bool:
    return bool(a and b) and os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))


@dataclass(eq=False)
class DocTab:
    """An open document and how it was being looked at."""
    doc: PdfDocument
    zoom: float | None = None  # None: not shown yet
    scroll: tuple[int, int] = (0, 0)  # horizontal, vertical
    pages: list[int] = field(default_factory=list)  # selected in the page panel
    thumbnails: tuple[int, list[QIcon]] | None = None  # document revision, pictures
    forms_open: bool = False
    find_open: bool = False
    find_text: str = ""
    replace_text: str = ""
    hits: list = field(default_factory=list)
    hit_index: int | None = None
    title: str | None = None  # shown while the document has no file of its own

    @property
    def name(self) -> str:
        return os.path.basename(self.doc.path) if self.doc.path else self.title or tr("Untitled")


def _dot(color: str) -> QIcon:
    pix = QPixmap(30, 30)
    pix.fill(Qt.GlobalColor.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(color))
    p.drawEllipse(6, 6, 18, 18)
    p.end()
    pix.setDevicePixelRatio(3)
    return QIcon(pix)


class _Bar(QTabBar):
    middleClicked = Signal(int)

    def mouseReleaseEvent(self, e):
        index = self.tabAt(e.position().toPoint())
        if e.button() == Qt.MouseButton.MiddleButton and index >= 0:
            self.middleClicked.emit(index)
            return
        super().mouseReleaseEvent(e)


class TabStrip(QWidget):
    """The row of tabs above the pages. It only shows the tabs; the window decides what happens."""
    selected = Signal(object)  # DocTab, after another tab became the current one
    closeRequested = Signal(object)  # DocTab
    openRequested = Signal()

    def __init__(self):
        super().__init__()
        self.setObjectName("tabStrip")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.bar = _Bar()
        self.bar.setObjectName("documentTabs")
        self.bar.setMovable(True)
        self.bar.setExpanding(False)
        self.bar.setDrawBase(False)
        self.bar.setElideMode(Qt.TextElideMode.ElideMiddle)
        self.bar.setUsesScrollButtons(True)
        self.bar.setIconSize(QSize(10, 10))
        self.bar.setAccessibleName(tr("Open documents"))
        self.bar.currentChanged.connect(self._current_changed)
        self.bar.middleClicked.connect(lambda i: self.closeRequested.emit(self.bar.tabData(i)))
        self._open = QToolButton()
        self._open.setToolTip(tr("Open another PDF"))
        self._open.setAccessibleName(self._open.toolTip())
        self._open.clicked.connect(self.openRequested)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(6, 4, 6, 0)
        lay.setSpacing(2)
        lay.addWidget(self.bar)
        lay.addWidget(self._open)
        lay.addStretch(1)
        self._restyle()
        theme.changed.connect(self._restyle)
        self.hide()

    # ---- tabs ----------------------------------------------------------------------

    def tabs(self) -> list[DocTab]:
        """All tabs, in the order shown."""
        return [self.bar.tabData(i) for i in range(self.bar.count())]

    def current(self) -> DocTab | None:
        return self.bar.tabData(self.bar.currentIndex()) if self.bar.count() else None

    def find(self, path: str) -> DocTab | None:
        return next((t for t in self.tabs() if same_file(t.doc.path, path)), None)

    def add(self, tab: DocTab) -> None:
        """Add a tab after the current one and select it."""
        self.bar.blockSignals(True)  # the first tab becomes current before it has its data
        index = self.bar.insertTab(self.bar.currentIndex() + 1, tab.name)
        self.bar.setTabData(index, tab)
        close = QToolButton()
        close.setObjectName("tabClose")
        close.setIcon(icons.icon("close"))
        close.setIconSize(QSize(12, 12))
        close.setToolTip(tr("Close tab") + " (Ctrl+W)")
        close.setAccessibleName(tr("Close tab"))
        close.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        close.clicked.connect(lambda: self.closeRequested.emit(tab))
        self.bar.setTabButton(index, QTabBar.ButtonPosition.RightSide, close)
        self.bar.setCurrentIndex(index)
        self.bar.blockSignals(False)
        self.refresh()
        self.selected.emit(tab)

    def remove(self, tab: DocTab) -> None:
        self.bar.removeTab(self.tabs().index(tab))
        self.refresh()

    def select(self, tab: DocTab) -> None:
        self.bar.setCurrentIndex(self.tabs().index(tab))

    def step(self, by: int) -> None:
        if self.bar.count() > 1:
            self.bar.setCurrentIndex((self.bar.currentIndex() + by) % self.bar.count())

    def refresh(self) -> None:
        """Update names and the marks for unsaved changes."""
        tabs = self.tabs()
        names = [t.name.lower() for t in tabs]
        dot = _dot(theme.current().accent)
        for i, tab in enumerate(tabs):
            label = tab.name
            if names.count(label.lower()) > 1 and tab.doc.path:  # tell files with the same name apart
                label += f" ({os.path.basename(os.path.dirname(tab.doc.path))})"
            self.bar.setTabText(i, label.replace("&", "&&"))
            self.bar.setTabIcon(i, dot if tab.doc.dirty else QIcon())
            tip = tab.doc.path or tab.name
            self.bar.setTabToolTip(i, tip + "\n" + tr("Unsaved changes") if tab.doc.dirty else tip)
        self.setVisible(bool(tabs))

    def _current_changed(self, index: int):
        if index >= 0:
            self.selected.emit(self.bar.tabData(index))

    # ---- look ------------------------------------------------------------------------

    def _restyle(self):
        t = theme.current()
        self.setStyleSheet(f"""
#tabStrip {{ background: {t.panel}; }}
#documentTabs {{ background: transparent; }}
#documentTabs::tab {{ background: transparent; color: {t.muted}; border: 1px solid transparent; border-bottom: none;
    border-top-left-radius: 8px; border-top-right-radius: 8px; padding: 6px 6px 6px 12px; margin-right: 2px;
    max-width: 230px; min-width: 60px; }}
#documentTabs::tab:hover {{ background: {t.card}; color: {t.text}; }}
#documentTabs::tab:selected {{ background: {t.window}; color: {t.text}; border-color: {t.line}; }}
#documentTabs QToolButton {{ background: {t.card}; border-radius: 6px; padding: 3px; }}
#documentTabs QToolButton#tabClose {{ background: transparent; }}
#documentTabs QToolButton#tabClose:hover {{ background: {t.line}; }}
""")
        self._open.setIcon(icons.icon("plus"))
        for i in range(self.bar.count()):
            self.bar.tabButton(i, QTabBar.ButtonPosition.RightSide).setIcon(icons.icon("close"))
        self.refresh()
