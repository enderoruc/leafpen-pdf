"""Side-by-side view of two PDFs with their differences marked."""
from __future__ import annotations

import os
import time
from bisect import bisect_right
from collections import OrderedDict

import pymupdf
from PySide6.QtCore import QEvent, QPointF, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QIcon, QImage, QKeySequence, QPainter, QPen, QPixmap, QShortcut
from PySide6.QtWidgets import (
    QAbstractScrollArea, QFileDialog, QHBoxLayout, QLabel, QListWidget, QListWidgetItem, QMessageBox,
    QProgressBar, QPushButton, QSizePolicy, QSplitter, QToolButton, QVBoxLayout, QWidget,
)

from ..core import compare
from ..core.document import PdfDocument, write_file
from ..i18n import tr
from . import icons, theme

SLICE_S = 0.025  # how long one round of background work may keep the window busy
MARGIN = 16  # around the pages, and between the two columns
CAPTION = 20  # the page number above each page
ZOOM_MIN, ZOOM_MAX, ZOOM_STEP = 0.2, 5.0, 1.2
CACHE_BYTES = 160 * 1024 * 1024
MAX_PIXELS = 16_000_000  # per rendered page


def _color(kind: str, alpha: int = 255) -> QColor:
    r, g, b = compare.COLORS[kind]
    return QColor.fromRgbF(r, g, b, alpha / 255)


def paint_mark(p: QPainter, kind: str, rect: QRectF, current: bool = False) -> None:
    """The mark of a difference over a white page: the same shapes as in the report."""
    color = _color(kind)
    pen = QPen(color, 1.4)
    p.setBrush(Qt.BrushStyle.NoBrush)
    if kind.startswith("page_"):
        pen.setWidthF(6 if current else 3)
        if kind == "page_removed":
            pen.setStyle(Qt.PenStyle.DashLine)
        p.setPen(pen)
        p.drawRect(rect.adjusted(1.5, 1.5, -1.5, -1.5))
        return
    r = rect.adjusted(-2, -1, 2, 1)
    if current:  # a soft halo and a heavier frame
        p.setPen(QPen(_color(kind, 80), 5))
        p.drawRoundedRect(r.adjusted(-4, -4, 4, 4), 5, 5)
        pen.setWidthF(2.2)
    if kind == "visual":
        pen.setStyle(Qt.PenStyle.DashLine)
        p.setPen(pen)
        p.drawRect(r)
        return
    p.fillRect(r, _color(kind, 70 if current else 48))
    if kind == "changed" or current:
        p.setPen(pen)
        p.drawRect(r)
    if kind == "removed":
        p.setPen(QPen(color, 1.4))
        p.drawLine(QPointF(r.left(), r.center().y()), QPointF(r.right(), r.center().y()))
    elif kind == "added":
        p.setPen(QPen(color, 2))
        p.drawLine(r.bottomLeft(), r.bottomRight())


def _swatch(kind: str) -> QPixmap:
    """A small white chip showing how a kind is marked (for the list and the legend)."""
    pix = QPixmap(66, 48)
    pix.setDevicePixelRatio(3)
    pix.fill(Qt.GlobalColor.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor("white"))
    p.drawRoundedRect(QRectF(0, 0, 22, 16), 3, 3)
    paint_mark(p, kind, QRectF(4, 4, 14, 8) if not kind.startswith("page_") else QRectF(4, 1, 14, 14))
    p.end()
    return pix


class _ElidedLabel(QLabel):
    def __init__(self, text: str):
        super().__init__()
        self._full = text
        self.setToolTip(text)
        self.setAccessibleName(text)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.setTextFormat(Qt.TextFormat.PlainText)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.setText(self.fontMetrics().elidedText(self._full, Qt.TextElideMode.ElideMiddle, self.width() - 16))


class CompareCanvas(QAbstractScrollArea):
    """Both documents in two columns; one scroll position, so they always move together."""

    zoomChanged = Signal()

    def __init__(self, comparison: compare.Comparison):
        super().__init__()
        self.comparison = comparison
        self.zoom = 1.0  # screen pixels per point
        self.fit_width = True
        self.current = -1  # index of the emphasised difference
        self.alive = True  # False once the documents are closed
        self._sizes: list[tuple] = []  # per row: (left size or None, right size or None) in points
        self._tops: list[float] = []
        self._widest = (1.0, 1.0)
        self._cache: OrderedDict[tuple, QImage] = OrderedDict()
        self._marks: dict[tuple[int, int], list[int]] = {}  # (row, side) -> difference indexes
        self._marked = 0
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setFrameShape(QAbstractScrollArea.Shape.NoFrame)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOn)
        self.setAccessibleName(tr("Compared pages"))
        self.verticalScrollBar().setSingleStep(40)
        self.horizontalScrollBar().setSingleStep(40)

    def refresh(self) -> None:
        """Pick up rows and differences that the comparison has added."""
        docs = (self.comparison.left, self.comparison.right)
        if not self._sizes and self.comparison.rows:
            for row in self.comparison.rows:
                sizes = []
                for doc, pno in zip(docs, row):
                    sizes.append(None if pno is None else (doc[pno].rect.width, doc[pno].rect.height))
                self._sizes.append(tuple(sizes))
            self._widest = tuple(max((s[side][0] for s in self._sizes if s[side]), default=595.0)
                                 for side in (0, 1))
            self._relayout()
        for index in range(self._marked, len(self.comparison.differences)):
            d = self.comparison.differences[index]
            for side, rects in enumerate((d.left_rects, d.right_rects)):
                if rects:
                    self._marks.setdefault((d.row, side), []).append(index)
        if self._marked != len(self.comparison.differences):
            self._marked = len(self.comparison.differences)
            self.viewport().update()

    # ---- layout ------------------------------------------------------------

    def _fit_zoom(self) -> float:
        room = self.viewport().width() - 3 * MARGIN
        return max(ZOOM_MIN, min(ZOOM_MAX, room / sum(self._widest)))

    def _column(self, side: int) -> tuple[float, float]:
        """x and width of a column in content coordinates."""
        left = self._widest[0] * self.zoom
        width = self._widest[side] * self.zoom
        content = left + self._widest[1] * self.zoom + 3 * MARGIN
        start = max(0.0, (self.viewport().width() - content) / 2)
        return start + MARGIN + (left + MARGIN if side else 0), width

    def _relayout(self) -> None:
        if not self._sizes:
            return
        if self.fit_width:
            self.zoom = self._fit_zoom()
        y = float(MARGIN)
        self._tops = []
        for sizes in self._sizes:
            self._tops.append(y)
            y += CAPTION + max(s[1] for s in sizes if s) * self.zoom + MARGIN
        view = self.viewport().size()
        for bar, total, page in ((self.verticalScrollBar(), y, view.height()),
                                 (self.horizontalScrollBar(), sum(self._widest) * self.zoom + 3 * MARGIN,
                                  view.width())):
            bar.setPageStep(page)
            bar.setRange(0, max(0, round(total) - page))
        self.zoomChanged.emit()
        self.viewport().update()

    def page_rect(self, row: int, side: int) -> QRectF:
        """Where a page (or its placeholder) is, in content coordinates."""
        x, width = self._column(side)
        size = self._sizes[row][side] or self._sizes[row][1 - side]
        w, h = size[0] * self.zoom, size[1] * self.zoom
        if self._sizes[row][side] is None:
            w = min(w, width)
        return QRectF(x + (width - w) / 2, self._tops[row] + CAPTION, w, h)

    def _mark_rect(self, page: QRectF, r) -> QRectF:
        z = self.zoom
        return QRectF(page.x() + r.x0 * z, page.y() + r.y0 * z, (r.x1 - r.x0) * z, (r.y1 - r.y0) * z)

    def set_zoom(self, zoom: float) -> None:
        """Zoom around the middle of the view, and stop following the window width."""
        if not self._sizes:
            return
        v, h = self.verticalScrollBar(), self.horizontalScrollBar()
        half_w, half_h = self.viewport().width() / 2, self.viewport().height() / 2
        cx, cy = h.value() + half_w, v.value() + half_h
        old = self.zoom
        self.fit_width = False
        self.zoom = max(ZOOM_MIN, min(ZOOM_MAX, zoom))
        self._relayout()
        h.setValue(round(cx * self.zoom / old - half_w))
        v.setValue(round(cy * self.zoom / old - half_h))

    def zoom_in(self) -> None:
        self.set_zoom(self.zoom * ZOOM_STEP)

    def zoom_out(self) -> None:
        self.set_zoom(self.zoom / ZOOM_STEP)

    def fit(self) -> None:
        if not self._sizes:
            return
        v = self.verticalScrollBar()
        cy, old = v.value(), self.zoom
        self.fit_width = True
        self._relayout()
        v.setValue(round(cy * self.zoom / old))

    def show_difference(self, index: int) -> None:
        """Emphasise a difference and scroll it into view."""
        self.current = index
        d = self.comparison.differences[index]
        side = 0 if d.left_rects else 1
        rects = d.left_rects or d.right_rects
        page = self.page_rect(d.row, side)
        target = self._mark_rect(page, rects[0])
        v, h = self.verticalScrollBar(), self.horizontalScrollBar()
        top = self._tops[d.row] if d.kind.startswith("page_") else target.top() - self.viewport().height() / 3
        v.setValue(round(top))
        if target.left() < h.value() or target.right() > h.value() + self.viewport().width():
            h.setValue(round(target.left() - MARGIN * 2))
        self.viewport().update()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._relayout()

    def scrollContentsBy(self, _dx, _dy):
        self.viewport().update()

    def wheelEvent(self, event):
        if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            if event.angleDelta().y():
                self.set_zoom(self.zoom * ZOOM_STEP ** (event.angleDelta().y() / 120))
            event.accept()
            return
        super().wheelEvent(event)

    def keyPressEvent(self, event):
        v = self.verticalScrollBar()
        if event.key() == Qt.Key.Key_Home:
            v.setValue(0)
        elif event.key() == Qt.Key.Key_End:
            v.setValue(v.maximum())
        else:
            super().keyPressEvent(event)

    # ---- painting ------------------------------------------------------------

    def _image(self, side: int, pno: int) -> QImage:
        dpr = self.viewport().devicePixelRatioF()
        doc = self.comparison.right if side else self.comparison.left
        page = doc[pno]
        scale = min(self.zoom * dpr, (MAX_PIXELS / max(1.0, page.rect.width * page.rect.height)) ** 0.5)
        key = side, pno, round(scale, 4)
        img = self._cache.get(key)
        if img is None:
            pix = page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), alpha=False)
            img = QImage(pix.samples, pix.width, pix.height, pix.stride, QImage.Format.Format_RGB888).copy()
            self._cache[key] = img
            while len(self._cache) > 1 and sum(i.sizeInBytes() for i in self._cache.values()) > CACHE_BYTES:
                self._cache.popitem(last=False)
        self._cache.move_to_end(key)
        return img

    def paintEvent(self, _event):
        p = QPainter(self.viewport())
        t = theme.current()
        p.fillRect(self.viewport().rect(), QColor(t.window))
        if not self.alive or not self._tops:
            return
        p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
        dx, dy = self.horizontalScrollBar().value(), self.verticalScrollBar().value()
        p.translate(-dx, -dy)
        bottom = dy + self.viewport().height()
        row = max(0, bisect_right(self._tops, dy) - 1)
        while row < len(self._tops) and self._tops[row] < bottom:
            for side, pno in enumerate(self.comparison.rows[row]):
                self._paint_page(p, t, row, side, pno)
            row += 1

    def _paint_page(self, p: QPainter, t, row: int, side: int, pno: int | None) -> None:
        rect = self.page_rect(row, side)
        muted = QColor(t.muted)
        if pno is None:
            p.setPen(QPen(muted, 1.2, Qt.PenStyle.DashLine))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(rect, 8, 8)
            # keep the note in view however tall the page is
            top = self.verticalScrollBar().value()
            seen = rect.intersected(QRectF(rect.x(), top, rect.width(), self.viewport().height()))
            p.drawText(seen.adjusted(16, 16, -16, -16),
                       Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap,
                       tr("No matching page in this file"))
            return
        p.setPen(muted)
        p.drawText(QRectF(rect.x(), rect.y() - CAPTION, rect.width(), CAPTION - 3),
                   Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignBottom, tr("Page {page}", page=pno + 1))
        p.fillRect(rect, QColor("white"))
        try:
            p.drawImage(rect, self._image(side, pno))
        except (RuntimeError, ValueError):  # a damaged page stays white
            pass
        p.setPen(QPen(QColor(t.line), 1))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRect(rect)
        indexes = self._marks.get((row, side), ())
        for index in sorted(indexes, key=lambda i: i == self.current):  # the current one on top
            d = self.comparison.differences[index]
            for r in (d.right_rects if side else d.left_rects):
                mark = rect if d.kind.startswith("page_") else self._mark_rect(rect, r)
                paint_mark(p, d.kind, mark, index == self.current)


class CompareWindow(QWidget):
    """A window comparing two documents. It owns them and closes them when it closes."""

    closed = Signal()

    def __init__(self, left: PdfDocument, right: PdfDocument, left_name: str, right_name: str,
                 parent: QWidget | None = None):
        super().__init__(parent, Qt.WindowType.Window)
        self.setObjectName("compareWindow")
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.setWindowTitle(tr("Compare: {left} and {right}", left=left_name, right=right_name))
        self.resize(1250, 820)
        self.documents = (left, right)
        self.names = (left_name, right_name)
        # Where "Save report" must not write (normcased absolute paths); the caller may add more.
        self.forbidden_paths = {os.path.normcase(os.path.abspath(d.path)) for d in self.documents if d.path}
        self.comparison = compare.Comparison(left, right)
        self.current = -1
        self._closed = False
        self._work = None  # the generator being run in time slices
        self._done_slot = None
        self._build(left_name, right_name)

        self._timer = QTimer(self)
        self._timer.setInterval(0)
        self._timer.timeout.connect(self._slice)
        theme.changed.connect(self._restyle)
        self._restyle()
        self._update_controls()
        self._start(self.comparison.steps(), tr("Comparing…"), self._compared)

    # ---- layout ------------------------------------------------------------

    def _tool(self, name: str, label: str, slot) -> QToolButton:
        button = QToolButton()
        button.setToolTip(label)
        button.setAccessibleName(label)
        button.setIconSize(QSize(20, 20))
        button.clicked.connect(lambda _c=False: slot())
        button.setProperty("iconName", name)
        self._icon_buttons.append(button)
        return button

    def _build(self, left_name: str, right_name: str) -> None:
        self._icon_buttons: list[QToolButton] = []
        self.canvas = CompareCanvas(self.comparison)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        bar = QWidget(objectName="compareBar")
        bar.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        row = QHBoxLayout(bar)
        row.setContentsMargins(10, 8, 10, 8)
        row.setSpacing(4)
        self.previous_button = self._tool("up", tr("Previous difference (Shift+F3)"), self.previous_difference)
        self.next_button = self._tool("down", tr("Next difference (F3)"), self.next_difference)
        self.counter = QLabel()
        self.counter.setMinimumWidth(110)
        self.counter.setAlignment(Qt.AlignmentFlag.AlignCenter)
        row.addWidget(self.previous_button)
        row.addWidget(self.counter)
        row.addWidget(self.next_button)
        row.addSpacing(18)
        self.zoom_out_button = self._tool("minus", tr("Zoom out"), self.canvas.zoom_out)
        self.zoom_label = QLabel()
        self.zoom_label.setMinimumWidth(52)
        self.zoom_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.zoom_in_button = self._tool("plus", tr("Zoom in"), self.canvas.zoom_in)
        row.addWidget(self.zoom_out_button)
        row.addWidget(self.zoom_label)
        row.addWidget(self.zoom_in_button)
        self.fit_button = QPushButton(tr("Fit width"))
        self.fit_button.clicked.connect(lambda _c=False: self.canvas.fit())
        row.addSpacing(6)
        row.addWidget(self.fit_button)
        row.addStretch(1)
        self.status = QLabel(objectName="muted")
        row.addWidget(self.status)
        self.progress = QProgressBar()
        self.progress.setRange(0, 1000)
        self.progress.setTextVisible(False)
        self.progress.setFixedSize(140, 6)
        row.addWidget(self.progress)
        row.addSpacing(10)
        self.save_button = QPushButton(tr("Save report…"), objectName="primaryButton")
        self.save_button.clicked.connect(lambda _c=False: self.save_report())
        row.addWidget(self.save_button)
        outer.addWidget(bar)

        splitter = QSplitter()
        splitter.setChildrenCollapsible(False)
        splitter.setHandleWidth(1)
        side = QWidget(objectName="compareSide")
        side.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        side.setMinimumWidth(240)
        column = QVBoxLayout(side)
        column.setContentsMargins(10, 10, 10, 10)
        column.setSpacing(8)
        title = QLabel(tr("Differences"), objectName="sideTitle")
        column.addWidget(title)
        self.list = QListWidget()
        self.list.setAccessibleName(tr("Differences"))
        self.list.setIconSize(QSize(22, 16))
        self.list.setSpacing(1)
        self.list.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list.setUniformItemSizes(True)
        self.list.currentRowChanged.connect(self.go_to)
        self.list.itemClicked.connect(lambda item: self.go_to(self.list.row(item)))  # scrolls back again
        self.list.installEventFilter(self)
        column.addWidget(self.list, 1)
        self.empty = QLabel(objectName="muted")
        self.empty.setWordWrap(True)
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        column.addWidget(self.empty, 1)
        self.note = QLabel(tr("Some pages have no text (for example scans). They were compared by appearance "
                              "only."), objectName="muted")
        self.note.setWordWrap(True)
        self.note.hide()
        column.addWidget(self.note)
        column.addLayout(self._legend())
        splitter.addWidget(side)

        main = QWidget()
        stack = QVBoxLayout(main)
        stack.setContentsMargins(0, 0, 0, 0)
        stack.setSpacing(0)
        header = QWidget(objectName="compareHeader")
        header.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        names = QHBoxLayout(header)
        names.setContentsMargins(0, 7, self.canvas.verticalScrollBar().sizeHint().width(), 7)
        names.setSpacing(0)
        self.name_labels = [_ElidedLabel(left_name), _ElidedLabel(right_name)]
        for label in self.name_labels:
            names.addWidget(label, 1)
        stack.addWidget(header)
        stack.addWidget(self.canvas, 1)
        splitter.addWidget(main)
        splitter.setStretchFactor(1, 1)
        splitter.setSizes([290, 960])
        outer.addWidget(splitter, 1)

        self.canvas.zoomChanged.connect(lambda: self.zoom_label.setText(f"{round(self.canvas.zoom * 100)}%"))
        for keys, slot in (("F3", self.next_difference), ("Shift+F3", self.previous_difference),
                           ("+", self.canvas.zoom_in), ("=", self.canvas.zoom_in), ("-", self.canvas.zoom_out),
                           (QKeySequence.StandardKey.ZoomIn, self.canvas.zoom_in),
                           (QKeySequence.StandardKey.ZoomOut, self.canvas.zoom_out),
                           ("Ctrl+0", self.canvas.fit), (QKeySequence.StandardKey.Save, self.save_report),
                           (QKeySequence.StandardKey.Close, self.close)):
            QShortcut(QKeySequence(keys), self, activated=slot)
        self.canvas.setFocus()

    def _legend(self):
        column = QVBoxLayout()
        column.setSpacing(3)
        pairs = (("changed", "visual"), ("added", "removed"), ("page_added", "page_removed"))
        for pair in pairs:
            row = QHBoxLayout()
            for kind in pair:
                chip = QLabel()
                chip.setPixmap(_swatch(kind))
                text = QLabel(compare.kind_label(kind), objectName="muted")
                cell = QHBoxLayout()
                cell.setSpacing(6)
                cell.addWidget(chip)
                cell.addWidget(text, 1)
                row.addLayout(cell, 1)
            column.addLayout(row)
        return column

    def _restyle(self) -> None:
        t = theme.current()
        self.setStyleSheet(f"""
#compareWindow {{ background: {t.panel}; }}
#compareBar {{ background: {t.panel}; border-bottom: 1px solid {t.line}; }}
#compareSide {{ background: {t.panel}; border-right: 1px solid {t.line}; }}
#compareHeader {{ background: {t.panel}; border-bottom: 1px solid {t.line}; }}
#compareHeader QLabel {{ color: {t.text}; font-weight: 600; }}
QLabel#muted {{ color: {t.muted}; }}
QLabel#sideTitle {{ color: {t.text}; font-weight: 600; }}
QToolButton:focus {{ border: 1px solid {t.accent}; }}
QListWidget::item {{ padding: 5px 4px; }}
QListWidget:focus {{ border-color: {t.accent}; }}
QProgressBar {{ background: {t.card}; border: none; border-radius: 3px; }}
QProgressBar::chunk {{ background: {t.accent}; border-radius: 3px; }}
""")
        for button in self._icon_buttons:
            button.setIcon(icons.icon(button.property("iconName")))
        self.save_button.setIcon(icons.icon("save", t.on_accent if self.save_button.isEnabled() else t.muted))
        self.canvas.viewport().update()

    # ---- background work ---------------------------------------------------

    @property
    def busy(self) -> bool:
        return self._work is not None

    def _start(self, work, status: str, done) -> None:
        self._work, self._done_slot = work, done
        self.status.setText(status)
        self.progress.setValue(0)
        self.status.show()
        self.progress.show()
        self._update_controls()
        self._timer.start()

    def _slice(self) -> None:
        deadline = time.monotonic() + SLICE_S
        fraction = None
        try:
            while time.monotonic() < deadline:
                fraction = next(self._work)
        except StopIteration as stop:
            self._finish()
            self._done_slot(stop.value)
            return
        except Exception as e:  # a damaged file can fail anywhere inside MuPDF
            self._finish()
            QMessageBox.warning(self, tr("Compare"), tr("The comparison failed: {error}", error=e))
            return
        if fraction is not None:
            self.progress.setValue(round(fraction * 1000))
        self._sync()

    def _finish(self) -> None:
        self._timer.stop()
        self._work = None
        self.status.hide()
        self.progress.hide()
        self._sync()

    def _compared(self, _result) -> None:
        self._sync()
        if self.comparison.differences and self.current < 0 and not self.canvas.verticalScrollBar().value():
            self.go_to(0)

    def _sync(self) -> None:
        """Show what the comparison has found so far."""
        self.canvas.refresh()
        for d in self.comparison.differences[self.list.count():]:
            text = f"{compare.kind_label(d.kind)} · {compare.page_label(d)}\n{compare.describe(d, 44)}"
            item = QListWidgetItem(QIcon(_swatch(d.kind)), text)
            item.setToolTip(f"{compare.kind_label(d.kind)} · {compare.page_label(d)}\n{compare.describe(d, 400)}")
            self.list.addItem(item)
        self.note.setVisible(bool(self.comparison.appearance_only))
        self._update_controls()

    def _update_controls(self) -> None:
        count = len(self.comparison.differences)
        done = self.comparison.done
        self.list.setVisible(count > 0)
        self.empty.setVisible(count == 0)
        self.empty.setText(tr("No differences found") if done else tr("Looking for differences…"))
        self.previous_button.setEnabled(count > 0)
        self.next_button.setEnabled(count > 0)
        if self.current >= 0:
            self.counter.setText(tr("{index} of {count}", index=self.current + 1, count=count))
        elif count:
            self.counter.setText(tr("Differences: {count}", count=count))
        else:
            self.counter.setText(tr("No differences") if done else "")
        ready = done and not self.busy
        if ready != self.save_button.isEnabled():
            self.save_button.setEnabled(ready)
            self.save_button.setIcon(icons.icon("save", theme.current().on_accent if ready
                                                else theme.current().muted))

    # ---- navigation --------------------------------------------------------

    def go_to(self, index: int) -> None:
        if not 0 <= index < len(self.comparison.differences):
            return
        self.current = index
        if self.list.currentRow() != index:
            self.list.blockSignals(True)
            self.list.setCurrentRow(index)
            self.list.blockSignals(False)
        self.list.scrollToItem(self.list.item(index))
        self.canvas.show_difference(index)
        self._update_controls()

    def next_difference(self) -> None:
        count = len(self.comparison.differences)
        if count:
            self.go_to((self.current + 1) % count)

    def previous_difference(self) -> None:
        count = len(self.comparison.differences)
        if count:
            self.go_to((self.current - 1) % count if self.current >= 0 else count - 1)

    # ---- report ------------------------------------------------------------

    def save_report(self) -> None:
        if self.busy or not self.comparison.done:
            return
        folder = os.path.dirname(self.documents[0].path or "")
        stem = os.path.splitext(self.names[0])[0]
        path, _ = QFileDialog.getSaveFileName(
            self, tr("Save report"), os.path.join(folder, tr("{name} comparison.pdf", name=stem)),
            tr("PDF files (*.pdf)"))
        if not path or self._closed:
            return
        if not path.lower().endswith(".pdf"):
            path += ".pdf"
        if os.path.normcase(os.path.abspath(path)) in self.forbidden_paths:
            QMessageBox.warning(self, tr("Save report"),
                                tr("The report cannot replace one of the compared files. Choose another name."))
            return

        def save(data: bytes) -> None:
            try:
                write_file(path, data)
            except Exception as e:
                QMessageBox.warning(self, tr("Save report"), tr("Could not save the report: {error}", error=e))

        self._start(compare.report_steps(self.comparison, *self.names), tr("Building report…"), save)

    # ---- closing -----------------------------------------------------------

    def eventFilter(self, watched, event):
        # The zoom keys must win over the list's type-ahead search: left ignored, the shortcut fires.
        if event.type() == QEvent.Type.ShortcutOverride and event.text() in ("+", "-", "="):
            event.ignore()
            return True
        return super().eventFilter(watched, event)

    def closeEvent(self, event):
        if not self._closed:
            self._closed = True
            self._timer.stop()
            if self._work is not None:
                self._work.close()
                self._work = None
            theme.changed.disconnect(self._restyle)
            self.canvas.alive = False
            for doc in self.documents:
                doc.close()
            self.closed.emit()
        super().closeEvent(event)


def choose_and_compare(window) -> CompareWindow | None:
    """Compare the shown document, as it is now, with a file the user chooses (or two files if none is open)."""
    folder, documents, names = window._last_dir(), [], []
    if window.doc is not None:
        doc = window.doc
        documents.append(PdfDocument(doc.recovery_bytes(), doc.path, doc.password))
        names.append(window._doc_name())
        titles = [tr("Compare {name} with", name=names[0])]
    else:
        titles = [tr("First PDF to compare"), tr("Second PDF to compare")]
    for title in titles:
        path, _ = QFileDialog.getOpenFileName(window, title, folder, tr("PDF documents (*.pdf)"))
        doc = window._read_document(path) if path else None
        if doc is None:
            for opened in documents:
                opened.close()
            return None
        folder = os.path.dirname(path)
        documents.append(doc)
        names.append(os.path.basename(path))
    result = CompareWindow(*documents, *names)
    result.setWindowIcon(window.windowIcon())
    return result
