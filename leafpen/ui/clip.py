""""Save clip": remembers the last seconds of the page view and turns them into a GIF ready to share."""
from __future__ import annotations

import bisect
import itertools
import math
import os
import subprocess
import sys
import threading
import time
import traceback
import zlib
from array import array
from collections import deque
from collections.abc import Sequence
from functools import lru_cache
from pathlib import Path
from typing import Callable, NamedTuple

from PIL import Image
from PySide6.QtCore import (QElapsedTimer, QEvent, QObject, QPointF, QRectF, QSize, Qt, QTimer, QUrl,
                            QVariantAnimation, Signal)
from PySide6.QtGui import (QColor, QDesktopServices, QFont, QFontMetricsF, QGuiApplication, QImage, QPainter,
                           QPainterPath, QPen, QPixmap)
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import (QAbstractButton, QApplication, QButtonGroup, QCheckBox, QDialog, QFileDialog,
                               QFileSystemModel,
                               QFrame, QGraphicsOpacityEffect, QHBoxLayout, QLabel, QProgressBar, QPushButton,
                               QSizePolicy, QSlider, QStackedWidget, QVBoxLayout, QWidget)

from .. import APP_NAME
from ..core import clipgif
from ..core.document import write_file
from ..i18n import language, tr
from . import theme
from .celebration import animations_enabled
from .dialogs import warn

ASSET_ICON = Path(__file__).resolve().parents[1] / "assets" / "icon.svg"
INTERVAL_MS = 60
MAX_SECONDS = 10
MAX_BYTES = 120 * 1024 * 1024
RECORD_RED = "#ef4444"
LOGO_HEIGHT = 22


def _qimage(image: Image.Image) -> QImage:
    data = image.tobytes()
    return QImage(data, image.width, image.height, 3 * image.width, QImage.Format.Format_RGB888).copy()


# ---- recording ------------------------------------------------------------

class _Shot(NamedTuple):
    t: float  # seconds, monotonic
    data: bytes  # zlib-compressed RGB
    rects: bytes  # int16 x0, y0, x1, y1 per box


class ClipFrames(Sequence):
    """A snapshot of recorded pictures; each one is unpacked only when asked for."""

    def __init__(self, shots: list[_Shot], size: tuple[int, int], end: float):
        self._shots = shots
        self.size = size
        self._end = end  # when the last picture stops being shown

    def __len__(self) -> int:
        return len(self._shots)

    def __getitem__(self, i: int) -> clipgif.Frame:
        shot = self._shots[i]
        image = Image.frombytes("RGB", self.size, zlib.decompress(shot.data))
        flat = array("h", shot.rects)
        return clipgif.Frame(image, list(zip(flat[0::4], flat[1::4], flat[2::4], flat[3::4])))

    @property
    def durations(self) -> list[float]:
        """Milliseconds each picture was on screen."""
        times = [s.t for s in self._shots] + [self._end]
        return [(b - a) * 1000 for a, b in zip(times, times[1:])]

    @property
    def seconds(self) -> float:
        return self._end - self._shots[0].t if self._shots else 0.0

    def tail(self, seconds: float, skip: float = 0.0) -> ClipFrames:
        """The last `seconds`, without the first `skip` seconds of them."""
        if not self._shots:
            return self
        start = min(max(self._shots[0].t, self._end - seconds) + skip, self._end - 0.02)
        times = [s.t for s in self._shots]
        first = max(0, bisect.bisect_right(times, start) - 1)
        shots = self._shots[first:]
        shots[0] = shots[0]._replace(t=max(start, shots[0].t))
        return ClipFrames(shots, self.size, self._end)


class _Ring:
    """The last seconds of pictures, shared between the UI thread and the worker."""

    def __init__(self, max_seconds: float, max_bytes: int):
        self.max_seconds, self.max_bytes = max_seconds, max_bytes
        self.lock = threading.Lock()
        self.shots: deque[_Shot] = deque()
        self.bytes = 0
        self.size: tuple[int, int] | None = None  # set by the first picture; later ones are fitted into it
        self.end = 0.0

    def add(self, shot: _Shot):
        with self.lock:
            self.end = shot.t
            last = self.shots[-1] if self.shots else None
            if last is None or last.data != shot.data or last.rects != shot.rects:  # a still view costs nothing
                self.shots.append(shot)
                self.bytes += len(shot.data) + len(shot.rects)
            start = self.end - self.max_seconds
            while len(self.shots) > 1 and (self.shots[1].t <= start or self.bytes > self.max_bytes):
                old = self.shots.popleft()
                self.bytes -= len(old.data) + len(old.rects)
            if self.shots[0].t < start:
                self.shots[0] = self.shots[0]._replace(t=start)

    def snapshot(self) -> ClipFrames:
        with self.lock:
            shots = list(self.shots)
            return ClipFrames(shots, self.size or (0, 0), self.end + INTERVAL_MS / 1000 if shots else 0.0)

    @property
    def seconds(self) -> float:
        with self.lock:
            if not self.shots:
                return 0.0
            return min(self.max_seconds, self.end - self.shots[0].t + INTERVAL_MS / 1000)


def _pack(ring: _Ring, t: float, image: QImage, rects: list[tuple]) -> None:
    """Shrink, fit and compress one picture (runs in the worker thread)."""
    if ring.size is None:
        width = max(4, min(clipgif.MAX_WIDTH, image.width()) // 4 * 4)  # rows of RGB888 then need no padding
        ring.size = width, max(2, round(image.height() * width / image.width() / 2) * 2)
    width, height = ring.size
    scale = min(width / image.width(), height / image.height())
    fit_w, fit_h = max(1, round(image.width() * scale)), max(1, round(image.height() * scale))
    if abs(width - fit_w) <= 2 and abs(height - fit_h) <= 2:
        fit_w, fit_h = width, height
    small = image.scaled(fit_w, fit_h, Qt.AspectRatioMode.IgnoreAspectRatio,
                         Qt.TransformationMode.SmoothTransformation)
    dx, dy = (width - fit_w) // 2, (height - fit_h) // 2
    if (fit_w, fit_h) != ring.size:  # the view changed its size: letterbox
        canvas = QImage(width, height, QImage.Format.Format_RGB888)
        canvas.fill(image.pixelColor(0, 0))
        small.setDevicePixelRatio(1)
        painter = QPainter(canvas)
        painter.drawImage(dx, dy, small)
        painter.end()
        small = canvas
    small = small.convertToFormat(QImage.Format.Format_RGB888)
    sx = image.devicePixelRatio() * fit_w / image.width()
    sy = image.devicePixelRatio() * fit_h / image.height()
    boxes = array("h")
    for x, y, w, h in rects:
        x0, y0 = max(0, int(x * sx) + dx), max(0, int(y * sy) + dy)
        x1, y1 = min(width, math.ceil((x + w) * sx) + dx), min(height, math.ceil((y + h) * sy) + dy)
        if x1 > x0 and y1 > y0:
            boxes.extend((x0, y0, x1, y1))
    ring.add(_Shot(t, zlib.compress(small.constBits(), 1), boxes.tobytes()))


class _Worker:
    """One background thread. Holds no reference to the recorder, so it can outlive it for a moment."""

    MAX_PENDING = 2

    def __init__(self):
        self._jobs: deque = deque()
        self._busy = False
        self._closed = False
        self._cond = threading.Condition()
        self.thread = threading.Thread(target=self._run, name="clip-recorder", daemon=True)
        self.thread.start()

    def full(self) -> bool:
        return len(self._jobs) >= self.MAX_PENDING

    def submit(self, *job):
        with self._cond:
            self._jobs.append(job)
            self._cond.notify_all()

    def flush(self, timeout: float = 2.0):
        with self._cond:
            self._cond.wait_for(lambda: not self._jobs and not self._busy, timeout)

    def close(self, *_):
        with self._cond:
            self._closed = True
            self._jobs.clear()
            self._cond.notify_all()
        self.thread.join(2.0)

    def _run(self):
        while True:
            with self._cond:
                self._cond.wait_for(lambda: self._jobs or self._closed)
                if self._closed:
                    return
                job = self._jobs.popleft()
                self._busy = True
            try:
                _pack(*job)
            except Exception:  # one bad picture must not end the recording
                traceback.print_exc()
            job = None
            with self._cond:
                self._busy = False
                self._cond.notify_all()


class ClipRecorder(QObject):
    """Takes a picture of the page view every 60 ms and keeps the last ten seconds in memory."""
    changed = Signal()

    def __init__(self, parent: QObject | None = None):
        super().__init__(parent)
        self.max_seconds, self.max_bytes = MAX_SECONDS, MAX_BYTES
        self.skipped = 0  # pictures dropped because the worker was behind
        self._ring = _Ring(self.max_seconds, self.max_bytes)
        self._worker: _Worker | None = None
        self._source: Callable[[], QImage | None] | None = None
        self._rects: Callable[[], list[QRectF]] | None = None
        self._timer = QTimer(self)
        self._timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._timer.setInterval(INTERVAL_MS)
        self._timer.timeout.connect(self._capture)
        app = QApplication.instance()
        if app is not None:
            app.aboutToQuit.connect(self.shutdown)

    @property
    def recording(self) -> bool:
        return self._timer.isActive()

    @property
    def seconds(self) -> float:
        return self._ring.seconds

    @property
    def has_clip(self) -> bool:
        return bool(self._ring.shots)

    def start(self, source: Callable[[], QImage | None], text_rects: Callable[[], list[QRectF]]):
        self._source, self._rects = source, text_rects
        self._ring = _Ring(self.max_seconds, self.max_bytes)  # a fresh one: late pictures go to the old
        if self._worker is None:
            self._worker = _Worker()
            self.destroyed.connect(self._worker.close)
        self._timer.start()
        self._capture()

    def stop(self):
        """Stop taking pictures; the ones taken stay."""
        if not self.recording:
            return
        self._timer.stop()
        self._source = self._rects = None
        if self._worker is not None:
            self._worker.flush()
        self.changed.emit()

    def clear(self):
        self._timer.stop()
        self._source = self._rects = None
        self._ring = _Ring(self.max_seconds, self.max_bytes)
        self.changed.emit()

    def frames(self) -> ClipFrames:
        return self._ring.snapshot()

    def shutdown(self):
        self.stop()
        if self._worker is not None:
            self._worker.close()
            self._worker = None

    def _capture(self):
        if self._worker.full():
            self.skipped += 1
            return
        try:
            now = time.perf_counter()
            image = self._source()
            if image is None or image.isNull():
                return
            # plain copies: the worker must not see the view's objects change under it
            rects = [r.getRect() for r in self._rects()]
            picture = QImage(image)
        except Exception:  # e.g. the view is gone; better no clip than an error box every 60 ms
            traceback.print_exc()
            self.stop()
            return
        self.changed.emit()
        self._worker.submit(self._ring, now, picture, rects)  # last: from here the worker competes with us


# ---- the logo -------------------------------------------------------------

@lru_cache(maxsize=4)
def logo_image(height: int = LOGO_HEIGHT) -> Image.Image:
    """The leaf and the name on a small dark pill, readable on white and on dark pages."""
    font = QFont()
    font.setFamilies(["Segoe UI", "sans-serif"])
    font.setPixelSize(max(9, round(height * 0.62)))
    font.setWeight(QFont.Weight.DemiBold)
    name = APP_NAME.split()[0]
    icon = height * 0.72
    left, gap, right = height * 0.24, height * 0.18, height * 0.45
    width = math.ceil(left + icon + gap + QFontMetricsF(font).horizontalAdvance(name) + right)
    image = QImage(width, height, QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(Qt.GlobalColor.transparent)
    p = QPainter(image)
    p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.TextAntialiasing)
    p.setPen(QPen(QColor(255, 255, 255, 70), 1))
    p.setBrush(QColor(12, 22, 17, 180))
    p.drawRoundedRect(QRectF(0.5, 0.5, width - 1, height - 1), height / 2 - 0.5, height / 2 - 0.5)
    QSvgRenderer(str(ASSET_ICON)).render(p, QRectF(left, (height - icon) / 2, icon, icon))
    p.setFont(font)
    p.setPen(QColor(240, 249, 243, 240))
    p.drawText(QRectF(left + icon + gap, 0, width, height - 1), Qt.AlignmentFlag.AlignVCenter, name)
    p.end()
    rgba = image.convertToFormat(QImage.Format.Format_RGBA8888)
    return Image.frombytes("RGBA", (width, height), bytes(rgba.constBits()), "raw", "RGBA", rgba.bytesPerLine())


# ---- the badge shown while recording --------------------------------------

class _Dot(QWidget):
    def __init__(self):
        super().__init__()
        self.phase = 0.0
        self.setFixedSize(14, 14)

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        wave = (1 - math.cos(self.phase)) / 2
        halo = QColor(RECORD_RED)
        halo.setAlphaF(0.3 * (1 - wave))
        p.setBrush(halo)
        p.drawEllipse(QPointF(7, 7), 4 + 3 * wave, 4 + 3 * wave)
        p.setBrush(QColor(RECORD_RED))
        p.drawEllipse(QPointF(7, 7), 4.5, 4.5)


class RecordingBadge(QWidget):
    """A small pill in the top-left corner of its parent, visible while `recorder` records."""
    stopRequested = Signal()

    def __init__(self, parent: QWidget, recorder: ClipRecorder):
        super().__init__(parent)
        self.setObjectName("recordingBadge")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.setCursor(Qt.CursorShape.ArrowCursor)
        self._recorder = recorder
        self._dot = _Dot()
        self._text = QLabel(tr("Recording"))
        self._time = QLabel()
        self._time.setObjectName("recordingTime")
        self._stop = QPushButton(tr("Stop"))
        self._stop.setObjectName("recordingStop")
        self._stop.setAccessibleName(tr("Stop recording"))
        self._stop.setToolTip(tr("Stop recording"))
        self._stop.setCursor(Qt.CursorShape.PointingHandCursor)
        self._stop.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self._stop.clicked.connect(self.stopRequested)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(11, 4, 5, 4)
        lay.setSpacing(7)
        for widget in (self._dot, self._text, self._time, self._stop):
            lay.addWidget(widget)
        self._pulse = QTimer(self)
        self._pulse.setInterval(50)
        self._pulse.timeout.connect(self._beat)
        self.set_manual(False)
        self._restyle()
        theme.changed.connect(self._restyle)
        recorder.changed.connect(self._refresh)
        parent.installEventFilter(self)
        self.hide()
        self._refresh()

    def set_manual(self, manual: bool):
        """A recording the user started has a Stop button; otherwise the mouse goes through the badge."""
        self._stop.setVisible(manual)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, not manual)
        self.layout().setContentsMargins(11, 4, 5 if manual else 13, 4)
        self._place()

    def _restyle(self):
        t = theme.current()
        self.setStyleSheet(
            f"#recordingBadge {{ background: {t.panel}; border: 1px solid {t.line}; border-radius: 18px; }}"
            f"#recordingBadge QLabel {{ color: {t.text}; font-weight: 600; background: transparent; }}"
            f"#recordingBadge QLabel#recordingTime {{ color: {t.muted}; font-weight: normal; }}"
            f"#recordingStop {{ background: {t.card}; color: {t.text}; border: 1px solid {t.line};"
            f" border-radius: 12px; padding: 0 12px; min-height: 24px; max-height: 24px; }}"
            f"#recordingStop:hover, #recordingStop:focus {{ border-color: {t.accent}; }}")
        self._place()

    def _refresh(self):
        on = self._recorder.recording
        if on:
            text = tr("{seconds} s", seconds=int(self._recorder.seconds))
            if text != self._time.text():
                self._time.setText(text)
                self._time.setMinimumWidth(self._time.fontMetrics().horizontalAdvance(
                    tr("{seconds} s", seconds=88)))
                self._place()
        if on != (not self.isHidden()):
            self.setVisible(on)
            if on and animations_enabled():
                self._pulse.start()
            else:
                self._pulse.stop()

    def _beat(self):
        self._dot.phase += 0.25
        self._dot.update()

    def _place(self):
        self.setFixedSize(self.layout().sizeHint().width(), 36)
        self.move(12, 12)

    def showEvent(self, e):
        super().showEvent(e)
        self._place()
        self.raise_()

    def eventFilter(self, obj, e):
        if obj is self.parentWidget() and e.type() == QEvent.Type.Resize:
            self._place()
        return False


# ---- the offer to save ----------------------------------------------------

class _Loop:
    """Which picture of a clip is on screen at this moment, playing over and over at real speed."""

    def __init__(self, frames: ClipFrames):
        self.frames = frames
        delays = clipgif.timing(frames.durations)
        self.ends = list(itertools.accumulate(delays))
        self.total = self.ends[-1] if self.ends else 0
        self._clock = QElapsedTimer()
        self._clock.start()

    def index(self) -> int:
        if not self.total:
            return 0
        return bisect.bisect_right(self.ends, self._clock.elapsed() % self.total)


class _Thumbnail(QWidget):
    def __init__(self):
        super().__init__()
        self.setFixedSize(96, 64)
        self._loop: _Loop | None = None
        self._index = -1
        self._picture = QPixmap()
        self._timer = QTimer(self)
        self._timer.setInterval(90)
        self._timer.timeout.connect(self._tick)

    def play(self, frames: ClipFrames | None):
        self._loop = _Loop(frames) if frames else None
        self._index = -1
        self._picture = QPixmap()
        if self._loop:
            self._tick()
            self._timer.start()
        else:
            self._timer.stop()

    def _tick(self):
        i = self._loop.index()
        if i == self._index:
            return
        self._index = i
        ratio = self.devicePixelRatioF()
        image = self._loop.frames[i].image
        image.thumbnail((round(96 * ratio * 1.5), round(64 * ratio * 1.5)), Image.Resampling.BILINEAR)
        self._picture = QPixmap.fromImage(_qimage(image).scaled(
            self.size() * ratio, Qt.AspectRatioMode.KeepAspectRatioByExpanding,
            Qt.TransformationMode.SmoothTransformation))
        self._picture.setDevicePixelRatio(ratio)
        self.update()

    def paintEvent(self, _e):
        t = theme.current()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        box = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        clip = QPainterPath()
        clip.addRoundedRect(box, 8, 8)
        p.fillPath(clip, QColor(t.window))
        if not self._picture.isNull():
            p.save()
            p.setClipPath(clip)
            size = self._picture.deviceIndependentSize()
            p.drawPixmap(QPointF((self.width() - size.width()) / 2, (self.height() - size.height()) / 2),
                         self._picture)
            p.restore()
        p.setPen(QPen(QColor(t.line), 1))
        p.drawPath(clip)


class _CloseButton(QAbstractButton):
    def __init__(self, label: str):
        super().__init__()
        self.setAccessibleName(label)
        self.setToolTip(label)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)

    def sizeHint(self) -> QSize:
        return QSize(28, 28)

    def paintEvent(self, _e):
        t = theme.current()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        lit = self.underMouse() or self.hasFocus()
        if lit:
            p.setPen(QPen(QColor(t.accent), 1.5) if self.hasFocus() else Qt.PenStyle.NoPen)
            p.setBrush(QColor(t.card))
            p.drawEllipse(QRectF(self.rect()).adjusted(1, 1, -1, -1))
        p.setPen(QPen(QColor(t.text if lit else t.muted), 1.7, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        c = QRectF(self.rect()).center()
        for dx in (-4.5, 4.5):
            p.drawLine(c + QPointF(dx, -4.5), c - QPointF(dx, -4.5))


class ClipOffer(QFrame):
    """A toast at the bottom of its parent offering to save the clip just recorded."""
    accepted = Signal()
    dismissed = Signal()

    SHOW_MS = 9000

    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self.setObjectName("clipOffer")
        self.setCursor(Qt.CursorShape.ArrowCursor)
        self.setAccessibleName(tr("That looked good. Share it?"))
        self._thumb = _Thumbnail()
        self._thumb.setAccessibleName(tr("Preview of the clip"))
        self._text = QLabel(tr("That looked good. Share it?"))
        font = self._text.font()
        font.setWeight(QFont.Weight.DemiBold)  # set here, not in the style sheet, so it is measured right
        self._text.setFont(font)
        self._save = QPushButton(tr("Save clip…"))
        self._save.setObjectName("primaryButton")
        self._save.setCursor(Qt.CursorShape.PointingHandCursor)
        self._save.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self._save.setAutoDefault(False)
        self._save.clicked.connect(self._accept)
        self._close = _CloseButton(tr("Close"))
        self._close.clicked.connect(self.dismiss)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(10, 10, 10, 10)
        lay.setSpacing(14)
        lay.addWidget(self._thumb)
        lay.addWidget(self._text, 1)
        lay.addWidget(self._save)
        lay.addWidget(self._close)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self._expire)
        self._left = self.SHOW_MS
        self._slide = QVariantAnimation(self)
        self._slide.setDuration(240)
        self._slide.valueChanged.connect(self._step)
        self._slide.finished.connect(lambda: self.setGraphicsEffect(None))
        self._offset = 0.0
        self._restyle()
        theme.changed.connect(self._restyle)
        parent.installEventFilter(self)
        self.hide()

    def offer(self, frames: ClipFrames):
        if not frames:
            return
        self._thumb.play(frames)
        self._left = self.SHOW_MS
        self._place()
        self.show()
        self.raise_()
        if animations_enabled():
            effect = QGraphicsOpacityEffect(self)
            effect.setOpacity(0)
            self.setGraphicsEffect(effect)
            self._slide.stop()
            self._slide.setStartValue(0.0)
            self._slide.setEndValue(1.0)
            self._slide.start()
        self._timer.start(self.SHOW_MS)

    def dismiss(self):
        if self.isHidden():
            return
        self._finish()
        self.dismissed.emit()

    def _accept(self):
        self._finish()
        self.accepted.emit()

    def _finish(self):
        self._timer.stop()
        self._slide.stop()
        self.setGraphicsEffect(None)
        self._offset = 0.0
        self.hide()
        self._thumb.play(None)  # lets the recorded pictures go

    def _expire(self):
        focus = QApplication.focusWidget()
        by_keyboard = self.window().testAttribute(Qt.WidgetAttribute.WA_KeyboardFocusChange)
        if focus is not None and self.isAncestorOf(focus) and by_keyboard:  # someone is tabbing through it
            self._timer.start(3000)
        else:
            self.dismiss()

    def _step(self, value: float):
        eased = 1 - (1 - value) ** 3
        effect = self.graphicsEffect()
        if effect is not None:
            effect.setOpacity(eased)
        self._offset = 18 * (1 - eased)
        self._place()

    def _restyle(self):
        t = theme.current()
        self.setStyleSheet(f"#clipOffer {{ background: {t.panel}; border: 1px solid {t.line};"
                           f" border-radius: 16px; }}"
                           f"#clipOffer QLabel {{ color: {t.text}; background: transparent; }}")

    def _place(self):
        parent = self.parentWidget()
        for widget in (self, self._text, self._save):
            widget.ensurePolished()  # the style sheet's bold font must count before measuring
        self._text.setWordWrap(False)
        self.layout().invalidate()
        width = self.layout().sizeHint().width()
        if width > parent.width() - 24:  # a narrow window: let the question take two lines
            self._text.setWordWrap(True)
            width = max(360, parent.width() - 24)
        self.resize(width, self.layout().sizeHint().height())
        self.move((parent.width() - width) // 2, round(parent.height() - self.height() - 20 + self._offset))

    def enterEvent(self, e):
        if self._timer.isActive():
            self._left = max(2000, self._timer.remainingTime())
            self._timer.stop()
        super().enterEvent(e)

    def leaveEvent(self, e):
        if not self.isHidden():
            self._timer.start(self._left)
        super().leaveEvent(e)

    def keyPressEvent(self, e):
        if e.key() == Qt.Key.Key_Escape:
            self.dismiss()
        else:
            super().keyPressEvent(e)

    def eventFilter(self, obj, e):
        if obj is self.parentWidget() and e.type() == QEvent.Type.Resize and not self.isHidden():
            self._place()
        return False


# ---- the dialog -----------------------------------------------------------

class _Preview(QWidget):
    """The clip as it will be saved, scaled to fit."""

    def __init__(self):
        super().__init__()
        self.setMinimumSize(560, 380)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setAccessibleName(tr("Preview of the clip"))
        self.blur = False
        self.picture: Image.Image | None = None  # the frame on screen, as rendered
        self._pixmap = QPixmap()
        self._loop: _Loop | None = None
        self._index = -1
        self._timer = QTimer(self)
        self._timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._timer.setInterval(20)
        self._timer.timeout.connect(self.tick)

    def play(self, frames: ClipFrames, blur: bool):
        self.blur = blur
        self._loop = _Loop(frames)
        self._index = -1
        self.tick()
        self._timer.start()

    def stop(self):
        self._timer.stop()

    def resume(self):
        self._timer.start()

    def tick(self):
        i = self._loop.index()
        if i == self._index:
            return
        self._index = i
        self.picture = clipgif.render_frame(self._loop.frames[i], logo=logo_image(), blur=self.blur)
        self._pixmap = QPixmap.fromImage(_qimage(self.picture))
        self.update()

    def paintEvent(self, _e):
        t = theme.current()
        p = QPainter(self)
        p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
        frame = QPainterPath()
        frame.addRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), 12, 12)
        p.fillPath(frame, QColor(t.window))
        p.setPen(QPen(QColor(t.line), 1))
        p.drawPath(frame)
        if self._pixmap.isNull():
            return
        w, h = self._pixmap.width(), self._pixmap.height()
        scale = min(1.0, (self.width() - 24) / w, (self.height() - 24) / h)
        target = QRectF((self.width() - w * scale) / 2, (self.height() - h * scale) / 2, w * scale, h * scale)
        p.drawPixmap(target, self._pixmap, QRectF(0, 0, w, h))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRect(target.adjusted(-0.5, -0.5, 0.5, 0.5))


class _Job:
    """Encodes and writes one GIF in a thread; the dialog looks at it from a timer."""

    def __init__(self, frames: ClipFrames, logo: Image.Image, blur: bool, path: str):
        self.path = path
        self.cancel = threading.Event()
        self.fraction = 0.0
        self.size = 0
        self.error = ""
        self.thread = threading.Thread(target=self._run, args=(frames, logo, blur), name="clip-encoder",
                                       daemon=True)
        self.thread.start()

    def _run(self, frames, logo, blur):
        try:
            data = clipgif.encode_gif(frames, frames.durations, logo=logo, blur=blur, cancelled=self.cancel.is_set,
                                      progress=lambda f: setattr(self, "fraction", f))
            if not self.cancel.is_set():
                write_file(self.path, data)
                self.size = len(data)
        except clipgif.Cancelled:
            pass
        except Exception as e:
            traceback.print_exc()
            self.error = str(e) or type(e).__name__


class ClipDialog(QDialog):
    """Preview, shorten and save a recorded clip.

    `seconds` and `blur` hold the current choices, for a caller that wants to remember them.
    """

    LENGTHS = (3, 5, 8, 10)

    def __init__(self, parent: QWidget | None, frames: ClipFrames, folder: str, base_name: str, *,
                 seconds: float | None = None, blur: bool = False):
        super().__init__(parent)
        self.setWindowTitle(tr("Save clip"))
        self._frames = frames
        self._folder, self._base_name = folder, base_name
        self._job: _Job | None = None
        self.saved_path = ""
        total = max(1, round(frames.seconds))
        lengths = [n for n in self.LENGTHS if n < total] + ([total] if total <= MAX_SECONDS else [])
        self.seconds = min(lengths, key=lambda n: abs(n - seconds)) if seconds else lengths[-1]
        self.blur = blur

        self.preview = _Preview()

        self.lengths = QButtonGroup(self)
        length_row = QHBoxLayout()
        length_row.setSpacing(4)
        length_row.addWidget(QLabel(tr("Length:")))
        length_row.addSpacing(6)
        for n in lengths:
            button = QPushButton(tr("{seconds} s", seconds=n))
            button.setObjectName("lengthButton")
            button.setCheckable(True)
            button.setChecked(n == self.seconds)
            button.setAutoDefault(False)
            button.setAccessibleName(tr("Last {seconds} seconds", seconds=n))
            self.lengths.addButton(button, n)
            length_row.addWidget(button)
        length_row.addStretch()
        self.info = QLabel()
        self.info.setObjectName("muted")
        length_row.addWidget(self.info)

        self.trim = QSlider(Qt.Orientation.Horizontal)  # tenths of a second cut off the start
        self.trim.setAccessibleName(tr("Trim the start"))
        self.trim.setPageStep(5)
        self.trim_value = QLabel()
        self.trim_value.setObjectName("muted")
        self.trim_value.setMinimumWidth(48)
        self.trim_value.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        trim_row = QHBoxLayout()
        trim_row.addWidget(QLabel(tr("Trim the start")))
        trim_row.addWidget(self.trim, 1)
        trim_row.addWidget(self.trim_value)

        self.blur_box = QCheckBox(tr("Blur the document's text"))
        self.blur_box.setChecked(blur)
        hint = QLabel(tr("Nobody can read what your document says, but the effect stays visible."))
        hint.setObjectName("muted")
        hint.setWordWrap(True)
        hint.setContentsMargins(24, 0, 0, 0)

        self.pages = QStackedWidget()
        self.pages.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        self.save_button = self._button(tr("Save GIF…"), self._save, primary=True)
        self.save_button.setDefault(True)
        self._page([self.save_button], before=[self._button(tr("Close"), self.reject)])

        self.progress = QProgressBar()
        self.progress.setRange(0, 1000)
        self.progress.setTextVisible(False)
        self.progress.setAccessibleName(tr("Making the GIF…"))
        self.cancel_button = self._button(tr("Cancel"), self._cancel)
        self._page([self.cancel_button], before=[QLabel(tr("Making the GIF…")), self.progress])

        self.done_label = QLabel()
        self.done_label.setObjectName("done")
        self.done_label.setTextFormat(Qt.TextFormat.PlainText)
        self.done_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.copy_button = self._button(tr("Copy file"), self._copy)
        self.folder_button = self._button(tr("Show in folder"), self._show_in_folder, primary=True)
        self._page([self.copy_button, self.folder_button], before=[self.done_label])

        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 16, 16, 14)
        lay.setSpacing(10)
        lay.addWidget(self.preview, 1)
        lay.addLayout(length_row)
        lay.addLayout(trim_row)
        lay.addWidget(self.blur_box)
        lay.addWidget(hint)
        lay.addSpacing(4)
        lay.addWidget(self.pages)

        self._poll_timer = QTimer(self)
        self._poll_timer.setInterval(40)
        self._poll_timer.timeout.connect(self._poll)
        self.lengths.idClicked.connect(self._choose_length)
        self.trim.valueChanged.connect(lambda _v: self._update())
        self.blur_box.toggled.connect(self._set_blur)
        self._restyle()
        theme.changed.connect(self._restyle)
        self._choose_length(self.seconds)
        self.resize(680, 670)

    def _button(self, text: str, slot, primary: bool = False) -> QPushButton:
        button = QPushButton(text)
        if primary:
            button.setObjectName("primaryButton")
        button.setAutoDefault(False)
        button.clicked.connect(lambda _c=False: slot())
        return button

    def _page(self, buttons: list, before: list):
        page = QWidget()
        row = QHBoxLayout(page)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(8)
        if len(before) == 1 and isinstance(before[0], QPushButton):
            row.addStretch()
        for widget in before:
            row.addWidget(widget, 1 if isinstance(widget, QProgressBar) or widget.objectName() == "done" else 0)
        for button in buttons:
            row.addWidget(button)
        self.pages.addWidget(page)

    def _restyle(self):
        t = theme.current()
        self.setStyleSheet(
            f"QLabel#muted {{ color: {t.muted}; }}"
            f"QLabel#done {{ font-weight: 600; }}"
            f"#lengthButton {{ padding: 5px 12px; }}"
            f"#lengthButton:checked {{ background: {t.accent}; color: {t.on_accent}; border-color: {t.accent};"
            f" font-weight: 600; }}"
            f"#lengthButton:focus {{ border: 2px solid {t.text}; padding: 4px 11px; }}"
            f"QSlider {{ min-height: 22px; }}"
            f"QSlider::groove:horizontal {{ background: {t.card}; border: 1px solid {t.line}; height: 4px;"
            f" border-radius: 3px; }}"
            f"QSlider::sub-page:horizontal {{ background: {t.accent}; border-radius: 3px; }}"
            f"QSlider::handle:horizontal {{ background: {t.accent}; width: 16px; margin: -6px 0;"
            f" border-radius: 8px; }}"
            f"QSlider::handle:horizontal:focus {{ border: 2px solid {t.text}; }}"
            f"QSlider::handle:horizontal:disabled {{ background: {t.line}; }}"
            f"QProgressBar {{ background: {t.card}; border: none; border-radius: 4px; max-height: 8px; }}"
            f"QProgressBar::chunk {{ background: {t.accent}; border-radius: 4px; }}")
        self.preview.update()

    def clip(self) -> ClipFrames:
        """The part of the recording that will be saved."""
        return self._frames.tail(self.seconds, self.trim.value() / 10)

    def _choose_length(self, seconds: int):
        self.seconds = seconds
        self.trim.blockSignals(True)
        self.trim.setValue(0)
        self.trim.setRange(0, max(0, round((min(seconds, self._frames.seconds) - 1) * 10)))
        self.trim.setEnabled(self.trim.maximum() > 0)
        self.trim.blockSignals(False)
        self._update()

    def _set_blur(self, on: bool):
        self.blur = on
        self._update()

    def _update(self):
        """The settings changed: play the new clip and offer to save it again."""
        clip = self.clip()
        width, height = clipgif.output_size(clip.size)
        length = self._number(sum(clipgif.timing(clip.durations)) / 1000)
        self.info.setText(f"{width} × {height} px · " + tr("{seconds} s", seconds=length))
        self.trim_value.setText(tr("{seconds} s", seconds=self._number(self.trim.value() / 10)))
        self.pages.setCurrentIndex(0)
        self.preview.play(clip, self.blur)

    @staticmethod
    def _number(value: float) -> str:
        text = f"{value:.1f}"
        return text.replace(".", ",") if language() == "tr" else text

    # ---- saving -------------------------------------------------------------

    def _set_busy(self, busy: bool):
        for widget in (*self.lengths.buttons(), self.blur_box):
            widget.setEnabled(not busy)
        self.trim.setEnabled(not busy and self.trim.maximum() > 0)

    def _save(self):
        suggested = os.path.join(self._folder, f"{self._base_name}.gif")
        path, _ = QFileDialog.getSaveFileName(self, tr("Save GIF"), suggested, tr("GIF images (*.gif)"))
        if not path:
            return
        if not path.lower().endswith(".gif"):
            path += ".gif"
        self._set_busy(True)
        self.preview.stop()  # its drawing and the encoder would slow each other down
        self.progress.setValue(0)
        self.pages.setCurrentIndex(1)
        self.cancel_button.setFocus()
        self._job = _Job(self.clip(), logo_image(), self.blur, path)
        self._poll_timer.start()

    def _poll(self):
        job = self._job
        self.progress.setValue(round(job.fraction * 1000))
        if job.thread.is_alive():
            return
        self._poll_timer.stop()
        self._job = None
        self._set_busy(False)
        self.preview.resume()
        if job.error:
            self.pages.setCurrentIndex(0)
            warn(self, tr("Could not save the GIF: {error}", error=job.error))
            return
        self.saved_path = job.path
        megabytes = self._number(max(0.1, job.size / 1e6))
        self.done_label.setText(tr("Saved: {name} ({size} MB)", name=Path(job.path).name, size=megabytes))
        self.done_label.setToolTip(job.path)
        self.copy_button.setText(tr("Copy file"))
        self.pages.setCurrentIndex(2)
        self.folder_button.setFocus()

    def _cancel(self):
        if self._job is not None:
            self._job.cancel.set()
            self._job = None
            self._poll_timer.stop()
        self._set_busy(False)
        self.preview.resume()
        self.pages.setCurrentIndex(0)

    def _copy(self):
        # Qt makes the clipboard data: a QMimeData made in Python crashes the app when it is still on the
        # clipboard at the end
        files = QFileSystemModel()
        QGuiApplication.clipboard().setMimeData(files.mimeData([files.index(self.saved_path)]))
        self.copy_button.setText(tr("Copied"))

    def _show_in_folder(self):
        if sys.platform == "win32":
            subprocess.Popen(f'explorer /select,"{os.path.normpath(self.saved_path)}"')
        else:
            QDesktopServices.openUrl(QUrl.fromLocalFile(os.path.dirname(self.saved_path)))

    def done(self, result: int):
        if self._job is not None:  # closing cancels
            self._job.cancel.set()
            self._job = None
        self._poll_timer.stop()
        self.preview.stop()
        super().done(result)
