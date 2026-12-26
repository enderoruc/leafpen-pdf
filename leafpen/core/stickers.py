"""Self-drawn vector stickers: flat art on a die-cut white border.

Only shapes and paths without arc commands, so MuPDF and QtSvg draw them alike.
"""
from __future__ import annotations

import pymupdf

from ..i18n import tr

_EDGE = "#9aa5a0"  # thin rim that keeps the white border visible on white paper
_INK = "#3b2f1e"


def _sticker(outline: str, art: str) -> str:
    """`outline` holds the silhouette shapes (no paint of their own); `art` is the colored drawing."""
    borders = "".join(f'<g fill="{c}" stroke="{c}" stroke-width="{w}" stroke-linejoin="round" '
                      f'stroke-linecap="round">{outline}</g>' for c, w in ((_EDGE, 12), ("#ffffff", 10)))
    return ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100" width="100" height="100">'
            f'{borders}{art}</svg>')


def _shape(d: str, fill: str, stroke: str, width: float = 3) -> str:
    return (f'<path d="{d}" fill="{fill}" stroke="{stroke}" stroke-width="{width}" stroke-linejoin="round" '
            f'stroke-linecap="round"/>')


def _line(d: str, color: str, width: float) -> str:
    return _shape(d, "none", color, width)


def _dot(cx: float, cy: float, rx: float, ry: float, fill: str, opacity: float = 1.0) -> str:
    return f'<ellipse cx="{cx}" cy="{cy}" rx="{rx}" ry="{ry}" fill="{fill}" fill-opacity="{opacity}"/>'


def _path(d: str) -> str:
    return f'<path d="{d}"/>'


def _disc(cx: float, cy: float, r: float) -> str:
    return f'<circle cx="{cx}" cy="{cy}" r="{r}"/>'


def _face(cx: float, cy: float, r: float, fill: str, stroke: str) -> str:
    return f'<circle cx="{cx}" cy="{cy}" r="{r}" fill="{fill}" stroke="{stroke}" stroke-width="3"/>'


_STAR = "M50 9L61.5 35L90 38L68.7 57L74.7 85L50 70.6L25.3 85L31.3 57L10 38L38.5 35Z"
_HEART = ("M50 86C22 68 9 52 9 35C9 22 19 13 30 13C39 13 46 18 50 26C54 18 61 13 70 13C81 13 91 22 91 35"
          "C91 52 78 68 50 86Z")
_CHECK = "M10 54L25 39L40 54L76 17L91 32L40 84Z"
_CROSS = "M26 11L50 35L74 11L89 26L65 50L89 74L74 89L50 65L26 89L11 74L35 50L11 26Z"
_THUMB = ("M32 46L45 30C48 25 49 19 49 13C49 9 52 8 56 9C63 11 65 19 63 28L60 40L80 40C87 40 90 45 88 51"
          "C91 55 90 61 85 63C87 68 85 73 80 74C81 80 77 85 70 85L47 85C41 85 37 82 32 80Z")
_CUFF = "M11 45L29 45L29 85L11 85Z"
_BULB = ("M50 9C33 9 22 22 22 36C22 46 28 52 33 58C36 62 37 65 37 68L63 68C63 65 64 62 67 58"
         "C72 52 78 46 78 36C78 22 67 9 50 9Z")
_BASE = "M38 68L62 68L62 82C62 85 59 86 57 86L55 90L45 90L43 86C41 86 38 85 38 82Z"
_CLOTH = "M26 15C40 8 48 24 62 21C72 20 80 16 88 14L82 34L88 54C76 58 68 62 56 60C44 58 38 50 26 55Z"
_POLE = "M19 10L27 10L27 90L19 90Z"
_FLAME = ("M52 8C56 24 74 32 80 48C90 72 74 91 50 91C28 91 14 76 17 56C18 46 23 39 29 34C29 42 32 48 38 50"
          "C35 32 40 18 52 8Z")
_FLAME_CORE = ("M51 46C55 58 68 62 66 75C65 84 58 88 50 88C41 88 34 83 34 74C34 66 40 62 42 56"
               "C45 61 47 62 49 62C48 57 49 51 51 46Z")
_CUP = "M27 12L73 12L71 37C69 51 60 58 50 58C40 58 31 51 29 37Z"
_HANDLE_L = "M29 19L14 19C13 34 20 43 33 45"
_HANDLE_R = "M71 19L86 19C87 34 80 43 67 45"
_STEM = "M45 57L55 57L57 74L43 74Z"
_PLINTH = "M29 74L71 74L71 90L29 90Z"
_LEAF = "M15 84C13 44 33 13 87 12C89 58 66 82 36 80C30 80 25 77 22 73Z"
_ARROW = "M10 37L50 37L50 17L91 50L50 83L50 63L10 63Z"
_BANG = "M43 25C43 17 57 17 57 25L54 57C54 61 46 61 46 57Z"

STICKERS: dict[str, str] = {
    "star": _sticker(
        _path(_STAR),
        _shape(_STAR, "#facc15", "#d97706") + _line("M45 30L49 21", "#fef9c3", 4)
        + _dot(41, 50, 3.2, 4.5, _INK) + _dot(59, 50, 3.2, 4.5, _INK) + _line("M42 60C46 66 54 66 58 60", _INK, 3)),
    "heart": _sticker(
        _path(_HEART),
        _shape(_HEART, "#fb4766", "#be123c") + _line("M19 36C19 28 23 23 30 22", "#fecdd3", 5.5)
        + _dot(20.5, 45, 2.6, 2.6, "#fecdd3")),
    "check": _sticker(
        _path(_CHECK),
        _shape(_CHECK, "#22c55e", "#15803d") + _line("M18 53L25 46L40 61L76 25", "#86efac", 4)),
    "cross": _sticker(
        _path(_CROSS),
        _shape(_CROSS, "#ef4444", "#b91c1c") + _line("M19 27L26 19L42 35", "#fca5a5", 4)),
    "question": _sticker(
        _disc(50, 50, 40),
        _face(50, 50, 40, "#8b5cf6", "#5b21b6") + _line("M37 37C37 20 64 20 64 37C64 49 50 48 50 62", "#ffffff", 10)
        + _dot(50, 76, 6, 6, "#ffffff")),
    "exclamation": _sticker(
        _disc(50, 50, 40),
        _face(50, 50, 40, "#f97316", "#c2410c") + _shape(_BANG, "#ffffff", "#ffffff")
        + _dot(50, 73, 7, 7, "#ffffff")),
    "smiley": _sticker(
        _disc(50, 50, 40),
        _face(50, 50, 40, "#facc15", "#d97706") + _dot(36, 40, 5, 7, _INK) + _dot(64, 40, 5, 7, _INK)
        + _shape("M28 57C38 62 62 62 72 57C69 73 61 79 50 79C39 79 31 73 28 57Z", "#7c2d12", _INK)
        + _dot(50, 73, 10, 4.5, "#fb7185") + _dot(25, 54, 6, 4, "#fb7185", 0.6)
        + _dot(75, 54, 6, 4, "#fb7185", 0.6)),
    "thinking": _sticker(
        _disc(50, 50, 40),
        _face(50, 50, 40, "#facc15", "#d97706") + _dot(37, 43, 4.5, 6, _INK) + _dot(65, 39, 4.5, 6, _INK)
        + _line("M28 31C33 28 39 28 44 31", _INK, 3.5) + _line("M56 25C62 19 70 20 74 25", _INK, 3.5)
        + _line("M44 62C51 58 60 58 66 61", _INK, 4)
        # a hand holding the chin
        + _shape("M25 84C22 76 25 71 32 71L40 72L46 66C50 63 55 68 51 72L47 77C53 76 55 82 50 84"
                 "L40 88C34 90 28 89 25 84Z", "#f59e0b", "#b45309")),
    "thumbs_up": _sticker(
        _path(_THUMB) + _path(_CUFF),
        _shape(_CUFF, "#3b82f6", "#1d4ed8") + _shape(_THUMB, "#fbbf24", "#b45309")
        + _line("M68 51L87 51M68 63L84 63M66 74L79 74", "#b45309", 3) + _dot(20, 76, 3, 3, "#bfdbfe")),
    "lightbulb": _sticker(
        _path(_BULB) + _path(_BASE),
        _shape(_BULB, "#fde047", "#ca8a04") + _shape(_BASE, "#94a3b8", "#475569")
        + _line("M39 76L61 76", "#475569", 3) + _line("M42 66L42 47L46 52L50 46L54 52L58 47L58 66", "#ca8a04", 3)
        + _line("M31 36C31 27 37 19 45 18", "#ffffff", 4.5)),
    "flag": _sticker(
        _path(_CLOTH) + _path(_POLE) + _disc(23, 12, 5),
        _shape(_CLOTH, "#ef4444", "#b91c1c") + _line("M34 22C42 20 48 31 58 31", "#fca5a5", 4)
        + _shape(_POLE, "#a16207", "#713f12") + _face(23, 12, 5, "#facc15", "#a16207")),
    "fire": _sticker(
        _path(_FLAME),
        _shape(_FLAME, "#f97316", "#c2410c") + _shape(_FLAME_CORE, "#facc15", "#facc15", 2)
        + _dot(50, 78, 8, 9, "#fef9c3")),
    "trophy": _sticker(
        _path(_CUP) + _path(_STEM) + _path(_PLINTH) + _path(_HANDLE_L) + _path(_HANDLE_R),
        _line(_HANDLE_L, "#d97706", 7) + _line(_HANDLE_R, "#d97706", 7) + _shape(_STEM, "#f59e0b", "#b45309")
        + _shape(_CUP, "#facc15", "#d97706") + _shape(_PLINTH, "#92400e", "#713f12")
        + _shape("M39 79L61 79L61 85L39 85Z", "#fde68a", "#fde68a", 1)
        + _shape("M50 21L53.5 29L62 29.8L55.5 35.4L57.5 44L50 39.4L42.5 44L44.5 35.4L38 29.8L46.5 29Z",
                 "#ffffff", "#ffffff", 1)),
    "leaf": _sticker(
        _path(_LEAF) + _path("M14 87L26 72L30 76L18 90Z"),
        _line("M15 88L28 74", "#15803d", 5) + _shape(_LEAF, "#4ade80", "#15803d")
        + _line("M27 74C40 54 56 38 76 23M42 56L40 41M55 42L55 30M44 55L61 56M57 41L72 41", "#15803d", 3)),
    "arrow": _sticker(
        _path(_ARROW),
        _shape(_ARROW, "#0ea5e9", "#0369a1") + _line("M16 44L57 44L57 32L68 41", "#bae6fd", 4)),
}


def labels() -> dict[str, str]:
    """Sticker names with their translated labels, in the order of `STICKERS`."""
    return {"star": tr("Star"), "heart": tr("Heart"), "check": tr("Check mark"), "cross": tr("Cross mark"),
            "question": tr("Question mark"), "exclamation": tr("Exclamation mark"), "smiley": tr("Smiley"),
            "thinking": tr("Thinking face"), "thumbs_up": tr("Thumbs up"), "lightbulb": tr("Lightbulb"),
            "flag": tr("Flag"), "fire": tr("Fire"), "trophy": tr("Trophy"), "leaf": tr("Leaf"),
            "arrow": tr("Pointing arrow")}


def render_png(name: str, size: int, rotation: int = 0) -> bytes:
    """A `size` x `size` transparent PNG of a sticker, turned clockwise by `rotation` degrees (0/90/180/270)."""
    with pymupdf.open(stream=STICKERS[name].encode(), filetype="svg") as doc:
        page = doc[0]
        zoom = size / page.rect.width
        matrix = pymupdf.Matrix(zoom, zoom).prerotate(rotation)
        return page.get_pixmap(matrix=matrix, alpha=True).tobytes("png")
