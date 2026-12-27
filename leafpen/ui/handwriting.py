"""Your own handwriting: the sheet you write the letters on, the text dialog and the live writing."""
from __future__ import annotations

import bisect
import math
import random
from pathlib import Path

from PySide6.QtCore import (QElapsedTimer, QEvent, QPointF, QRectF, QSize, Qt, QTimer, Signal)
from PySide6.QtGui import (QColor, QFont, QFontMetricsF, QImage, QKeySequence, QPainter, QPainterPath, QPen,
                           QPixmap, QPointingDevice, QRadialGradient, QShortcut)
from PySide6.QtWidgets import (QAbstractButton, QApplication, QCheckBox, QColorDialog, QDialog, QDialogButtonBox,
                               QDoubleSpinBox, QFileDialog, QFormLayout, QFrame, QHBoxLayout, QLabel, QLineEdit,
                               QMessageBox, QPlainTextEdit, QProgressBar, QPushButton, QScrollArea, QSizePolicy,
                               QSlider, QTabWidget, QToolButton, QVBoxLayout, QWidget)

from ..core import handwriting as hw
from ..i18n import tr
from . import celebration, icons, theme
from .dialogs import data_dir, warn

# the paper and what is on it look the same in every theme, like the PDF page itself
PAPER = QColor("#fffefb")
INK = QColor("#1c2b5e")
_GUIDE = QColor("#b9c8e0")
_PENCIL = QColor("#8a8f99")

EM = 88                 # pixels per em in a cell
_CELL_W, _CELL_H, _BASE = 104, 120, 84
_GAP = 8


def hand_path() -> Path:
    return data_dir("handwriting") / "hand.json"


def stroke_path(points) -> QPainterPath:
    """A smooth line through pen samples (QPointF): curves between the midpoints."""
    path = QPainterPath(points[0])
    if len(points) == 1:
        path.lineTo(points[0] + QPointF(0.2, 0.2))
        return path
    for a, b in zip(points[1:-1], points[2:]):
        path.quadTo(a, (a + b) / 2)
    path.lineTo(points[-1])
    return path


def _pen(color: QColor, width: float) -> QPen:
    return QPen(color, width, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)


def paint_strokes(p: QPainter, strokes, color: QColor, width: float) -> None:
    """Strokes as the straight segments of a PDF ink annotation."""
    p.setPen(_pen(color, width))
    p.setBrush(Qt.BrushStyle.NoBrush)
    for s in strokes:
        path = QPainterPath(QPointF(*s[0]))
        for x, y in s[1:]:
            path.lineTo(x, y)
        p.drawPath(path)


def _muted(label: QLabel) -> QLabel:
    label.setStyleSheet("color: palette(placeholder-text);")
    return label


# ---- the sheet -------------------------------------------------------------

class _Cell(QWidget):
    """One letter's box on the sheet. `versions` hold strokes in em, from the cell's left and baseline."""
    edited = Signal(object, object)     # the cell, its (versions, index) before the change

    def __init__(self, char: str):
        super().__init__()
        self.char = char
        self.versions: list = [[]]
        self.index = 0
        self.highlight = False
        self._live: list[QPointF] | None = None
        self._source = None     # which device is drawing the current stroke
        self._finger = None
        self.setFixedSize(_CELL_W, _CELL_H)
        self.setAttribute(Qt.WidgetAttribute.WA_AcceptTouchEvents)
        self.setCursor(Qt.CursorShape.CrossCursor)
        self.setAccessibleName(tr("Drawing box for {letter}", letter=char))
        self.clear_button = self._button("trash", tr("Clear this letter"), _CELL_W - 23, 3, self.clear)
        self.add_button = self._button("plus", tr("Write another version"), _CELL_W - 23, _CELL_H - 23,
                                       self.add_version)
        self._update_buttons()

    def _button(self, icon: str, tip: str, x: int, y: int, action) -> QToolButton:
        button = QToolButton(self)
        button.setIcon(icons.icon(icon, "#6b7280"))
        button.setIconSize(QSize(14, 14))
        button.setToolTip(tip)
        button.setAccessibleName(tip)
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.setStyleSheet("QToolButton { background: transparent; border: none; border-radius: 5px; }"
                             "QToolButton:hover, QToolButton:focus { background: #e5e7eb; }")
        button.setGeometry(x, y, 20, 20)
        button.clicked.connect(lambda _=False: action())
        return button

    def load(self, variants: list) -> None:
        """Show saved versions (which start at x = 0), each in the middle of the box."""
        shown = []
        for strokes in variants:
            width = max(x for s in strokes for x, _ in s)
            left = max(0.02, (_CELL_W / EM - width) / 2)
            shown.append([[(x + left, y) for x, y in s] for s in strokes])
        self.versions = shown or [[]]
        self.index = min(self.index, len(self.versions) - 1)
        self._live = None
        self._update_buttons()
        self.update()

    def restore(self, state) -> None:
        self.versions, self.index = list(state[0]), state[1]
        self._update_buttons()
        self.update()

    def _state(self):
        return list(self.versions), self.index

    def _changed(self, before) -> None:
        self._update_buttons()
        self.update()
        self.edited.emit(self, before)

    def clear(self) -> None:
        before = self._state()
        del self.versions[self.index]
        self.versions = self.versions or [[]]
        self.index = min(self.index, len(self.versions) - 1)
        self._changed(before)

    def add_version(self) -> None:
        if self.versions[-1] and len(self.versions) < hw.MAX_VARIANTS:
            self.versions.append([])
        self.index = len(self.versions) - 1
        self._update_buttons()
        self.update()

    def show_version(self, index: int) -> None:
        self.index = index % len(self.versions)
        self._update_buttons()
        self.update()

    def _update_buttons(self):
        drawn = bool(self.versions[self.index])
        self.clear_button.setVisible(drawn or len(self.versions) > 1)
        self.add_button.setVisible(drawn and self.index == len(self.versions) - 1
                                   and len(self.versions) < hw.MAX_VARIANTS)

    # -- input ----------------------------------------------------------------

    def _dot_rects(self) -> list[QRectF]:
        if len(self.versions) < 2:
            return []
        return [QRectF(6 + i * 12, _CELL_H - 16, 12, 12) for i in range(len(self.versions))]

    def _begin(self, pos: QPointF, source: str) -> None:
        if self._source:
            return
        for i, rect in enumerate(self._dot_rects()):
            if rect.contains(pos):
                self.show_version(i)
                return
        self._source = source
        self._live = [self._inside(pos)]
        self.highlight = False
        self.update()

    def _extend(self, pos: QPointF, source: str) -> None:
        if self._source != source:
            return
        pos = self._inside(pos)
        if (pos - self._live[-1]).manhattanLength() >= 0.8:
            self._live.append(pos)
            self.update()

    def _end(self, source: str) -> None:
        if self._source != source:
            return
        points, self._live, self._source = self._live, None, None
        for _ in range(2):  # take the pixel steps out of mouse input
            points = [points[0]] + [(a + b * 2 + c) / 4 for a, b, c in
                                    zip(points, points[1:], points[2:])] + points[1:][-1:]
        stroke = [(p.x() / EM, (p.y() - _BASE) / EM) for p in points]
        before = self._state()
        if len(self.versions[self.index]) >= hw.MAX_STROKES:
            self.update()
            return
        self.versions[self.index] = self.versions[self.index] + [stroke]
        self._changed(before)

    @staticmethod
    def _inside(pos: QPointF) -> QPointF:
        return QPointF(min(max(pos.x(), 1.0), _CELL_W - 1.0), min(max(pos.y(), 1.0), _CELL_H - 1.0))

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self._begin(e.position(), "mouse")

    def mouseMoveEvent(self, e):
        self._extend(e.position(), "mouse")

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self._end("mouse")

    def mouseDoubleClickEvent(self, e):
        self.mousePressEvent(e)     # two quick dots are two strokes

    def tabletEvent(self, e):
        e.accept()      # keeps Qt from sending the same movement again as a mouse
        if e.type() == QEvent.Type.TabletPress:
            self._begin(e.position(), "pen")
        elif e.type() == QEvent.Type.TabletMove:
            self._extend(e.position(), "pen")
        elif e.type() == QEvent.Type.TabletRelease:
            self._end("pen")

    def event(self, e):
        kind = e.type()
        if kind in (QEvent.Type.TouchBegin, QEvent.Type.TouchUpdate, QEvent.Type.TouchEnd,
                    QEvent.Type.TouchCancel):
            e.accept()      # the scroll area must not take the finger for scrolling
            if e.device() and e.device().type() == QPointingDevice.DeviceType.TouchPad:
                return True
            points = e.points()
            if kind == QEvent.Type.TouchBegin and points:
                button = self.childAt(points[0].position().toPoint())
                if isinstance(button, QAbstractButton):     # no mouse event follows an accepted touch
                    button.click()
                    return True
                self._finger = points[0].id()
                self._begin(points[0].position(), "touch")
            else:
                for point in points:
                    if point.id() == self._finger:
                        self._extend(point.position(), "touch")
                if kind in (QEvent.Type.TouchEnd, QEvent.Type.TouchCancel):
                    self._end("touch")
            return True
        return super().event(e)

    # -- picture ---------------------------------------------------------------

    def paintEvent(self, _e):
        t = theme.current()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        box = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        p.setPen(QPen(QColor(t.accent), 3) if self.highlight else QPen(QColor(t.line), 1))
        p.setBrush(PAPER)
        p.drawRoundedRect(box, 8, 8)
        x_height = _BASE + hw.X_HEIGHT * EM
        p.setPen(QPen(_GUIDE, 1.2))
        p.drawLine(QPointF(8, _BASE), QPointF(_CELL_W - 8, _BASE))
        dashed = QPen(_GUIDE, 1, Qt.PenStyle.CustomDashLine)
        dashed.setDashPattern([3, 4])
        p.setPen(dashed)
        p.drawLine(QPointF(8, x_height), QPointF(_CELL_W - 8, x_height))
        strokes = self.versions[self.index]
        if not strokes and not self._live:
            self._paint_ghost(p)
        font = QFont(self.font())
        font.setPixelSize(12)
        p.setFont(font)
        p.setPen(_PENCIL)
        p.drawText(QPointF(7, 15), self.char)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(_pen(INK, 3.2))
        for stroke in strokes:
            p.drawPath(stroke_path([QPointF(x * EM, _BASE + y * EM) for x, y in stroke]))
        if self._live:
            p.drawPath(stroke_path(self._live))
        for i, rect in enumerate(self._dot_rects()):
            p.setPen(QPen(INK, 1))
            p.setBrush(INK if i == self.index else PAPER)
            p.drawEllipse(rect.center(), 3, 3)

    def _paint_ghost(self, p: QPainter):
        font = QFont(self.font())
        font.setPixelSize(100)
        cap = QFontMetricsF(font).capHeight() or 70.0
        font.setPixelSize(max(1, round(100 * -hw.CAP_HEIGHT * EM / cap)))
        width = QFontMetricsF(font).horizontalAdvance(self.char)
        p.setFont(font)
        p.setPen(QColor(30, 40, 70, 30))
        p.drawText(QPointF((_CELL_W - width) / 2, _BASE), self.char)


class _Grid(QWidget):
    """Cells in as many columns as fit."""

    def __init__(self, cells: list[_Cell]):
        super().__init__()
        self.cells = cells
        for cell in cells:
            cell.setParent(self)
        self.setMinimumWidth(4 * (_CELL_W + _GAP) + _GAP)

    def resizeEvent(self, _e):
        columns = max(4, (self.width() - _GAP) // (_CELL_W + _GAP))
        left = max(_GAP, (self.width() - columns * (_CELL_W + _GAP) + _GAP) // 2)
        for i, cell in enumerate(self.cells):
            cell.move(left + i % columns * (_CELL_W + _GAP), _GAP + i // columns * (_CELL_H + _GAP))
        self.setMinimumHeight(_GAP + -(-len(self.cells) // columns) * (_CELL_H + _GAP))


class _Strip(QWidget):
    """A strip of paper on which the "Try it" line appears in the user's handwriting."""

    def __init__(self, hand: hw.Hand):
        super().__init__()
        self.hand = hand
        self.text = ""
        self.written = hw.Written()
        self.setFixedHeight(92)
        self.setAccessibleName(tr("Your handwriting preview"))

    def write(self, text: str) -> None:
        self.text = text
        width, height = max(100, self.width() - 36), self.height() - 8
        size = hw.fit_size(self.hand, text, width, height, 38, seed=7)
        self.written = hw.compose(self.hand, text, size, width, seed=7)
        self._size = size
        self.update()

    def resizeEvent(self, _e):
        self.write(self.text)

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(PAPER)
        p.drawRoundedRect(self.rect(), 8, 8)
        if not self.written.strokes:
            p.setPen(_PENCIL)
            p.drawText(self.rect().adjusted(16, 0, -16, 0),
                       Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap,
                       tr("Write a few letters above and watch them appear here."))
            return
        p.translate(18, max(2.0, (self.height() - self.written.height) / 2))
        paint_strokes(p, self.written.strokes, INK, max(1.4, self._size * 0.062))


class HandwritingSheet(QDialog):
    """The sheet on which every letter is written; each finished stroke is saved by itself."""

    def __init__(self, parent=None, hand: hw.Hand | None = None):
        super().__init__(parent)
        self.setWindowTitle(tr("Your handwriting"))
        self.hand = hand if hand is not None else hw.Hand.load(hand_path())
        self._history: list = []
        self._dirty = False
        self._save_failed = False

        title = QLabel(tr("Your handwriting"))
        title.setStyleSheet("font-size: 20px; font-weight: 600;")
        intro = _muted(QLabel(tr("Write each letter on the line, with a mouse, pen or finger. It is saved as you "
                                 "go, so you can stop and continue later.") + " "
                             + tr("Stored only on this computer.")))
        intro.setWordWrap(True)
        head = QVBoxLayout()
        head.setSpacing(2)
        head.addWidget(title)
        head.addWidget(intro)

        self.progress_label = QLabel()
        self.progress = QProgressBar()
        self.progress.setRange(0, len(hw.required()))
        self.progress.setTextVisible(False)
        self.progress.setFixedHeight(8)
        self.next_button = QPushButton(tr("Next empty letter"))
        self.next_button.clicked.connect(self.next_empty)
        side = QVBoxLayout()
        side.addWidget(self.progress_label, alignment=Qt.AlignmentFlag.AlignRight)
        side.addWidget(self.progress)
        side.addWidget(self.next_button)
        top = QHBoxLayout()
        top.addLayout(head, 1)
        top.addSpacing(16)
        top.addLayout(side)

        self.missing_label = _muted(QLabel())
        self.missing_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.status = QLabel()
        self.status.setWordWrap(True)
        self.status.hide()
        if self.hand.damaged:
            self.status.setText(tr("The saved handwriting could not be read completely. "
                                   "A copy was kept as {name}.",
                                   name=self.hand.damaged.name))
            self.status.show()

        self.tabs = QTabWidget()
        self.cells: dict[str, _Cell] = {}
        self._areas: list[QScrollArea] = []
        titles = {"lowercase": tr("Small letters"), "uppercase": tr("Capital letters"), "digits": tr("Digits"),
                  "punctuation": tr("Punctuation")}
        for group, chars in hw.CHARSETS.items():
            cells = []
            for char in chars:
                cell = self.cells[char] = _Cell(char)
                cell.edited.connect(self._edited)
                cells.append(cell)
            area = QScrollArea()
            area.setWidgetResizable(True)
            area.setFrameShape(QFrame.Shape.NoFrame)
            area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            area.setWidget(_Grid(cells))
            area.viewport().setAutoFillBackground(False)
            area.widget().setAutoFillBackground(False)
            self._areas.append(area)
            self.tabs.addTab(area, titles[group])
        self.tabs.setMinimumHeight(2 * (_CELL_H + _GAP))

        self.try_frame = QFrame()
        self.try_frame.setObjectName("tryFrame")
        try_title = QLabel(tr("Try it"))
        try_title.setStyleSheet("font-size: 15px; font-weight: 600;")
        self.try_edit = QLineEdit(tr("Hello, this is my own handwriting!"))
        self.try_edit.setAccessibleName(tr("Try it"))
        self.try_edit.setMaxLength(120)
        self.strip = _Strip(self.hand)
        row = QHBoxLayout()
        row.addWidget(try_title)
        row.addWidget(self.try_edit, 1)
        try_lay = QVBoxLayout(self.try_frame)
        try_lay.setContentsMargins(12, 10, 12, 12)
        try_lay.addLayout(row)
        try_lay.addWidget(self.strip)

        self.export_button = QPushButton(tr("Export…"))
        self.import_button = QPushButton(tr("Import…"))
        self.delete_button = QPushButton(tr("Delete…"))
        self.done_button = QPushButton(tr("Done"))
        self.done_button.setObjectName("primaryButton")
        bottom = QHBoxLayout()
        for button, action in ((self.export_button, self.export_hand), (self.import_button, self.import_hand),
                               (self.delete_button, self.delete_hand), (self.done_button, self.accept)):
            button.setAutoDefault(False)    # Enter in the "Try it" line must not press anything
            button.clicked.connect(lambda _=False, a=action: a())
            if button is self.done_button:
                bottom.addStretch()
            bottom.addWidget(button)

        lay = QVBoxLayout(self)
        lay.addLayout(top)
        lay.addWidget(self.status)
        lay.addWidget(self.missing_label)
        lay.addWidget(self.tabs, 1)
        lay.addWidget(self.try_frame)
        lay.addLayout(bottom)

        self._save_timer = QTimer(self, singleShot=True, interval=400)
        self._save_timer.timeout.connect(self.flush)
        self._try_timer = QTimer(self, singleShot=True, interval=60)
        self._try_timer.timeout.connect(lambda: self.strip.write(self.try_edit.text()))
        self.try_edit.textChanged.connect(lambda _t: self._try_timer.start())
        QShortcut(QKeySequence.StandardKey.Undo, self, self.undo)
        theme.changed.connect(self._restyle)
        self._restyle()
        self._reload()
        self.strip.write(self.try_edit.text())
        screen = (parent.screen() if parent else QApplication.primaryScreen()).availableGeometry()
        self.resize(min(940, screen.width() - 40), min(800, screen.height() - 60))

    def _restyle(self):
        t = theme.current()
        self.try_frame.setStyleSheet(f"#tryFrame {{ background: {t.card}; border: 2px solid {t.accent};"
                                     f" border-radius: 12px; }}")
        self.progress.setStyleSheet(f"QProgressBar {{ background: {t.card}; border: none; border-radius: 4px; }}"
                                    f"QProgressBar::chunk {{ background: {t.accent}; border-radius: 4px; }}")
        self.status.setStyleSheet(f"background: {t.card}; border: 1px solid {t.accent}; border-radius: 6px;"
                                  f" padding: 6px 8px;")

    def _reload(self):
        for char, cell in self.cells.items():
            cell.index = 0
            cell.load(self.hand.variants(char))
        self._history.clear()
        self._update_progress()

    def _update_progress(self):
        missing = self.hand.missing()
        total = len(hw.required())
        self.progress.setValue(total - len(missing))
        self.progress_label.setText(tr("{count} of {total} letters", count=total - len(missing), total=total))
        self.next_button.setEnabled(bool(self.hand.missing(self._order())))
        self.export_button.setEnabled(not self.hand.is_empty)
        self.delete_button.setEnabled(not self.hand.is_empty)
        self._elide_missing()

    def _elide_missing(self):
        missing = self.hand.missing()
        text = (tr("Still to write: {letters}", letters=" ".join(missing)) if missing
                else tr("All letters and digits are written."))
        metrics = self.missing_label.fontMetrics()
        self.missing_label.setText(metrics.elidedText(text, Qt.TextElideMode.ElideRight,
                                                      max(100, self.missing_label.width())))
        self.missing_label.setToolTip(text if missing else "")

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._elide_missing()

    def showEvent(self, e):
        super().showEvent(e)
        self.layout().activate()
        self._elide_missing()

    @staticmethod
    def _order() -> str:
        return hw.required() + hw.CHARSETS["punctuation"]

    def go_to(self, char: str) -> None:
        """Bring the box of `char` into view and mark it."""
        cell = self.cells.get(char)
        if not cell:
            return
        for other in self.cells.values():
            if other.highlight:
                other.highlight = False
                other.update()
        index = next(i for i, chars in enumerate(hw.CHARSETS.values()) if char in chars)
        self.tabs.setCurrentIndex(index)
        cell.highlight = True
        cell.update()
        self._current = char
        QApplication.processEvents()    # the tab lays out its boxes before it can be scrolled
        self._areas[index].ensureWidgetVisible(cell, 0, _GAP)

    def next_empty(self) -> None:
        missing = self.hand.missing(self._order())
        if not missing:
            return
        order = self._order()
        current = getattr(self, "_current", None)
        after = order.index(current) if current in order else -1
        self.go_to(next((c for c in missing if order.index(c) > after), missing[0]))

    def _edited(self, cell: _Cell, before) -> None:
        self._history.append((cell, before))
        del self._history[:-100]
        self._current = cell.char
        self._sync(cell)

    def _sync(self, cell: _Cell) -> None:
        self.hand.set_variants(cell.char, cell.versions)
        self._dirty = True
        self._save_timer.start()
        self._try_timer.start()
        self._update_progress()

    def undo(self) -> None:
        if self._history:
            cell, before = self._history.pop()
            cell.restore(before)
            self._sync(cell)

    def flush(self) -> None:
        """Save now if anything changed."""
        self._save_timer.stop()
        if not self._dirty:
            return
        try:
            self.hand.save(hand_path())
            self._dirty = False
        except OSError as e:
            if not self._save_failed:
                self._save_failed = True
                warn(self, tr("The handwriting could not be saved: {error}", error=e))

    def done(self, result):
        self.flush()
        super().done(result)

    def hideEvent(self, e):
        self.flush()
        super().hideEvent(e)

    def export_hand(self) -> None:
        name, _ = QFileDialog.getSaveFileName(self, tr("Export handwriting"), "leafpen-handwriting.json",
                                              tr("Handwriting files (*.json)"))
        if not name:
            return
        try:
            copy = hw.Hand()
            copy.replace_with(self.hand)
            copy.save(Path(name))
        except OSError as e:
            warn(self, tr("The handwriting could not be saved: {error}", error=e))

    def import_hand(self) -> None:
        name, _ = QFileDialog.getOpenFileName(self, tr("Import handwriting"), "", tr("Handwriting files (*.json)"))
        if not name:
            return
        try:
            with open(name, "rb") as f:
                new = hw.Hand.from_json(f.read(hw.MAX_BYTES + 1))
        except (OSError, ValueError):
            warn(self, tr("This file does not contain usable handwriting."))
            return
        if not self.hand.is_empty and QMessageBox.question(
                self, tr("Import handwriting"), tr("Replace your current handwriting with the one in this file?")
        ) != QMessageBox.StandardButton.Yes:
            return
        self.hand.replace_with(new)
        self._dirty = True
        self._reload()
        self.flush()
        self.strip.write(self.try_edit.text())

    def delete_hand(self) -> None:
        if QMessageBox.question(
                self, tr("Delete handwriting"),
                tr("Delete your handwriting from this computer? This cannot be undone."),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
            return
        self._save_timer.stop()
        try:
            hand_path().unlink(missing_ok=True)
        except OSError as e:
            warn(self, tr("The handwriting could not be deleted: {error}", error=e))
            return
        self.hand.replace_with(hw.Hand())
        self.hand.locked, self._dirty = False, False
        self._reload()
        self.strip.write(self.try_edit.text())


# ---- writing text ----------------------------------------------------------

class _InkSwatch(QAbstractButton):
    """A round ink color; without a color it opens the color chooser."""

    def __init__(self, color: QColor | None, label: str):
        super().__init__()
        self.color = color
        self.setCheckable(color is not None)
        self.setToolTip(label)
        self.setAccessibleName(label)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedSize(28, 28)

    def paintEvent(self, _e):
        t = theme.current()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        box = QRectF(self.rect()).adjusted(5, 5, -5, -5)
        if self.color is None:
            p.drawPixmap(box.topLeft(), icons.pixmap("plus", t.text, int(box.width())))
        else:
            p.setPen(QPen(QColor(t.line), 1))
            p.setBrush(self.color)
            p.drawEllipse(box)
        if self.isChecked() or self.hasFocus() or self.underMouse():
            p.setPen(QPen(QColor(t.accent if self.isChecked() else t.muted), 2))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawEllipse(box.adjusted(-3, -3, 3, 3))


class _Preview(QWidget):
    """The text on paper, exactly as it will be written."""
    MARGIN = 16

    def __init__(self):
        super().__init__()
        self.written = hw.Written()
        self.box = (100.0, None)
        self.color, self.pen_width, self.factor = INK, 1.0, 1.0
        self.setAccessibleName(tr("Your handwriting preview"))

    def fit(self, available: QSize, scale: float) -> None:
        width, height = self.box
        self.factor = max(0.2, min(max(scale, 2.2), (available.width() - 2 * self.MARGIN) / width))
        tall = max(self.written.height, height or 0)
        edge = 2 * self.MARGIN
        self.setMinimumSize(QSize(int(width * self.factor) + edge, int(tall * self.factor) + edge))
        self.update()

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.fillRect(self.rect(), PAPER)
        p.translate(self.MARGIN, self.MARGIN)
        p.scale(self.factor, self.factor)
        width, height = self.box
        if height:
            frame = QPen(_GUIDE, 1, Qt.PenStyle.DashLine)
            frame.setCosmetic(True)
            p.setPen(frame)
            p.drawRect(QRectF(0, 0, width, height))
        paint_strokes(p, self.written.strokes, self.color, self.pen_width)


class HandwritingTextDialog(QDialog):
    """Type a text and see it in your handwriting before it goes on the page.

    `box_width` and `box_height` (None: as tall as needed) are in points, `scale` is the pixels per point of
    the page on screen. With `fit`, `size` is the largest size and the text is shrunk to the box.
    After exec(): `written`, `color`, `pen_width`.
    """

    INKS = ("#1c2b5e", "#1d4ed8", "#111111", "#c01c28")

    def __init__(self, parent, hand: hw.Hand, box_width: float, box_height: float | None, scale: float,
                 size: float, color: QColor, text: str = "", fit: bool = False):
        super().__init__(parent)
        self.setWindowTitle(tr("Write in your handwriting"))
        self.hand, self.scale = hand, scale
        self.box_width, self.box_height = max(10.0, box_width), box_height
        self.fit = fit and box_height is not None
        self.seed = random.randrange(1 << 30)
        self.color = QColor(color)
        self.written = hw.Written()
        self.pen_width = 1.0
        self.size_used = float(size)
        self._pen_auto = True

        self.text = QPlainTextEdit(text)
        self.text.setPlaceholderText(tr("Type your text here"))
        self.text.setAccessibleName(tr("Your text"))
        self.text.setTabChangesFocus(True)
        self.size = QDoubleSpinBox()
        self.size.setRange(4, 120)
        self.size.setDecimals(1)
        self.size.setSuffix(" pt")
        self.size.setValue(size)
        self.pen = QDoubleSpinBox()
        self.pen.setRange(0.2, 8)
        self.pen.setDecimals(1)
        self.pen.setSingleStep(0.1)
        self.pen.setSuffix(" pt")

        inks = QHBoxLayout()
        inks.setSpacing(2)
        names = (tr("Blue-black"), tr("Blue"), tr("Black"), tr("Red"))
        self.swatches = [_InkSwatch(QColor(c), n) for c, n in zip(self.INKS, names)]
        self._custom = _InkSwatch(QColor("#000000"), tr("Your color"))
        self._custom.hide()
        more = _InkSwatch(None, tr("Another color…"))
        for swatch in (*self.swatches, self._custom):
            swatch.clicked.connect(lambda _=False, s=swatch: self.set_color(s.color))
            inks.addWidget(swatch)
        more.clicked.connect(self._pick_color)
        inks.addWidget(more)
        inks.addStretch()

        self.slant = self._slider(-30, 40, 0)
        self.liveliness = self._slider(0, 100, 50)
        self.join = QCheckBox(tr("Join letters"))
        self.join.setChecked(True)
        self.again = QPushButton(tr("Write it differently"))
        self.again.setAutoDefault(False)
        self.again.clicked.connect(self.reroll)

        form = QFormLayout()
        form.addRow(tr("Largest size:") if self.fit else tr("Size:"), self.size)
        form.addRow(tr("Ink:"), inks)
        form.addRow(tr("Pen:"), self.pen)
        form.addRow(tr("Slant:"), self.slant)
        form.addRow(tr("Liveliness:"), self.liveliness)
        form.addRow("", self.join)

        left = QWidget()
        left.setFixedWidth(330)
        left_lay = QVBoxLayout(left)
        left_lay.setContentsMargins(0, 0, 0, 0)
        left_lay.addWidget(self.text, 1)
        left_lay.addLayout(form)
        left_lay.addWidget(self.again)

        self.preview = _Preview()
        self.preview.box = (self.box_width, box_height)
        self.area = QScrollArea()
        self.area.setWidget(self.preview)
        self.area.setWidgetResizable(True)
        self.area.viewport().installEventFilter(self)

        middle = QHBoxLayout()
        middle.addWidget(left)
        middle.addWidget(self.area, 1)

        self.warning = QFrame()
        self.warning.setObjectName("handWarning")
        self.warning_label = QLabel()
        self.warning_label.setWordWrap(True)
        self.write_missing = QPushButton(tr("Write them now…"))
        self.write_missing.setAutoDefault(False)
        self.write_missing.clicked.connect(self._open_sheet)
        warning_lay = QHBoxLayout(self.warning)
        warning_lay.setContentsMargins(10, 6, 6, 6)
        warning_lay.addWidget(self.warning_label, 1)
        warning_lay.addWidget(self.write_missing)
        self.warning.hide()

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        self.ok_button = buttons.button(QDialogButtonBox.StandardButton.Ok)
        self.ok_button.setText(tr("Write on the page"))
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)

        lay = QVBoxLayout(self)
        lay.addLayout(middle, 1)
        lay.addWidget(self.warning)
        lay.addWidget(buttons)

        self._timer = QTimer(self, singleShot=True, interval=60)
        self._timer.timeout.connect(self.refresh)
        for signal in (self.text.textChanged, self.size.valueChanged, self.slant.valueChanged,
                       self.liveliness.valueChanged, self.join.toggled):
            signal.connect(lambda *_: self._timer.start())
        self.pen.valueChanged.connect(self._pen_changed)
        theme.changed.connect(self._restyle)
        self._restyle()
        self.set_color(self.color)
        screen = (parent.screen() if parent else QApplication.primaryScreen()).availableGeometry()
        self.resize(min(1040, screen.width() - 40), min(620, screen.height() - 60))
        self.refresh()
        self.text.setFocus()

    def _slider(self, low: int, high: int, value: int) -> QSlider:
        slider = QSlider(Qt.Orientation.Horizontal)
        slider.setRange(low, high)
        slider.setValue(value)
        return slider

    def _restyle(self):
        t = theme.current()
        self.warning.setStyleSheet(f"#handWarning {{ background: {t.card}; border: 1px solid {t.accent};"
                                   f" border-radius: 8px; }}")

    def set_color(self, color: QColor) -> None:
        self.color = QColor(color)
        known = color.name() in self.INKS
        if not known:
            self._custom.color = QColor(color)
            self._custom.show()
        for swatch in (*self.swatches, self._custom):
            swatch.setChecked(swatch.color.name() == color.name() and (swatch is not self._custom or not known))
            swatch.update()
        self.preview.color = self.color
        self.preview.update()

    def _pick_color(self):
        color = QColorDialog.getColor(self.color, self, tr("Choose color"))
        if color.isValid():
            self.set_color(color)

    def _pen_changed(self, value: float):
        self._pen_auto = False
        self.pen_width = self.preview.pen_width = value
        self.preview.update()

    def reroll(self) -> None:
        self.seed = random.randrange(1 << 30)
        self.refresh()

    def options(self) -> dict:
        """What `compose` is called with besides hand, text, size and width."""
        return {"seed": self.seed, "slant": self.slant.value() / 100,
                "liveliness": self.liveliness.value() / 100, "join": self.join.isChecked()}

    def refresh(self) -> None:
        self._timer.stop()
        text = self.text.toPlainText().rstrip()
        size = self.size.value()
        if self.fit:
            size = hw.fit_size(self.hand, text, self.box_width, self.box_height, size, **self.options())
        self.size_used = size
        self.written = hw.compose(self.hand, text, size, self.box_width, **self.options())
        if self._pen_auto:
            self.pen.blockSignals(True)
            self.pen.setValue(max(0.3, size * 0.06))
            self.pen.blockSignals(False)
        self.pen_width = self.pen.value()
        self.preview.written, self.preview.pen_width = self.written, self.pen_width
        self.preview.fit(self.area.viewport().size(), self.scale)
        self.ok_button.setEnabled(bool(self.written.strokes))
        missing = self.written.missing
        if missing:
            self.warning_label.setText(tr("Not written yet, so these are left out: {letters}",
                                          letters="  ".join(missing[:30])))
        self.write_missing.setVisible(any(c in "".join(hw.CHARSETS.values()) for c in missing))
        self.warning.setVisible(bool(missing))

    def _open_sheet(self):
        sheet = HandwritingSheet(self, self.hand)
        if self.written.missing:
            QTimer.singleShot(0, lambda: sheet.go_to(self.written.missing[0]))
        sheet.exec()
        sheet.deleteLater()
        self.refresh()

    def eventFilter(self, obj, e):
        if e.type() == QEvent.Type.Resize and obj is self.area.viewport():
            self.preview.fit(e.size(), self.scale)
        return super().eventFilter(obj, e)

    def accept(self):
        if self._timer.isActive():
            self.refresh()
        if self.written.strokes:
            super().accept()

    def settings(self) -> dict:
        return {"size": self.size.value(), "color": self.color.name(),
                "pen": 0.0 if self._pen_auto else self.pen.value(), "slant": self.slant.value(),
                "liveliness": self.liveliness.value(), "join": self.join.isChecked()}

    def restore(self, saved: dict) -> None:
        """Take over remembered options; what does not make sense (from a settings file) is ignored."""
        def number(key):
            try:
                value = float(saved[key])
            except (KeyError, TypeError, ValueError):
                return None
            return value if math.isfinite(value) else None

        if not isinstance(saved, dict):
            return
        if (size := number("size")) is not None and not self.fit:
            self.size.setValue(size)
        if (slant := number("slant")) is not None:
            self.slant.setValue(round(min(max(slant, -100), 100)))
        if (lively := number("liveliness")) is not None:
            self.liveliness.setValue(round(min(max(lively, 0), 100)))
        if "join" in saved:
            self.join.setChecked(str(saved["join"]).lower() not in ("false", "0"))
        color = QColor(str(saved.get("color", "")))
        if color.isValid():
            self.set_color(color)
        pen = number("pen")
        self._pen_auto = not pen or pen <= 0
        if not self._pen_auto:
            self.pen.blockSignals(True)
            self.pen.setValue(pen)
            self.pen.blockSignals(False)
        self.refresh()


# ---- the live writing --------------------------------------------------------

class HandWriter(QWidget):
    """Writes strokes over `parent` as an unseen hand would, on top of the picture `before`.

    It changes nothing: it emits `finished` and removes itself when done, or at any click or key.
    """
    finished = Signal()
    FADE = 0.25

    def __init__(self, parent: QWidget, before: QPixmap, strokes: list, color: QColor, pen_width: float,
                 duration: float | None = None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setGeometry(parent.rect())
        self.color, self.pen_width = QColor(color), pen_width
        self.strokes = [list(s) for s in strokes if s]
        self.still = not celebration.animations_enabled()
        self._before = before
        ratio = before.devicePixelRatio() or 1.0
        self._cache = QPixmap(QSize(max(1, round(self.width() * ratio)), max(1, round(self.height() * ratio))))
        self._cache.setDevicePixelRatio(ratio)
        self._cache.fill(Qt.GlobalColor.transparent)
        p = QPainter(self._cache)
        p.drawPixmap(0, 0, before)
        p.end()
        self._inked = 0         # strokes already painted into the cache
        self._done = False
        self._now = 0.0
        self._schedule(duration)
        if self.still:
            self.duration = self.FADE
        self._clock = QElapsedTimer()
        self._timer = QTimer(self)
        self._timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._timer.timeout.connect(self._tick)
        parent.installEventFilter(self)
        QApplication.instance().installEventFilter(self)
        self.show()
        self.raise_()
        self.setFocus(Qt.FocusReason.OtherFocusReason)
        self._clock.start()
        self._timer.start(16)

    def _schedule(self, duration: float | None) -> None:
        """When the pen reaches every point: slower in curves, with a lift between strokes and words."""
        times, clock, length, previous = [], 0.0, 0.0, None
        for stroke in self.strokes:
            if previous is not None:
                jump = math.hypot(stroke[0].x() - previous.x(), stroke[0].y() - previous.y())
                clock += 14 + min(jump, 140) * 0.9      # in pixels of drawing time
            stamps, heading = [clock], None
            for a, b in zip(stroke, stroke[1:]):
                step = math.hypot(b.x() - a.x(), b.y() - a.y())
                angle = math.atan2(b.y() - a.y(), b.x() - a.x())
                turn = abs(math.remainder(angle - heading, math.tau)) if heading is not None else 0.0
                heading = angle
                clock += step + min(turn, 2.0) * 4.0
                length += step
                stamps.append(clock)
            times.append(stamps)
            previous = stroke[-1]
        if duration is None:
            duration = min(6.0, max(2.5, 1.6 + length / 1400))
        self.duration = max(0.05, duration) if self.strokes else 0.05
        scale = self.duration / clock if clock else 0.0
        self._times = [[t * scale for t in stamps] for stamps in times]
        self._ends = [stamps[-1] for stamps in self._times]

    def seek(self, seconds: float) -> None:
        """Show the state `seconds` after the start."""
        self._now = min(max(0.0, seconds), self.duration)
        if not self.still:
            upto = bisect.bisect_right(self._ends, self._now)
            if upto > self._inked:
                p = QPainter(self._cache)
                p.setRenderHint(QPainter.RenderHint.Antialiasing)
                self._ink(p, self.strokes[self._inked:upto])
                p.end()
                self._inked = upto
        self.update()

    def _ink(self, p: QPainter, strokes) -> None:
        paint_strokes(p, [[(q.x(), q.y()) for q in s] if len(s) > 1 else [(s[0].x(), s[0].y())] * 2
                          for s in strokes], self.color, self.pen_width)

    def _tick(self):
        seconds = self._clock.elapsed() / 1000
        self.seek(seconds)
        if seconds >= self.duration + (0.0 if self.still else 0.12):
            self.finish()

    def finish(self) -> None:
        """End at once."""
        if self._done:
            return
        self.seek(self.duration)
        self._done = True
        self._timer.stop()
        QApplication.instance().removeEventFilter(self)
        if self.parentWidget():
            self.parentWidget().removeEventFilter(self)
        self.finished.emit()
        self.hide()
        self.deleteLater()

    def frame(self) -> QImage | None:
        """The current picture, at the resolution of `before`."""
        image = QImage(self._cache.size(), QImage.Format.Format_ARGB32_Premultiplied)
        image.setDevicePixelRatio(self._cache.devicePixelRatio())
        image.fill(Qt.GlobalColor.transparent)
        p = QPainter(image)
        self._paint(p)
        p.end()
        return image

    def _paint(self, p: QPainter) -> None:
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.drawPixmap(0, 0, self._cache)
        if self.still:
            p.setOpacity(self._now / self.duration)
            self._ink(p, self.strokes)
            return
        i = self._inked
        if i >= len(self.strokes):
            return      # all written: the pen has left
        stroke, times = self.strokes[i], self._times[i]
        if self._now >= times[0]:
            k = bisect.bisect_right(times, self._now)
            a, b = stroke[k - 1], stroke[min(k, len(stroke) - 1)]
            span = times[min(k, len(times) - 1)] - times[k - 1]
            tip = a + (b - a) * ((self._now - times[k - 1]) / span if span else 0.0)
            self._ink(p, [stroke[:k] + [tip]])
            self._paint_pen(p, tip, 0.0)
        else:       # between two strokes: the lifted pen glides to the next one
            start = self._ends[i - 1] if i else 0.0
            share = (self._now - start) / (times[0] - start) if times[0] > start else 1.0
            share = share * share * (3 - 2 * share)
            a = self.strokes[i - 1][-1] if i else stroke[0]
            self._paint_pen(p, a + (stroke[0] - a) * share, math.sin(share * math.pi))

    def _paint_pen(self, p: QPainter, tip: QPointF, lift: float) -> None:
        unit = max(1.0, self.pen_width / 1.6) ** 0.5
        length, half = 46 * unit, 4.6 * unit
        p.save()
        # soft shadow where the tip meets the paper; it drifts away when the pen lifts
        shade = QRadialGradient(QPointF(0, 0), 9 * unit)
        shade.setColorAt(0, QColor(0, 0, 0, round(70 - 40 * lift)))
        shade.setColorAt(1, QColor(0, 0, 0, 0))
        p.translate(tip + QPointF(4, 3) * (unit * (0.5 + lift)))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(shade)
        p.drawEllipse(QPointF(0, 0), 9 * unit, 6 * unit)
        p.restore()
        p.save()
        p.translate(tip + QPointF(0, -5 * unit * lift))
        p.rotate(38)    # held in the right hand, leaning up and to the right
        cone = QPainterPath(QPointF(0, 0))
        cone.lineTo(-half, -length * 0.28)
        cone.lineTo(half, -length * 0.28)
        cone.closeSubpath()
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#d9d3c4"))
        p.drawPath(cone)
        p.setBrush(self.color)
        nib = QPainterPath(QPointF(0, 0))
        nib.lineTo(-half * 0.34, -length * 0.095)
        nib.lineTo(half * 0.34, -length * 0.095)
        nib.closeSubpath()
        p.drawPath(nib)
        body = QColor(theme.current().accent)
        p.setBrush(body)
        p.drawRoundedRect(QRectF(-half, -length, half * 2, length * 0.73), half * 0.8, half * 0.8)
        p.setBrush(body.darker(135))
        p.drawRect(QRectF(half * 0.2, -length * 0.96, half * 0.55, length * 0.66))
        p.restore()

    def paintEvent(self, _e):
        p = QPainter(self)
        self._paint(p)

    def keyPressEvent(self, _e):
        self.finish()

    def mousePressEvent(self, _e):
        self.finish()

    def eventFilter(self, obj, e):
        kind = e.type()
        if obj is self.parentWidget() and kind == QEvent.Type.Resize:
            self.finish()
        elif isinstance(obj, QWidget):
            if kind == QEvent.Type.ShortcutOverride:
                e.accept()      # the key press that follows is ours, not a shortcut's
                return True
            if kind == QEvent.Type.KeyPress:
                self.finish()
                return True
            if kind in (QEvent.Type.MouseButtonPress, QEvent.Type.TabletPress, QEvent.Type.TouchBegin,
                        QEvent.Type.Wheel):
                over = obj is self or obj is self.parentWidget() or self.parentWidget().isAncestorOf(obj)
                self.finish()
                return over and kind != QEvent.Type.Wheel
        return False
