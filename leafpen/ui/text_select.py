"""Selecting text with the mouse in the Browse tool, across pages."""
from __future__ import annotations

import time

from PySide6.QtCore import QObject, QPoint, QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QCursor, QPainter
from PySide6.QtWidgets import QApplication

from ..core.textselect import PageText
from . import theme

_SCROLL_MS = 30


class TextSelector(QObject):
    """The selection of a `PageView`: from an anchor to where the mouse is, as (page, position) pairs."""
    changed = Signal()

    def __init__(self, view):
        super().__init__(view)
        self.view = view
        self._anchor: tuple | None = None
        self._focus: tuple | None = None
        self._dragging = False
        self._cache: dict[int, PageText] = {}
        self._revision = None
        self._double: tuple[float, QPoint] | None = None  # when and where the last double click was
        self._scroll = QTimer(self)  # keeps scrolling while the mouse is held outside the view
        self._scroll.setInterval(_SCROLL_MS)
        self._scroll.timeout.connect(self._scroll_on)

    # ---- text and state -----------------------------------------------------------------

    def page(self, pno: int) -> PageText:
        revision = (id(self.view.doc), self.view.doc.revision)
        if revision != self._revision:
            self._revision = revision
            self._cache.clear()
        if pno not in self._cache:
            self._cache[pno] = self.view.doc.page_text(pno)
        return self._cache[pno]

    def _range(self):
        return min(self._anchor, self._focus), max(self._anchor, self._focus)

    def is_empty(self) -> bool:
        return self._anchor is None or self._focus is None or self._anchor == self._focus

    def _parts(self):
        """(page, start, end) for every page with selected text."""
        if self.is_empty():
            return
        (first, start), (last, end) = self._range()
        for pno in range(first, last + 1):
            text = self.page(pno)
            if text.lines:
                yield pno, start if pno == first else text.start(), end if pno == last else text.end()

    def areas(self) -> list[tuple[int, list]]:
        """(page, rects) of the selection, one rect per line."""
        return [(pno, rects) for pno, a, b in self._parts() if (rects := self.page(pno).rects(a, b))]

    def text(self) -> str:
        return "\n".join(t for pno, a, b in self._parts() if (t := self.page(pno).text(a, b)))

    def contains(self, pno: int, x: float, y: float) -> bool:
        return any(p == pno and r.x0 <= x <= r.x1 and r.y0 <= y <= r.y1 for p, rects in self.areas() for r in rects)

    def _set(self, anchor, focus):
        if (anchor, focus) != (self._anchor, self._focus):
            self._anchor, self._focus = anchor, focus
            for w in self.view._pages:
                w.update()
            self.changed.emit()

    def clear(self):
        self._dragging = False
        self._scroll.stop()
        self._set(None, None)

    def select_page(self, pno: int):
        text = self.page(pno)
        self._set((pno, text.start()), (pno, text.end()))

    def select_word(self, pno: int, x: float, y: float) -> bool:
        return self._select(pno, self.page(pno).word(x, y))

    def _select(self, pno: int, found) -> bool:
        if found is None:
            return False
        self._set((pno, found[0]), (pno, found[1]))
        return True

    # ---- mouse (called by the page widgets while the Browse tool is active) ---------------------

    def press(self, widget, e) -> bool:
        """Start selecting if there is text under the mouse; otherwise the page is dragged to scroll."""
        x, y = widget._pt(e.position())
        self.view.setFocus()
        if not self.page(widget.pno).on_text(x, y):
            self.clear()
            return False
        if self._double is not None:
            when, where = self._double
            self._double = None
            near = (e.globalPosition().toPoint() - where).manhattanLength() < QApplication.startDragDistance()
            if near and (time.monotonic() - when) * 1000 < QApplication.doubleClickInterval():
                return self._select(widget.pno, self.page(widget.pno).line(x, y))
        here = (widget.pno, self.page(widget.pno).position(x, y))
        extend = e.modifiers() & Qt.KeyboardModifier.ShiftModifier and self._anchor is not None
        self._set(self._anchor if extend else here, here)
        self._dragging = True
        return True

    def double_click(self, widget, e) -> bool:
        self._double = (time.monotonic(), e.globalPosition().toPoint())
        return self.select_word(widget.pno, *widget._pt(e.position()))

    def drag(self, global_pos: QPointF) -> bool:
        """The mouse moved. Returns False if no selection is being made."""
        if not self._dragging:
            return False
        inside = self.view.viewport().rect().contains(self.view.viewport().mapFromGlobal(global_pos.toPoint()))
        if inside:
            self._scroll.stop()
        elif not self._scroll.isActive():
            self._scroll.start()
        self._extend(global_pos)
        return True

    def _extend(self, global_pos: QPointF):
        pos = self.view._container.mapFromGlobal(global_pos)
        widgets = [w for w in self.view._pages if self.page_has_text(w.pno, pos.y(), w)]
        if not widgets:
            return
        widget = min(widgets, key=lambda w: max(w.y() - pos.y(), pos.y() - w.y() - w.height(), 0))
        at = self.page(widget.pno).position(*widget._pt(pos - QPointF(widget.pos())))
        if at is not None:
            self._set(self._anchor, (widget.pno, at))

    def page_has_text(self, pno: int, y: float, widget) -> bool:
        """Whether a page near height `y` can take the selection (only near pages are read)."""
        near = widget.y() - 40 <= y <= widget.y() + widget.height() + 40
        return (near or pno == self._anchor[0]) and bool(self.page(pno).lines)

    def _scroll_on(self):
        if not (QApplication.mouseButtons() & Qt.MouseButton.LeftButton):  # released outside the window
            self.release()
            return
        pos = QCursor.pos()
        y, height = self.view.viewport().mapFromGlobal(pos).y(), self.view.viewport().height()
        by = y if y < 0 else max(y - height, 0)
        bar = self.view.verticalScrollBar()
        bar.setValue(bar.value() + max(-60, min(by, 60)))
        self._extend(QPointF(pos))

    def release(self) -> bool:
        """Returns True if a selection was being made."""
        was, self._dragging = self._dragging, False
        self._scroll.stop()
        return was

    def over_text(self, widget, pos: QPointF) -> bool:
        return self.page(widget.pno).on_text(*widget._pt(pos))

    def paint(self, pno: int, p: QPainter):
        if self.is_empty():
            return
        (first, _), (last, _) = self._range()
        if not first <= pno <= last:
            return
        color = QColor(theme.current().accent)
        color.setAlpha(90)
        z = self.view.zoom
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(color)
        for page, a, b in self._parts():
            if page == pno:
                for r in self.page(pno).rects(a, b):
                    p.drawRect(QRectF(r.x0 * z, r.y0 * z, r.width * z, r.height * z))
