"""How a page is meant to be read: paragraphs, headings, lists, tables, columns, headers and footers.

`pageread` says what is drawn where; this module puts it together in reading order, without knowing anything
about Word or Excel. A PDF holds no paragraphs or tables, only letters and lines, so all of this is judged
from positions. Where that is not certain, the text is kept as it is rather than guessed at.
"""
from __future__ import annotations

import io
import re
import statistics
from collections import Counter
from dataclasses import dataclass, field, replace

import pymupdf
from PIL import Image

from .pageread import THIN, WHITE, Canvas, Edge, Fill, Picture, RawPage, Seg, Source, Style, Turned, merge

MAX_COLUMNS = 60
MAX_ROWS = 2000
_BULLETS = "•●▪■◦○▫□◆❖❑➢➤►✓✔→‣⁃·–—-*o"
_NUMBER = re.compile(r"^(\(?)((?:\d{1,3}\.)*)(\d{1,3}|[a-zA-Z]|[ivxlc]{2,6}|[IVXLC]{2,6})([.)])$")
_LEADERS = re.compile(r"^(.*?)[\s.…·_]*(?:\.{4,}|…{2,}|(?:\. ){4,}|_{8,})[\s.…·_]*([\divxlc-]{1,8})$", re.I)
_CAPTION = re.compile(r"^(?:figure|fig\.?|table|chart|şekil|tablo|grafik|resim|görsel|çizelge)\b", re.I)
_NUMBERED_TITLE = re.compile(r"^(?:\d{1,2}(?:\.\d{1,2})*[.)]?|[IVX]{1,5}\.|(?:madde|bölüm|kısım|ek|article|section|chapter|"
                             r"part|appendix)\s+[\dIVXA-Z]{1,5}\b.?)\s+\S", re.I)


@dataclass
class Para:
    runs: list[tuple[str, Style]]  # the text may contain "\t" and "\n"
    rect: pymupdf.Rect
    base0: float  # baseline of the first line
    base1: float  # and of the last
    size: float
    lines: int = 1
    pitch: float | None = None  # baseline distance inside the paragraph
    align: str = "left"
    left: float = 0.0  # indents, from the sides of the column
    right: float = 0.0
    first: float = 0.0  # extra indent of the first line; negative for a hanging one
    tabs: list[tuple[float, str, bool]] = field(default_factory=list)  # position, "left"|"right", dots before it
    marker: str = ""
    marker_style: Style | None = None
    number: tuple[str, str, int] | None = None  # (kind, text before the number, value), kind as in Word
    list_id: int = 0  # 0: not in a list
    level: int = 0
    heading: int = 0
    full: bool = False  # the last line reaches the right side: the paragraph may go on elsewhere

    @property
    def text(self) -> str:
        return "".join(t for t, _ in self.runs)

    @property
    def style(self) -> Style:
        """The style of most of its letters."""
        count: Counter = Counter()
        for text, style in self.runs:
            count[replace(style, link="", back=None, rise=0)] += len(text.strip())
        return count.most_common(1)[0][0] if count else Style()


@dataclass
class Rule:
    """A horizontal line between paragraphs."""
    rect: pymupdf.Rect
    left: float
    right: float
    width: float
    color: int


@dataclass
class Cell:
    row: int
    col: int
    rows: int
    cols: int
    rect: pymupdf.Rect
    segs: list[Seg] = field(default_factory=list)
    items: list = field(default_factory=list)  # tables and pictures inside
    blocks: list = field(default_factory=list)
    fill: int | None = None
    borders: list[tuple[float, int] | None] = field(default_factory=lambda: [None] * 4)  # top, left, bottom, right
    valign: str = "top"

    @property
    def text(self) -> str:
        """The lines of the cell, wrapped ones joined."""
        return "\n".join(b.text for b in self.blocks if isinstance(b, Para))


@dataclass
class Table:
    rect: pymupdf.Rect
    xs: list[float]
    ys: list[float]
    cells: list[Cell]
    ruled: bool = True
    layout: bool = False  # not a table: blocks that stand side by side
    header_rows: int = 0  # repeated rows at the top, once joined with its continuation
    pad: float = 5.4
    page: int = 0
    room: float = 0.0  # height of its page
    end: float | None = None  # bottom of its last part, once joined


@dataclass
class Band:
    """A part of a page in one or more columns of text."""
    columns: list[list]  # blocks
    edges: list[tuple[float, float]]  # x0, x1 of each column
    top: float = 0.0
    bottom: float = 0.0


@dataclass
class PageFlow:
    number: int
    width: float
    height: float
    bands: list[Band] = field(default_factory=list)
    behind: list[Picture] = field(default_factory=list)
    turned: list[Turned] = field(default_factory=list)
    scanned: bool = False
    recognized: bool = False
    left: float = 0.0  # sides of the text
    right: float = 0.0


@dataclass
class Layout:
    pages: list[PageFlow]
    header: list = field(default_factory=list)  # blocks
    footer: list = field(default_factory=list)
    first_differs: bool = False  # the first page has neither header nor footer
    page_offset: int = 0  # printed page number minus the number counted from the first page
    body: Style = field(default_factory=Style)
    body_pitch: float = 1.15  # line distance as a part of the font size
    unapplied: bool = False  # redaction marks that were never applied


# ---- intervals ------------------------------------------------------------------------------------

def _overlap(a0: float, a1: float, b0: float, b1: float) -> float:
    return min(a1, b1) - max(a0, b0)


def _cluster(values: list[float], tolerance: float) -> list[float]:
    out: list[list[float]] = []
    for v in sorted(values):
        if out and v - out[-1][-1] <= tolerance:
            out[-1].append(v)
        else:
            out.append([v])
    return [sum(c) / len(c) for c in out]


def _gaps(intervals: list[tuple[float, float]], least: float) -> list[tuple[float, float]]:
    """The free places between intervals."""
    out, end = [], None
    for a, b in sorted(intervals):
        if end is not None and a - end >= least:
            out.append((end, a))
        end = b if end is None else max(end, b)
    return out


def _common(strips: list[tuple[float, float]], intervals: list[tuple[float, float]], least: float):
    """What is left of the strips when the intervals are taken away; a strip that is cut keeps its widest part."""
    out = []
    for a, b in strips:
        parts, at = [], a
        for c, d in sorted(intervals):
            if d <= a or c >= b:
                continue
            parts.append((at, min(c, b)))
            at = max(at, d)
        parts.append((at, b))
        best = max(parts, key=lambda p: p[1] - p[0])
        if best[1] - best[0] >= least:
            out.append(best)
    return out


# ---- rows of text ------------------------------------------------------------------------------------

def _rows(segs: list[Seg]) -> list[list[Seg]]:
    rows: list[list[Seg]] = []
    for seg in sorted(segs, key=lambda s: s.base):
        if rows and abs(seg.base - rows[-1][0].base) <= 0.3 * min(seg.size, rows[-1][0].size):
            rows[-1].append(seg)
        else:
            rows.append([seg])
    for row in rows:
        row.sort(key=lambda s: s.x0)
    return rows


def _joined(left: Seg, right: Seg) -> Seg:
    bits = [replace(b) for b in right.bits]
    bits[0].gap = True
    main = left if left.size >= right.size else right
    return Seg(left.bits + bits, main.base, main.size, left.marker, left.marker_x, left.marker_style)


def _rejoin(rows: list[list[Seg]]) -> list[list[Seg]]:
    """Undo wide spaces inside justified text: the lines above or below run on across the space."""
    spans = [[(s.x0, s.x1) for s in row] for row in rows]
    out = []
    for i, row in enumerate(rows):
        new = [row[0]]
        for seg in row[1:]:
            a, b = new[-1].x1, seg.x0
            near = [k for k in (i - 1, i + 1) if 0 <= k < len(rows)
                    and abs(rows[k][0].base - row[0].base) < 2 * seg.size]
            across = any(x0 < a - 2 * seg.size and x1 > b + 2 * seg.size for k in near for x0, x1 in spans[k])
            if b - a < 2.5 * seg.size and across and len(new[-1].text) > 1:
                new[-1] = _joined(new[-1], seg)
            else:
                new.append(seg)
        out.append(new)
    return out


def _split_numbers(rows: list[list[Seg]]) -> None:
    """"12  Title    45": the number in front of a title is a column of its own."""
    for row in rows:
        first = row[0]
        if len(row) > 1 and not first.marker and len(first.bits) > 1 and first.bits[1].gap \
                and re.fullmatch(r"\d{1,2}(\.\d{1,2})*", first.bits[0].text) \
                and first.bits[1].x0 - first.bits[0].x1 > 0.35 * first.size:
            row[:1] = [Seg(first.bits[:1], first.base, first.size),
                       Seg([replace(first.bits[1], gap=False), *first.bits[2:]], first.base, first.size)]


def _number(text: str) -> tuple[str, str, int] | None:
    """(kind, prefix, value) of a list number such as "3.", "b)" or "2.1."; None if it is not one."""
    m = _NUMBER.match(text) or (_NUMBER.match(text + ".") if re.match(r"^\d{1,2}(\.\d{1,2})+$", text) else None)
    if not m:
        return None
    lead, prefix, last, end = m.groups()
    before = lead + prefix
    if last.isdigit():
        return "decimal", before, int(last)
    if prefix:
        return None
    if len(last) == 1:
        return ("lowerLetter" if last.islower() else "upperLetter"), before, ord(last.lower()) - 96
    value, total = 0, 0
    for c in reversed(last.lower()):
        v = {"i": 1, "v": 5, "x": 10, "l": 50, "c": 100}[c]
        total, value = (total - v, value) if v < value else (total + v, v)
    return ("lowerRoman" if last.islower() else "upperRoman"), before, total


def _is_marker(text: str) -> bool:
    return (len(text) == 1 and text in _BULLETS) or _number(text) is not None


def _take_markers(rows: list[list[Seg]]) -> None:
    """Set bullets and numbers apart from the text after them."""
    for row in rows:
        first = row[0]
        if first.marker:
            continue
        end = next((i for i, b in enumerate(first.bits) if i and b.gap), len(first.bits))
        word = "".join(b.text for b in first.bits[:end])
        if not _is_marker(word):
            continue
        style, x = first.bits[0].style, first.x0
        if end < len(first.bits):
            first.bits = first.bits[end:]
        elif len(row) > 1 and row[1].x0 - first.x1 < 5 * first.size and len(row[1].text) > 1:
            first.bits, first.base, first.size = row[1].bits, row[1].base, row[1].size
            del row[1]
        else:
            continue
        first.bits[0].gap = False
        first.marker, first.marker_x, first.marker_style = word, x, style


# ---- ruled tables --------------------------------------------------------------------------------------

def _components(across: list[Edge], down: list[Edge]) -> list[tuple[list[Edge], list[Edge]]]:
    """Lines that touch each other."""
    parent = list(range(len(across) + len(down)))

    def root(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    order = sorted(range(len(down)), key=lambda j: down[j].pos)
    for i, h in enumerate(across):
        for j in order:
            v = down[j]
            if v.pos > h.b + 3:
                break
            if v.pos >= h.a - 3 and v.a - 3 <= h.pos <= v.b + 3:
                parent[root(i)] = root(len(across) + j)
    groups: dict[int, tuple[list[Edge], list[Edge]]] = {}
    for i, h in enumerate(across):
        groups.setdefault(root(i), ([], []))[0].append(h)
    for j, v in enumerate(down):
        groups.setdefault(root(len(across) + j), ([], []))[1].append(v)
    return list(groups.values())


def _covers(edges: list[Edge], pos: float, a: float, b: float, tolerance: float = 2.5) -> Edge | None:
    """The line that runs along most of a stretch."""
    best, most = None, 0.55 * (b - a)
    total = 0.0
    for e in edges:
        if abs(e.pos - pos) <= tolerance:
            shared = _overlap(e.a, e.b, a, b)
            if shared > 0:
                total += shared
                if best is None or shared > _overlap(best.a, best.b, a, b) or (best.width == 0 and e.width):
                    best = e
    return best if total > most else None


def _side_edges(fills: list[Fill]) -> tuple[list[Edge], list[Edge]]:
    """The sides of colored areas as invisible lines."""
    across, down = [], []
    for f in fills:
        r = f.rect
        if r.width >= 6 and r.height >= 6:
            across += [Edge(r.y0, r.x0, r.x1), Edge(r.y1, r.x0, r.x1)]
            down += [Edge(r.x0, r.y0, r.y1), Edge(r.x1, r.y0, r.y1)]
    return across, down


def _grid(across: list[Edge], down: list[Edge], raw: RawPage) -> Table | None:
    xs = _cluster([v.pos for v in down] + [x for h in across if h.b - h.a > 6 for x in (h.a, h.b)], 3.5)
    ys = _cluster([h.pos for h in across] + [y for v in down if v.b - v.a > 6 for y in (v.a, v.b)], 3.5)
    if not 2 <= len(xs) <= MAX_COLUMNS or not 2 <= len(ys) <= MAX_ROWS:
        return None
    nx, ny = len(xs) - 1, len(ys) - 1
    parent = {(r, c): (r, c) for r in range(ny) for c in range(nx)}

    def root(k):
        while parent[k] != k:
            k = parent[k]
        return k

    for r in range(ny):
        for c in range(nx):
            if c + 1 < nx and _covers(down, xs[c + 1], ys[r], ys[r + 1]) is None:
                parent[root((r, c + 1))] = root((r, c))
            if r + 1 < ny and _covers(across, ys[r + 1], xs[c], xs[c + 1]) is None:
                parent[root((r + 1, c))] = root((r, c))
    groups: dict[tuple, list[tuple[int, int]]] = {}
    for k in parent:
        groups.setdefault(root(k), []).append(k)
    cells = []
    for members in groups.values():
        rows, cols = {r for r, _ in members}, {c for _, c in members}
        r0, r1, c0, c1 = min(rows), max(rows), min(cols), max(cols)
        if len(members) == (r1 - r0 + 1) * (c1 - c0 + 1):
            cells.append(Cell(r0, c0, r1 - r0 + 1, c1 - c0 + 1, pymupdf.Rect(xs[c0], ys[r0], xs[c1 + 1], ys[r1 + 1])))
        else:  # not a rectangle: one cell per row
            for r in rows:
                at = sorted(c for rr, c in members if rr == r)
                start = at[0]
                for c, after in zip(at, at[1:] + [None]):
                    if after != c + 1:
                        cells.append(Cell(r, start, 1, c - start + 1,
                                          pymupdf.Rect(xs[start], ys[r], xs[c + 1], ys[r + 1])))
                        start = after
    table = Table(pymupdf.Rect(xs[0], ys[0], xs[-1], ys[-1]), xs, ys, cells, page=raw.number)
    _set_borders(table, across, down)
    return table


def _set_borders(table: Table, across: list[Edge], down: list[Edge]) -> None:
    for c in table.cells:
        r = c.rect
        found = (_covers(across, r.y0, r.x0, r.x1), _covers(down, r.x0, r.y0, r.y1),
                 _covers(across, r.y1, r.x0, r.x1), _covers(down, r.x1, r.y0, r.y1))
        c.borders = [(e.width, e.color) if e is not None and e.width else None for e in found]


def _set_fills(table: Table, fills: list[Fill]) -> None:
    for c in table.cells:
        middle = pymupdf.Point((c.rect.x0 + c.rect.x1) / 2, (c.rect.y0 + c.rect.y1) / 2)
        for f in fills:
            shared = f.rect & c.rect
            if middle in f.rect and shared.width * shared.height > 0.6 * c.rect.width * c.rect.height:
                c.fill = f.color


def _spread(values: list[float]) -> float:
    return max(values) - min(values)


def _split_seg(seg: Seg, x: float) -> list[Seg]:
    """A piece of text that runs across a column border, cut between two words."""
    if not seg.x0 < x - 2 or not seg.x1 > x + 2:
        return [seg]
    at = next((i for i, b in enumerate(seg.bits) if i and b.gap and (b.x0 + b.x1) / 2 > x
               and (seg.bits[i - 1].x0 + seg.bits[i - 1].x1) / 2 < x), None)
    if at is None or seg.bits[at - 1].x1 > x + 1.5 or seg.bits[at].x0 < x - 1.5:
        return [seg]
    right = [replace(seg.bits[at], gap=False), *seg.bits[at + 1:]]
    return [Seg(seg.bits[:at], seg.base, seg.size), Seg(right, seg.base, seg.size)]


def _fill_cells(table: Table, segs: list[Seg], items: list) -> tuple[list[Seg], list]:
    """Put text and pictures into the cells they are drawn in. Returns what stays outside."""
    rest, others = [], []
    for seg in segs:
        middle = seg.base - 0.3 * seg.size
        row = [c for c in table.cells if c.rect.y0 - 1 <= middle < c.rect.y1 + 1]
        parts = [seg]
        for x in sorted({c.rect.x0 for c in row}):
            parts = [p for part in parts for p in _split_seg(part, x)]
        for part in parts:
            x = (part.x0 + part.x1) / 2
            cell = next((c for c in row if c.rect.x0 <= x < c.rect.x1 and c.rect.y0 <= middle < c.rect.y1), None) \
                or next((c for c in row if c.rect.x0 <= x < c.rect.x1), None)
            (cell.segs if cell else rest).append(part)
    for item in items:
        r = item.rect
        point = pymupdf.Point((r.x0 + r.x1) / 2, (r.y0 + r.y1) / 2)
        cell = next((c for c in table.cells if point in c.rect and r.width <= c.rect.width + 4
                     and r.height <= c.rect.height + 4), None)
        (cell.items if cell else others).append(item)
    return rest, others


def _unmerge(table: Table) -> None:
    """Cells without a line between them that still hold text column by column."""
    for cell in list(table.cells):
        if cell.cols == 1 or len(cell.segs) < 2 or cell.items:
            continue
        borders = table.xs[cell.col + 1:cell.col + cell.cols]
        cuts = [x for x in borders if any(s.x1 <= x + 1.5 for s in cell.segs) and any(s.x0 >= x - 1.5 for s in cell.segs)
                and not any(s.x0 < x - 1.5 and s.x1 > x + 1.5 for s in cell.segs)]
        if not cuts or not any(len(row) > 1 for row in _rows(cell.segs)):
            continue
        edges = [cell.rect.x0, *(x for x in borders if not any(s.x0 < x - 1.5 and s.x1 > x + 1.5 for s in cell.segs)),
                 cell.rect.x1]
        table.cells.remove(cell)
        for a, b in zip(edges, edges[1:]):
            col, end = table.xs.index(a), table.xs.index(b)
            part = Cell(cell.row, col, cell.rows, end - col, pymupdf.Rect(a, cell.rect.y0, b, cell.rect.y1),
                        [s for s in cell.segs if a <= (s.x0 + s.x1) / 2 < b], fill=cell.fill)
            part.borders = [cell.borders[0], cell.borders[1] if a == cell.rect.x0 else None, cell.borders[2],
                            cell.borders[3] if b == cell.rect.x1 else None]
            table.cells.append(part)


def _add_columns(table: Table) -> None:
    """Find columns that are only set apart by space, in a table whose rows are ruled or colored."""
    c = 0
    while c < len(table.xs) - 1 and len(table.xs) < MAX_COLUMNS:
        here = [cell for cell in table.cells if cell.col == c and cell.cols == 1 and cell.segs and not cell.items]
        rows = [row for cell in here for row in _rows(cell.segs)]
        several = [row for row in rows if len(row) > 1]
        strips = []
        if len(several) >= 2 and len(several) >= 0.5 * len(rows) and len(here) >= 2:
            size = statistics.median(s.size for row in several for s in row)
            strips = _gaps([(s.x0, s.x1) for row in several for s in row], max(0.6 * size, 4))
        if not strips:
            c += 1
            continue
        x = (strips[0][0] + strips[0][1]) / 2
        at = c + 1
        table.xs.insert(at, x)
        new = []
        for cell in table.cells:
            if cell.col >= at:
                cell.col += 1
            elif cell.col + cell.cols > c and (cell.col, cell.cols) != (c, 1):
                cell.cols += 1
            elif (cell.col, cell.cols) == (c, 1):
                if any(s.x0 < x - 1 and s.x1 > x + 1 for s in cell.segs) or cell.items:
                    cell.cols = 2
                    continue
                right = Cell(cell.row, at, cell.rows, 1, pymupdf.Rect(x, cell.rect.y0, cell.rect.x1, cell.rect.y1),
                             [s for s in cell.segs if s.x0 > x - 1], fill=cell.fill)
                right.borders = [cell.borders[0], None, cell.borders[2], cell.borders[3]]
                cell.segs = [s for s in cell.segs if s.x0 <= x - 1]
                cell.rect = pymupdf.Rect(cell.rect.x0, cell.rect.y0, x, cell.rect.y1)
                cell.borders = [*cell.borders[:3], None]
                new.append(right)
        table.cells += new
        c += 1


_VALUE = re.compile(r"^[^\w]*[\d.,:/%-]+[^\w]*(?:[A-Z₺$€£]{1,3})?$")


def _split_rows(table: Table) -> None:
    """Rows of a table that has only column lines: every value stands on the line its row starts with."""
    r = 0
    while r < len(table.ys) - 1 and len(table.ys) < MAX_ROWS:
        here = [c for c in table.cells if c.row == r and c.rows == 1]
        columns = [(c, _rows(c.segs)) for c in here if c.segs and not c.items]
        r += 1
        if len(columns) < 2 or any(c.row < r - 1 < c.row + c.rows - 1 for c in table.cells):
            continue
        # The column with values on most lines tells where rows start.
        data = [(c, rows) for c, rows in columns if len(rows) >= 3
                and sum(bool(_VALUE.match("".join(s.text for s in row))) for row in rows) >= 0.8 * len(rows)]
        if not data:
            continue
        starts = [row[0].base for row in max(data, key=lambda d: len(d[1]))[1]]
        size = columns[0][1][0][0].size
        others = [sum(any(abs(row[0].base - s) < 0.3 * size for row in rows) for s in starts) >= 0.8 * len(starts)
                  for _, rows in columns]
        if sum(others) < 2:
            continue
        cuts = []
        for above, below in zip(starts, starts[1:]):
            lines = sorted(s.base for c, _ in columns for s in c.segs if above + 0.3 * size < s.base < below - 0.3 * size)
            cuts.append(((lines[-1] if lines else above) + below - 0.55 * size) / 2)
        top = r - 1
        table.ys[top + 1:top + 1] = cuts
        added = len(cuts)
        new = []
        for cell in table.cells:
            if cell.row > top:
                cell.row += added
            elif cell in here:
                limits = [cell.rect.y0, *cuts, cell.rect.y1]
                parts = []
                for k, (a, b) in enumerate(zip(limits, limits[1:])):
                    part = Cell(top + k, cell.col, 1, cell.cols, pymupdf.Rect(cell.rect.x0, a, cell.rect.x1, b),
                                [s for s in cell.segs if a <= s.base - 0.3 * s.size < b], fill=cell.fill)
                    part.borders = [cell.borders[0] if k == 0 else None, cell.borders[1],
                                    cell.borders[2] if k == added else None, cell.borders[3]]
                    parts.append(part)
                new.append((cell, parts))
        for cell, parts in new:
            table.cells.remove(cell)
            table.cells += parts
        r = top + added + 1


def _drop_empty_lines(table: Table) -> None:
    """Rows and columns that exist only because of double lines or a frame around the table."""
    for axis in ("row", "col"):
        lines, span = (table.ys, "rows") if axis == "row" else (table.xs, "cols")
        i = 0
        while i < len(lines) - 1 and len(lines) > 2:
            if lines[i + 1] - lines[i] >= 6 or any(getattr(c, axis) == i and getattr(c, span) == 1 and (c.segs or c.items)
                                                   for c in table.cells):
                i += 1
                continue
            keep = []
            for c in table.cells:
                at, n = getattr(c, axis), getattr(c, span)
                if at <= i < at + n:
                    if n == 1:
                        continue
                    setattr(c, span, n - 1)
                elif at > i:
                    setattr(c, axis, at - 1)
                keep.append(c)
            table.cells = keep
            del lines[i + 1 if i + 1 < len(lines) - 1 else i]


def _is_table(table: Table, raw: RawPage) -> bool:
    if table.rect.width < 15 or table.rect.height < 7:
        return False
    if len(table.cells) == 1:
        box = table.rect
        part = box.width * box.height / (raw.width * raw.height)
        only = table.cells[0]
        if box.x0 < 3 or box.x1 > raw.width - 3 or box.y1 > raw.height - 3:
            return False  # a colored band across the page
        if not only.segs and not only.items:  # an empty box to write in
            return all(only.borders) and part < 0.15 and box.height > 11 and box.width > 20
        return part < 0.45
    with_text = sum(bool(c.segs or c.items) for c in table.cells)
    return with_text >= 0.2 * len(table.cells) and with_text >= 1


def _rails(across: list[Edge], raw: RawPage) -> list[Edge]:
    """Sides for tables that only have lines between their rows, so that the lines are seen as one table."""
    groups: list[list[Edge]] = []
    for e in sorted((e for e in across if e.b - e.a > 80), key=lambda e: e.pos):
        group = next((g for g in groups if abs(g[-1].a - e.a) < 4 and abs(g[-1].b - e.b) < 4), None)
        if group is None:
            groups.append([e])
        elif e.pos - group[-1].pos > 4:
            group.append(e)
    sides = []
    for group in groups:
        run: list[Edge] = [group[0]]
        for e in [*group[1:], None]:
            rows = [] if e is None else _rows([s for s in raw.segs if run[-1].pos < s.base - 0.3 * s.size < e.pos
                                               and e.a - 3 < s.x0 and s.x1 < e.b + 3])
            if rows and len(rows) <= 6 and any(len(row) > 1 for row in rows):
                run.append(e)
                continue
            if len(run) > 3:
                sides += [Edge(x, run[0].pos, run[-1].pos) for x in (run[0].a, run[0].b)]
            run = [e]
    return sides


def _ruled_tables(raw: RawPage) -> tuple[list[Table], list[Seg], list]:
    """The tables and boxes of a page; removes their lines, text and pictures from what is left."""
    extra_across, extra_down = _side_edges(raw.fills)
    across = raw.across + extra_across
    down = raw.down + extra_down + _rails(across, raw)
    if not across or not down or len(across) * len(down) > 4_000_000:
        return [], raw.segs, list(raw.pictures)
    grids: list[Table] = []
    used: set[int] = set()
    segs, items = raw.segs, list(raw.pictures)
    for h, v in _components(across, down):
        if len(h) < 2 and sum(e.b - e.a > 6 for e in v) < 2:
            continue
        tall = merge([e for e in v if e.b - e.a > THIN or len(h) > 2], 1.5, 3)
        table = _grid(merge(h, 1.5, 3), tall, raw)
        if table is None:
            continue
        table.across, table.down = h, v
        grids.append(table)
    grids.sort(key=lambda t: t.rect.width * t.rect.height)  # inner tables first
    found: list[Table] = []
    for table in grids:
        inside = [s for s in segs if _inside(s, table.rect)]
        _set_fills(table, raw.fills)
        rest, others = _fill_cells(table, inside, [*items, *found])
        if not _is_table(table, raw):
            continue
        kept = {id(s) for s in inside}
        segs = [s for s in segs if id(s) not in kept] + rest
        nested = [t for t in found if any(t is i for c in table.cells for i in c.items)]
        found = [t for t in found if not any(t is n for n in nested)]
        items = [i for i in items if any(i is o for o in others)]
        used |= {id(e) for e in table.across + table.down}
        _unmerge(table)
        _add_columns(table)
        _unmerge(table)
        _split_rows(table)
        _drop_empty_lines(table)
        table.cells.sort(key=lambda c: (c.row, c.col))
        found.append(table)
    areas = [t.rect + (-1, -1, 1, 1) for t in found]
    raw.fills = [f for f in raw.fills if not any(_within(f.rect, a) for a in areas)]
    raw.across = [e for e in raw.across if id(e) not in used]
    raw.down = [e for e in raw.down if id(e) not in used]
    return found, segs, items


def _inside(seg: Seg, rect: pymupdf.Rect) -> bool:
    middle = seg.base - 0.3 * seg.size
    return rect.y0 - 1 <= middle <= rect.y1 + 1 and _overlap(seg.x0, seg.x1, rect.x0, rect.x1) > 0.5 * (seg.x1 - seg.x0)


def _within(rect: pymupdf.Rect, area: pymupdf.Rect) -> bool:
    x, y = (rect.x0 + rect.x1) / 2, (rect.y0 + rect.y1) / 2
    return area.x0 <= x <= area.x1 and area.y0 <= y <= area.y1


# ---- tables without lines ----------------------------------------------------------------------------------

def _spans(row: list[Seg]) -> list[tuple[float, float]]:
    return [(s.marker_x if s.marker else s.x0, s.x1) for s in row]


def _aligned(cells: list[tuple[float, float]]) -> bool:
    """The cells of a column share their left side, right side or middle."""
    for values in ([a for a, _ in cells], [b for _, b in cells], [(a + b) / 2 for a, b in cells]):
        middle = statistics.median(values)
        if sum(abs(v - middle) <= 2.5 for v in values) >= 0.7 * len(values):
            return True
    return False


def _open_table(rows: list[list[Seg]], start: int, page: int) -> tuple[int, Table] | None:
    """A table set apart only by space that begins at row `start`: (row after it, table)."""
    size = statistics.median(s.size for s in rows[start])
    least = max(0.45 * size, 4)
    strips = _gaps(_spans(rows[start]), least)
    if not strips:
        return None
    members, crossing = [start], []
    last_several, at = start, start + 1
    while at < len(rows):
        row, before = rows[at], rows[at - 1]
        step = row[0].base - before[0].base
        if step > max(2.6 * size, 24) or abs(row[0].size - size) > 0.35 * size:
            break
        spans = _spans(row)
        if len(row) > 1:
            left = _common(strips, spans, least)
            if len(left) >= max(1, 0.6 * min(len(strips), len(row) - 1)) and (len(left) == len(strips) or len(members) < 3
                                                                               or len(left) >= 2):
                strips = left
                members.append(at)
            elif len(members) >= 3 and len(crossing) < 1 + len(members) // 4 and _common(strips, spans, 2):
                crossing.append(at)  # a total under several columns, for example
            else:
                break
            last_several = at
        else:
            a, b = spans[0]
            if step > 1.7 * size or len(_common(strips, spans, least)) < len(strips) or at - last_several > 3:
                break
        at += 1
    end = last_several + 1
    several = [rows[i] for i in members]
    columns = len(strips) + 1
    if len(several) < (3 if columns < 4 else 2):
        return None
    left = min(a for i in range(start, end) for a, _ in _spans(rows[i]))
    right = max(b for i in range(start, end) for _, b in _spans(rows[i]))
    # Close to the text on the left of numbers, close to the text on the right of words.
    xs = [left - 2.7, *(max(b - 2.7, (a + b) / 2) for a, b in strips), right + 2.7]
    held: list[list[tuple[float, float]]] = [[] for _ in range(columns)]
    texts: list[list[str]] = [[] for _ in range(columns)]
    for row in several:
        for seg, (a, b) in zip(row, _spans(row)):
            c = max(0, min(sum(x <= (a + b) / 2 for x in xs) - 1, columns - 1))
            held[c].append((a, b))
            texts[c].append(seg.text)
    if any(len(h) < 0.3 * len(several) for h in held):
        return None
    if sum(_aligned(h) for h in held) < columns - (columns > 3):
        return None
    long = [statistics.median(len(t) for t in column) > 38 for column in texts]
    data = [sum(bool(_VALUE.match(t)) for t in column) >= 0.6 * len(column) for column in texts]
    if sum(long) > 1 or (columns == 2 and any(long) and not any(data)):
        return None
    if columns == 2 and not any(data) and not all(t.endswith(":") for t in texts[0]) \
            and statistics.median(len(t) for column in texts for t in column) > 24:
        return None

    # Lines that belong to the row above: only some columns, close below it.
    starts = [start]
    bases = [rows[i][0].base for i in range(start, end)]
    first_column = [any((a + b) / 2 < xs[1] for a, b in _spans(rows[i])) for i in range(start, end)]
    steps = [b - a for a, b in zip(bases, bases[1:])]
    normal = statistics.median(steps) if steps else 0
    for i in range(start + 1, end):
        step = rows[i][0].base - rows[i - 1][0].base
        if step <= 1.35 * size and (len(rows[i]) == 1 or not first_column[i - start]) and (
                len(rows[i]) == 1 or step < 0.9 * normal):
            continue
        starts.append(i)
    ends = [*starts[1:], end]
    tops = [min(s.y0 for s in rows[i]) for i in starts]
    bottoms = [max(s.y1 for i in range(a, b) for s in rows[i]) for a, b in zip(starts, ends)]
    ys = [tops[0] - 1, *((b + t) / 2 for b, t in zip(bottoms, tops[1:])), bottoms[-1] + 1]
    cells = []
    for r, (a, b) in enumerate(zip(starts, ends)):
        taken: list[Cell] = []
        for i in range(a, b):
            for seg, (x0, x1) in zip(rows[i], _spans(rows[i])):
                c0 = max(0, min(sum(x <= x0 + 3 for x in xs) - 1, columns - 1))
                c1 = max(c0, min(sum(x < x1 - 3 for x in xs) - 1, columns - 1))
                cell = next((c for c in taken if c.col <= c1 and c0 < c.col + c.cols), None)
                if cell is None:
                    cell = Cell(r, c0, 1, c1 - c0 + 1, pymupdf.Rect())
                    taken.append(cell)
                elif not (cell.col <= c0 and c1 < cell.col + cell.cols):
                    low, high = min(cell.col, c0), max(cell.col + cell.cols, c1 + 1)
                    for other in [o for o in taken if o is not cell and o.col < high and low < o.col + o.cols]:
                        low, high = min(low, other.col), max(high, other.col + other.cols)
                        cell.segs += other.segs
                        taken.remove(other)
                    cell.col, cell.cols = low, high - low
                cell.segs.append(seg)
        for c in range(columns):
            if not any(o.col <= c < o.col + o.cols for o in taken):
                taken.append(Cell(r, c, 1, 1, pymupdf.Rect()))
        for cell in taken:
            cell.rect = pymupdf.Rect(xs[cell.col], ys[r], xs[cell.col + cell.cols], ys[r + 1])
        cells += sorted(taken, key=lambda c: c.col)
    return end, Table(pymupdf.Rect(xs[0], ys[0], xs[-1], ys[-1]), xs, ys, cells, ruled=False, pad=2.7, page=page)


# ---- paragraphs ----------------------------------------------------------------------------------------------

class _Words:
    """Words of the document that are written with a hyphen, to keep it when one falls at a line end."""

    def __init__(self, raws: list[RawPage]):
        self.hyphened: set[str] = set()
        for raw in raws:
            for seg in raw.segs:
                for word in seg.text.split():
                    if "-" in word[1:-1]:
                        self.hyphened.add(word.strip(".,;:!?()\"'“”").lower())

    def keeps(self, before: str, after: str) -> bool:
        """The hyphen between two halves belongs to the word."""
        if len(before) < 2 or before[-1:].isdigit():
            return True
        return any(w.startswith(f"{before}-{after}".lower()[:len(before) + 4]) for w in self.hyphened)


def _first_word_width(seg: Seg) -> float:
    end = next((b.x0 for i, b in enumerate(seg.bits) if i and b.gap), None)
    return (end if end is not None else seg.x1) - seg.x0


def _add_line(runs: list[tuple[str, Style]], seg: Seg, words: _Words, glue: str = " ") -> None:
    """Append a line to the text of a paragraph."""
    for i, bit in enumerate(seg.bits):
        lead = " " if bit.gap and i else ""
        if i == 0 and runs:
            text, style = runs[-1]
            before = re.split(r"\s", text)[-1]
            if glue == " " and text.endswith("\u00ad"):
                runs[-1] = (text[:-1], style)
            elif glue == " " and re.search(r"\w[-‐]$", before) and bit.text[:1].islower():
                if not words.keeps(before[:-1], bit.text):
                    runs[-1] = (text[:-1], style)
            else:
                lead = glue
        if runs and runs[-1][1] == bit.style:
            runs[-1] = (runs[-1][0] + lead + bit.text, bit.style)
        elif lead and runs:
            same = replace(runs[-1][1], underline=False, strike=False, back=None, link="", rise=0)
            plain = runs[-1][1] if runs[-1][1].underline == bit.style.underline and runs[-1][1].link == bit.style.link \
                and runs[-1][1].back == bit.style.back and not runs[-1][1].rise else None
            if plain:
                runs[-1] = (runs[-1][0] + lead, plain)
            else:
                runs.append((lead, same))
            runs.append((bit.text, bit.style))
        else:
            runs.append((lead + bit.text, bit.style))


def _pitch(rows: list[list[Seg]]) -> float | None:
    """The usual line distance of a column of text."""
    steps = sorted(b[0].base - a[0].base for a, b in zip(rows, rows[1:])
                   if abs(a[0].size - b[0].size) < 0.1 * a[0].size and b[0].base - a[0].base < 2.3 * a[0].size)
    if not steps:
        return None
    for i, step in enumerate(steps):
        near = sum(step <= s <= step * 1.06 + 0.3 for s in steps[i:])
        if near >= max(1, 0.2 * len(steps)):
            return statistics.median(s for s in steps if step <= s <= step * 1.06 + 0.3)
    return steps[0]


def _paragraphs(rows: list[list[Seg]], x0: float, x1: float, words: _Words, cell: bool = False) -> list[Para]:
    """Lines of one column joined to paragraphs."""
    if not rows:
        return []
    pitch = _pitch(rows)
    ends = [row[-1].x1 for row in rows if len(row) == 1]
    limit, widest = x1, max(ends, default=x1)
    if not cell and len(ends) >= 4:
        most = max(ends)
        if sum(abs(e - most) < 1.5 for e in ends) >= 3:  # justified text shows where the column ends
            limit = most
    groups: list[list[Seg]] = []
    out: list[Para | list[Seg]] = []
    for row in rows:
        if len(row) > 1:
            out.append(_tabbed(row, x0, x1, words))
            groups = []
            continue
        seg = row[0]
        if groups and _goes_on(groups[-1], seg, limit, widest, pitch):
            groups[-1].append(seg)
        else:
            groups.append([seg])
            out.append(groups[-1])
    paras = [_paragraph(p, x0, x1, limit, words, cell) if isinstance(p, list) else p for p in out]
    _line_up(paras, x0, x1)
    indents = {round(p.first) for p in paras if p.lines > 1 and p.first > 3 and not p.marker}
    for p in paras:
        if p.lines == 1 and p.align == "left" and not p.marker and any(abs(p.left - i) < 1.5 for i in indents):
            p.first, p.left = p.left, 0.0
    return paras


def _line_up(paras: list[Para], x0: float, x1: float) -> None:
    """Short lines below each other that share their middle or right side, such as a name and a title under a letter."""
    for a, b in zip(paras, paras[1:]):
        if all(p.lines == 1 and not p.marker and not p.tabs and p.rect.x0 - x0 > 2 * p.size and abs(x1 - p.rect.x1) < 3
               for p in (a, b)) and abs(a.rect.x0 - b.rect.x0) > 5 and b.base0 - a.base1 < 8 * a.size:
            for p in (a, b):
                p.align, p.left, p.right = "right", 0.0, 0.0
    at = 0
    while at < len(paras):
        end = at + 1
        first = paras[at]
        middle = (first.rect.x0 + first.rect.x1) / 2
        while end < len(paras) and paras[end].base0 - paras[end - 1].base1 < 2.6 * first.size \
                and abs((paras[end].rect.x0 + paras[end].rect.x1) / 2 - middle) < 1.2:
            end += 1
        block = paras[at:end]
        if len(block) > 1 and all(p.lines == 1 and p.align == "left" and p.left > 2 * p.size and not p.marker
                                  and not p.tabs for p in block) and _spread([p.left for p in block]) > 1.2:
            off = 2 * middle - x0 - x1
            for p in block:
                p.align, p.left, p.right = "center", max(off, 0), max(-off, 0)
        at = end


def _goes_on(group: list[Seg], seg: Seg, limit: float, widest: float, pitch: float | None) -> bool:
    """`seg` is the next line of the paragraph."""
    last = group[-1]
    step = seg.base - last.base
    if _LEADERS.match(last.text) or _LEADERS.match(seg.text):
        return False
    if seg.marker or abs(seg.size - last.size) > 0.12 * last.size or step > 2.3 * seg.size or step < 0.5 * seg.size:
        return False
    own = (last.base - group[0].base) / (len(group) - 1) if len(group) > 1 else pitch
    if own is not None and step > 1.18 * min(own, pitch or own) + 0.4:
        return False
    if re.search(r"[^\W\d_][-‐]$", last.text) and seg.text[:1].islower():
        return True
    reach = last.x1 + 0.2 * seg.size + _first_word_width(seg)
    if reach < limit - 0.3 * seg.size and not last.text.endswith("\u00ad"):
        # The first word would have fitted on the line above; some programs keep further away from the side, though.
        if reach < widest or len(last.text) < 50 or re.search(r"[.:;!?]$", last.text):
            return False
    if last.bold and len(group) == 1 and not seg.bold and all(b.style.bold for b in last.bits) \
            and not seg.bits[0].style.bold and last.x1 < limit - 2 * seg.size:
        return False
    left = min(s.x0 for s in group[1:]) if len(group) > 1 else None
    if left is not None and seg.x0 > left + 0.9 * seg.size and abs((seg.x0 + seg.x1) - (last.x0 + last.x1)) > seg.size:
        return False  # indented: a new paragraph
    return True


def _paragraph(segs: list[Seg], x0: float, x1: float, limit: float, words: _Words, cell: bool) -> Para:
    first = segs[0]
    size = statistics.median(s.size for s in segs)
    runs: list[tuple[str, Style]] = []
    for seg in segs:
        _add_line(runs, seg, words)
    rect = pymupdf.Rect(segs[0].rect)
    for s in segs[1:]:
        rect |= s.rect
    para = Para(runs, rect, first.base, segs[-1].base, size, len(segs), marker=first.marker,
                marker_style=first.marker_style)
    if len(segs) > 1:
        para.pitch = (segs[-1].base - first.base) / (len(segs) - 1)
    para.full = segs[-1].x1 > limit - 1.2 * size or segs[-1].x1 + 4 * size > limit and len(segs) > 1 and \
        segs[-1].x1 > limit - 5 * size and not re.search(r"[.:!?…]$", segs[-1].text)
    starts, stops = [s.x0 for s in segs], [s.x1 for s in segs]
    middles = [(a + b) / 2 for a, b in zip(starts, stops)]
    tolerance = max(1.5, 0.15 * size)
    width = x1 - x0
    if first.marker:
        inner = min(starts[1:], default=first.x0)
        hanging = inner > first.marker_x + 0.6 * size
        para.left = (inner if hanging else first.marker_x) - x0
        para.first = first.marker_x - x0 - para.left
        if len(segs) == 1:
            para.left, para.first = first.x0 - x0, first.marker_x - first.x0
        elif not hanging:
            para.left = inner - x0
            para.first = first.marker_x - inner
        if len(segs) > 1 and _spread(stops[:-1]) <= tolerance and (len(segs) > 2 or abs(stops[0] - limit) < 1):
            para.align = "justify"
        para.number = _number(first.marker)
        return para
    left, right = min(starts) - x0, x1 - max(stops)
    if len(segs) == 1:
        middle = abs(left - right) / 2
        if left > (3 if cell else 1.2 * size) and middle < (2.5 if cell else max(3, 0.012 * width)):
            para.align = "center"
            return para
        if left > (4 if cell else 0.35 * width) and right < 3 and left > right + 3:
            para.align = "right"
            return para
        para.left = left if left > 1 else 0.0
        return para
    if _spread(starts[1:]) <= tolerance and abs(starts[0] - starts[1]) < 8 * size:
        steady = _spread(stops[:-1]) <= tolerance
        para.align = "justify" if steady and (len(segs) > 2 or abs(stops[0] - limit) < 1) else "left"
        in_middle = left > (3 if cell else 1.2 * size) and abs(left - right) < (5 if cell else 0.024 * width)
        if _spread(middles) <= tolerance and (_spread(starts) > tolerance or in_middle):
            para.align = "center"
        else:
            para.left = max(starts[1] - x0, 0) if abs(starts[1] - x0) > 1 else 0.0
            para.first = starts[0] - starts[1] if abs(starts[0] - starts[1]) > tolerance else 0.0
            if para.align == "justify" and x1 - max(stops) > 2 * size:
                para.right = x1 - max(stops)
            return para
    if _spread(middles) <= tolerance:
        para.align = "center"
        off = (middles[0] - (x0 + x1) / 2) * 2
        if abs(off) > 6:
            para.left, para.right = max(off, 0), max(-off, 0)
    elif _spread(stops) <= tolerance:
        para.align = "right"
        para.right = right if right > 3 else 0.0
    else:
        para.left = left if left > 1 else 0.0
    return para


def _tabbed(row: list[Seg], x0: float, x1: float, words: _Words) -> Para:
    """A line of several pieces, kept apart with tab stops."""
    runs: list[tuple[str, Style]] = []
    rect = pymupdf.Rect(row[0].rect)
    para = Para(runs, rect, row[0].base, row[0].base, max(s.size for s in row))
    para.left = max(row[0].x0 - x0, 0)
    if para.left < 1:
        para.left = 0.0
    for i, seg in enumerate(row):
        if i:
            last = i == len(row) - 1
            ends = last and abs(x1 - seg.x1) < 3
            para.tabs.append((seg.x1 - x0, "right", False) if ends else (seg.x0 - x0, "left", False))
        _add_line(runs, seg, words, "\t")
        para.rect |= seg.rect
    if row[0].marker:
        para.marker, para.marker_style, para.number = row[0].marker, row[0].marker_style, _number(row[0].marker)
        para.first = row[0].marker_x - row[0].x0
    return para


def _take_leaders(para: Para, x0: float) -> None:
    """"Title ........ 12" becomes a title, a tab with dots and the page number."""
    if "." not in para.text and "…" not in para.text or para.lines > 1:
        return
    text = para.text.replace("\t", " ")
    m = _LEADERS.match(text)
    if not m or not m.group(1).strip():
        return
    style = para.runs[0][1]
    para.runs = [(m.group(1).strip(), style), ("\t" + m.group(2), para.runs[-1][1])]
    para.tabs = [(para.rect.x1 - x0, "right", True)]
    para.align, para.full = "left", False
    _put_back(para)


# ---- reading order ---------------------------------------------------------------------------------------------

@dataclass
class _Slab:
    """Things that stand at the same height."""
    items: list
    y0: float
    y1: float

    @property
    def spans(self) -> list[tuple[float, float]]:
        return [(i.rect.x0, i.rect.x1) for i in self.items]


def _slabs(items: list) -> list[_Slab]:
    out: list[_Slab] = []
    for item in sorted(items, key=lambda i: i.rect.y0):
        r = item.rect
        if out and out[-1].y1 - r.y0 > 0.3 * min(r.height, out[-1].y1 - out[-1].y0):
            out[-1].items.append(item)
            out[-1].y1 = max(out[-1].y1, r.y1)
        else:
            out.append(_Slab([item], r.y0, r.y1))
    return out


def _sides(items: list, strips: list[tuple[float, float]]) -> list[list]:
    cuts = [(a + b) / 2 for a, b in strips]
    sides: list[list] = [[] for _ in range(len(cuts) + 1)]
    for item in items:
        x = (item.rect.x0 + item.rect.x1) / 2
        sides[sum(c < x for c in cuts)].append(item)
    return sides


def _is_prose(items: list) -> bool:
    rows = _rejoin(_rows([i for i in items if isinstance(i, Seg)]))
    if len(rows) < 2:
        return False
    x0, x1 = min(row[0].x0 for row in rows), max(row[-1].x1 for row in rows)
    widths = [max(s.x1 - s.x0 for s in row) for row in rows]
    letters = [max(len(s.text) for s in row) for row in rows]
    if len(rows) < 4:  # the first lines of columns that go on on the next page
        return min(letters) > 28 and min(widths) > 0.8 * (x1 - x0)
    return statistics.median(widths) > 0.6 * (x1 - x0) and statistics.median(letters) >= 18


class _Reader:
    """Puts the pieces of one page in order."""

    def __init__(self, page: int, words: _Words):
        self.page, self.words = page, words

    def bands(self, items: list, x0: float, x1: float) -> list[Band]:
        """The page as parts with one or more columns."""
        out: list[Band] = []
        plain: list = []

        def flush():
            if plain:
                blocks = self.blocks(self._with_tables(plain), x0, x1)
                out.append(Band([blocks], [(x0, x1)], min(i.rect.y0 for i in plain), max(i.rect.y1 for i in plain)))
                plain.clear()

        for part in self._parts(items, top=True):
            if isinstance(part, list):
                plain += part
                continue
            strips, sides = part.strips, part.sides
            edges = []
            for k, side in enumerate(sides):
                edges.append((x0 if k == 0 else min(i.rect.x0 for i in side),
                              max(x1, max(i.rect.x1 for i in side)) if k == len(strips) else max(i.rect.x1 for i in side)))
            flush()
            out.append(Band([self.blocks(self._with_tables(s), a, b) for s, (a, b) in zip(sides, edges)], edges,
                            min(i.rect.y0 for s in sides for i in s), max(i.rect.y1 for s in sides for i in s)))
        flush()
        return out

    def blocks(self, items: list, x0: float, x1: float, cell: bool = False, depth: int = 0) -> list:
        """One column from top to bottom, as paragraphs, tables, pictures and lines."""
        if cell:
            items = self._with_tables(items, few=True) if depth < 1 else items
        out: list = []
        run: list[Seg] = []

        def flush():
            if run:
                rows = _rejoin(_rows(run))
                _take_markers(rows)
                _split_numbers(rows)
                paras = _paragraphs(rows, x0, x1, self.words, cell)
                for p in paras:
                    _take_leaders(p, x0)
                out.extend(paras)
                run.clear()

        for part in self._parts(items) if depth < 2 else [items]:
            if not isinstance(part, list):
                flush()
                out.append(self._side_by_side(part, x0, x1, depth))
                continue
            for item in sorted(part, key=lambda i: i.base - 0.5 * i.size if isinstance(i, Seg) else i.rect.y0):
                if isinstance(item, Seg):
                    run.append(item)
                    continue
                flush()
                if isinstance(item, Edge):
                    item = Rule(pymupdf.Rect(item.a, item.pos, item.b, item.pos), max(item.a - x0, 0),
                                max(x1 - item.b, 0), item.width, item.color)
                elif isinstance(item, _RuleItem):
                    e = item.edge
                    item = Rule(item.rect, max(e.a - x0, 0), max(x1 - e.b, 0), e.width, e.color)
                elif isinstance(item, Table):
                    self.finish(item, depth + 1)
                out.append(item)
        flush()
        return out

    def _with_tables(self, items: list, few: bool = False) -> list:
        """Text that is lined up in columns becomes a table."""
        segs = [i for i in items if isinstance(i, Seg)]
        if len(segs) < 6:
            return items
        others = [i for i in items if not isinstance(i, Seg)]
        rows = _rejoin(_rows(segs))
        _take_markers(rows)
        _split_numbers(rows)
        kept: list[Seg] = []
        at = 0
        while at < len(rows):
            found = _open_table(rows, at, self.page) if len(rows[at]) > 1 else None
            if found and any(_overlap(o.rect.y0, o.rect.y1, found[1].rect.y0, found[1].rect.y1) > 4
                             and _overlap(o.rect.x0, o.rect.x1, found[1].rect.x0, found[1].rect.x1) > 4
                             for o in others if not isinstance(o, _RuleItem)):
                found = None
            if found:
                at, table = found
                others = [o for o in others if not (isinstance(o, _RuleItem) and self._take_rule(table, o.edge))]
                others.append(table)
            else:
                kept += rows[at]
                at += 1
        return kept + others

    @staticmethod
    def _take_rule(table: Table, edge: Edge) -> bool:
        """A line between two rows of a table that has no other lines."""
        if edge.b - edge.a < 0.5 * table.rect.width or not table.ys[0] - 6 <= edge.pos <= table.ys[-1] + 6:
            return False
        at = min(range(len(table.ys)), key=lambda i: abs(table.ys[i] - edge.pos))
        table.ys[at] = edge.pos
        for c in table.cells:
            if c.row == at:
                c.borders[0] = (edge.width, edge.color)
                c.rect.y0 = edge.pos
            if c.row + c.rows == at:
                c.borders[2] = (edge.width, edge.color)
                c.rect.y1 = edge.pos
        table.rect = pymupdf.Rect(table.xs[0], table.ys[0], table.xs[-1], table.ys[-1])
        return True

    @dataclass
    class _Split:
        strips: list[tuple[float, float]]
        sides: list[list]
        rows: list[list[list]] | None = None  # the sides of each row, if left and right belong together line by line

    def _parts(self, items: list, top: bool = False) -> list:
        """Lists of items to read from top to bottom, and `_Split`s: parts that stand side by side.

        For the whole page (`top`) only columns of running text count; the rest is looked at again later.
        """
        slabs = _slabs(items)
        sizes = [i.size for i in items if isinstance(i, Seg)]
        size = statistics.median(sizes) if sizes else 10
        least = max(9, 0.9 * size)
        out: list = []
        plain: list[_Slab] = []
        at = 0
        while at < len(slabs):
            strips = _gaps(slabs[at].spans, least)
            if not strips:
                plain.append(slabs[at])
                at += 1
                continue
            end = at + 1
            while end < len(slabs) and slabs[end].y0 - slabs[end - 1].y1 < 3.5 * size:
                left = _common(strips, slabs[end].spans, least)
                if not left:
                    break
                strips = left
                end += 1
            part = self._split(slabs, plain, at, end, strips, size, top)
            if part is None:
                plain.append(slabs[at])
                at += 1
                continue
            split, end = part
            if plain:
                out.append([i for s in plain for i in s.items])
                plain = []
            out.append(split)
            at = end
        if plain:
            out.append([i for s in plain for i in s.items])
        return out

    def _split(self, slabs, plain, start, end, strips, size, top):
        def one_sided(slab: _Slab) -> bool:
            return sum(bool(s) for s in _sides(slab.items, strips)) == 1

        # What follows below one side only belongs to it if it comes right after.
        last = max(i for i in range(start, end) if not one_sided(slabs[i]))
        tight = 1.6 * size if top else 0.75 * size
        while last + 1 < end and slabs[last + 1].y0 - slabs[last].y1 < tight:
            last += 1
        end = last + 1
        first = start
        while plain and one_sided(plain[-1]) and slabs[first].y0 - plain[-1].y1 < 0.6 * size \
                and all(abs(getattr(i, "size", size) - size) < 0.1 * size for i in plain[-1].items):
            first -= 1
            plain.pop()
        members = [i for s in slabs[first:end] for i in s.items]
        sides = _sides(members, strips)
        if any(not s for s in sides):
            plain += slabs[first:start]
            return None
        prose = [_is_prose(s) for s in sides]
        if top:
            height = max(i.rect.y1 for i in members) - min(i.rect.y0 for i in members)
            if sum(prose) >= 2 and min(b - a for a, b in strips) > 9:
                return self._Split(strips, sides), end
            plain += slabs[first:start]
            return None
        lines = max(len(_rows([i for i in s if isinstance(i, Seg)])) for s in sides)
        only_text = all(isinstance(i, Seg) for i in members)
        paired = only_text and all(len(_rows([i for i in s.items if isinstance(i, Seg)])) == 1 for s in slabs[first:end])
        if only_text and (lines < 2 or (paired and end - first < 3 and not any(prose))):
            plain += slabs[first:start]
            return None  # a line or two with tabs says it better than a table
        rows = [_sides(s.items, strips) for s in slabs[first:end]]
        labels = [i for i in sides[0] if isinstance(i, Seg)]
        together = len(rows) > 1 and all(all(row) for row in rows) and (
            all(any(not isinstance(i, Seg) for side in row[1:] for i in side) for row in rows)
            or len(labels) == len(rows) and all(s.text.endswith(":") for s in labels))
        return self._Split(strips, sides, rows if together else None), end

    def _side_by_side(self, split, x0: float, x1: float, depth: int) -> Table:
        """Blocks beside each other as the cells of a table without lines."""
        xs = [x0]
        for (a, b), side in zip(split.strips, split.sides[1:]):
            starts = [i.rect.x0 for i in side]
            edge = min(starts)
            steady = sum(abs(s - edge) < 2 for s in starts) >= 0.6 * len(starts)
            xs.append(max(edge - 0.5, a + 1) if steady else (a + b) / 2)
        xs.append(max(x1, max(i.rect.x1 for i in split.sides[-1])))
        members = [i for s in split.sides for i in s]
        y0, y1 = min(i.rect.y0 for i in members), max(i.rect.y1 for i in members)
        cells, ys = [], [y0]
        rows = split.rows or [split.sides]
        for r, row in enumerate(rows):
            bottom = y1 if r == len(rows) - 1 else min(i.rect.y0 for side in rows[r + 1] for i in side)
            for k, side in enumerate(row):
                cell = Cell(r, k, 1, 1, pymupdf.Rect(xs[k], ys[-1], xs[k + 1], bottom))
                limit = max(i.rect.x1 for i in side)
                cell.blocks = self.blocks(side, xs[k], max(xs[k + 1] - (3 if k < len(xs) - 2 else 0), limit),
                                          depth=depth + 1)
                cells.append(cell)
            ys.append(bottom)
        return Table(pymupdf.Rect(x0, y0, xs[-1], y1), xs, ys, cells, ruled=False, layout=True, pad=0, page=self.page)

    def finish(self, table: Table, depth: int = 0) -> None:
        """Turn the text of the cells into paragraphs."""
        offsets = [min(s.x0 for s in c.segs) - c.rect.x0 for c in table.cells if c.segs]
        if table.ruled and offsets:
            table.pad = min(max(min(offsets), 1.5), 5.4)
        for c in table.cells:
            c.blocks = self.blocks([*c.segs, *c.items], c.rect.x0 + table.pad, c.rect.x1 - table.pad, True, depth)
            paras = [b for b in c.blocks if isinstance(b, Para)]
            if c.segs and table.ruled:
                above = min(s.y0 for s in c.segs) - c.rect.y0
                below = c.rect.y1 - max(s.y1 for s in c.segs)
                size = c.segs[0].size
                if above > below + 0.5 * size and above > 0.8 * size:
                    c.valign = "bottom" if below < 0.6 * size else "center"
                elif abs(above - below) <= 0.5 * size and above > 0.6 * size:
                    c.valign = "center"
            for p in paras:
                if p.heading:
                    p.heading = 0
        _agree(table)


def _agree(table: Table) -> None:
    """The cells of a column that could be read either way follow the others."""
    aligned: dict[int, tuple[str, float, float]] = {}
    for col in range(len(table.xs) - 1):
        paras = [(c, p) for c in table.cells if c.col == col and c.cols == 1 for p in c.blocks
                 if isinstance(p, Para) and p.lines == 1 and not p.marker]
        if len(paras) < 3:
            continue
        x0, x1, pad = table.xs[col], table.xs[col + 1], table.pad
        off = 0.0
        if not table.ruled:  # there the borders of a column are only guessed: go by its text
            text0, text1 = min(p.rect.x0 for _, p in paras), max(p.rect.x1 for _, p in paras)
            off = text0 + text1 - x0 - x1
            x0, x1, pad = text0, text1, 0
        fits = {"left": [p.rect.x0 - x0 < pad + 2 for _, p in paras],
                "right": [x1 - p.rect.x1 < pad + 2.5 for _, p in paras],
                "center": [abs(p.rect.x0 - x0 - x1 + p.rect.x1) < 4 for _, p in paras]}
        rights = _spread(sorted(p.rect.x1 for _, p in paras)[len(paras) // 5:])
        lefts = _spread(sorted(p.rect.x0 for _, p in paras)[:max(1, len(paras) - len(paras) // 5)])
        if lefts > 4 and rights < 2 and sum(fits["left"]) < 0.5 * len(paras):
            fits["right"] = [abs(p.rect.x1 - max(p.rect.x1 for _, p in paras)) < 2.5 for _, p in paras]
            best = "right"
        else:
            best = max(("left", "right", "center"), key=lambda k: sum(fits[k]))
        if sum(fits[best]) < 0.6 * len(paras):
            continue
        aligned[col] = (best, x0, x1)
        for (_, p), fit in zip(paras, fits[best]):
            if fit:
                p.align, p.left, p.right, p.first = best, 0.0, 0.0, 0.0
                if best == "center" and abs(off) > 4:
                    p.left, p.right = max(off, 0), max(-off, 0)
    if table.ruled:
        return
    # The borders between the columns are free: put them where the text of the columns ends or starts.
    moved = list(table.xs)
    for col in range(1, len(table.xs) - 1):
        here, after = aligned.get(col - 1), aligned.get(col)
        if here and here[0] == "right" and not (after and after[0] == "left"):
            moved[col] = min(here[2] + table.pad, moved[col] + 20)
        elif here and here[0] == "right":
            for c in table.cells:
                if c.col + c.cols == col and c.cols == 1:
                    for p in c.blocks:
                        if isinstance(p, Para) and p.align == "right":
                            p.right = max(table.xs[col] - table.pad - here[2], 0)
    if all(b - a > 4 for a, b in zip(moved, moved[1:])):
        table.xs[:] = moved
        for c in table.cells:
            c.rect.x0, c.rect.x1 = moved[c.col], moved[c.col + c.cols]


@dataclass
class _RuleItem:
    edge: Edge

    @property
    def rect(self) -> pymupdf.Rect:
        return pymupdf.Rect(self.edge.a, self.edge.pos - 0.5, self.edge.b, self.edge.pos + 0.5)


# ---- drawings that are not lines or tables ----------------------------------------------------------------------

def _figures(raw: RawPage, tables: list[Table], segs: list[Seg], canvas: Canvas) -> tuple[list[Seg], list[Picture]]:
    """Charts and other drawings as pictures, with the words inside them. Returns the text that is left."""
    loose = [e for e in raw.down if e.b - e.a > 4]
    areas = list(raw.art) + [f.rect for f in raw.fills] + [pymupdf.Rect(e.pos - 0.5, e.a, e.pos + 0.5, e.b) for e in loose]
    areas = [a for a in areas if not any(_within(a, t.rect) and a.width * a.height < 0.9 * t.rect.width * t.rect.height
                                         for t in tables)]
    if len(areas) > 6000:
        areas = [_bounds(areas)]
    # The axes and grid of a chart hold its parts together.
    joints = []
    for e in raw.across:
        line = pymupdf.Rect(e.a, e.pos - 1, e.b, e.pos + 1)
        if sum(a.intersects(line + (-3, -3, 3, 3)) for a in areas[:400]) > 1:
            joints.append(line)
    areas = areas + joints
    groups: list[pymupdf.Rect] = []
    for area in areas:
        area = pymupdf.Rect(area) + (-3, -3, 3, 3)
        while True:
            touching = [g for g in groups if g.intersects(area)]
            if not touching:
                break
            groups = [g for g in groups if not any(g is t for t in touching)]
            for t in touching:
                area |= t
        groups.append(area)
    page = pymupdf.Rect(0, 0, raw.width, raw.height)
    pictures = []
    lines = [e for e in raw.across]
    for area in groups:
        area = (area + (3, 3, -3, -3)) & page
        if area.is_empty or area.width < 2 and area.height < 2:
            continue
        for e in lines:  # the axes and grid of a chart
            if area.y0 - 4 <= e.pos <= area.y1 + 4 and _overlap(e.a, e.b, area.x0, area.x1) > 0.5 * (e.b - e.a) \
                    and area.height > 25:
                area |= pymupdf.Rect(e.a, e.pos - 0.5, e.b, e.pos + 0.5)
        inside = [s for s in segs if _within(s.rect, area)]
        side = area.x0 < 3 or area.x1 > raw.width - 3 or area.y0 < 3 or area.y1 > raw.height - 3  # decoration
        long = sum(len(s.text) for s in inside if len(s.text) > 30)
        if side and inside or long > 90 or area.width * area.height > 0.6 * raw.width * raw.height or (
                inside and area.width * area.height < 40 * sum(s.size * (s.x1 - s.x0) for s in inside) / 10
                and all(len(s.text) > 3 for s in inside)):
            if canvas is not None:
                pictures.append(canvas.picture(area, text=False, dpi=150, behind=True))
            continue
        if area.height > 40 and area.width > 40:  # labels beside a chart
            grown = True
            while grown:
                grown = False
                for s in segs:
                    if not any(s is i for i in inside) and len(s.text) <= 22 and not _CAPTION.match(s.text) \
                            and s.rect.intersects(area + (-10, -9, 10, 9)) and s.size < 13:
                        inside.append(s)
                        area = (area | s.rect) & page
                        grown = True
        raw.across = [e for e in raw.across if not (area.y0 - 1 <= e.pos <= area.y1 + 1
                                                    and _overlap(e.a, e.b, area.x0, area.x1) > 0.5 * (e.b - e.a))]
        taken = {id(s) for s in inside}
        segs = [s for s in segs if id(s) not in taken]
        small = area.width < 14 and area.height < 14
        pictures.append(canvas.picture(area + (-1, -1, 1, 1), dpi=200, behind=small or min(area.width, area.height) < 5))
    return segs, pictures


def _plain_picture(raw: RawPage) -> Picture:
    """The color of the page as a picture."""
    out = io.BytesIO()
    Image.new("RGB", (8, 8), f"#{raw.background:06x}").save(out, "PNG")
    return Picture(pymupdf.Rect(0, 0, raw.width, raw.height), out.getvalue(), "png", behind=True)


def _bounds(rects: list[pymupdf.Rect]) -> pymupdf.Rect:
    out = pymupdf.Rect(rects[0])
    for r in rects[1:]:
        out |= r
    return out


# ---- headers and footers -------------------------------------------------------------------------------------------

@dataclass
class _Margin:
    segs: list[Seg] = field(default_factory=list)
    items: list = field(default_factory=list)


def _is_page_number(text: str) -> bool:
    return bool(re.fullmatch(r"\W{0,2}(?:\d{1,4}|[ivxlc]{1,7})\W{0,2}", text))


def _counted(text: str) -> str:
    """The text with its numbers left open."""
    return "#" if _is_page_number(text) else re.sub(r"\d+", "#", text)


def _repeated(raws: list[RawPage]) -> tuple[_Margin, _Margin, bool, int]:
    """Take what is repeated at the top and bottom of the pages out of them."""
    header, footer = _Margin(), _Margin()
    pages = [r for r in raws if r.segs and not r.scanned]
    if len(pages) < 2:
        return header, footer, False, 0
    seen: dict[tuple, dict[int, object]] = {}

    def note(raw: RawPage, thing, top: float, bottom: float, name: str):
        zone = "top" if bottom < 0.16 * raw.height else "bottom" if top > 0.84 * raw.height else ""
        if zone:
            distance = top if zone == "top" else raw.height - top
            for shift in (0, 1):  # neighbouring cells, so a small difference does not matter
                seen.setdefault((zone, name, round(distance / 4 + shift / 2), shift), {})[raw.number] = thing

    for raw in pages:
        for seg in raw.segs:
            note(raw, seg, seg.y0, seg.y1, _counted(seg.text))
        for e in raw.across:
            note(raw, e, e.pos, e.pos, f"line {round(e.a / 5)} {round(e.b / 5)}")
        for p in raw.pictures:
            note(raw, p, p.rect.y0, p.rect.y1, f"picture {p.key} {round(p.rect.x0 / 5)}")
    enough = max(2, 0.5 * len(pages) + 0.01)
    if len(pages) == 2:
        enough = 2
    chosen: dict[str, dict[int, list]] = {"top": {}, "bottom": {}}
    for (zone, name, _d, _s), found in seen.items():
        if len(found) >= enough:
            for number, thing in found.items():
                if not any(thing is t for t in chosen[zone].setdefault(number, [])):
                    chosen[zone][number].append(thing)
    # Text that only looks repeated because it starts the same on each page stays: nothing may stand outside it.
    for zone, by_page in chosen.items():
        for raw in pages:
            mine = [t for t in by_page.get(raw.number, []) if isinstance(t, Seg)]
            others = [s for s in raw.segs if not any(s is t for t in by_page.get(raw.number, []))]
            for t in mine:
                if any((s.base < t.base - 2 if zone == "top" else s.base > t.base + 2) for s in others):
                    by_page[raw.number] = [k for k in by_page[raw.number] if k is not t]
    offset = 0
    for zone, target in (("top", header), ("bottom", footer)):
        by_page = {n: t for n, t in chosen[zone].items() if any(not isinstance(x, Edge) for x in t)}
        if len(by_page) < 2:
            continue
        most = Counter(len(t) for t in by_page.values()).most_common(1)[0][0]
        number = next(n for n, t in by_page.items() if len(t) == most)
        sample = by_page[number]
        target.segs = [t for t in sample if isinstance(t, Seg)]
        target.items = [t if isinstance(t, Picture) else _RuleItem(t) for t in sample if not isinstance(t, Seg)]
        offset = _page_numbers(target.segs, by_page, number, raws) or offset
    taken = {id(t) for zone in chosen.values() for things in zone.values() for t in things}
    if not header.segs and not header.items and not footer.segs and not footer.items:
        return header, footer, False, 0
    first = pages[0].number
    first_differs = not any(chosen[z].get(first) for z in chosen)
    for raw in pages:
        raw.segs = [s for s in raw.segs if id(s) not in taken]
        raw.across = [e for e in raw.across if id(e) not in taken]
        raw.pictures = [p for p in raw.pictures if id(p) not in taken]
    return header, footer, first_differs, offset


PAGE_FIELD, COUNT_FIELD = "\ue000", "\ue001"  # stand for the page number and the number of pages


def _page_numbers(segs: list[Seg], by_page: dict[int, list], number: int, raws: list[RawPage]) -> int:
    """Replace the printed page number with a field. Returns printed number minus counted number."""
    order = {r.number: i + 1 for i, r in enumerate(raws)}
    offset = 0
    for seg in segs:
        if _is_page_number(seg.text):  # nothing else can be meant, even if the counting starts anew somewhere
            shifts = Counter(int(m.group()) - order[page] for page, things in by_page.items() for t in things
                             if isinstance(t, Seg) and _is_page_number(t.text) and (m := re.search(r"\d+", t.text)))
            offset = shifts.most_common(1)[0][0] if shifts else offset
            sides = re.fullmatch(r"(\W*)\w+(\W*)", seg.text).groups()
            seg.bits = [replace(seg.bits[0], text=sides[0] + PAGE_FIELD + sides[1], x1=seg.x1)]
            continue
        for bit in seg.bits:
            for m in reversed(list(re.finditer(r"\d+", bit.text))):
                shift = int(m.group()) - order[number]
                matches = total = 0
                shape = re.sub(r"\d+", "#", seg.text)
                for page, things in by_page.items():
                    for t in things:
                        if isinstance(t, Seg) and re.sub(r"\d+", "#", t.text) == shape:
                            total += 1
                            matches += str(order[page] + shift) in re.findall(r"\d+", t.text)
                if total > 1 and matches == total:
                    bit.text = bit.text[:m.start()] + PAGE_FIELD + bit.text[m.end():]
                    offset = shift
                elif int(m.group()) == len(raws) and re.search(r"(?:/|of|dan|den|von|sur)\s*$|^/", seg.text[:seg.text.find(
                        m.group()) + 1] if m.group() in seg.text else "", re.I):
                    bit.text = bit.text[:m.start()] + COUNT_FIELD + bit.text[m.end():]
    return offset


# ---- the document --------------------------------------------------------------------------------------------------

def _sides_of_text(raws: list[RawPage], tables: dict[int, list[Table]]) -> dict[tuple[int, int], tuple[float, float]]:
    """Where the text starts and ends, for every page size."""
    found: dict[tuple[int, int], list[tuple[float, float]]] = {}
    for raw in raws:
        spans = [(s.marker_x if s.marker else s.x0, s.x1) for s in raw.segs]
        spans += [(t.rect.x0, t.rect.x1) for t in tables.get(raw.number, [])]
        spans += [(p.rect.x0, p.rect.x1) for p in raw.pictures if p.rect.width < 0.9 * raw.width]
        if spans:
            found.setdefault((round(raw.width), round(raw.height)), []).append(
                (min(a for a, _ in spans), max(b for _, b in spans)))
    out = {}
    for size, sides in found.items():
        left = max(sorted(a for a, _ in sides)[len(sides) // 10], 8)
        right = min(sorted(b for _, b in sides)[-1 - len(sides) // 10], size[0] - 8)
        if left < 0.25 * size[0]:
            right = max(right, size[0] - left)  # short lines do not show where the text would end
        out[size] = (left, max(right, left + 40))
    return out


def read(source: Source, pages: list[int], progress=None) -> Layout:
    """Read the given pages. `progress(done, total)` is called after each."""
    raws: list[RawPage] = []
    held: dict[int, tuple[list[Table], list[Picture]]] = {}
    for i, pno in enumerate(pages):
        raw, canvas = source.read(pno)
        try:
            if raw.scanned or raw.recognized:
                held[pno] = ([], [])
            else:
                tables, segs, pictures = _ruled_tables(raw)
                raw.segs, raw.pictures = segs, pictures
                raw.segs, drawn = _figures(raw, tables, segs, canvas)
                held[pno] = (tables, drawn)
        finally:
            canvas.close()
        raws.append(raw)
        if progress:
            progress(i + 1, len(pages))

    words = _Words(raws)
    header, footer, first_differs, offset = _repeated(raws)
    sides = _sides_of_text(raws, {n: t for n, (t, _) in held.items()})
    flows = []
    for raw in raws:
        tables, drawn = held[raw.number]
        x0, x1 = sides.get((round(raw.width), round(raw.height)), (0.1 * raw.width, 0.9 * raw.width))
        flow = PageFlow(raw.number, raw.width, raw.height, turned=raw.turned, scanned=raw.scanned,
                        recognized=raw.recognized, left=x0, right=x1)
        full = [p for p in raw.pictures if p.rect.width * p.rect.height > 0.75 * raw.width * raw.height and raw.segs]
        for p in full:
            p.behind = True
        everything = raw.pictures + drawn
        # a picture with text on it lies behind the text
        for p in everything:
            if any(_within(s.rect, p.rect) for s in raw.segs) or any(t.rect.intersects(p.rect) for t in tables):
                p.behind = True
        flow.behind = [p for p in everything if p.behind]
        if raw.background != WHITE and not raw.scanned:
            flow.behind.insert(0, _plain_picture(raw))
        reader = _Reader(raw.number, words)
        items = [*raw.segs, *tables, *(p for p in everything if not p.behind),
                 *(_RuleItem(e) for e in raw.across if e.b - e.a > 12)]
        flow.bands = reader.bands(items, x0, x1) if items else []
        for table in (b for band in flow.bands for column in band.columns for b in column if isinstance(b, Table)):
            table.room = raw.height
        flows.append(flow)
    layout = Layout(flows, first_differs=first_differs, page_offset=offset, unapplied=source.unapplied)
    if raws:
        x0, x1 = sides.get((round(raws[0].width), round(raws[0].height)), (0.1 * raws[0].width, 0.9 * raws[0].width))
        for part, margin in (("header", header), ("footer", footer)):
            if margin.segs or margin.items:
                setattr(layout, part, _Reader(raws[0].number, words).blocks([*margin.segs, *margin.items], x0, x1))
    _set_body(layout)
    _set_headings(layout)
    _set_lists(layout)
    return layout


def walk(blocks: list):
    """Every paragraph, also those in tables."""
    for b in blocks:
        if isinstance(b, Para):
            yield b
        elif isinstance(b, Table):
            for c in b.cells:
                yield from walk(c.blocks)


def top_paragraphs(layout: Layout) -> list[Para]:
    return [b for f in layout.pages for band in f.bands for column in band.columns for b in column if isinstance(b, Para)]


def _set_body(layout: Layout) -> None:
    """The style most of the text is written in."""
    count: Counter = Counter()
    for flow in layout.pages:
        for band in flow.bands:
            for column in band.columns:
                for p in walk(column):
                    for text, style in p.runs:
                        count[style.font, style.generic, round(style.size * 2) / 2, style.color] += len(text)
    if count:
        font, generic, size, color = count.most_common(1)[0][0]
        layout.body = Style(font, generic, size, color=color)
    # Two lines alone do not show whether text is justified.
    paras = [p for f in layout.pages for b in f.bands for column in b.columns for p in walk(column)]
    if not any(p.align == "justify" and p.lines > 2 for p in paras):
        for p in paras:
            if p.align == "justify":
                p.align = "left"
    ratios = [p.pitch / p.size for p in top_paragraphs(layout) if p.pitch and abs(p.size - layout.body.size) < 0.6
              for _ in range(p.lines - 1)]
    if ratios:
        layout.body_pitch = statistics.median(ratios)


def _set_headings(layout: Layout) -> None:
    paras = top_paragraphs(layout)
    body = layout.body.size
    large = [p for p in paras if p.size > 1.13 * body and p.lines <= 3 and 1 < len(p.text) < 160 and not p.tabs
             and any(c.isalpha() for c in p.text) and (not p.marker or p.number)]
    sizes = _cluster([p.size for p in large], 0.6)[::-1]
    for p in large:
        p.heading = min(1 + min(range(len(sizes)), key=lambda i: abs(sizes[i] - p.size)), 4)
    # Bold titles in the size of the text count if they are numbered and there are several.
    bold = []
    for p, after in zip(paras, paras[1:]):
        text = f"{p.marker} {p.text}" if p.marker else p.text
        if not p.heading and p.style.bold and p.lines <= 2 and len(text) < 110 and not p.tabs and not after.style.bold \
                and all(s.bold for t, s in p.runs if t.strip()) and _NUMBERED_TITLE.match(text) and abs(p.size - body) < 1:
            bold.append(p)
    if len(bold) > 1:
        for p in bold:
            p.heading = min(len(sizes) + 1, 4)
    for p in paras:
        if p.heading:
            _put_back(p, " ")


def _put_back(para: Para, glue: str = "\t") -> None:
    """A number that is not part of a list is text."""
    if not para.marker:
        return
    text, style = para.runs[0]
    mark = para.marker_style or style
    if para.first >= 0 or -para.first < 1.6 * para.size and glue == " ":
        glue = " "
    if mark == style:
        para.runs[0] = (para.marker + glue + text, style)
    else:
        para.runs.insert(0, (para.marker + glue, mark))
    if glue == " " and para.lines == 1:
        para.left, para.first = max(para.left + para.first, 0), 0.0
    elif glue == "\t" and not para.tabs:
        para.tabs = [(para.left, "left", False)] if para.first < 0 else []
    para.marker, para.number = "", None


def _set_lists(layout: Layout) -> None:
    """Numbers that count up belong together; bullets with the same sign and indent do too."""
    ids = 0
    members: dict[int, list[Para]] = {}
    for flow_paras in _list_scopes(layout):
        open_lists: list[tuple[tuple, int, int, float]] = []  # key, last value, id, x
        for p in flow_paras:
            if not p.marker or p.heading:
                continue
            x = p.left + p.first
            if p.number is None:
                key, value = ("bullet", p.marker), 0
            else:
                kind, prefix, value = p.number
                key = (kind, prefix, p.marker[-1])
                if kind.endswith("Letter") and value in (9, 22, 24) and not any(
                        o[0] == key and o[1] == value - 1 for o in open_lists):
                    roman = {9: 1, 22: 5, 24: 10}[value]
                    key, value = (kind.replace("Letter", "Roman"), prefix, p.marker[-1]), roman
                    p.number = (key[0], prefix, value)
            match = next((i for i in range(len(open_lists) - 1, -1, -1) if open_lists[i][0] == key
                          and abs(open_lists[i][3] - x) < 5 and (value == 0 or open_lists[i][1] == value - 1)), None)
            if match is None:
                if value > 1:
                    continue
                ids += 1
                open_lists.append((key, value, ids, x))
                match = len(open_lists) - 1
            else:
                open_lists[match] = (key, value, open_lists[match][2], x)
            p.list_id = open_lists[match][2]
            p.level = min(len({round(o[3] / 6) for o in open_lists if o[3] < x - 5}), 8)
            members.setdefault(p.list_id, []).append(p)
    for flow_paras in _list_scopes(layout):
        for p in flow_paras:
            if p.marker and not p.heading and (not p.list_id or (len(members[p.list_id]) < 2 and (
                    p.number is not None or p.marker in "-–—*o·"))):
                p.list_id = 0
                _put_back(p)


def _list_scopes(layout: Layout):
    """Lists do not go on from one table cell to another."""
    yield top_paragraphs(layout)
    for flow in layout.pages:
        for band in flow.bands:
            for column in band.columns:
                for b in column:
                    if isinstance(b, Table):
                        for c in b.cells:
                            yield list(walk(c.blocks))
    for part in (layout.header, layout.footer):
        yield list(walk(part))


# ---- what goes on from page to page ----------------------------------------------------------------------------------

def _same_columns(a: Table, b: Table) -> bool:
    """The column lines of one of them are all in the other too."""
    few, many = sorted((a.xs, b.xs), key=len)
    tolerance = 4 if a.ruled and b.ruled else 9
    return (len(few) > 1 and abs(few[0] - many[0]) < 9 and abs(few[-1] - many[-1]) < (4 if a.ruled and b.ruled else 25)
            and all(min(abs(x - y) for y in many) <= tolerance for x in few[1:-1]) and len(many) - len(few) <= 2)


def _row_text(table: Table, row: int) -> list[str]:
    return [c.text.strip() for c in table.cells if c.row == row]


def _spread_columns(table: Table, xs: list[float]) -> None:
    """Put the table on a finer set of columns."""
    at = [min(range(len(xs)), key=lambda i: abs(xs[i] - x)) for x in table.xs]
    for c in table.cells:
        start, end = at[c.col], at[c.col + c.cols]
        c.col, c.cols = start, max(end - start, 1)
    table.xs = list(xs)


def append_table(first: Table, more: Table) -> None:
    """Add the rows of a table that goes on on the next page, without its repeated heading."""
    xs = first.xs if len(first.xs) >= len(more.xs) else more.xs
    _spread_columns(first, xs)
    _spread_columns(more, xs)
    skip = 0
    while skip < min(len(more.ys) - 2, len(first.ys) - 1, 3) and any(_row_text(more, skip)) \
            and _row_text(first, skip) == _row_text(more, skip) and all(c.rows == 1 for c in more.cells if c.row == skip):
        skip += 1
    first.header_rows = max(first.header_rows, skip)
    rows = len(first.ys) - 1
    shift = first.ys[-1] - more.ys[skip]
    for c in more.cells:
        if c.row >= skip:
            c.row += rows - skip
            first.cells.append(c)
    first.ys += [y + shift for y in more.ys[skip + 1:]]
    first.end = more.rect.y1


def goes_on(table: Table, more: Table) -> bool:
    """`more`, at the top of the next page, continues `table`, the last thing on its page."""
    if table.layout or more.layout or table.ruled != more.ruled or len(table.xs) < 3 or not _same_columns(table, more):
        return False
    heading = _row_text(table, 0)
    if any(heading) and heading == _row_text(more, 0):
        return True
    bottom = table.rect.y1 if table.end is None else table.end
    return bottom > 0.6 * table.room and more.rect.y0 < 0.4 * more.room


def continues(para: Para, after: Para) -> bool:
    """`after`, at the top of the next column or page, is the rest of `para`."""
    if not para.full or para.heading or after.heading or after.marker or after.tabs or para.tabs \
            or para.align in ("center", "right") or after.align in ("center", "right"):
        return False
    a, b = para.style, after.style
    if a.font != b.font or a.bold != b.bold or abs(a.size - b.size) > 0.3 or after.first > 3 and not para.marker:
        return False
    start = after.text.lstrip("\"'“”‘’(«")[:1]
    return start.islower() or not re.search(r"[.:!?…]['\"”’)»]*$", para.text) and bool(start)


def join_paragraphs(para: Para, after: Para) -> None:
    text, style = para.runs[-1]
    first, first_style = after.runs[0]
    if re.search(r"\w[-‐\u00ad]$", text) and first[:1].islower():
        para.runs[-1] = (text[:-1], style)
    else:
        para.runs[-1] = (text + " ", style)
    if style == first_style:
        para.runs[-1] = (para.runs[-1][0] + first, style)
        para.runs += after.runs[1:]
    else:
        para.runs += after.runs
    if after.pitch and not para.pitch:
        para.pitch = after.pitch
    if para.lines < 3 and after.lines > 2 and not para.marker:
        para.align = after.align
    para.lines += after.lines
    para.base1, para.full = after.base1, after.full
