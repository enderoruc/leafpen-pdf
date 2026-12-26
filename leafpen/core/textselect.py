"""The text of a page as the viewer reads it: finding it under the mouse, selecting and copying it.

A position is (line, offset): the gap before character `offset` of a line. Positions compare in reading
order, so the smaller of two is where a selection starts. All coordinates are display coordinates.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

import pymupdf

from . import fonts

Position = tuple[int, int]

_FLAGS = pymupdf.TEXTFLAGS_RAWDICT & ~(pymupdf.TEXT_PRESERVE_LIGATURES | pymupdf.TEXT_PRESERVE_IMAGES)
_LIST_ITEM = re.compile(r"^\s*(?:[•◦▪‣●○■□–—*-]\s|\(?\w{1,3}[.)]\s)")

_SHORTEST_WRAPPED = 28  # characters; shorter lines of about the same length are more likely a list than a paragraph


@dataclass
class Line:
    text: str
    boxes: list[pymupdf.Rect]  # one per character
    rect: pymupdf.Rect
    direction: tuple[float, float]  # where the text runs to, for the viewer
    size: float
    bold: bool = False
    region: int = 0  # lines of the same column of text share a number

    @property
    def upright(self) -> bool:
        return self.direction[0] > 0.99

    def along(self, x: float, y: float) -> float:
        return x * self.direction[0] + y * self.direction[1]

    def offset_at(self, x: float, y: float) -> int:
        """The gap between characters nearest to a point."""
        at = self.along(x, y)
        for i, box in enumerate(self.boxes):
            if at < self.along((box.x0 + box.x1) / 2, (box.y0 + box.y1) / 2):
                return i
        return len(self.text)


def _overlap(a0: float, a1: float, b0: float, b1: float) -> float:
    """Shared length of two intervals as a part of the shorter one."""
    return (min(a1, b1) - max(a0, b0)) / max(min(a1 - a0, b1 - b0), 1e-3)


def _same_row(a: Line, b: Line) -> bool:
    return _overlap(a.rect.y0, a.rect.y1, b.rect.y0, b.rect.y1) > 0.6


def _above(a: Line, b: Line) -> bool:
    """`a` is above `b` in the same column."""
    return (_overlap(a.rect.x0, a.rect.x1, b.rect.x0, b.rect.x1) > 0.3 and not _same_row(a, b)
            and a.rect.y0 + a.rect.y1 < b.rect.y0 + b.rect.y1)


def reading_order(lines: list[Line]) -> list[Line]:
    """Content order, which is nearly always the reading order, but with lines that were rewritten back in place.

    Editing text (here and in other editors) moves it to the end of the page's content. Such a line has text
    below it that came earlier; it is put next to its neighbours instead.
    """
    out: list[Line] = []
    for line in lines:
        out.insert(_place(out, line) if line.upright else len(out), line)
    return out


def _place(out: list[Line], line: Line) -> int:
    below = [i for i, o in enumerate(out) if o.upright and _above(line, o)]
    above = [i for i, o in enumerate(out) if o.upright and _above(o, line)]
    row = [i for i, o in enumerate(out) if o.upright and _same_row(o, line)]

    def in_table(i: int) -> bool:
        """Its neighbour in reading order stands beside it: text that is read row by row."""
        return any(0 <= n < len(out) and out[n].upright and _same_row(out[n], out[i]) for n in (i - 1, i + 1))

    if row and any(in_table(i) for i in below + above):
        left = [i for i in row if out[i].rect.x0 < line.rect.x0]
        return max(left, key=lambda i: out[i].rect.x0) + 1 if left else min(row)
    if not below:
        return len(out)
    under = min(below, key=lambda i: out[i].rect.y0)
    if above:
        over = max(above, key=lambda i: out[i].rect.y1)
        gap_over, gap_under = line.rect.y0 - out[over].rect.y1, out[under].rect.y0 - line.rect.y1
        if over < under and gap_over < gap_under and gap_over < line.size:
            return over + 1
    return under


def _mark_regions(lines: list[Line]) -> None:
    region, box, last = -1, None, None
    for line in lines:
        r = line.rect
        if (last is None or line.direction != last.direction or not line.upright
                or _overlap(box.x0, box.x1, r.x0, r.x1) < 0.3
                or not -0.3 * line.size < r.y0 - last.rect.y1 + line.size * 0.5 < 2.5 * line.size):
            region, box = region + 1, pymupdf.Rect(r)
        box |= r
        line.region, last = region, line


def _distance(rect: pymupdf.Rect, x: float, y: float) -> tuple[float, float]:
    return max(rect.y0 - y, y - rect.y1, 0), max(rect.x0 - x, x - rect.x1, 0)


@dataclass
class PageText:
    lines: list[Line] = field(default_factory=list)  # in reading order

    # ---- finding positions ----------------------------------------------------------------

    def on_text(self, x: float, y: float) -> bool:
        return self._line_at(x, y) is not None

    def _line_at(self, x: float, y: float) -> int | None:
        p = pymupdf.Point(x, y)
        return next((i for i, line in enumerate(self.lines) if p in line.rect + (-2, -1, 2, 1)), None)

    def position(self, x: float, y: float) -> Position | None:
        """The position nearest to a point, anywhere on the page."""
        if not self.lines:
            return None
        index = self._line_at(x, y)
        if index is None:
            regions: dict[int, pymupdf.Rect] = {}
            for line in self.lines:
                regions[line.region] = regions.get(line.region, line.rect) | line.rect
            region = min(regions, key=lambda n: sum(d * d for d in _distance(regions[n], x, y)))
            index = min((i for i, line in enumerate(self.lines) if line.region == region),
                        key=lambda i: _distance(self.lines[i].rect, x, y))
            if self.lines[index].upright and y < regions[region].y0:
                return index, 0
            if self.lines[index].upright and y > regions[region].y1:
                return index, len(self.lines[index].text)
        return index, self.lines[index].offset_at(x, y)

    def word(self, x: float, y: float) -> tuple[Position, Position] | None:
        """Start and end of the word under a point."""
        index = self._line_at(x, y)
        if index is None:
            return None
        text = self.lines[index].text
        at = min(max(self.lines[index].offset_at(x, y), 0), len(text) - 1)
        # offset_at rounds to the nearest gap; the character under the point may be the one before it
        box = self.lines[index].boxes[at]
        if at and self.lines[index].along(x, y) < self.lines[index].along(box.x0, box.y0):
            at -= 1

        def kind(c: str) -> int:
            return 0 if c.isspace() else 1 if c.isalnum() or c in "_'’" else 2

        start = end = at
        while start and kind(text[start - 1]) == kind(text[at]):
            start -= 1
        while end < len(text) and kind(text[end]) == kind(text[at]):
            end += 1
        return (index, start), (index, end)

    def line(self, x: float, y: float) -> tuple[Position, Position] | None:
        index = self._line_at(x, y)
        return None if index is None else ((index, 0), (index, len(self.lines[index].text)))

    def start(self) -> Position:
        return 0, 0

    def end(self) -> Position:
        return (len(self.lines) - 1, len(self.lines[-1].text)) if self.lines else (0, 0)

    # ---- using a selection -----------------------------------------------------------------

    def _parts(self, a: Position, b: Position):
        """(line, first offset, end offset) of every line between two positions."""
        a, b = min(a, b), max(a, b)
        for i in range(a[0], min(b[0] + 1, len(self.lines))):
            line = self.lines[i]
            first, last = a[1] if i == a[0] else 0, b[1] if i == b[0] else len(line.text)
            if first < last:
                yield line, first, last

    def rects(self, a: Position, b: Position) -> list[pymupdf.Rect]:
        """The selected area, one rect per line."""
        out = []
        for line, first, last in self._parts(a, b):
            r = pymupdf.Rect(line.boxes[first])
            for box in line.boxes[first + 1:last]:
                r |= box
            if line.upright:  # even heights: characters of a line can have different fonts
                r.y0, r.y1 = line.rect.y0, line.rect.y1
            out.append(r)
        return out

    def text(self, a: Position, b: Position) -> str:
        """The selected text. Lines that only end because the paragraph was wrapped are joined."""
        parts = list(self._parts(a, b))
        out = ""
        for n, (line, first, last) in enumerate(parts):
            piece = line.text[first:last]
            if n:
                out, piece = self._join(parts[n - 1][0], line, out, piece)
            out += piece
        return out.replace("\u00ad", "").replace("\u00a0", " ").strip("\n")

    def _join(self, prev: Line, line: Line, out: str, piece: str) -> tuple[str, str]:
        """Both sides of a line break, with what belongs between them added."""
        if prev.upright and line.upright and _same_row(prev, line):
            gap = line.rect.x0 - prev.rect.x1
            return out.rstrip(), ("\t" if gap > 1.5 * line.size else " ") + piece.lstrip()
        if not self._wrapped(prev, line):
            return out.rstrip(), "\n" + piece.lstrip()
        out, piece = out.rstrip(), piece.lstrip()
        if out.endswith("\u00ad") or (len(out) > 1 and out[-1] in "-‐" and out[-2].isalpha() and piece[:1].islower()):
            return out[:-1], piece
        return out + " ", piece

    def _wrapped(self, prev: Line, line: Line) -> bool:
        """The line break is only there because the next word did not fit."""
        if (prev.region != line.region or len(prev.text) < _SHORTEST_WRAPPED or not line.upright
                or abs(prev.size - line.size) > 0.15 * line.size
                or prev.bold != line.bold or _LIST_ITEM.match(line.text)):
            return False
        lines = [o for o in self.lines if o.region == line.region]
        gaps = [b.rect.y0 - a.rect.y0 for a, b in zip(lines, lines[1:]) if not _same_row(a, b)]
        if line.rect.y0 - prev.rect.y0 > 1.3 * min(gaps):  # extra space: a new paragraph
            return False
        right = max(o.rect.x1 for o in lines)
        first_word = len(line.text) - len(line.text.lstrip())
        end = next((i for i in range(first_word, len(line.text)) if line.text[i].isspace()), len(line.text))
        width = line.boxes[end - 1].x1 - line.boxes[first_word].x0 if end > first_word else 0
        return prev.rect.x1 + width + 0.15 * line.size > right


def read_page(page: pymupdf.Page) -> PageText:
    """The text of a page; text outside a cropped page is left out."""
    to_display = page.rotation_matrix
    visible = page.rect
    lines = []
    for block in page.get_text("rawdict", flags=_FLAGS)["blocks"]:
        for raw in block.get("lines", ()):
            chars, boxes = [], []
            for span in raw["spans"]:
                for c in span["chars"]:
                    box = pymupdf.Rect(c["bbox"]) * to_display
                    if pymupdf.Point((box.x0 + box.x1) / 2, (box.y0 + box.y1) / 2) in visible:
                        chars.append(c["c"])
                        boxes.append(box)
            while chars and chars[-1].isspace():
                chars.pop()
                boxes.pop()
            while chars and chars[0].isspace():
                del chars[0], boxes[0]
            if not chars:
                continue
            rect = pymupdf.Rect(boxes[0])
            for box in boxes[1:]:
                rect |= box
            ux, uy = raw["dir"]
            direction = (ux * to_display.a + uy * to_display.c, ux * to_display.b + uy * to_display.d)
            lines.append(Line("".join(chars), boxes, rect, direction, max(s["size"] for s in raw["spans"]),
                              all(fonts.classify(s["font"], s["flags"])[1] for s in raw["spans"])))
    lines = reading_order(lines)
    _mark_regions(lines)
    return PageText(lines)
