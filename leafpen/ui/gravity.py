"""Gravity mode: the letters of the visible pages come loose, fall and pile up, and fly back on request.

An overlay on the page view that draws everything itself, so neither the document nor the view behind it
changes. Positions are device pixels of the page they belong to.
"""
from __future__ import annotations

import math
import random
from collections import deque

from PySide6.QtCore import QElapsedTimer, QEvent, QPoint, QPointF, QRect, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QCursor, QImage, QPainter
from PySide6.QtWidgets import QWidget

from ..core import loose
from ..core.pile import Pile
from ..i18n import tr
from . import theme

_TURNS = 48  # pictures of a letter per full turn
SHIVER_S = 0.42  # the letters tremble before the first one lets go
SPREAD_S = 0.95  # from the first letter that lets go to the last
FLIGHT_S = 0.8  # one letter's way back
BACK_SPREAD_S = 0.75
FADE_S = 0.14
HINT_S = 5.0
_STIR_RADIUS = 62
_GATHER_RADIUS = 300  # at first; it grows while the button is held
_FORMAT = QImage.Format.Format_ARGB32_Premultiplied


def _ease(t: float) -> float:
    return 4 * t ** 3 if t < 0.5 else 1 - (2 - 2 * t) ** 3 / 2


class _Shapes:
    """Pictures of the letters in every direction, drawn when they are first needed."""

    def __init__(self, shapes: dict[tuple, tuple[int, int, bytes]], dpr: float):
        self._dpr = dpr
        self._flat = {key: QImage(data, w, h, w * 4, QImage.Format.Format_RGBA8888).convertToFormat(_FORMAT)
                      for key, (w, h, data) in shapes.items()}
        self._shadow: dict[tuple, QImage] = {}
        self._turned: dict[tuple, list] = {key: [None] * _TURNS for key in shapes}

    def flat(self, key: tuple) -> QImage:
        return self._flat[key]

    def turned(self, key: tuple) -> list:
        """The pictures by direction; None where `turn` has not drawn one yet."""
        return self._turned[key]

    def turn(self, key: tuple, step: int) -> tuple[QImage, int]:
        """(picture, distance from its corner to the middle) of the letter in direction `step`, with a soft shadow."""
        flat = self._flat[key]
        shadow = self._shadow.get(key)
        if shadow is None:
            shadow = QImage(flat)
            p = QPainter(shadow)
            p.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceIn)
            p.fillRect(shadow.rect(), QColor(0, 0, 0, 46))
            p.end()
            self._shadow[key] = shadow
        w, h, dpr = flat.width(), flat.height(), self._dpr
        middle = math.ceil(math.hypot(w, h) / 2 + 3 * dpr)
        picture = QImage(2 * middle, 2 * middle, _FORMAT)
        picture.fill(Qt.GlobalColor.transparent)
        p = QPainter(picture)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        for image, dx, dy in ((shadow, 0.9, 1.6), (shadow, 1.4, 2.4), (flat, 0, 0)):
            p.resetTransform()
            p.translate(middle + dx * dpr, middle + dy * dpr)
            p.rotate(step * 360 / _TURNS)
            p.drawImage(QPointF(-w / 2, -h / 2), image)
        p.end()
        self._turned[key][step] = (picture, middle)
        return picture, middle


class _Page:
    """The loose text of one page."""

    def __init__(self, text: loose.LooseText, widget: QWidget, dpr: float):
        self.widget = widget
        self.width, self.height = text.width, text.height
        self.bare = QImage(text.bare, text.width, text.height, text.width * 3,
                           QImage.Format.Format_RGB888).convertToFormat(QImage.Format.Format_RGB32)
        self.corner = QPoint()  # on the overlay, in device pixels
        self.keys = [piece.shape for piece in text.pieces]
        self.homes = [(piece.x, piece.y) for piece in text.pieces]
        self.sizes = [text.shapes[piece.shape][:2] for piece in text.pieces]
        self.shapes = _Shapes(text.shapes, dpr)
        self.margin = math.ceil(max(math.hypot(w, h) for w, h in self.sizes) / 2 + 6 * dpr)
        self.turned = [self.shapes.turned(key) for key in self.keys]
        self.pile = Pile([(*home, *size) for home, size in zip(self.homes, self.sizes)], unit=dpr)
        self.drop_at: list[tuple[float, int]] = []  # (time, piece), latest first
        self.flights: list[tuple] = []


class GravityOverlay(QWidget):
    """Covers the viewport of a `PageView`. States: "shiver", "loose", "back"; it deletes itself at the end."""
    finished = Signal()
    KEYS = (Qt.Key.Key_Escape, Qt.Key.Key_G)

    def __init__(self, view, texts: list[tuple[int, loose.LooseText]], seed: int | None = None):
        super().__init__(view.viewport())
        self.view = view
        self._rng = random.Random(seed)
        self._dpr = view.devicePixelRatioF()
        self._pages = [_Page(text, view._pages[pno], self._dpr) for pno, text in texts]
        self.state = "shiver"
        self._since = 0.0  # when the state began
        self._backdrop: QImage | None = None
        self._frames: deque[QImage] = deque()  # drawn into in turn: new memory for every frame is slow
        self._frame: QImage | None = None
        self._drawn: deque[QRect] = deque(maxlen=3)  # where the last three frames show more than the backdrop
        self._changed = QRect()  # what the last frame changed on screen
        self._mouse: QPointF | None = None
        self._mouse_step = QPointF()
        self._holding = False
        self._held_since = 0.0
        self._window_step = QPointF()  # how far the window moved during this frame
        self._window_speed = QPointF()
        self._window_pos = view.window().pos()
        self._ticks = 0
        self._done = False
        self.frame_ms: list[float] = []  # calculating and drawing time of the last frames
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        self.setAccessibleName(tr("Gravity"))
        self._hint = tr("Stir with the mouse  ·  Hold to gather, let go to throw  ·  Shake the window  ·  "
                        "G: put it back")
        self.setGeometry(view.viewport().rect())
        view.viewport().installEventFilter(self)
        view.window().installEventFilter(self)
        theme.changed.connect(self._arrange)
        self._arrange()
        self._plan_drop()
        self._clock = QElapsedTimer()
        self._clock.start()
        self._timer = QTimer(self)
        self._timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._timer.timeout.connect(self._tick)
        self._timer.start(1000 // 60)
        self._draw()

    # ---- places ----------------------------------------------------------------

    def _arrange(self):
        """Find the pages again after the view was resized, and move walls and floors along."""
        dpr = self._dpr
        size = self.size() * dpr
        self._backdrop = QImage(size, QImage.Format.Format_RGB32)
        self._backdrop.fill(QColor(theme.current().window))
        self._frames = deque(QImage(size, QImage.Format.Format_RGB32) for _ in range(3))
        self._drawn.extend([self._backdrop.rect()] * 3)
        p = QPainter(self._backdrop)
        shown = {page.widget for page in self._pages}
        for widget in self.view._pages:
            corner = widget.mapTo(self.view.viewport(), QPoint(0, 0))
            if widget not in shown and corner.y() < self.height() and corner.y() + widget.height() > 0:
                image = QImage(self.view.page_image(widget.pno))
                image.setDevicePixelRatio(1)
                p.drawImage(corner * dpr, image)
        for page in self._pages:
            page.corner = page.widget.mapTo(self.view.viewport(), QPoint(0, 0)) * dpr
            p.drawImage(page.corner, page.bare)
            floor = min(page.height, size.height() - page.corner.y()) - 2 * dpr
            right = min(page.width, size.width() - page.corner.x())
            page.pile.set_box(max(0, -page.corner.x()) + 2 * dpr, -400 * dpr, right - 2 * dpr, floor)
        p.end()

    def _plan_drop(self):
        """Letters let go in a wave that starts at the mouse (or at the top of the text)."""
        spot = QPointF(self.mapFromGlobal(QCursor.pos()))
        if not self.rect().contains(spot.toPoint()):
            spot = QPointF(self.width() / 2, self.height() * 0.3)
        reach = math.hypot(self.width(), self.height()) * self._dpr
        for page in self._pages:
            sx, sy = spot.x() * self._dpr - page.corner.x(), spot.y() * self._dpr - page.corner.y()
            page.drop_at = sorted(((min(1.0, math.hypot(x - sx, y - sy) / reach * 1.25) ** 1.2 * SPREAD_S * 0.72
                                    + self._rng.random() ** 2 * SPREAD_S * 0.28, i)
                                   for i, (x, y) in enumerate(page.homes)
                                   if y - page.sizes[i][1] / 2 < page.pile.floor
                                   and page.pile.left < x + page.sizes[i][0] / 2
                                   and x - page.sizes[i][0] / 2 < page.pile.right), reverse=True)

    def eventFilter(self, obj, event):
        kind = event.type()
        if obj is self.view.viewport() and kind == QEvent.Type.Resize and not self._done:
            self.setGeometry(obj.rect())
            self._arrange()
            if self.state == "back":
                self._plan_flight()
        elif kind == QEvent.Type.Move and obj is self.view.window():
            pos = obj.pos()
            self._window_step += QPointF(pos - self._window_pos)
            self._window_pos = pos
        return False

    # ---- time ------------------------------------------------------------------

    def _now(self) -> float:
        return self._clock.elapsed() / 1000 - self._since

    def _set_state(self, state: str):
        self.state = state
        self._since = self._clock.elapsed() / 1000

    def _tick(self):
        due = int(self._clock.elapsed() * 0.06) - self._ticks
        if due <= 0:
            return
        self._ticks += due  # a slow computer sees slow motion, not a frozen window
        started = self._clock.nsecsElapsed()
        quick = not self.frame_ms or self.frame_ms[-1] < 10  # catching up must not make it slower still
        if self.advance(2 if due > 1 and quick else 1):
            self._draw()
            box, dpr = self._changed, self._dpr
            self.update(QRectF(box.x() / dpr, box.y() / dpr, box.width() / dpr, box.height() / dpr).toAlignedRect())
            if self.state == "loose" and self._now() < HINT_S + 0.1:
                self.update(self._hint_box().toAlignedRect())
        self.frame_ms.append((self._clock.nsecsElapsed() - started) / 1e6)
        del self.frame_ms[:-600]

    def advance(self, frames: int = 1) -> bool:
        """Move everything on by some screen frames. True if there is something new to draw."""
        now = self._now()
        if self.state == "shiver":
            if now >= SHIVER_S:
                self._set_state("loose")
            return True
        if self.state == "back":
            if now >= FLIGHT_S + BACK_SPREAD_S + FADE_S:
                self.end()
            return True
        moved = now < HINT_S + 1
        self._feel_window()
        for page in self._pages:
            pile, due = page.pile, page.drop_at
            while due and due[-1][0] <= now:
                pile.release(due.pop()[1], self._rng.gauss(0, 0.55) * self._dpr,
                             -self._rng.random() * 1.1 * self._dpr, self._rng.gauss(0, 3.4))
            self._feel_mouse(page)
            for _ in range(frames):
                moved = pile.frame() or moved
        self._mouse_step = QPointF()
        return moved

    def _feel_window(self):
        """The letters are thrown when the window starts, stops or turns, not while it glides."""
        speed, self._window_step = self._window_step, QPointF()
        change = speed - self._window_speed
        self._window_speed = speed
        dx, dy = (max(-26.0, min(26.0, v)) * self._dpr * 0.55 for v in (change.x(), change.y()))
        if abs(dx) + abs(dy) > 0.4:
            for page in self._pages:
                page.pile.jolt(-dx, -dy)

    def _feel_mouse(self, page: _Page):
        if self._mouse is None:
            return
        dpr = self._dpr
        x, y = self._mouse.x() * dpr - page.corner.x(), self._mouse.y() * dpr - page.corner.y()
        if self._holding:
            page.pile.gather(x, y, self._reach() * dpr)
        elif not self._mouse_step.isNull():
            page.pile.stir(x, y, self._mouse_step.x() * dpr, self._mouse_step.y() * dpr, _STIR_RADIUS * dpr)

    def _reach(self) -> float:
        return _GATHER_RADIUS * (1 + min(1.0, (self._clock.elapsed() / 1000 - self._held_since) / 1.5))

    # ---- going back --------------------------------------------------------------

    def put_back(self):
        """Every letter flies back to its place, then the overlay goes away."""
        if self.state == "back" or self._done:
            return
        self._holding = False
        self._plan_flight()
        self._set_state("back")

    def _plan_flight(self):
        for page in self._pages:
            poses = page.pile.now
            order = sorted(range(len(poses)), key=lambda i: (page.homes[i][1] // (6 * self._dpr), page.homes[i][0]))
            page.flights = []
            for rank, i in enumerate(order):
                x, y, angle = poses[i]
                hx, hy = page.homes[i]
                free = page.pile.free[i]
                angle = (angle + 180) % 360 - 180  # the short way round, plus a full turn for show
                if free and abs(x - hx) + abs(y - hy) > 60 * self._dpr:
                    angle += 360 if hx > x else -360
                bow = self._rng.uniform(-0.22, 0.22)
                # the point that bends the way: first up, then across
                bend = ((x + hx) / 2 + (hy - y) * bow, min(y, hy) + (y - hy) * 0.12)
                delay = BACK_SPREAD_S * rank / max(1, len(order)) if free else 0.0
                page.flights.append((i, delay, x, y, angle, bend, hx, hy))

    def drop_again(self):
        """Pressed again on the way back: down they go."""
        for page in self._pages:
            page.pile = Pile([(*home, *size) for home, size in zip(page.homes, page.sizes)], unit=self._dpr)
        self._arrange()
        self._plan_drop()
        self._set_state("shiver")

    def end(self):
        """Take the overlay away at once; the real page is behind it."""
        if self._done:
            return
        self._done = True
        self._timer.stop()
        theme.changed.disconnect(self._arrange)
        self.view.viewport().removeEventFilter(self)
        self.view.window().removeEventFilter(self)
        self.hide()
        self.finished.emit()
        self.deleteLater()

    # ---- drawing -----------------------------------------------------------------

    def picture(self) -> QImage | None:
        """What the overlay shows, without the hint (for clips)."""
        return self._frame

    def scattered_pages(self) -> list[int]:
        """Pages whose letters lie about so that nothing can be read."""
        reading = (self.state == "shiver" or (self.state == "loose" and self._now() < SPREAD_S + 0.25)
                   or (self.state == "back" and self._now() > 0.35))
        return [page.widget.pno for page in self._pages] if not reading else []

    def _draw(self):
        self._frames.rotate(1)
        frame = self._frames[0]
        frame.setDevicePixelRatio(1)
        box = self._letters_box()
        stale = box.united(self._drawn[0])  # this picture was last drawn three frames ago
        self._changed = box.united(self._drawn[-1])
        self._drawn.append(box)
        p = QPainter(frame)
        p.drawImage(stale, self._backdrop, stale)
        now = self._now()
        for page in self._pages:
            p.resetTransform()
            p.setClipRect(page.corner.x(), page.corner.y() - round(400 * self._dpr), page.width,
                          page.height + round(400 * self._dpr))
            p.translate(page.corner)
            if self.state == "shiver":
                self._draw_shiver(p, page, min(1.0, now / SHIVER_S))
            elif self.state == "loose":
                self._draw_loose(p, page)
            else:
                self._draw_flight(p, page, now)
        p.end()
        frame.setDevicePixelRatio(self._dpr)
        self._frame = frame

    def _letters_box(self) -> QRect:
        """The part of the frame with letters: most of the time they lie at the bottom, and copying the rest of
        a large window sixty times a second takes longer than drawing them."""
        if self.state != "loose":
            return self._backdrop.rect()
        box = QRect()
        for page in self._pages:
            poses = page.pile.now + page.pile.before if page.pile.halfway else page.pile.now
            xs, ys = [pose[0] for pose in poses], [pose[1] for pose in poses]
            box |= QRect(QPoint(int(min(xs)), int(min(ys))), QPoint(int(max(xs)), int(max(ys)))).adjusted(
                -page.margin, -page.margin, page.margin, page.margin).translated(page.corner)
        return box & self._backdrop.rect()

    def _draw_shiver(self, p: QPainter, page: _Page, force: float):
        reach, noise = 1.7 * self._dpr * force ** 1.5, self._rng.random
        draw, flat = p.drawImage, page.shapes.flat
        for key, (x, y), (w, h) in zip(page.keys, page.homes, page.sizes):
            draw(QPointF(x - w / 2 + (noise() - 0.5) * 2 * reach, y - h / 2 + (noise() - 0.5) * 2 * reach), flat(key))

    def _draw_loose(self, p: QPainter, page: _Page):
        draw, pile, i = p.drawImage, page.pile, -1
        halfway, per_degree = pile.halfway, _TURNS / 360
        for free, turned, old, (x, y, angle) in zip(pile.free, page.turned, pile.before, pile.now):
            i += 1
            if not free:
                w, h = page.sizes[i]
                draw(int(x - w / 2), int(y - h / 2), page.shapes.flat(page.keys[i]))
                continue
            if halfway:
                x, y = (old[0] + x) / 2, (old[1] + y) / 2
            step = int(angle * per_degree) % _TURNS
            picture, middle = turned[step] or page.shapes.turn(page.keys[i], step)
            draw(int(x) - middle, int(y) - middle, picture)

    def _draw_flight(self, p: QPainter, page: _Page, now: float):
        draw, shapes = p.drawImage, page.shapes
        for i, delay, x, y, angle, (bx, by), hx, hy in page.flights:
            t = (now - delay) / FLIGHT_S
            key = page.keys[i]
            if t >= 1:
                w, h = page.sizes[i]
                draw(QPointF(hx - w / 2, hy - h / 2), shapes.flat(key))
                continue
            t = _ease(max(0.0, t))
            u = 1 - t
            step = round(angle * u * _TURNS / 360) % _TURNS
            picture, middle = shapes.turned(key)[step] or shapes.turn(key, step)
            draw(round(u * u * x + 2 * u * t * bx + t * t * hx) - middle,
                 round(u * u * y + 2 * u * t * by + t * t * hy) - middle, picture)
        landed = now - FLIGHT_S - BACK_SPREAD_S
        if landed > 0:  # over to the real page: exact to the pixel
            p.setOpacity(min(1.0, landed / FADE_S))
            real = QImage(self.view.page_image(page.widget.pno))
            real.setDevicePixelRatio(1)
            p.drawImage(0, 0, real)
            p.setOpacity(1.0)

    def paintEvent(self, _event):
        p = QPainter(self)
        if self._frame is not None:
            p.drawImage(0, 0, self._frame)
        if self.state == "loose":
            now = self._now() - SPREAD_S
            alpha = min(1.0, now / 0.4, (HINT_S - self._now()) / 0.6)
            if alpha > 0:
                self._paint_hint(p, alpha)

    def _hint_box(self) -> QRectF:
        metrics = self.fontMetrics()
        w, h = metrics.horizontalAdvance(self._hint) + 30, metrics.height() + 14
        return QRectF((self.width() - w) / 2, 14, w, h)

    def _paint_hint(self, p: QPainter, alpha: float):
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        box = self._hint_box()
        p.setOpacity(alpha)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(20, 20, 20, 205))
        p.drawRoundedRect(box, box.height() / 2, box.height() / 2)
        p.setPen(QColor("#f2f2f2"))
        p.drawText(box, Qt.AlignmentFlag.AlignCenter, self._hint)

    # ---- input -------------------------------------------------------------------

    def event(self, e):
        # these keys belong to actions of the window; while letters are loose they mean "put them back"
        if e.type() == QEvent.Type.ShortcutOverride and self._is_back_key(e):
            e.accept()
            return True
        return super().event(e)

    def _is_back_key(self, e) -> bool:
        undo = e.key() == Qt.Key.Key_Z and e.modifiers() == Qt.KeyboardModifier.ControlModifier
        return undo or (e.key() in self.KEYS and not e.modifiers())

    def keyPressEvent(self, e):
        if not self._is_back_key(e):
            super().keyPressEvent(e)
        elif not e.isAutoRepeat():
            if self.state != "back":
                self.put_back()
            elif e.key() == Qt.Key.Key_G:
                self.drop_again()

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton and self.state == "loose":
            self._mouse = e.position()
            self._holding = True
            self._held_since = self._clock.elapsed() / 1000
            self.setCursor(Qt.CursorShape.ClosedHandCursor)

    def mouseMoveEvent(self, e):
        if self._mouse is not None:
            self._mouse_step += e.position() - self._mouse
        self._mouse = e.position()

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton and self._holding:
            self._holding = False
            self.setCursor(Qt.CursorShape.OpenHandCursor)
            for page in self._pages:
                page.pile.burst(e.position().x() * self._dpr - page.corner.x(),
                                e.position().y() * self._dpr - page.corner.y(), 200 * self._dpr, 24)

    def leaveEvent(self, _e):
        self._mouse = None

    def wheelEvent(self, e):
        """The page stays where it is; the wheel makes the letters hop."""
        turn = max(-1.0, min(1.0, e.angleDelta().y() / 120))
        for page in self._pages:
            page.pile.jolt(0, -9 * abs(turn) * self._dpr)
        e.accept()


def start(view, doc, seed: int | None = None) -> GravityOverlay | None:
    """Loosen the text of the pages in sight. None if they have no text."""
    scale = view.zoom * view.devicePixelRatioF()
    height = view.viewport().height()
    seen = [w for w in view._pages
            if min(height, w.mapTo(view.viewport(), QPoint(0, 0)).y() + w.height())
            - max(0, w.mapTo(view.viewport(), QPoint(0, 0)).y()) > min(60, w.height() / 2)]
    texts = []
    for widget in seen:
        text = doc.loose_text(widget.pno, scale, view.reading_mode, loose.MAX_PIECES // len(seen))
        if text.pieces:
            texts.append((widget.pno, text))
    if not texts:
        return None
    overlay = GravityOverlay(view, texts, seed)
    overlay.show()
    overlay.raise_()
    overlay.setFocus(Qt.FocusReason.OtherFocusReason)
    return overlay
