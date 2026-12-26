"""A pop-up grid for choosing a sticker."""
from __future__ import annotations

from PySide6.QtCore import QEvent, QPoint, QSize, Qt, Signal
from PySide6.QtGui import QIcon, QPixmap
from PySide6.QtWidgets import QFrame, QGridLayout, QToolButton, QWidget

from ..core import stickers
from ..i18n import tr
from . import theme

_COLUMNS = 5
_ICON = 48


class StickerPicker(QFrame):
    picked = Signal(str)  # sticker name; the pop-up then closes

    def __init__(self, parent=None):
        super().__init__(parent, Qt.WindowType.Popup)
        self.setObjectName("stickerPicker")
        self.setAccessibleName(tr("Stickers"))
        grid = QGridLayout(self)
        grid.setContentsMargins(8, 8, 8, 8)
        grid.setSpacing(4)
        self.buttons: list[QToolButton] = []
        for i, (name, label) in enumerate(stickers.labels().items()):
            pix = QPixmap()
            pix.loadFromData(stickers.render_png(name, _ICON * 3))  # 3x: sharp on scaled screens
            button = QToolButton()
            button.setIcon(QIcon(pix))
            button.setIconSize(QSize(_ICON, _ICON))
            button.setToolTip(label)
            button.setAccessibleName(label)
            button.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.clicked.connect(lambda _=False, n=name: self._pick(n))
            button.installEventFilter(self)
            grid.addWidget(button, i // _COLUMNS, i % _COLUMNS)
            self.buttons.append(button)
        self._restyle()

    def _restyle(self):
        t = theme.current()
        self.setStyleSheet(
            f"#stickerPicker {{ background: {t.panel}; border: 1px solid {t.line}; }}"
            f"#stickerPicker QToolButton {{ background: transparent; border: 2px solid transparent;"
            f" border-radius: 10px; padding: 4px; }}"
            f"#stickerPicker QToolButton:hover {{ background: {t.card}; border-color: {t.line}; }}"
            f"#stickerPicker QToolButton:focus {{ background: {t.card}; border-color: {t.accent}; }}")

    def _pick(self, name: str):
        self.close()
        self.picked.emit(name)

    def popup_below(self, widget: QWidget) -> None:
        """Open under `widget`, kept inside its screen (above it if there is no room below)."""
        self._restyle()  # the theme may have changed since the last time
        self.adjustSize()
        size = self.sizeHint()
        area = widget.screen().availableGeometry()
        top_left = widget.mapToGlobal(QPoint(0, 0))
        y = top_left.y() + widget.height()
        if y + size.height() > area.bottom() + 1:
            y = top_left.y() - size.height()
        x = max(area.left(), min(top_left.x(), area.right() + 1 - size.width()))
        y = max(area.top(), min(y, area.bottom() + 1 - size.height()))
        self.move(x, y)
        self.show()
        self.buttons[0].setFocus(Qt.FocusReason.PopupFocusReason)

    def eventFilter(self, button, event):
        if event.type() != QEvent.Type.KeyPress or button not in self.buttons:
            return super().eventFilter(button, event)
        key, i = event.key(), self.buttons.index(button)
        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            button.click()
        elif key == Qt.Key.Key_Escape:
            self.close()
        else:
            step = {Qt.Key.Key_Left: -1, Qt.Key.Key_Right: 1, Qt.Key.Key_Up: -_COLUMNS,
                    Qt.Key.Key_Down: _COLUMNS}.get(key)
            if step is None:
                return super().eventFilter(button, event)
            if 0 <= i + step < len(self.buttons):
                self.buttons[i + step].setFocus(Qt.FocusReason.TabFocusReason)
        return True
