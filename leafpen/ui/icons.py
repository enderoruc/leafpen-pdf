"""Line icons drawn from small SVG paths, colored to match the theme."""
from __future__ import annotations

from PySide6.QtCore import QByteArray, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

from . import theme

# 24 x 24, stroked (no fill) with round caps.
_PATHS = {
    "open": "M3 18V6a1 1 0 0 1 1-1h5l2 3h8a1 1 0 0 1 1 1v2M3 18l3-7h15.5l-3 7a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1z",
    "save": "M5 4h11l4 4v11a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V5a1 1 0 0 1 1-1zM8 4v5h7V4M8 20v-6h8v6",
    "undo": "M9 5L4 10l5 5M4 10h10a5 5 0 0 1 0 10h-3",
    "redo": "M15 5l5 5-5 5M20 10H10a5 5 0 0 0 0 10h3",
    "browse": "M8 13V6a1.5 1.5 0 0 1 3 0v5M11 11V4.5a1.5 1.5 0 0 1 3 0V11M14 11V6a1.5 1.5 0 0 1 3 0v6"
              "M17 9.500a1.500 1.500 0 0 1 3 0V15a6 6 0 0 1-6 6h-1.500a6 6 0 0 1-5-2.700L4 13.500"
              "a1.500 1.500 0 0 1 2.500-1.700L8 13.500",
    "select": "M5 3l14 8-6 2-3 6z",
    "text": "M5 7V5h14v2M12 5v14M9 19h6",
    "edit_text": "M4 7V5h11v2M9.500 5v12M7 17h5M14 19l1-3 5-5 2 2-5 5z",
    "paragraph": "M4 5h16M4 10h16M4 15h7M4 20h5M14 20l1-3 4.500-4.500 2 2L17 19z",
    "highlight": "M4 20h5M9 14l-3 3 2 2h2l1-2M9 14l8-9.500a1.500 1.500 0 0 1 2.200 0l.8.8a1.500 1.500 0 0 1 0 2.200L12 17z",
    "pen": "M4 20l1-4L16 5a2 2 0 0 1 3 3L8 19zM14 7l3 3",
    "rect": "M4 6h16v12H4z",
    "ellipse": "M3 12a9 6.500 0 1 0 18 0a9 6.500 0 1 0-18 0z",
    "line": "M5 19L19 5",
    "arrow": "M5 19L19 5M10 5h9v9",
    "note": "M5 4h14a1 1 0 0 1 1 1v9l-6 6H5a1 1 0 0 1-1-1V5a1 1 0 0 1 1-1zM20 14h-5a1 1 0 0 0-1 1v5M8 9h8M8 13h3",
    "stamp": "M5 20h14M6 16h12v-1a2 2 0 0 0-2-2h-1.500c-1 0-1-1.500 0-3.500a3 3 0 1 0-5 0c1 2 1 3.500 0 3.500H8"
             "a2 2 0 0 0-2 2z",
    "sticker": "M20 12a8 8 0 1 0-8 8zM20 12c-5 0-8 3-8 8M9 9.500v.01M14 9.500v.01M8.500 13c.7.8 1.600 1.200 2.500 1.200",
    "image": "M4 5h16v14H4zM4 16l5-5 4 4 2-2 5 5M15 9v.01",
    "signature": "M3 17c3-2 6-7 6-10.500C9 5 7 5 7 7.500 7 12 8 17 10 17c1.500 0 2-3 3-3s.500 2.500 2 2.500 2-1.500 3-1.500 1 1 3 1"
                 "M3 21h18",
    "redact": "M4 8h16M4 12h16M4 16h16M6 8v8M10 8v8M14 8v8M18 8v8",
    "erase": "M19 20H9l-4.500-4.500a1.500 1.500 0 0 1 0-2L13 5a1.500 1.500 0 0 1 2 0l5 5a1.500 1.500 0 0 1 0 2L12 20M9 9l7 7",
    "crop": "M7 3v13a1 1 0 0 0 1 1h13M3 7h13a1 1 0 0 1 1 1v13",
    "form": "M4 5h16v5H4zM4 14h16v5H4zM7 7.500h4M7 16.500h7",
    "merge": "M8 3h7l4 4v9a1 1 0 0 1-1 1H8a1 1 0 0 1-1-1V4a1 1 0 0 1 1-1zM15 3v4h4M4 7v13a1 1 0 0 0 1 1h10",
    "split": "M4 7a2.500 2.500 0 1 0 5 0a2.500 2.500 0 1 0-5 0M4 17a2.500 2.500 0 1 0 5 0a2.500 2.500 0 1 0-5 0"
             "M8.600 8.500L20 17M8.600 15.500L20 7",
    "lock": "M6 11h12v9H6zM8 11V8a4 4 0 0 1 8 0v3M12 15v2",
    "rotate_left": "M5 5v5h5M5.500 10a7.500 7.500 0 1 1-1 5",
    "rotate_right": "M19 5v5h-5M18.500 10a7.500 7.500 0 1 0 1 5",
    "up": "M6 15l6-6 6 6",
    "down": "M6 9l6 6 6-6",
    "trash": "M4 7h16M9 7V4h6v3M6 7l1 13h10l1-13M10 11v5M14 11v5",
    "moon": "M12 4a7 7 0 0 0 8 9.500A8.500 8.500 0 1 1 12 4z",
    "present": "M3 4h18M5 4v11h14V4M12 15v3M8 21l4-3 4 3M10 7.500v4l3.500-2z",
    "search": "M4 10.500a6.500 6.500 0 1 0 13 0a6.500 6.500 0 1 0-13 0M15.500 15.500L20 20",
    "minus": "M6 12h12",
    "plus": "M6 12h12M12 6v12",
    "file": "M7 3h7l4 4v13a1 1 0 0 1-1 1H7a1 1 0 0 1-1-1V4a1 1 0 0 1 1-1zM14 3v4h4",
    "leaf": "M5 20c0-9 4-15 15-15 0 10-5 14-11 14-2 0-3-1-3-3M5 20c1-5 4-8 9-10",
    "batch": "M8 3h11v14H8zM8 7H5v14h11v-4M11 8h5M11 12h5",
    "compare": "M4 4h6v16H4zM14 4h6v16h-6zM6 9h2M6 13h2M16 9h2M16 15h2",
    "word": "M7 3h7l4 4v13a1 1 0 0 1-1 1H7a1 1 0 0 1-1-1V4a1 1 0 0 1 1-1zM14 3v4h4M8.500 11l1.500 6 2-5 2 5 1.500-6",
    "excel": "M7 3h7l4 4v13a1 1 0 0 1-1 1H7a1 1 0 0 1-1-1V4a1 1 0 0 1 1-1zM14 3v4h4M8.500 11h7v6.500h-7z"
             "M8.500 14.200h7M12 11v6.500",
    "office": "M4 4h9v9H4zM6.500 7h4M6.500 10h4M11 16v3a1 1 0 0 0 1 1h7a1 1 0 0 0 1-1v-8a1 1 0 0 0-1-1h-3"
              "M4.500 16.500c0 2 1 3 3.500 3M6.500 17.800l1.700 1.700-1.700 1.700",
    "check": "M5 12.500l4.500 4.500L19 7.500",
    "copy": "M9 9h10v11H9zM5 15V4h10v2",
    "link": "M10 14a4 4 0 0 0 5.700 0l3-3a4 4 0 0 0-5.700-5.700l-1.500 1.500"
            "M14 10a4 4 0 0 0-5.700 0l-3 3a4 4 0 0 0 5.700 5.700l1.500-1.500",
    "close": "M6.500 6.500l11 11M17.500 6.500l-11 11",
    "fun": "M4 20L14.500 9.500l2 2L6 22zM12.500 11.500l2 2M17 3v4M15 5h4M20.500 10v3M19 11.500h3M8 3v3M6.500 4.500h3",
    "gravity": "M5 21h14M6 17.500h4M14 17.500h4M10 14h4M12 3v7M9 7.500l3 3 3-3",
    "torch": "M3.500 15.500l5 5 3-3v-3L15 11l-2-2-3.500 3.500h-3zM17 7l3.500-3.500M14 5.500V2M18.500 10H22",
    "handwriting": "M3 14c2.500-5 5-6 5-3.500S5 17 7 17s3-6 5-6-1.500 6 .5 6S15 12 17 12s0 5 4 4M3 21h18",
    "clip": "M4 5h16v14H4zM8 5v14M16 5v14M4 9.500h4M4 14.500h4M16 9.500h4M16 14.500h4M11 10v4l2.500-2z",
}


def pixmap(name: str, color: str | QColor, size: int = 24) -> QPixmap:
    """An icon as a pixmap (drawn at 3x, so it stays sharp on scaled screens)."""
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><path d="{_PATHS[name]}" fill="none" '
           f'stroke="{QColor(color).name()}" stroke-width="1.7" stroke-linecap="round" '
           f'stroke-linejoin="round"/></svg>')
    pix = QPixmap(size * 3, size * 3)
    pix.fill(Qt.GlobalColor.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    QSvgRenderer(QByteArray(svg.encode())).render(p, QRectF(0, 0, size * 3, size * 3))
    p.end()
    pix.setDevicePixelRatio(3)
    return pix


def icon(name: str, color: str | None = None) -> QIcon:
    """A theme-colored icon; on a checked (accent) button it uses the color for the accent background."""
    t = theme.current()
    result = QIcon()
    M, S = QIcon.Mode, QIcon.State
    faded = QColor(t.muted) if color is None else QColor(color)
    normal = pixmap(name, color or t.text)
    disabled = QPixmap(normal.size())
    disabled.setDevicePixelRatio(3)
    disabled.fill(Qt.GlobalColor.transparent)
    p = QPainter(disabled)
    p.setOpacity(0.45)
    p.drawPixmap(0, 0, pixmap(name, faded))
    p.end()
    result.addPixmap(normal, M.Normal, S.Off)
    result.addPixmap(normal, M.Active, S.Off)
    result.addPixmap(pixmap(name, t.on_accent), M.Normal, S.On)
    result.addPixmap(pixmap(name, t.on_accent), M.Active, S.On)
    result.addPixmap(disabled, M.Disabled, S.Off)
    result.addPixmap(disabled, M.Disabled, S.On)
    return result


NAMES = frozenset(_PATHS)
ICON_SIZE = QSize(22, 22)
