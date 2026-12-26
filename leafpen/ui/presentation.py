"""Full-screen presentation of the open document, with a laser pointer."""
from __future__ import annotations

import math
from collections import OrderedDict, deque

from PySide6.QtCore import QElapsedTimer, QPointF, QRectF, Qt, QTimer, QVariantAnimation, Signal
from PySide6.QtGui import QColor, QCursor, QFont, QImage, QLinearGradient, QPainter, QPolygonF, QRadialGradient
from PySide6.QtWidgets import QWidget

from ..i18n import tr
from . import celebration

FADE_MS = 180
CACHE_SIZE = 4
CURSOR_HIDE_MS = 2000
TRAIL_S = 0.22
COUNTER_S = 2.0   # how long the page counter stays
HINT_S = 4.0
HUD_FADE_S = 0.6


class PresentationWindow(QWidget):
    closed = Signal(int)  # the page shown last

    def __init__(self, doc, page: int = 0, parent=None):
        super().__init__(parent, Qt.WindowType.Window)
        self.doc = doc
        self.page = max(0, min(page, doc.page_count - 1))
        self.black = False
        self.laser = False
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMouseTracking(True)
        self.setWindowTitle(tr("Presentation"))
        screen = parent.screen() if parent is not None else self.screen()
        self.setScreen(screen)
        self.setGeometry(screen.geometry())

        self._cache: OrderedDict[tuple, QImage] = OrderedDict()
        self._digits = ""
        self._wheel = 0
        self._done = False
        self._old: QImage | None = None  # the page being faded out
        self._trail: deque[tuple[float, QPointF]] = deque()
        self._pointer: QPointF | None = None
        self._clock = QElapsedTimer()
        self._clock.start()
        self._counter_since = 0.0

        self._fade = QVariantAnimation(self, startValue=0.0, endValue=1.0, duration=FADE_MS)
        self._fade.valueChanged.connect(lambda _v: self.update())
        self._fade.finished.connect(self._fade_done)
        self._tick = self._timer(16, self._on_tick, single=False)
        self._idle = self._timer(CURSOR_HIDE_MS, self._hide_cursor)
        self._prerender = self._timer(0, self._render_next)
        self._forget = self._timer(3000, self._clear_digits)
        self._tick.start()
        self._idle.start()

    def _timer(self, ms: int, slot, single: bool = True) -> QTimer:
        timer = QTimer(self)
        timer.setSingleShot(single)
        timer.setInterval(ms)
        timer.timeout.connect(slot)
        return timer

    def _now(self) -> float:
        return self._clock.elapsed() / 1000

    # ---- navigation --------------------------------------------------------

    def next(self):
        self.go_to(self.page + 1)

    def previous(self):
        self.go_to(self.page - 1)

    def go_to(self, pno: int):
        pno = max(0, min(pno, self.doc.page_count - 1))
        uncovered, self.black = self.black, False
        self._show_counter()
        if pno == self.page:
            if uncovered:
                self.update()
            return
        old = self._cache.get(self._key(self.page))
        self.page = pno
        self._fade.stop()
        self._old = None
        if old is not None and not uncovered and self.isVisible() and celebration.animations_enabled():
            self._old = old
            self._fade.start()
        self.update()

    def _show_counter(self):
        self._counter_since = self._now()
        if not self._done:
            self._tick.start()

    def _fade_done(self):
        self._old = None
        self.update()

    # ---- rendering ---------------------------------------------------------

    def _key(self, pno: int) -> tuple:
        return pno, self.width(), self.height(), self.devicePixelRatioF()

    def _image(self, pno: int) -> QImage:
        key = self._key(pno)
        img = self._cache.get(key)
        if img is None:
            dpr = self.devicePixelRatioF()
            w, h = self.doc.page_size(pno)
            pix = self.doc.render(pno, min(self.width() / w, self.height() / h) * dpr)
            img = QImage(pix.samples, pix.width, pix.height, pix.stride, QImage.Format.Format_RGB888).copy()
            img.setDevicePixelRatio(dpr)
            self._cache[key] = img
        self._cache.move_to_end(key)
        while len(self._cache) > CACHE_SIZE:
            self._cache.popitem(last=False)
        return img

    def _render_next(self):
        if self.page + 1 < self.doc.page_count:
            self._image(self.page + 1)
            self._cache.move_to_end(self._key(self.page))

    def _place(self, img: QImage) -> QRectF:
        size = img.deviceIndependentSize()
        dpr = img.devicePixelRatio()
        # whole device pixels, or the page would be resampled and blurred
        x = round((self.width() - size.width()) / 2 * dpr) / dpr
        y = round((self.height() - size.height()) / 2 * dpr) / dpr
        return QRectF(QPointF(x, y), size)

    def paintEvent(self, _event):
        p = QPainter(self)
        p.fillRect(self.rect(), Qt.GlobalColor.black)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        if not self.black:
            img = self._image(self.page)
            rect = self._place(img)
            if self._old is not None:
                t = float(self._fade.currentValue() or 0.0)
                old_rect = self._place(self._old)
                # same-sized pages stay opaque underneath, so the blend does not dip to black
                p.setOpacity(1.0 if old_rect == rect else 1.0 - t)
                p.drawImage(old_rect.topLeft(), self._old)
                p.setOpacity(t)
            p.drawImage(rect.topLeft(), img)
            p.setOpacity(1.0)
            self._prerender.start()
            self._paint_hud(p)
        if self.laser:
            self._paint_laser(p)

    def _hud_opacity(self, since: float, stay: float) -> float:
        return max(0.0, min(1.0, (since + stay + HUD_FADE_S - self._now()) / HUD_FADE_S))

    def _paint_hud(self, p: QPainter):
        font = QFont(self.font())
        font.setPixelSize(15)
        p.setFont(font)
        counter = None
        if self._digits:
            text, alpha = tr("Go to page {page}", page=self._digits), 1.0
        else:
            text = f"{self.page + 1} / {self.doc.page_count}"
            alpha = self._hud_opacity(self._counter_since, COUNTER_S)
        if alpha > 0:
            counter = self._pill(p, text, alpha, lambda w, h: QPointF(self.width() - w - 20, self.height() - h - 18))
        alpha = self._hud_opacity(0.0, HINT_S)
        if alpha > 0:
            def centered(w, h):
                x, y = (self.width() - w) / 2, self.height() - h - 18
                if counter is not None and x + w + 10 > counter.left():  # narrow screen: go above it
                    y = counter.top() - h - 8
                return QPointF(x, y)
            self._pill(p, tr("Arrows or click: turn pages  ·  L: laser pointer  ·  B: black screen  ·  Esc: exit"),
                       alpha, centered)

    def _pill(self, p: QPainter, text: str, alpha: float, place) -> QRectF:
        metrics = p.fontMetrics()
        w, h = metrics.horizontalAdvance(text) + 26, metrics.height() + 12
        rect = QRectF(place(w, h), QRectF(0, 0, w, h).size())
        p.save()
        p.setOpacity(alpha)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(20, 20, 20, 190))
        p.drawRoundedRect(rect, h / 2, h / 2)
        p.setPen(QColor("#f2f2f2"))
        p.drawText(rect, Qt.AlignmentFlag.AlignCenter, text)
        p.restore()
        return rect

    def _paint_laser(self, p: QPainter):
        if self._pointer is None:
            return
        now = self._now()
        points = [(t, pos) for t, pos in self._trail if now - t < TRAIL_S]
        if len(points) > 1:
            self._paint_trail(p, now, [pos for _, pos in points], [t for t, _ in points])
        glow = QRadialGradient(self._pointer, 18)
        glow.setColorAt(0.0, QColor(255, 40, 40, 190))
        glow.setColorAt(0.4, QColor(255, 30, 30, 100))
        glow.setColorAt(1.0, QColor(255, 0, 0, 0))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(glow)
        p.drawEllipse(self._pointer, 18, 18)
        p.setBrush(QColor(255, 36, 36))
        p.drawEllipse(self._pointer, 5.5, 5.5)
        p.setBrush(QColor(255, 190, 190))
        p.drawEllipse(self._pointer, 2.2, 2.2)

    def _paint_trail(self, p: QPainter, now: float, points: list, times: list):
        """One tapering ribbon; separate translucent segments would show a bead at every joint."""
        left, right = [], []
        for i, pos in enumerate(points):
            ahead = points[min(i + 1, len(points) - 1)] - points[max(i - 1, 0)]
            length = math.hypot(ahead.x(), ahead.y()) or 1.0
            half = 0.5 + 3 * max(0.0, 1 - (now - times[i]) / TRAIL_S)
            side = QPointF(-ahead.y(), ahead.x()) * (half / length)
            left.append(pos + side)
            right.append(pos - side)
        fade = QLinearGradient(points[0], points[-1])
        fade.setColorAt(0.0, QColor(255, 40, 40, 0))
        fade.setColorAt(1.0, QColor(255, 40, 40, 170))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(fade)
        p.drawPolygon(QPolygonF(left + right[::-1]), Qt.FillRule.WindingFill)

    def _on_tick(self):
        """Repaint while something fades; stop once the screen is still."""
        now = self._now()
        trailing = bool(self._trail)
        while self._trail and now - self._trail[0][0] >= TRAIL_S:
            self._trail.popleft()
        fading = (now < self._counter_since + COUNTER_S + HUD_FADE_S + 0.05
                  or now < HINT_S + HUD_FADE_S + 0.05)
        if not fading and not trailing:
            self._tick.stop()
        self.update()

    # ---- input -------------------------------------------------------------

    def keyPressEvent(self, event):
        key = event.key()
        K = Qt.Key
        if key in (K.Key_Escape, K.Key_F5):
            self.close()
            return
        text = event.text()
        if len(text) == 1 and text in "0123456789":
            self._digits = (self._digits + text)[-6:]
            self.black = False
            self._forget.start()
            self.update()
            return
        digits = self._digits
        if digits and key == K.Key_Backspace:
            self._digits = digits[:-1]
            self.update()
            return
        self._clear_digits()
        if digits and key in (K.Key_Return, K.Key_Enter):
            self.go_to(int(digits) - 1)
        elif key in (K.Key_Right, K.Key_Down, K.Key_Space, K.Key_PageDown, K.Key_Return, K.Key_Enter):
            self.next()
        elif key in (K.Key_Left, K.Key_Up, K.Key_Backspace, K.Key_PageUp):
            self.previous()
        elif key == K.Key_Home:
            self.go_to(0)
        elif key == K.Key_End:
            self.go_to(self.doc.page_count - 1)
        elif key == K.Key_B:
            self.black = not self.black
            self._fade.stop()
            self._old = None
            self.update()
        elif key == K.Key_L:
            self.toggle_laser()
        else:
            super().keyPressEvent(event)

    def _clear_digits(self):
        self._forget.stop()
        if self._digits:
            self._digits = ""
            self._show_counter()
            self.update()

    def toggle_laser(self):
        self.laser = not self.laser
        self._trail.clear()
        if self.laser:
            self._pointer = QPointF(self.mapFromGlobal(QCursor.pos()))
            self._idle.stop()
            self.setCursor(Qt.CursorShape.BlankCursor)
        else:
            self.unsetCursor()
            self._idle.start()
        self.update()

    def mouseMoveEvent(self, event):
        if self.laser:
            self._pointer = event.position()
            self._trail.append((self._now(), self._pointer))
            if not self._done:
                self._tick.start()
            self.update()
        else:
            self.unsetCursor()
            self._idle.start()

    def _hide_cursor(self):
        self.setCursor(Qt.CursorShape.BlankCursor)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.next()
        elif event.button() == Qt.MouseButton.RightButton:
            self.previous()

    def mouseDoubleClickEvent(self, event):
        self.mousePressEvent(event)  # quick clicks must each turn a page

    def wheelEvent(self, event):
        delta = event.angleDelta().y()
        if delta * self._wheel < 0:
            self._wheel = 0
        self._wheel += delta
        while abs(self._wheel) >= 120:  # touchpads send many small deltas
            step = 1 if self._wheel > 0 else -1
            self._wheel -= 120 * step
            self.go_to(self.page - step)
        event.accept()

    # ---- closing -----------------------------------------------------------

    def closeEvent(self, event):
        if not self._done:
            self._done = True
            self._fade.stop()
            for timer in (self._tick, self._idle, self._prerender, self._forget):
                timer.stop()
            self._cache.clear()
            self._old = None
            self.closed.emit(self.page)
        event.accept()
