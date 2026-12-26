"""The small floating row of colors shown over the page while highlighting."""
from __future__ import annotations

from PySide6.QtCore import QEvent, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QAbstractButton, QColorDialog, QFrame, QHBoxLayout, QWidget

from ..i18n import tr
from . import icons, theme


class _Swatch(QAbstractButton):
    """A round color button; the last one ("+") picks any color."""

    def __init__(self, color: QColor | None, label: str):
        super().__init__()
        self.color = color
        self.setCheckable(color is not None)
        self.setToolTip(label)
        self.setAccessibleName(label)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def sizeHint(self) -> QSize:
        return QSize(28, 28)

    def paintEvent(self, _e):
        t = theme.current()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        box = QRectF(self.rect()).adjusted(5, 5, -5, -5)
        if self.color is not None:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(self.color)
            p.drawEllipse(box)
        else:
            p.drawPixmap(box.topLeft(), icons.pixmap("plus", t.text, int(box.width())))
        if self.isChecked() or self.hasFocus() or self.underMouse():
            ring = QColor(t.accent if self.isChecked() else t.muted)
            p.setPen(QPen(ring, 2))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawEllipse(box.adjusted(-3, -3, 3, 3))


class ColorStrip(QFrame):
    """Sits at the top center of its parent and stays there when the parent is resized."""
    colorChosen = Signal(QColor)

    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self.setObjectName("colorStrip")
        self.setCursor(Qt.CursorShape.ArrowCursor)
        self._custom = _Swatch(QColor("#ffffff"), tr("Your color"))
        self._swatches = [_Swatch(QColor(code), label) for code, label in (
            ("#ffe600", tr("Yellow")), ("#86efac", tr("Green")), ("#93c5fd", tr("Blue")),
            ("#f9a8d4", tr("Pink")), ("#fdba74", tr("Orange")))] + [self._custom]
        lay = QHBoxLayout(self)
        lay.setContentsMargins(10, 4, 10, 4)
        lay.setSpacing(2)
        for s in self._swatches:
            s.clicked.connect(lambda _c=False, s=s: self._choose(s.color))
            lay.addWidget(s)
        self._custom.hide()
        more = _Swatch(None, tr("Another color…"))
        more.clicked.connect(self._pick)
        lay.addWidget(more)
        self._restyle()
        theme.changed.connect(self._restyle)
        parent.installEventFilter(self)
        self.hide()

    def _restyle(self):
        t = theme.current()
        self.setStyleSheet(f"#colorStrip {{ background: {t.panel}; border: 1px solid {t.line};"
                           f" border-radius: 18px; }}")

    def set_color(self, color: QColor):
        """Mark `color` as the current one (without a signal)."""
        known = [s.color.name() for s in self._swatches[:-1]]
        if color.name() not in known:
            self._custom.color = QColor(color)
            self._custom.show()
        for s in self._swatches:
            s.setChecked(s.color.name() == color.name() and (s is not self._custom or color.name() not in known))
            s.update()
        self._place()

    def _choose(self, color: QColor):
        self.set_color(color)
        self.colorChosen.emit(color)

    def _pick(self):
        current = next((s.color for s in self._swatches if s.isChecked()), QColor("#ffe600"))
        color = QColorDialog.getColor(current, self.window(), tr("Highlight color"))
        if color.isValid():
            self._choose(color)

    def _place(self):
        self.adjustSize()
        self.move((self.parentWidget().width() - self.width()) // 2, 10)

    def showEvent(self, e):
        super().showEvent(e)
        self._place()
        self.raise_()

    def eventFilter(self, obj, e):
        if obj is self.parentWidget() and e.type() == QEvent.Type.Resize:
            self._place()
        return super().eventFilter(obj, e)
