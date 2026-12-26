"""Links in the page view: following them in the Browse tool, and adding or changing them with the Link tool."""
from __future__ import annotations

import pymupdf
from PySide6.QtCore import QPointF, QRectF, Qt, QUrl
from PySide6.QtGui import QColor, QDesktopServices, QPainter, QPen
from PySide6.QtWidgets import (QApplication, QDialog, QDialogButtonBox, QGridLayout, QLabel, QLineEdit,
                               QPlainTextEdit, QRadioButton, QSpinBox, QVBoxLayout)

from ..core import links
from ..core.links import Link
from ..i18n import tr
from . import theme

_CLICK_PX = 4  # a press that moves farther selects text or drags the page instead


class LinkLayer:
    """The links of the shown document, for the page widgets."""

    def __init__(self, view):
        self.view = view
        self._shown = (None, -1)  # document, revision
        self._links: dict[int, list[Link]] = {}
        self._pressed: tuple[Link, QPointF] | None = None

    def on_page(self, pno: int) -> list[Link]:
        doc = self.view.doc
        if doc is None:
            return []
        if self._shown != (doc, doc.revision):
            self._shown, self._links = (doc, doc.revision), {}
        if pno not in self._links:
            self._links[pno] = doc.links(pno)
        return self._links[pno]

    def at(self, pno: int, x: float, y: float) -> Link | None:
        """The link at a display position; the topmost one if they overlap."""
        return next((k for k in reversed(self.on_page(pno)) if pymupdf.Point(x, y) in k.rect), None)

    def press(self, widget, pos: QPointF):
        link = self.at(widget.pno, *widget._pt(pos))
        self._pressed = (link, pos) if link is not None else None

    def release(self, widget, pos: QPointF):
        """Follow the link if it was clicked, not dragged over."""
        pressed, self._pressed = self._pressed, None
        if pressed is not None and (pos - pressed[1]).manhattanLength() < _CLICK_PX:
            self.view.linkClicked.emit(pressed[0])

    def hover(self, widget, pos: QPointF) -> bool:
        """Show where the link under the mouse leads. Returns True if there is one."""
        link = self.at(widget.pno, *widget._pt(pos))
        tip = describe(link) if link is not None else ""
        if widget.toolTip() != tip:
            widget.setToolTip(tip)
        return link is not None

    def paint(self, pno: int, p: QPainter):
        """Outline every link (in the Link tool, where they are edited)."""
        color, z = QColor(theme.current().accent), self.view.zoom
        p.setPen(QPen(color, 1.2, Qt.PenStyle.DashLine))
        color.setAlpha(28)
        p.setBrush(color)
        for link in self.on_page(pno):
            r = link.rect
            p.drawRect(QRectF(r.x0 * z, r.y0 * z, r.width * z, r.height * z))


def describe(link: Link) -> str:
    if link.target >= 0:
        return tr("Go to page {number}", number=link.target + 1)
    if link.uri:
        # A plain tooltip is one line, so a long address is cut; the question before opening shows all of it.
        address = links.shown(links.web_url(link.uri))
        return address if len(address) <= 90 else address[:89] + "…"
    return tr("This link opens a file or runs an action; it is blocked.")


class OpenLinkDialog(QDialog):
    """Shows the whole address and asks before anything leaves the app."""

    def __init__(self, parent, url: QUrl):
        super().__init__(parent)
        self.setWindowTitle(tr("Open link"))
        mail = url.scheme().lower() == "mailto"
        question = QLabel(tr("Write an email to this address?") if mail
                          else tr("Open this address in your browser?"))
        self.address = QPlainTextEdit(links.shown(url))
        self.address.setReadOnly(True)
        self.address.setAccessibleName(tr("Web address"))
        self.address.setFixedHeight(84)
        lay = QVBoxLayout(self)
        lay.addWidget(question)
        lay.addWidget(self.address)
        if not mail:
            host = bytes(QUrl.toAce(url.host())).decode("ascii") or url.host()
            site = QLabel(tr("Site: {host}", host=host))
            site.setTextFormat(Qt.TextFormat.PlainText)
            site.setWordWrap(True)
            lay.addWidget(site)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        open_button = buttons.addButton(tr("Open"), QDialogButtonBox.ButtonRole.AcceptRole)
        open_button.setObjectName("primaryButton")
        open_button.setDefault(True)
        copy = buttons.addButton(tr("Copy address"), QDialogButtonBox.ButtonRole.ActionRole)
        copy.clicked.connect(lambda: QApplication.clipboard().setText(self.address.toPlainText()))
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        lay.addWidget(buttons)
        self.resize(480, 200)
        open_button.setFocus()


class LinkDialog(QDialog):
    """Where a link leads: a web address or a page of this document."""

    def __init__(self, parent, page_count: int, link: Link | None = None, page: int = 0):
        super().__init__(parent)
        self.setWindowTitle(tr("Add link") if link is None else tr("Edit link"))
        self.removed = False
        self.uri, self.target = "", -1  # the result: one of them
        self.to_web = QRadioButton(tr("Web or email address:"))
        self.to_page = QRadioButton(tr("Page in this document:"))
        self.address = QLineEdit(link.uri if link is not None else "")
        self.address.setPlaceholderText(tr("example.com or name@example.com"))
        self.address.setAccessibleName(tr("Web address"))
        self.page = QSpinBox()
        self.page.setRange(1, page_count)
        self.page.setSuffix(tr(" of {total}", total=page_count))
        self.page.setValue((link.target if link is not None and link.target >= 0 else page) + 1)
        self.page.setAccessibleName(tr("Page in this document:"))
        self.error = QLabel()
        self.error.setWordWrap(True)
        self.error.hide()
        grid = QGridLayout()
        grid.addWidget(self.to_web, 0, 0)
        grid.addWidget(self.address, 0, 1)
        grid.addWidget(self.to_page, 1, 0)
        grid.addWidget(self.page, 1, 1, Qt.AlignmentFlag.AlignLeft)
        grid.setColumnStretch(1, 1)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self._check)
        buttons.rejected.connect(self.reject)
        lay = QVBoxLayout(self)
        lay.addLayout(grid)
        if link is not None and link.other:
            note = QLabel(tr("This link opens a file or runs an action; it is blocked."))
            note.setWordWrap(True)
            lay.addWidget(note)
        lay.addWidget(self.error)
        lay.addWidget(buttons)
        if link is not None:
            remove = buttons.addButton(tr("Remove link"), QDialogButtonBox.ButtonRole.ResetRole)
            remove.clicked.connect(self._remove)
        self.to_web.toggled.connect(lambda _on: self._update())
        (self.to_page if link is not None and link.target >= 0 else self.to_web).setChecked(True)
        self._update()
        self.resize(460, self.sizeHint().height())

    def _update(self):
        web = self.to_web.isChecked()
        self.address.setEnabled(web)
        self.page.setEnabled(not web)
        self.error.hide()
        (self.address if web else self.page).setFocus()

    def _check(self):
        if self.to_page.isChecked():
            self.target = self.page.value() - 1
        else:
            address = links.complete_address(self.address.text())
            if address is None:
                self.error.setText(tr("Enter a web address (http, https) or an email address."))
                self.error.show()
                self.address.setFocus()
                return
            self.uri = address
        self.accept()

    def _remove(self):
        self.removed = True
        self.accept()


def open_url(url: QUrl):
    QDesktopServices.openUrl(url)


def follow(window, link: Link):
    """What a click on a link does. Only pages, web and email addresses are ever opened."""
    if link.target >= 0:
        window.view.go_to(link.target, link.point[1] if link.point else 0)
        return
    url = links.web_url(link.uri) if link.uri else None
    if url is None:
        window.statusBar().showMessage(tr("This link opens a file or runs an action; it is blocked."), 6000)
    elif OpenLinkDialog(window, url).exec():
        open_url(url)


def edit(window, link: Link):
    if not link.xref:
        window.statusBar().showMessage(tr("This link cannot be changed."), 6000)
        return
    dlg = LinkDialog(window, window.doc.page_count, link, link.page)
    if not dlg.exec():
        return
    if dlg.removed:
        window._run(lambda: window.doc.delete_link(link), [link.page])
    elif (dlg.uri, dlg.target) != (link.uri, link.target):
        window._run(lambda: window.doc.change_link(link, dlg.uri, dlg.target), [link.page])


def add(window, areas: list[tuple[int, list[pymupdf.Rect]]]):
    """Ask where the link leads and put it over the areas: (page, display rects) pairs."""
    dlg = LinkDialog(window, window.doc.page_count, page=areas[0][0])
    if dlg.exec():
        window._run(lambda: window.doc.add_links(areas, dlg.uri, dlg.target), [pno for pno, _ in areas])


def drawn(window, pno: int, rect: pymupdf.Rect):
    """The Link tool was used: a click changes a link, a drag adds one."""
    if rect.width < 3 and rect.height < 3:
        link = window.view.links.at(pno, rect.x0, rect.y0)
        if link is not None:
            edit(window, link)
        else:
            window.statusBar().showMessage(tr("Drag over the place that should become a link."), 5000)
    elif rect.width >= 3 and rect.height >= 3:
        add(window, [(pno, [rect])])


def fill_menu(window, menu, pno: int, x: float, y: float):
    """The link entries of the page's right-click menu."""
    link = window.view.links.at(pno, x, y)
    if link is not None:
        if link.uri:
            address = links.shown(links.web_url(link.uri))
            menu.addAction(tr("Open link"), lambda: follow(window, link))
            menu.addAction(tr("Copy link address"), lambda: QApplication.clipboard().setText(address))
        elif link.target >= 0:
            menu.addAction(describe(link), lambda: follow(window, link))
        menu.addAction(tr("Edit link…"), lambda: edit(window, link))
    elif not window.view.text_select.is_empty():
        areas = window.view.text_select.areas()
        menu.addAction(tr("Add link…"), lambda: add(window, areas))
