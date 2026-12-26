"""A short burst of falling leaves, shown after something worth celebrating."""
from __future__ import annotations

import ctypes
import math
import random
import sys

from PySide6.QtCore import QElapsedTimer, QEvent, QPointF, Qt, QTimer
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QWidget

DURATION = 2.2
FADE = 0.6
COUNT = 40
COLORS = ("#4ade80", "#22c55e", "#15803d", "#4ade80", "#22c55e", "#15803d", "#facc15", "#f59e0b", "#ea7a3c")


def animations_enabled() -> bool:
    """The Windows "Animation effects" setting; True where it cannot be asked."""
    if sys.platform != "win32":
        return True
    value = ctypes.c_int(1)
    ok = ctypes.windll.user32.SystemParametersInfoW(0x1042, 0, ctypes.byref(value), 0)  # CLIENTAREAANIMATION
    return bool(value.value) if ok else True


def celebrate(parent: QWidget) -> QWidget | None:
    """Drop leaves over `parent`; the overlay removes itself. None when animations are off."""
    if not animations_enabled():
        return None
    overlay = _Leaves(parent)
    overlay.show()
    overlay.raise_()
    return overlay


def _leaf() -> QPainterPath:
    """A leaf of length 2 pointing up, centered on the origin."""
    path = QPainterPath(QPointF(0, -1))
    path.cubicTo(0.75, -0.55, 0.7, 0.4, 0, 0.8)
    path.cubicTo(-0.7, 0.4, -0.75, -0.55, 0, -1)
    return path


class _Leaves(QWidget):
    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setGeometry(parent.rect())
        parent.installEventFilter(self)
        self._path = _leaf()
        self._leaves = []
        for i in range(COUNT):
            self._leaves.append({
                "x": (i + random.random()) / COUNT,  # one per column, so they never clump
                "y": random.uniform(-0.12, 0.22),
                "fall": random.uniform(0.35, 0.8),
                "delay": random.uniform(0, 0.3),
                "sway": random.uniform(12, 42),
                "rate": random.uniform(2.4, 4.6),
                "phase": random.uniform(0, math.tau),
                "spin": random.uniform(-110, 110),
                "angle": random.uniform(0, 360),
                "size": random.uniform(9, 18),
                "color": QColor(random.choice(COLORS)),
            })
        self._clock = QElapsedTimer()
        self._clock.start()
        self._timer = QTimer(self)
        self._timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._timer.timeout.connect(self._tick)
        self._timer.start(16)

    def eventFilter(self, obj, event):
        if event.type() == QEvent.Type.Resize and obj is self.parent():
            self.setGeometry(obj.rect())
        return False

    def _tick(self):
        if self._clock.elapsed() >= DURATION * 1000:
            self._timer.stop()
            self.hide()
            self.deleteLater()
            return
        self.update()

    def paintEvent(self, _event):
        now = self._clock.elapsed() / 1000
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        ending = max(0.0, min(1.0, (DURATION - now) / FADE))
        for leaf in self._leaves:
            t = now - leaf["delay"]
            if t <= 0:
                continue
            progress = min(t / (DURATION - leaf["delay"]), 1.0)
            eased = 0.35 * progress + 0.65 * (1 - (1 - progress) ** 2)  # a quick start that settles
            wave = math.sin(leaf["phase"] + leaf["rate"] * t)
            p.save()
            p.translate(leaf["x"] * self.width() + leaf["sway"] * wave,
                        (leaf["y"] + leaf["fall"] * eased) * self.height())
            p.rotate(leaf["angle"] + leaf["spin"] * t + 25 * wave)
            turn = math.cos(leaf["phase"] + leaf["rate"] * 1.3 * t)  # the leaf showing its edge
            p.scale(leaf["size"] * math.copysign(max(abs(turn), 0.25), turn), leaf["size"])
            p.setOpacity(ending * min(1.0, t / 0.18))
            color = leaf["color"]
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(color)
            p.drawPath(self._path)
            vein = QPen(color.darker(150), 1.1)
            vein.setCosmetic(True)
            p.setPen(vein)
            p.drawLine(QPointF(0, -0.65), QPointF(0, 1.15))
            p.restore()
