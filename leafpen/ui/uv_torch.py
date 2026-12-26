"""UV torch: the room goes dark, a violet beam follows the mouse and invisible ink glows in its light.

`TorchOverlay` covers the viewport of a `PageView` and draws everything itself; `TorchBar` is the strip of
tools above it. Neither changes the document: what is written or erased is announced with signals.
"""
from __future__ import annotations

import math
import random
from collections import deque

import pymupdf
from PySide6.QtCore import QElapsedTimer, QEvent, QPoint, QPointF, QRect, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import (QColor, QCursor, QFont, QFontMetricsF, QGuiApplication, QImage, QPainter, QPainterPath,
                           QPen, QRadialGradient, QTransform)
from PySide6.QtWidgets import (QButtonGroup, QCheckBox, QDialog, QDialogButtonBox, QFormLayout, QFrame, QHBoxLayout,
                               QLabel, QLineEdit, QSlider, QToolButton, QVBoxLayout, QWidget)

from ..core.invisible_ink import InkStroke, InkText, Item
from ..i18n import tr
from . import icons, theme

BEAM = 150  # radius of the light in pixels
AFTERGLOW_S = 1.5  # ink keeps glowing this long after the light has moved on
SWITCH_ON_S = 0.55
SWITCH_OFF_S = 0.28
HINT_S = 6.0
_COARSE = 6  # the picture of where light has been is this much smaller than the screen
_MOTES = 46
_FAMILIES = ["Segoe Print", "Ink Free", "Comic Sans MS"]
_GLOW = ((9.0, 16), (5.5, 26), (3.0, 52), (1.6, 110))  # (extra width in pixels, opacity) of the halo
_HALO, _CORE = QColor(30, 255, 178), QColor(206, 255, 240)
_DARK, _LIT = QColor(23, 18, 47), QColor(104, 84, 232)  # what white paper looks like without and with the light
_FORMAT = QImage.Format.Format_ARGB32_Premultiplied
LOOK, DRAW, WRITE, ERASE = "look", "draw", "write", "erase"


def ink_font(size: float) -> QFont:
    font = QFont(_FAMILIES)
    font.setPixelSize(max(1, round(size)))
    return font


def text_path(item: InkText, zoom: float) -> QPainterPath:
    """The text as a shape; its first baseline starts at the origin."""
    path, font = QPainterPath(), ink_font(100)
    for i, line in enumerate(item.text.split("\n")):
        path.addText(QPointF(0, i * 150), font, line)
    scale = item.size * zoom / 100
    turn = math.radians(item.angle)
    c, s = math.cos(turn) * scale, math.sin(turn) * scale
    return QTransform(c, s, -s, c, item.x * zoom, item.y * zoom).map(path)


def item_path(item: Item, zoom: float) -> QPainterPath:
    if isinstance(item, InkText):
        return text_path(item, zoom)
    points = [QPointF(x * zoom, y * zoom) for x, y in item.points]
    path = QPainterPath(points[0])
    for a, b in zip(points[1:], points[2:]):  # curves through the middles: no corners
        path.quadTo(a, (a + b) / 2)
    path.lineTo(points[-1] if len(points) > 1 else points[0] + QPointF(0.1, 0.1))
    return path


def paint_item(p: QPainter, item: Item, zoom: float, px: float):
    """Draw an item glowing; `px` = device pixels per screen pixel."""
    path = item_path(item, zoom)
    text = isinstance(item, InkText)
    width = 0.0 if text else max(1.2 * px, item.width * zoom)
    p.setBrush(Qt.BrushStyle.NoBrush)
    for extra, alpha in _GLOW:
        color = QColor(_HALO)
        color.setAlpha(alpha)
        p.setPen(QPen(color, width + extra * 2 * px, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap,
                      Qt.PenJoinStyle.RoundJoin))
        p.drawPath(path)
    if text:
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(_CORE)
    else:
        p.setPen(QPen(_CORE, width, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
    p.drawPath(path)


class TorchOverlay(QWidget):
    written = Signal(int, object)  # page, Item in display coordinates
    erased = Signal(int, int)  # page, index in the list of `ink`
    undoRequested = Signal()
    finished = Signal()

    def __init__(self, view, ink, motion: bool = True, seed: int | None = None):
        """`ink(pno)` returns the items on a page that may be shown."""
        super().__init__(view.viewport())
        self.view = view
        self._ink = ink
        self._motion = motion
        self._rng = random.Random(seed)
        self.tool = LOOK
        self.size_pt = 24.0  # letter size and, divided by ten, the width of the pen
        self.hint = ""
        self._dpr = view.devicePixelRatioF()
        self._light = QPointF(self.mapFromGlobal(QCursor.pos()))
        self._aim: QPointF | None = None  # where the mouse is; the light follows with a little inertia
        self._trail: deque[tuple[float, QPointF]] = deque()
        self._motes = [[self._rng.random(), self._rng.random(), self._rng.uniform(0.6, 1.7),
                        self._rng.uniform(0, math.tau), self._rng.uniform(0.25, 1.0)] for _ in range(_MOTES)]
        self._stroke: tuple[int, list[QPointF]] | None = None
        self._typing: tuple[int, InkText] | None = None
        self._items: list[tuple[int, int, Item, QRectF]] = []  # page, index, item, box on the overlay
        self._shines: dict[tuple, tuple[QRectF, QPoint, QImage]] = {}
        self._frames: deque[QImage] = deque()
        self._frame: QImage | None = None
        self._closing: float | None = None
        self._done = False
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent)
        self.setAttribute(Qt.WidgetAttribute.WA_InputMethodEnabled)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAccessibleName(tr("UV torch"))
        self.setGeometry(view.viewport().rect())
        view.viewport().installEventFilter(self)
        self._links = [(view.verticalScrollBar().valueChanged, self._moved),
                       (view.horizontalScrollBar().valueChanged, self._moved), (view.zoomChanged, self._moved),
                       (theme.changed, self._moved)]
        for signal, slot in self._links:
            signal.connect(slot)
        if not self.rect().contains(self._light.toPoint()):
            self._light = QPointF(self.width() / 2, self.height() * 0.4)
        self._stale = False
        self._clock = QElapsedTimer()
        self._clock.start()
        self.refresh()
        self.set_tool(LOOK)
        self._timer = QTimer(self)
        self._timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._timer.timeout.connect(self._tick)
        self._timer.start(1000 // 60)
        self._draw()

    # ---- pictures of the page ----------------------------------------------------

    def _moved(self, *_):
        self._stale = True  # rebuilt with the next frame, however many signals arrive until then

    def refresh(self):
        """Build the dark page, the lit page and the ink again: something moved or changed."""
        self._stale = False
        dpr, size = self._dpr, self.size() * self._dpr
        base = QImage(size, QImage.Format.Format_RGB32)
        base.fill(QColor(theme.current().window))
        glow = QImage(size, _FORMAT)
        glow.fill(Qt.GlobalColor.transparent)
        p, g = QPainter(base), QPainter(glow)
        g.setRenderHint(QPainter.RenderHint.Antialiasing)
        self._items = []
        for widget in self.view._pages:
            corner = widget.mapTo(self.view.viewport(), QPoint(0, 0))
            if corner.y() > self.height() or corner.y() + widget.height() < 0:
                continue
            image = QImage(self.view.page_image(widget.pno))
            image.setDevicePixelRatio(1)
            p.drawImage(corner * dpr, image)
            g.setClipRect(QRect(corner * dpr, widget.size() * dpr))
            for index, item in enumerate(self._ink(widget.pno)):
                box, spot, shine = self._shine(item)
                g.drawImage(corner * dpr + spot, shine)
                self._items.append((widget.pno, index, item, box.translated(corner)))
        p.end()
        g.end()
        self._glow = glow
        self._lit = self._tinted(base, _LIT)
        self._dark = self._tinted(base, _DARK)
        self._frames = deque(QImage(size, QImage.Format.Format_RGB32) for _ in range(3))

    def _shine(self, item: Item) -> tuple[QRectF, QPoint, QImage]:
        """(box, position, picture) of a glowing item relative to its page; kept, so that scrolling is quick."""
        points = tuple(item.points) if isinstance(item, InkStroke) else ()
        key = (self.view.zoom, points, *(v for k, v in vars(item).items() if k != "points"))
        found = self._shines.get(key)
        if found is None:
            dpr, zoom = self._dpr, self.view.zoom
            box = item_path(item, zoom).boundingRect()
            room = 14 + (item.width * zoom if points else 0)
            area = QRectF((box.x() - room) * dpr, (box.y() - room) * dpr, (box.width() + 2 * room) * dpr,
                          (box.height() + 2 * room) * dpr).toAlignedRect()
            area &= QRect(-50, -50, 8000, 8000)
            picture = QImage(area.size().expandedTo(QSize(1, 1)), _FORMAT)
            picture.fill(Qt.GlobalColor.transparent)
            p = QPainter(picture)
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            p.translate(-area.topLeft())
            paint_item(p, item, zoom * dpr, dpr)
            p.end()
            if len(self._shines) > 200:
                self._shines.clear()
            found = self._shines[key] = (box, area.topLeft(), picture)
        return found

    @staticmethod
    def _tinted(image: QImage, color: QColor) -> QImage:
        out = image.copy()
        p = QPainter(out)
        p.setCompositionMode(QPainter.CompositionMode.CompositionMode_Multiply)
        p.fillRect(out.rect(), color)
        p.end()
        return out

    # ---- time --------------------------------------------------------------------

    def _now(self) -> float:
        return self._clock.elapsed() / 1000

    def _tick(self):
        now = self._now()
        if self._closing is not None and now - self._closing >= SWITCH_OFF_S:
            self.end()
            return
        if self._stale:
            self.refresh()
        self._advance(now)
        self._draw()
        self.update()

    def _advance(self, now: float):
        if self._aim is not None:
            self._light += (self._aim - self._light) * (0.38 if self._stroke is None else 1.0)
        last = self._trail[-1][1] if self._trail else None
        if last is not None and (self._light - last).manhattanLength() < 12:
            self._trail[-1] = (now, last)
        else:
            self._trail.append((now, QPointF(self._light)))
        while self._trail and now - self._trail[0][0] > AFTERGLOW_S:
            self._trail.popleft()

    def _power(self, now: float) -> float:
        """Brightness of the torch: it flickers when it is switched on and dies away at the end."""
        if self._closing is not None:
            return max(0.0, 1 - (now - self._closing) / SWITCH_OFF_S)
        if now >= SWITCH_ON_S or not self._motion:
            return min(1.0, 0.985 + 0.015 * math.sin(now * 23)) if self._motion else min(1.0, now / 0.2)
        steps = ((0.10, 0.0), (0.16, 0.75), (0.24, 0.12), (0.30, 0.95), (0.36, 0.45))
        for until, power in steps:
            if now < until:
                return power
        return 0.45 + 0.55 * (now - 0.36) / (SWITCH_ON_S - 0.36)

    # ---- drawing -------------------------------------------------------------------

    def picture(self) -> QImage | None:
        """What the overlay shows, without the hint (for clips)."""
        return self._frame

    def _draw(self):
        now, dpr = self._now(), self._dpr
        power = self._power(now)
        self._frames.rotate(1)
        frame = self._frames[0]
        frame.setDevicePixelRatio(1)
        p = QPainter(frame)
        p.drawImage(0, 0, self._dark)
        fade = min(1.0, now / 0.3) if self._closing is None else power
        if fade < 1:  # between the normal page and the dark room
            p.setOpacity(1 - fade)
            self._paint_page(p)
            p.setOpacity(1)
        self._paint_beam(p, power)
        self._paint_ink(p, now, power)
        if self._motion:
            self._paint_motes(p, now, power)
        self._paint_unfinished(p, now)
        p.end()
        frame.setDevicePixelRatio(dpr)
        self._frame = frame

    def _paint_page(self, p: QPainter):
        for widget in self.view._pages:
            corner = widget.mapTo(self.view.viewport(), QPoint(0, 0))
            if corner.y() <= self.height() and corner.y() + widget.height() >= 0:
                image = QImage(self.view.page_image(widget.pno))
                image.setDevicePixelRatio(1)
                p.drawImage(corner * self._dpr, image)

    def _paint_beam(self, p: QPainter, power: float):
        if power <= 0:
            return
        dpr, r = self._dpr, round(BEAM * self._dpr)
        center = (self._light * dpr).toPoint()
        spot = QImage(2 * r, 2 * r, _FORMAT)
        spot.fill(Qt.GlobalColor.transparent)
        q = QPainter(spot)
        q.drawImage(QPoint(0, 0), self._lit, QRect(center - QPoint(r, r), QSize(2 * r, 2 * r)))
        q.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationIn)
        light = QRadialGradient(QPointF(r, r), r)
        for at, alpha in ((0, 255), (0.5, 225), (0.72, 170), (0.80, 176), (0.86, 96), (0.92, 34), (1, 0)):
            light.setColorAt(at, QColor(0, 0, 0, round(alpha * power)))
        q.fillRect(spot.rect(), light)
        q.end()
        p.drawImage(center - QPoint(r, r), spot)
        p.setCompositionMode(QPainter.CompositionMode.CompositionMode_Plus)
        # a hot center, and light scattered in the air around the beam
        haze = QRadialGradient(QPointF(center), 1.75 * r)
        for at, color in ((0, QColor(150, 175, 255, 92)), (0.14, QColor(130, 130, 255, 62)),
                          (0.36, QColor(120, 80, 255, 34)), (0.6, QColor(110, 60, 255, 20)),
                          (1, QColor(90, 40, 255, 0))):
            color.setAlpha(round(color.alpha() * power))
            haze.setColorAt(at, color)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(haze)
        p.drawEllipse(QPointF(center), 1.75 * r, 1.75 * r)
        p.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)

    def _paint_ink(self, p: QPainter, now: float, power: float):
        """Ink shines where the light is and dies away slowly where it has been."""
        if not self._items or not self._trail:
            return
        dpr, r = self._dpr, BEAM * 0.92
        mask = QImage(self.width() // _COARSE + 1, self.height() // _COARSE + 1, _FORMAT)
        mask.fill(Qt.GlobalColor.transparent)
        q = QPainter(mask)
        q.scale(1 / _COARSE, 1 / _COARSE)
        q.setPen(Qt.PenStyle.NoPen)
        reach = QRectF()
        for since, spot in (*self._trail, (now, self._light)):
            left = 1 - (now - since) / AFTERGLOW_S
            strength = 255 * left ** 2 * (power if since == now else 0.55 * min(1.0, power * 2))
            light = QRadialGradient(spot, r)
            for at, share in ((0, 1.0), (0.5, 0.92), (0.8, 0.4), (1, 0)):
                light.setColorAt(at, QColor(0, 0, 0, max(0, min(255, round(strength * share)))))
            q.setBrush(light)
            q.drawEllipse(spot, r, r)
            reach |= QRectF(spot.x() - r, spot.y() - r, 2 * r, 2 * r)
        q.end()
        boxes = QRectF()
        for _pno, _index, _item, box in self._items:
            boxes |= box.adjusted(-14, -14, 14, 14)
        area = (reach & boxes & QRectF(self.rect())).toAlignedRect()
        if area.isEmpty():
            return
        shine = QImage(area.size() * dpr, _FORMAT)
        shine.fill(Qt.GlobalColor.transparent)
        q = QPainter(shine)
        q.drawImage(QPoint(0, 0), self._glow, QRect(area.topLeft() * dpr, shine.size()))
        q.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationIn)
        q.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        q.drawImage(QRectF(shine.rect()), mask, QRectF(area.x() / _COARSE, area.y() / _COARSE,
                                                       area.width() / _COARSE, area.height() / _COARSE))
        q.end()
        p.drawImage(area.topLeft() * dpr, shine)

    def _paint_motes(self, p: QPainter, now: float, power: float):
        """Dust that shows up in the beam."""
        dpr, reach = self._dpr, BEAM * 1.15
        p.setCompositionMode(QPainter.CompositionMode.CompositionMode_Plus)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        side = 2.4 * reach
        for x, y, size, phase, depth in self._motes:
            # the dust hangs in the room, so it slides through the beam when the torch moves
            dx = (x * side + 9 * depth * now + 16 * math.sin(now * 0.4 + phase)
                  - self._light.x() * depth) % side - side / 2
            dy = (y * side - 6 * depth * now + 12 * math.cos(now * 0.33 + phase)
                  - self._light.y() * depth) % side - side / 2
            near = 1 - math.hypot(dx, dy) / reach
            if near > 0:
                alpha = power * near ** 0.8 * (0.45 + 0.4 * math.sin(now * 1.7 + phase * 3))
                spot = QPointF((self._light.x() + dx) * dpr, (self._light.y() + dy) * dpr)
                for grow, share in ((2.6, 45), (1.0, 210)):
                    p.setBrush(QColor(205, 200, 255, max(0, round(share * alpha * (0.4 + 0.6 * depth)))))
                    p.drawEllipse(spot, size * grow * dpr, size * grow * dpr)
        p.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)

    def _paint_unfinished(self, p: QPainter, now: float):
        """What is being drawn or typed right now glows with or without the light."""
        dpr = self._dpr
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        if self._stroke is not None:
            pno, points = self._stroke
            p.save()
            p.translate(QPointF(self._corner(pno)) * dpr)
            paint_item(p, self._stroke_item(points), self.view.zoom * dpr, dpr)
            p.restore()
        if self._typing is not None:
            pno, item = self._typing
            p.save()
            p.translate(QPointF(self._corner(pno)) * dpr)
            zoom = self.view.zoom * dpr
            if item.text.strip():
                paint_item(p, item, zoom, dpr)
            if math.sin(now * 6) > -0.4:
                lines = item.text.split("\n")
                size = item.size * zoom
                x = item.x * zoom + QFontMetricsF(ink_font(100)).horizontalAdvance(lines[-1]) * size / 100 + 2 * dpr
                y = item.y * zoom + (len(lines) - 1) * 1.5 * size
                p.setPen(QPen(_HALO, 2 * dpr))
                p.drawLine(QPointF(x, y + 0.25 * size), QPointF(x, y - 0.95 * size))
            p.restore()

    def paintEvent(self, _event):
        p = QPainter(self)
        if self._frame is not None:
            p.drawImage(0, 0, self._frame)
        now = self._now()
        alpha = min(1.0, (now - SWITCH_ON_S) / 0.4, (HINT_S - now) / 0.6)
        if self.hint and alpha > 0 and self._closing is None:
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            metrics = p.fontMetrics()
            w, h = metrics.horizontalAdvance(self.hint) + 30, metrics.height() + 14
            box = QRectF((self.width() - w) / 2, self.height() - h - 18, w, h)
            p.setOpacity(alpha)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(12, 9, 28, 215))
            p.drawRoundedRect(box, h / 2, h / 2)
            p.setPen(QColor("#e9e4ff"))
            p.drawText(box, Qt.AlignmentFlag.AlignCenter, self.hint)

    # ---- tools -----------------------------------------------------------------------

    def set_tool(self, tool: str):
        self.commit_text()
        self.tool = tool
        self.setCursor({LOOK: Qt.CursorShape.BlankCursor, DRAW: Qt.CursorShape.CrossCursor,
                        WRITE: Qt.CursorShape.IBeamCursor, ERASE: Qt.CursorShape.PointingHandCursor}[tool])

    def _corner(self, pno: int) -> QPoint:
        return self.view._pages[pno].mapTo(self.view.viewport(), QPoint(0, 0))

    def _page_at(self, pos: QPointF) -> int | None:
        for widget in self.view._pages:
            if QRect(self._corner(widget.pno), widget.size()).contains(pos.toPoint()):
                return widget.pno
        return None

    def _stroke_item(self, points: list[QPointF]) -> InkStroke:
        return InkStroke([(q.x(), q.y()) for q in points], self.size_pt / 9)

    def _on_page(self, pno: int, pos: QPointF) -> QPointF:
        widget = self.view._pages[pno]
        q = pos - QPointF(self._corner(pno))
        return QPointF(min(max(q.x(), 0), widget.width()), min(max(q.y(), 0), widget.height())) / self.view.zoom

    def item_at(self, pos: QPointF) -> tuple[int, int] | None:
        """(page, index) of the topmost item under a point of the overlay."""
        for pno, index, item, box in reversed(self._items):
            if not box.adjusted(-8, -8, 8, 8).contains(pos):
                continue
            if isinstance(item, InkText):
                return pno, index
            q, reach = pos - QPointF(self._corner(pno)), 9 + item.width * self.view.zoom / 2
            z = self.view.zoom
            ends = [pymupdf.Point(x * z, y * z) for x, y in item.points]
            here = pymupdf.Point(q.x(), q.y())
            for a, b in zip(ends, ends[1:] or ends):
                d = b - a
                length = d.x * d.x + d.y * d.y
                t = max(0.0, min(1.0, ((here - a).x * d.x + (here - a).y * d.y) / length)) if length else 0.0
                if abs(here - (a + d * t)) <= reach:
                    return pno, index
        return None

    def commit_text(self):
        """Finish the text being typed."""
        typing, self._typing = self._typing, None
        if typing is not None and typing[1].text.strip():
            typing[1].text = typing[1].text.rstrip()
            self.written.emit(*typing)

    # ---- input -----------------------------------------------------------------------

    def mousePressEvent(self, e):
        if e.button() != Qt.MouseButton.LeftButton or self._closing is not None:
            return
        self.setFocus()
        pos = self._aim = e.position()
        typing = self._typing is not None
        self.commit_text()
        pno = self._page_at(pos)
        if pno is None:
            return
        if self.tool == DRAW:
            self._stroke = (pno, [self._on_page(pno, pos)])
        elif self.tool == WRITE and not typing:  # the first click outside only finishes the text
            q = self._on_page(pno, pos)
            self._typing = (pno, InkText(q.x(), q.y() + self.size_pt * 0.3, "", self.size_pt))
        elif self.tool == ERASE:
            hit = self.item_at(pos)
            if hit is not None:
                self.erased.emit(*hit)

    def mouseMoveEvent(self, e):
        self._aim = e.position()
        if self._stroke is not None:
            pno, points = self._stroke
            q = self._on_page(pno, e.position())
            if (q - points[-1]).manhattanLength() * self.view.zoom >= 2:
                points.append(q)

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton and self._stroke is not None:
            (pno, points), self._stroke = self._stroke, None
            self.written.emit(pno, self._stroke_item(points))

    def wheelEvent(self, e):
        self.view.wheelEvent(e)  # scroll and zoom as always

    def event(self, e):
        # single keys are shortcuts of the window; here they are text, "undo" or "switch off"
        if e.type() == QEvent.Type.ShortcutOverride and (self._typing is not None or self._own_key(e)):
            e.accept()
            return True
        return super().event(e)

    @staticmethod
    def _own_key(e) -> bool:
        undo = e.key() == Qt.Key.Key_Z and e.modifiers() == Qt.KeyboardModifier.ControlModifier
        return undo or (e.key() in (Qt.Key.Key_Escape, Qt.Key.Key_U) and not e.modifiers())

    def keyPressEvent(self, e):
        key, K = e.key(), Qt.Key
        if self._typing is not None:
            pno, item = self._typing
            if key == K.Key_Escape:
                self._typing = None
            elif key in (K.Key_Return, K.Key_Enter):
                if e.modifiers() & Qt.KeyboardModifier.ShiftModifier:
                    self._type("\n")
                else:
                    self.commit_text()
            elif key == K.Key_Backspace:
                item.text = item.text[:-1]
            elif key == K.Key_V and e.modifiers() == Qt.KeyboardModifier.ControlModifier:
                self._type(QGuiApplication.clipboard().text().replace("\r\n", "\n").replace("\t", " "))
            elif e.text().isprintable():
                self._type(e.text())
        elif not self._own_key(e):
            super().keyPressEvent(e)
        elif key == K.Key_Z:
            self.undoRequested.emit()
        elif not e.isAutoRepeat():
            self.switch_off()

    def inputMethodEvent(self, e):
        if self._typing is not None and e.commitString():
            self._type(e.commitString())
        e.accept()

    def _type(self, text: str):
        item = self._typing[1]
        item.text = (item.text + "".join(c for c in text if c == "\n" or c.isprintable()))[:500]

    def eventFilter(self, obj, event):
        if obj is self.view.viewport() and event.type() == QEvent.Type.Resize and not self._done:
            self.setGeometry(obj.rect())
            self._stale = True
        return False

    # ---- the end -----------------------------------------------------------------------

    def switch_off(self):
        """The light goes out, then the overlay goes away."""
        if self._closing is None and not self._done:
            self.commit_text()
            self._closing = self._now()

    def end(self):
        """Take the overlay away at once."""
        if self._done:
            return
        self._done = True
        self._timer.stop()
        for signal, slot in self._links:
            signal.disconnect(slot)
        self.view.viewport().removeEventFilter(self)
        self.hide()
        self.finished.emit()
        self.deleteLater()


class TorchBar(QFrame):
    """The tools for invisible ink, floating over the top of the page view."""
    toolChosen = Signal(str)
    sizeChosen = Signal(float)
    lockRequested = Signal()
    closeRequested = Signal()

    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self.setObjectName("torchBar")
        self.setCursor(Qt.CursorShape.ArrowCursor)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(10, 5, 8, 5)
        lay.setSpacing(3)
        self._group = QButtonGroup(self)
        self.buttons: dict[str, QToolButton] = {}
        for tool, icon, text, tip in (
                (LOOK, "torch", tr("Look"), tr("Move the light over the page")),
                (WRITE, "text", tr("Write"), tr("Click on the page and type a secret message")),
                (DRAW, "pen", tr("Draw"), tr("Draw with invisible ink")),
                (ERASE, "erase", tr("Erase"), tr("Click a message or drawing to remove it"))):
            b = QToolButton()
            b.setCheckable(True)
            b.setText(text)
            b.setToolTip(tip)
            b.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
            b.setFocusPolicy(Qt.FocusPolicy.TabFocus)
            b.clicked.connect(lambda _c=False, t=tool: self.toolChosen.emit(t))
            b.setProperty("icon_name", icon)
            self._group.addButton(b)
            lay.addWidget(b)
            self.buttons[tool] = b
        self.buttons[LOOK].setChecked(True)
        self.size_slider = QSlider(Qt.Orientation.Horizontal)
        self.size_slider.setRange(12, 60)
        self.size_slider.setValue(24)
        self.size_slider.setFixedWidth(84)
        self.size_slider.setToolTip(tr("Size of writing and pen"))
        self.size_slider.setAccessibleName(tr("Size of writing and pen"))
        self.size_slider.valueChanged.connect(lambda v: self.sizeChosen.emit(float(v)))
        lay.addWidget(self.size_slider)
        self.lock_btn = QToolButton()
        self.lock_btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.lock_btn.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.lock_btn.setProperty("icon_name", "lock")
        self.lock_btn.clicked.connect(self.lockRequested)
        lay.addWidget(self.lock_btn)
        done = QToolButton()
        done.setText(tr("Done"))
        done.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        done.clicked.connect(self.closeRequested)
        lay.addWidget(done)
        self.set_state(protected=False, locked=False)
        self._restyle()
        theme.changed.connect(self._restyle)
        parent.installEventFilter(self)

    def set_state(self, protected: bool, locked: bool):
        """`protected`: a password is set; `locked`: the page has ink that it does not open."""
        if locked:
            self.lock_btn.setText(tr("Locked ink: unlock…"))
            self.lock_btn.setToolTip(tr("This page has invisible ink that needs a password"))
        elif protected:
            self.lock_btn.setText(tr("With password"))
            self.lock_btn.setToolTip(tr("What you write now can only be read with your password"))
        else:
            self.lock_btn.setText(tr("Hidden, not secret"))
            self.lock_btn.setToolTip(tr("Without a password the ink is only hidden: someone with technical tools can "
                                        "find it.\nClick to protect it with a password."))
        self._place()

    def _restyle(self):
        # always dark: it floats in a dark room, whatever the theme is
        self.setStyleSheet(
            "#torchBar { background: #1a1433; border: 1px solid #43358a; border-radius: 19px; }"
            "#torchBar QToolButton { color: #e9e4ff; padding: 5px 9px; border-radius: 12px; }"
            "#torchBar QToolButton:hover { background: #2c2257; }"
            "#torchBar QToolButton:focus { border: 1px solid #8b7bf0; }"
            "#torchBar QToolButton:checked { background: #6d4dff; color: white; }"
            "#torchBar QSlider::groove:horizontal { height: 4px; border-radius: 2px; background: #43358a; }"
            "#torchBar QSlider::handle:horizontal { width: 14px; margin: -5px 0; border-radius: 7px;"
            " background: #b9adff; }")
        for b in (*self.buttons.values(), self.lock_btn):
            pix = icons.pixmap(b.property("icon_name"), "#e9e4ff", 18)
            b.setIcon(pix)
            b.setIconSize(QSize(18, 18))

    def _place(self):
        self.adjustSize()
        self.move(max(0, (self.parentWidget().width() - self.width()) // 2), 12)

    def showEvent(self, e):
        super().showEvent(e)
        self._place()
        self.raise_()

    def eventFilter(self, obj, e):
        if obj is self.parentWidget() and e.type() == QEvent.Type.Resize:
            self._place()
        return False


class InkPasswordDialog(QDialog):
    """Asks for the password of locked ink, or for a new one."""

    def __init__(self, parent, unlock: bool, check=None):
        """`check(password)`: whether the password opens locked ink (when unlocking)."""
        super().__init__(parent)
        self._unlock, self._check = unlock, check
        self.setWindowTitle(tr("Unlock invisible ink") if unlock else tr("Password for invisible ink"))
        lay = QVBoxLayout(self)
        note = QLabel(tr("Enter the password this ink was written with.") if unlock else
                      tr("What you write from now on is encrypted and can only be read with this password. Anyone can "
                         "still see that something is hidden.\n\nKeep the password safe: without it nobody can bring "
                         "the text back."))
        note.setWordWrap(True)
        note.setMinimumWidth(380)
        lay.addWidget(note)
        form = QFormLayout()
        self.edit, self.again = QLineEdit(), QLineEdit()
        for edit in (self.edit, self.again):
            edit.setEchoMode(QLineEdit.EchoMode.Password)
            edit.textChanged.connect(self._validate)
        form.addRow(tr("Password:"), self.edit)
        if not unlock:
            form.addRow(tr("Password again:"), self.again)
        lay.addLayout(form)
        show = QCheckBox(tr("Show password"))
        show.toggled.connect(lambda on: [e.setEchoMode(
            QLineEdit.EchoMode.Normal if on else QLineEdit.EchoMode.Password) for e in (self.edit, self.again)])
        lay.addWidget(show)
        self.problem = QLabel()
        self.problem.setStyleSheet("color: #dc2626;")
        lay.addWidget(self.problem)
        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        lay.addWidget(self.buttons)
        self._validate()

    def _validate(self):
        same = self._unlock or not self.again.text() or self.edit.text() == self.again.text()
        self.problem.setText("" if same else tr("The two passwords are different."))
        ready = bool(self.edit.text()) and (self._unlock or self.edit.text() == self.again.text())
        self.buttons.button(QDialogButtonBox.StandardButton.Ok).setEnabled(ready)

    def accept(self):
        if self._unlock and not self._check(self.edit.text()):
            self.problem.setText(tr("Wrong password."))
            self.edit.selectAll()
            return
        super().accept()

    def password(self) -> str:
        return self.edit.text()
