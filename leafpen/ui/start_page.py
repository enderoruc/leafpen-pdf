"""The start page shown while no document is open: greeting, quick tasks and recently opened files."""
from __future__ import annotations

import datetime
import html
import os
from dataclasses import dataclass

import pymupdf
from PySide6.QtCore import QRect, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QImage, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import (QAbstractButton, QFrame, QGridLayout, QHBoxLayout, QLabel, QPushButton,
                               QScrollArea, QSizePolicy, QVBoxLayout, QWidget)

from ..i18n import fmt_date, tr
from . import icons, theme

MAX_WIDTH = 860
MAX_CARDS = 8
COLUMNS = 4
THUMB_HEIGHT = 132
RENDER_WIDTH = 400  # about twice the width a thumbnail has on screen
_DRIVE_REMOTE = 4
_CLOUD_ONLY = 0x400000  # FILE_ATTRIBUTE_RECALL_ON_DATA_ACCESS: reading the file would download it

# broken files are expected here and get a placeholder, not console noise
pymupdf.TOOLS.mupdf_display_errors(False)
pymupdf.TOOLS.mupdf_display_warnings(False)


def _now() -> datetime.datetime:
    return datetime.datetime.now()


def greeting(hour: int) -> str:
    if 5 <= hour < 12:
        return tr("Good morning")
    if 12 <= hour < 18:
        return tr("Good afternoon")
    if 18 <= hour < 22:
        return tr("Good evening")
    return tr("Hello, night owl")


def _drive_type(root: str) -> int:
    try:
        import ctypes
        return ctypes.windll.kernel32.GetDriveTypeW(root)
    except (AttributeError, OSError, ValueError):
        return 0


def _on_network(path: str) -> bool:
    """Decided without touching the file: a dead share blocks the caller for many seconds."""
    if path.replace("/", "\\").startswith("\\\\"):
        return True
    drive = os.path.splitdrive(path)[0]
    return len(drive) == 2 and drive[1] == ":" and _drive_type(drive + "\\") == _DRIVE_REMOTE


@dataclass(frozen=True)
class _Info:
    icon: str = "file"  # placeholder when there is no thumbnail
    image: QImage | None = None
    pages: int = 0  # 0: unknown
    mtime: float | None = None


def _read(path: str, mtime: float) -> _Info:
    try:
        with pymupdf.open(path, filetype="pdf") as doc:
            if doc.needs_pass:
                return _Info("lock", mtime=mtime)
            pages = doc.page_count
            if not pages:
                return _Info(mtime=mtime)
            page = doc[0]
            width, height = page.rect.width, page.rect.height
            zoom = RENDER_WIDTH / width
            # only the top part is shown, so a very tall page is not rendered in full
            clip = pymupdf.Rect(0, 0, width, min(height, width * 1.5))
            pix = page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), clip=clip, alpha=False,
                                  colorspace=pymupdf.csRGB)
            image = QImage(pix.samples, pix.width, pix.height, pix.stride, QImage.Format.Format_RGB888).copy()
            return _Info(image=None if image.isNull() else image, pages=pages, mtime=mtime)
    except Exception:  # MuPDF raises many types for damaged files
        return _Info(mtime=mtime)


def _meta_text(info: _Info) -> str:
    if info.mtime is None:
        return ""
    try:
        day = datetime.date.fromtimestamp(info.mtime)
    except (OverflowError, OSError, ValueError):
        return ""
    age = (_now().date() - day).days
    date = tr("Today") if age == 0 else tr("Yesterday") if age == 1 else fmt_date(day)
    if info.pages == 1:
        return tr("{date}, 1 page", date=date)
    return tr("{date}, {count} pages", date=date, count=info.pages) if info.pages else date


class _Card(QAbstractButton):
    """A clickable rounded card, painted from the current theme."""

    def __init__(self):
        super().__init__()
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)

    def keyPressEvent(self, e):
        if e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.click()
        else:
            super().keyPressEvent(e)

    def paint_frame(self, p: QPainter):
        t = theme.current()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        focus, hover = self.hasFocus(), self.underMouse()
        width = 2.5 if focus else 1.0
        pen = QPen(QColor(t.accent if focus or hover else t.line), width)
        p.setPen(pen)
        p.setBrush(QColor(t.card if focus or hover or self.isDown() else t.panel))
        p.drawRoundedRect(QRectF(self.rect()).adjusted(width / 2, width / 2, -width / 2, -width / 2), 12, 12)


class _ActionCard(_Card):
    ICON = 34

    def __init__(self, icon: str, title: str):
        super().__init__()
        self.icon_name, self.title = icon, title
        self.setText(title.replace("&", "&&"))
        self.setAccessibleName(title)
        self.setMinimumWidth(96)

    def sizeHint(self) -> QSize:
        return QSize(150, 66 + 2 * QFontMetrics(self.font()).height())

    def paintEvent(self, _e):
        p = QPainter(self)
        self.paint_frame(p)
        t = theme.current()
        p.drawPixmap((self.width() - self.ICON) // 2, 18, icons.pixmap(self.icon_name, t.accent, self.ICON))
        p.setPen(QColor(t.text))
        top = 18 + self.ICON + 8
        p.drawText(QRect(6, top, self.width() - 12, self.height() - top - 4),
                   Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop | Qt.TextFlag.TextWordWrap, self.title)


class _RecentCard(_Card):
    PAD = 8

    def __init__(self, path: str):
        super().__init__()
        self.path = path
        self.name = os.path.basename(path.rstrip("\\/")) or path
        self.info = _Info()
        self.meta = ""
        self.setText(self.name.replace("&", "&&"))
        self.setAccessibleName(self.name)
        self.setAccessibleDescription(path)
        self.setToolTip(f"<p style='white-space: pre'>{html.escape(path)}</p>")
        self.setMinimumWidth(110)

    def set_info(self, info: _Info):
        self.info = info
        self.meta = _meta_text(info)
        self.setAccessibleDescription(f"{self.path}, {self.meta}" if self.meta else self.path)
        self.update()

    def _small_font(self) -> QFont:
        font = QFont(self.font())
        font.setPointSizeF(max(7.0, font.pointSizeF() - 1))
        return font

    def sizeHint(self) -> QSize:
        lines = QFontMetrics(self.font()).height() + QFontMetrics(self._small_font()).height()
        return QSize(190, THUMB_HEIGHT + lines + 3 * self.PAD + 2)

    def paintEvent(self, _e):
        p = QPainter(self)
        self.paint_frame(p)
        t = theme.current()
        box = QRect(self.PAD, self.PAD, self.width() - 2 * self.PAD, THUMB_HEIGHT)
        image = self.info.image
        if image is None:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(t.window))
            p.drawRoundedRect(box, 7, 7)
            icon: QPixmap = icons.pixmap(self.info.icon, t.muted, 40)
            p.drawPixmap(box.center().x() - 19, box.center().y() - 19, icon)
        else:
            full = box.width() * image.height() / image.width()
            shown = min(full, box.height())
            page = QRectF(box.x(), box.y() + (box.height() - shown) / 2, box.width(), shown)
            clip = QPainterPath()
            clip.addRoundedRect(page, 7, 7)
            p.save()
            p.setClipPath(clip)
            p.fillRect(page, QColor("#ffffff"))
            # crop from the bottom instead of squashing
            p.drawImage(page, image, QRectF(0, 0, image.width(), image.height() * shown / full))
            p.restore()
            p.setPen(QPen(QColor(t.line), 1))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(page, 7, 7)

        y = box.bottom() + 1 + self.PAD
        for font, color, text, mode in ((self.font(), t.text, self.name, Qt.TextElideMode.ElideMiddle),
                                        (self._small_font(), t.muted, self.meta, Qt.TextElideMode.ElideRight)):
            fm = QFontMetrics(font)
            p.setFont(font)
            p.setPen(QColor(color))
            line = QRect(self.PAD, y, box.width(), fm.height())
            p.drawText(line, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                       fm.elidedText(text.replace("\n", " "), mode, line.width()))
            y += fm.height() + 2


class _OpenButton(QPushButton):
    def keyPressEvent(self, e):
        if e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.click()
        else:
            super().keyPressEvent(e)


def _label(text: str = "") -> QLabel:
    label = QLabel()
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setWordWrap(True)
    label.setText(text)
    return label


class StartPage(QWidget):
    openRequested = Signal()
    actionRequested = Signal(str)  # a key of `action_cards`
    recentRequested = Signal(str)  # full path of the clicked recent file

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("startPage")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self._paths: list[str] = []
        self._cards: list[_RecentCard] = []
        self._cache: dict[tuple[str, float, int], _Info] = {}
        self._last: dict[str, _Info] = {}  # shown at once while the file is checked again
        self._queue: list[_RecentCard] = []
        self._timer = QTimer(self)
        self._timer.setInterval(0)
        self._timer.timeout.connect(self._load_next)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        outer.addWidget(scroll)
        content = QWidget()
        scroll.setWidget(content)
        content.setAutoFillBackground(False)  # setWidget() turns it on, with the panel color
        row = QHBoxLayout(content)
        row.setContentsMargins(24, 32, 24, 32)
        column = QWidget()
        column.setMaximumWidth(MAX_WIDTH)
        row.addStretch(1)
        row.addWidget(column, 1000)
        row.addStretch(1)
        body = QVBoxLayout(column)
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(14)

        header = QHBoxLayout()
        header.setSpacing(14)
        self._leaf = QLabel()
        header.addWidget(self._leaf, 0, Qt.AlignmentFlag.AlignVCenter)
        titles = QVBoxLayout()
        titles.setSpacing(2)
        self._greeting = _label(greeting(_now().hour))
        self._subtitle = _label(tr("Drop a PDF here or pick a task"))
        titles.addWidget(self._greeting)
        titles.addWidget(self._subtitle)
        header.addLayout(titles, 1)
        self.open_button = _OpenButton(tr("Open PDF"))
        self.open_button.setObjectName("primaryButton")
        self.open_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.open_button.clicked.connect(lambda _c=False: self.openRequested.emit())
        header.addWidget(self.open_button, 0, Qt.AlignmentFlag.AlignVCenter)
        body.addLayout(header)
        body.addSpacing(10)

        actions = QGridLayout()
        actions.setSpacing(12)
        self.action_cards: dict[str, _ActionCard] = {}
        for i, (key, icon, title) in enumerate((
                ("word", "word", tr("PDF to Word")), ("excel", "excel", tr("PDF to Excel")),
                ("office", "office", tr("Office to PDF")), ("images", "image", tr("Images to PDF")),
                ("merge", "merge", tr("Merge")), ("split", "split", tr("Split")),
                ("sign", "signature", tr("Sign")), ("protect", "lock", tr("Protect")))):
            card = _ActionCard(icon, title)
            card.clicked.connect(lambda _c=False, k=key: self.actionRequested.emit(k))
            actions.addWidget(card, i // COLUMNS, i % COLUMNS)
            actions.setColumnStretch(i % COLUMNS, 1)
            self.action_cards[key] = card
        body.addLayout(actions)
        body.addSpacing(14)

        self._heading = _label(tr("Recent files"))
        body.addWidget(self._heading)
        self._grid_host = QWidget()
        self._grid = QGridLayout(self._grid_host)
        self._grid.setContentsMargins(0, 0, 0, 0)
        self._grid.setSpacing(12)
        for i in range(COLUMNS):
            self._grid.setColumnStretch(i, 1)
        body.addWidget(self._grid_host)
        self._hint = _label(tr("No files yet. The PDFs you open will be waiting for you here."))
        self._hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        body.addWidget(self._hint)
        body.addStretch(1)

        theme.changed.connect(self._restyle)
        self._restyle()
        self._show_sections()

    # ---- recent files ----------------------------------------------------------------

    def set_recent(self, paths: list[str]) -> None:
        """Show these files, newest first. Nothing is read from disk here."""
        paths = list(paths)[:MAX_CARDS]
        if paths != self._paths:
            self._paths = paths
            self._queue.clear()
            for card in self._cards:
                self._grid.removeWidget(card)
                card.hide()
                card.deleteLater()
            self._cards = []
            for i, path in enumerate(paths):
                card = _RecentCard(path)
                card.clicked.connect(lambda _c=False, p=path: self.recentRequested.emit(p))
                if path in self._last:
                    card.set_info(self._last[path])
                self._grid.addWidget(card, i // COLUMNS, i % COLUMNS)
                self._cards.append(card)
            self._last = {p: info for p, info in self._last.items() if p in paths}
            self._cache = {k: info for k, info in self._cache.items() if k[0] in paths}
            self._show_sections()
        self._refresh()

    def _show_sections(self):
        has = bool(self._paths)
        self._heading.setVisible(has)
        self._grid_host.setVisible(has)
        self._hint.setVisible(not has)

    def _refresh(self):
        """Check every file again, as soon as the page is visible."""
        self._queue = list(self._cards)
        if self._queue and self.isVisible():
            self._timer.start()

    def _load_next(self):
        if not self._queue or not self.isVisible():
            self._timer.stop()
            return
        card = self._queue.pop(0)
        info = self._load(card.path)
        self._last[card.path] = info
        card.set_info(info)
        if not self._queue:
            self._timer.stop()

    def _load(self, path: str) -> _Info:
        if _on_network(path):
            return _Info()
        try:
            stat = os.stat(path)
        except (OSError, ValueError):
            return _Info()
        if getattr(stat, "st_file_attributes", 0) & _CLOUD_ONLY:
            return _Info(mtime=stat.st_mtime)
        key = (path, stat.st_mtime, stat.st_size)
        if key not in self._cache:
            self._cache[key] = _read(path, stat.st_mtime)
        return self._cache[key]

    # ---- appearance ------------------------------------------------------------------

    def showEvent(self, e):
        super().showEvent(e)
        self._greeting.setText(greeting(_now().hour))
        self._refresh()

    def hideEvent(self, e):
        self._timer.stop()
        super().hideEvent(e)

    def _restyle(self):
        t = theme.current()
        self._leaf.setPixmap(icons.pixmap("leaf", t.accent, 48))
        self._greeting.setStyleSheet(f"font-size: 26px; font-weight: 600; color: {t.text};")
        self._subtitle.setStyleSheet(f"font-size: 13px; color: {t.muted};")
        self._heading.setStyleSheet(f"font-size: 15px; font-weight: 600; color: {t.text};")
        self._hint.setStyleSheet(f"color: {t.muted}; border: 1px dashed {t.line}; border-radius: 12px; "
                                 "padding: 28px 16px;")
        # the application style sheet has no focus state for the primary button
        self.open_button.setStyleSheet(
            "#primaryButton { border: 2px solid transparent; padding: 7px 16px; }"
            f"#primaryButton:focus {{ border-color: {t.text}; }}")
        for card in [*self.action_cards.values(), *self._cards]:
            card.update()
