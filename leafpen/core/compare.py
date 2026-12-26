"""Compare two PDFs: match their pages, find word and appearance differences, and write a report.

Everything is read-only, and every rect is in display coordinates (see `document`). PyMuPDF is not
thread safe, so the slow work is offered as generators that do at most a page's work per step.
"""
from __future__ import annotations

import difflib
import unicodedata
from collections import Counter
from dataclasses import dataclass

import pymupdf
from PIL import Image, ImageChops, ImageFilter, ImageStat

from ..i18n import tr
from . import fonts

# Marks are drawn over white paper, so they do not follow the theme. Each kind also has its own shape
# (struck through, underlined, boxed, dashed) for people who cannot tell the colors apart.
COLORS = {
    "removed": (0.82, 0.12, 0.12),
    "added": (0.05, 0.55, 0.22),
    "changed": (0.80, 0.50, 0.00),
    "visual": (0.11, 0.40, 0.82),
    "page_removed": (0.82, 0.12, 0.12),
    "page_added": (0.05, 0.55, 0.22),
}
KINDS = ("changed", "added", "removed", "visual", "page_added", "page_removed")

MATCH_THRESHOLD = 0.3  # how alike two pages must be to be shown side by side
_DP_CELLS = 100_000  # beyond this, a gap is only searched near its diagonal
_VISUAL_SIZE = 500  # long side, in pixels, of the renderings compared by appearance
_VISUAL_DELTA = 48  # channel difference that is more than anti-aliasing
_VISUAL_PIXELS = 6


@dataclass
class Difference:
    kind: str  # one of KINDS
    left_page: int | None
    left_rects: list[pymupdf.Rect]  # one per line of text touched
    right_page: int | None
    right_rects: list[pymupdf.Rect]
    left_text: str
    right_text: str
    row: int = -1  # index into Comparison.rows


def kind_label(kind: str) -> str:
    return {"changed": tr("Changed"), "added": tr("Added"), "removed": tr("Removed"),
            "visual": tr("Looks different"), "page_added": tr("Page added"),
            "page_removed": tr("Page removed")}[kind]


def page_label(d: Difference) -> str:
    left, right = d.left_page, d.right_page
    if left is None:
        return tr("Page {page} (right)", page=right + 1)
    if right is None:
        return tr("Page {page} (left)", page=left + 1)
    if left == right:
        return tr("Page {page}", page=left + 1)
    return tr("Left page {left}, right page {right}", left=left + 1, right=right + 1)


def shorten(text: str, limit: int = 60) -> str:
    return text if len(text) <= limit else text[:limit - 1].rstrip() + "…"


def describe(d: Difference, limit: int = 60) -> str:
    """The text of a difference, shortened for a list."""
    if d.kind == "visual":
        return tr("The page looks different")
    if d.kind == "changed":
        half = max(8, limit // 2)
        return f"“{shorten(d.left_text, half)}” → “{shorten(d.right_text, half)}”"
    text = d.left_text or d.right_text
    return f"“{shorten(text, limit)}”" if text else tr("Page without text")


# ---- reading a page ---------------------------------------------------------


@dataclass
class _Word:
    text: str
    rect: pymupdf.Rect
    line: int = 0


@dataclass
class _Page:
    words: list[_Word]
    key: object  # equal for pages that are certainly the same
    bag: frozenset  # the words as a multiset
    thumb: Image.Image | None  # only for pages without text


def _image(page: pymupdf.Page, long_side: int, gray: bool = False) -> Image.Image:
    zoom = long_side / max(page.rect.width, page.rect.height, 1)
    pix = page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), alpha=False,
                          colorspace=pymupdf.csGRAY if gray else pymupdf.csRGB)
    return Image.frombytes("L" if gray else "RGB", (pix.width, pix.height), pix.samples)


def _raw_words(page: pymupdf.Page) -> list[_Word]:
    to_display, bounds = page.rotation_matrix, page.rect
    words = []
    for x0, y0, x1, y1, text, *_ in page.get_text("words"):
        r = pymupdf.Rect(x0, y0, x1, y1) * to_display
        if pymupdf.Point((r.x0 + r.x1) / 2, (r.y0 + r.y1) / 2) in bounds:  # else cropped away
            words.append(_Word(unicodedata.normalize("NFC", text), r))
    return words


def _segments(words: list[_Word]) -> list[tuple[pymupdf.Rect, list[_Word]]]:
    """Words grouped into pieces of lines by position; a wide gap (a column gutter) ends a piece."""
    rows: list[list[_Word]] = []
    mid = height = 0.0
    for w in sorted(words, key=lambda w: (w.rect.y0 + w.rect.y1, w.rect.x0)):
        y = (w.rect.y0 + w.rect.y1) / 2
        if rows and abs(y - mid) <= 0.5 * min(height, w.rect.height):
            rows[-1].append(w)
        else:
            rows.append([w])
            mid, height = y, w.rect.height
    out = []
    for row in rows:
        row.sort(key=lambda w: (w.rect.x0, w.rect.y0))
        piece = [row[0]]
        for w in row[1:]:
            if w.rect.x0 - piece[-1].rect.x1 > 0.8 * min(w.rect.height, piece[-1].rect.height):
                out.append(piece)
                piece = [w]
            else:
                piece.append(w)
        out.append(piece)
    result = []
    for piece in out:
        box = pymupdf.Rect(piece[0].rect)
        for w in piece[1:]:
            box |= w.rect
        result.append((box, piece))
    return result


def _widest_gap(spans: list[tuple[float, float]]) -> tuple[float, float]:
    """(width, position) of the widest empty stretch between intervals."""
    spans = sorted(spans)
    best, at, end = 0.0, 0.0, spans[0][1]
    for a, b in spans[1:]:
        if a - end > best:
            best, at = a - end, (a + end) / 2
        end = max(end, b)
    return best, at


def _reading_order(segments: list) -> list:
    """Recursive XY cut: columns are read one after the other, everything else top to bottom."""
    out, stack = [], [segments]
    while stack:
        part = stack.pop()
        if len(part) < 2:
            out.extend(part)
            continue
        heights = sorted(r.height for r, _ in part)
        width, x = _widest_gap([(r.x0, r.x1) for r, _ in part])
        if width >= 0.8 * heights[len(heights) // 2]:
            first = [s for s in part if s[0].x0 < x]
            second = [s for s in part if s[0].x0 >= x]
            if min(len(first), len(second)) >= 3:
                stack += [second, first]
                continue
        # line boxes overlap at normal spacing, so look between their cores
        gap, y = _widest_gap([(r.y0 + 0.25 * r.height, r.y1 - 0.25 * r.height) for r, _ in part])
        if gap > 0:
            stack += [[s for s in part if s[0].y0 + s[0].y1 >= 2 * y],
                      [s for s in part if s[0].y0 + s[0].y1 < 2 * y]]
            continue
        out.extend(sorted(part, key=lambda s: (s[0].y0, s[0].x0)))
    return out


def _read(page: pymupdf.Page) -> _Page:
    words = []
    for line, (_box, piece) in enumerate(_reading_order(_segments(_raw_words(page)))):
        for w in piece:
            w.line = line
            words.append(w)
    seen: dict[str, int] = {}
    bag = []
    for w in words:
        seen[w.text] = n = seen.get(w.text, 0) + 1
        bag.append((w.text, n))
    if words:
        return _Page(words, tuple(w.text for w in words), frozenset(bag), None)
    thumb = _image(page, 64, gray=True)
    return _Page(words, (thumb.size, thumb.tobytes()), frozenset(), thumb.resize((32, 32)))


# ---- matching pages ---------------------------------------------------------


def _similarity(a: _Page, b: _Page) -> float:
    if a.words and b.words:
        return 2 * len(a.bag & b.bag) / (len(a.bag) + len(b.bag))
    if a.words or b.words:
        return 0.0
    # Two scans: always pairable, and the more alike they look the better.
    mean = ImageStat.Stat(ImageChops.difference(a.thumb, b.thumb)).mean[0]
    return 0.35 + 0.6 * max(0.0, 1 - mean / 64)


def _align(a: list[_Page], b: list[_Page]):
    """Best order-keeping pairing of two runs of pages. Yields between rows of the table; returns
    [(index in a or None, index in b or None)]."""
    n, m = len(a), len(b)
    if not n or not m:
        return [(i, None) for i in range(n)] + [(None, j) for j in range(m)]
    half = max(n, m)
    if n * m > _DP_CELLS:
        half = max(min(abs(n - m) + 20, _DP_CELLS // (2 * n)), m // n + 2)
    bands = [(0, m)]
    for i in range(1, n + 1):
        centre = i * m // n
        bands.append((max(0, centre - half), min(m, centre + half)))
    scores = [[0.0] * (m + 1)]
    back = [bytearray()]
    for i in range(1, n + 1):
        (lo, hi), (plo, phi) = bands[i], bands[i - 1]
        prev = scores[i - 1]

        def above(j):
            return prev[min(j, phi) - plo] if j >= plo else 0.0

        row, moves = [], bytearray()
        for j in range(lo, hi + 1):
            best, move = above(j), 1  # 1: a page only in a, 2: only in b, 3: a pair
            if j > lo and row[-1] >= best:  # on a tie, removed pages come before added ones
                best, move = row[-1], 2
            if j:
                sim = _similarity(a[i - 1], b[j - 1])
                if sim >= MATCH_THRESHOLD and above(j - 1) + sim > best:
                    best, move = above(j - 1) + sim, 3
            row.append(best)
            moves.append(move)
        scores.append(row)
        back.append(moves)
        yield
    out = []
    i, j = n, m
    while i or j:
        if not i:
            move = 2
        elif not j:
            move = 1
        else:
            lo, hi = bands[i]
            move = 2 if j > hi else 1 if j < lo else back[i][j - lo]
        if move == 3:
            i, j = i - 1, j - 1
            out.append((i, j))
        elif move == 2:
            j -= 1
            out.append((None, j))
        else:
            i -= 1
            out.append((i, None))
    out.reverse()
    return out


# ---- differences ------------------------------------------------------------


def _line_rects(words: list[_Word]) -> list[pymupdf.Rect]:
    rects: dict[int, pymupdf.Rect] = {}
    for w in words:
        if w.line in rects:
            rects[w.line] |= w.rect
        else:
            rects[w.line] = pymupdf.Rect(w.rect)
    return list(rects.values())


def _unmoved(a: list[_Word], removed: set[int], b: list[_Word], added: set[int]) -> None:
    """Drop words that are on both pages at the same spot: only their reading order differed."""
    spots: dict[str, list[int]] = {}
    for j in added:
        spots.setdefault(b[j].text, []).append(j)
    for i in sorted(removed):
        for j in spots.get(a[i].text, ()):
            if j in added and abs(a[i].rect.x0 - b[j].rect.x0) < 2 and abs(a[i].rect.y0 - b[j].rect.y0) < 2:
                removed.discard(i)
                added.discard(j)
                break


def _word_changes(a: list[_Word], b: list[_Word]) -> list[tuple[list[_Word], list[_Word]]]:
    """Runs of differing words as (words on the left, words on the right), in reading order."""
    matcher = difflib.SequenceMatcher(None, [w.text for w in a], [w.text for w in b], autojunk=False)
    ops = matcher.get_opcodes()
    removed = {i for tag, i1, i2, _j1, _j2 in ops if tag != "equal" for i in range(i1, i2)}
    added = {j for tag, _i1, _i2, j1, j2 in ops if tag != "equal" for j in range(j1, j2)}
    _unmoved(a, removed, b, added)
    hunks: list[tuple[list[_Word], list[_Word]]] = []
    bridge = None  # one tiny unchanged word since the last change
    joined = False
    for tag, i1, i2, j1, j2 in ops:
        if tag == "equal":
            tiny = i2 - i1 == 1 and len(a[i1].text) <= 2
            bridge = (a[i1], b[j1]) if tiny and joined else None
            joined = False
            continue
        left = [a[i] for i in range(i1, i2) if i in removed]
        right = [b[j] for j in range(j1, j2) if j in added]
        if not left and not right:
            bridge, joined = None, False
            continue
        if bridge and left and right and hunks[-1][0] and hunks[-1][1]:
            hunks[-1][0].extend([bridge[0], *left])
            hunks[-1][1].extend([bridge[1], *right])
        else:
            hunks.append((left, right))
        bridge, joined = None, True
    return hunks


def _visual_box(left: pymupdf.Page, right: pymupdf.Page) -> pymupdf.Rect | None:
    """Where two same-sized pages clearly look different, or None."""
    a, b = _image(left, _VISUAL_SIZE), _image(right, _VISUAL_SIZE)
    if a.size != b.size:
        b = b.resize(a.size)
    if a.tobytes() == b.tobytes():
        return None
    # A pixel counts only if nothing within one pixel of it on the other page explains it.
    excess = None
    for x, y in ((a, b), (b, a)):
        for part in (ImageChops.subtract(x, y.filter(ImageFilter.MaxFilter(3))),
                     ImageChops.subtract(y.filter(ImageFilter.MinFilter(3)), x)):
            excess = part if excess is None else ImageChops.lighter(excess, part)
    r, g, bl = excess.split()
    mask = ImageChops.lighter(ImageChops.lighter(r, g), bl).point(lambda v: 255 if v > _VISUAL_DELTA else 0)
    if mask.histogram()[255] < _VISUAL_PIXELS:
        return None
    x0, y0, x1, y1 = mask.getbbox()
    sx, sy = left.rect.width / a.width, left.rect.height / a.height
    return pymupdf.Rect(x0 * sx, y0 * sy, x1 * sx, y1 * sy) & left.rect


def _text(words: list[_Word]) -> str:
    return " ".join(w.text for w in words)


class Comparison:
    """The comparison of two documents (`PdfDocument` or `pymupdf.Document`), neither of which is changed.

    Run `steps()` to fill `rows`, `differences` and `appearance_only`; `differences` grows while it runs.
    """

    def __init__(self, left, right):
        self.left: pymupdf.Document = getattr(left, "_doc", left)
        self.right: pymupdf.Document = getattr(right, "_doc", right)
        self.rows: list[tuple[int | None, int | None]] = []  # (left page, right page) in reading order
        self.differences: list[Difference] = []
        self.appearance_only: set[int] = set()  # rows of two pages without text
        self.done = False

    def run(self) -> "Comparison":
        for _ in self.steps():
            pass
        return self

    def steps(self):
        """Yield the progress (0..1) after every small piece of work."""
        total = self.left.page_count + self.right.page_count
        pages: tuple[list[_Page], list[_Page]] = ([], [])
        for doc, out in zip((self.left, self.right), pages):
            for pno in range(doc.page_count):
                out.append(_read(doc[pno]))
                yield 0.45 * (len(pages[0]) + len(pages[1])) / total
        rows = yield from self._match(*pages)
        self.rows = rows
        for index, (i, j) in enumerate(rows):
            self._diff_row(index, i, j, pages)
            yield 0.55 + 0.45 * (index + 1) / len(rows)
        self.done = True
        yield 1.0

    def _match(self, a: list[_Page], b: list[_Page]):
        first, last = 0, 0  # equal pages at both ends
        short = min(len(a), len(b))
        while first < short and a[first].key == b[first].key:
            first += 1
        while last < short - first and a[-1 - last].key == b[-1 - last].key:
            last += 1
        # In between, only pages that exist once are fixed points: a repeated page (blank, or the same form)
        # could be any of its twins, so those are matched by the pages around them.
        counts = [Counter(p.key for p in side) for side in (a, b)]
        keys = [[p.key if counts[0][p.key] <= 1 and counts[1][p.key] <= 1 else (n, i)
                 for i, p in enumerate(side)] for n, side in enumerate((a, b))]
        middle = difflib.SequenceMatcher(None, keys[0][first:len(a) - last], keys[1][first:len(b) - last],
                                         autojunk=False).get_opcodes()
        opcodes = [("equal", 0, first, 0, first), *((tag, *(k + first for k in span)) for tag, *span in middle),
                   ("equal", len(a) - last, len(a), len(b) - last, len(b))]
        rows = []
        for tag, i1, i2, j1, j2 in opcodes:
            if tag == "equal":
                rows.extend(zip(range(i1, i2), range(j1, j2)))
                continue
            align = _align(a[i1:i2], b[j1:j2])
            while True:
                try:
                    next(align)
                except StopIteration as stop:
                    pairs = stop.value
                    break
                yield 0.5
            rows.extend((None if i is None else i + i1, None if j is None else j + j1) for i, j in pairs)
        return rows

    def _diff_row(self, row: int, i: int | None, j: int | None, pages) -> None:
        add = self.differences.append
        if i is None:
            add(Difference("page_added", None, [], j, [self.right[j].rect], "", _text(pages[1][j].words), row))
            return
        if j is None:
            add(Difference("page_removed", i, [self.left[i].rect], None, [], _text(pages[0][i].words), "", row))
            return
        a, b = pages[0][i].words, pages[1][j].words
        if not a and not b:
            self.appearance_only.add(row)
        hunks = _word_changes(a, b)
        for left, right in hunks:
            kind = "changed" if left and right else "removed" if left else "added"
            add(Difference(kind, i, _line_rects(left), j, _line_rects(right), _text(left), _text(right), row))
        if hunks:
            return
        left_page, right_page = self.left[i], self.right[j]
        same_size = (abs(left_page.rect.width - right_page.rect.width) < 1
                     and abs(left_page.rect.height - right_page.rect.height) < 1)
        box = _visual_box(left_page, right_page) if same_size else left_page.rect
        if box is not None:
            add(Difference("visual", i, [box], j, [box if same_size else right_page.rect], "", "", row))


# ---- report -----------------------------------------------------------------

_PAGE_W, _PAGE_H = pymupdf.paper_size("a4")
_MARGIN = 40
_INK = (0.10, 0.13, 0.12)
_GREY = (0.40, 0.43, 0.42)


def draw_mark(page: pymupdf.Page, kind: str, r: pymupdf.Rect) -> None:
    """The mark of a difference kind around `r` on a report page."""
    color = COLORS[kind]
    if kind.startswith("page_"):
        page.draw_rect(r, color=color, width=3, dashes="[7 4] 0" if kind == "page_removed" else None)
        return
    r = r + (-1, -0.5, 1, 0.5)
    if kind == "visual":
        page.draw_rect(r, color=color, width=1.2, dashes="[4 2] 0")
        return
    page.draw_rect(r, color=color if kind == "changed" else None, fill=color, width=0.8, fill_opacity=0.22)
    if kind == "removed":
        y = (r.y0 + r.y1) / 2
        page.draw_line((r.x0, y), (r.x1, y), color=color, width=1)
    elif kind == "added":
        page.draw_line((r.x0, r.y1), (r.x1, r.y1), color=color, width=1.4)


class _Writer:
    """Text on the report's pages, in a font that has the Turkish letters."""

    def __init__(self, out: pymupdf.Document):
        self.out = out
        self.fonts = {}
        for bold in (False, True):
            path = fonts.font_file("sans", bold)
            measure = pymupdf.Font(fontfile=path) if path else pymupdf.Font("helv")
            self.fonts[bold] = (fonts.font_args("sans", bold), measure)

    def width(self, text: str, size: float, bold: bool = False) -> float:
        return self.fonts[bold][1].text_length(text, fontsize=size)

    def fit(self, text: str, width: float, size: float, bold: bool = False) -> str:
        if self.width(text, size, bold) <= width:
            return text
        lo, hi = 0, len(text)
        while lo < hi:
            mid = (lo + hi + 1) // 2
            if self.width(text[:mid] + "…", size, bold) <= width:
                lo = mid
            else:
                hi = mid - 1
        return text[:lo].rstrip() + "…"

    def put(self, page, x: float, y: float, text: str, size: float = 10, bold: bool = False, color=_INK,
            width: float | None = None) -> None:
        if width is not None:
            text = self.fit(text, width, size, bold)
        page.insert_text((x, y), text, fontsize=size, color=color, **self.fonts[bold][0])


def _summary(writer: _Writer, cmp: Comparison, left_name: str, right_name: str) -> None:
    out = writer.out
    room = _PAGE_W - 2 * _MARGIN

    def new_page():
        page = out.new_page(width=_PAGE_W, height=_PAGE_H)
        return page, _MARGIN + 14.0

    page, y = new_page()
    writer.put(page, _MARGIN, y + 6, tr("Comparison report"), 18, True)
    y += 34
    for text in (tr("Left: {name}", name=left_name), tr("Right: {name}", name=right_name)):
        writer.put(page, _MARGIN, y, text, 11, width=room)
        y += 17
    writer.put(page, _MARGIN, y, tr("“Added” means only in the right file, “removed” only in the left file."),
               9, color=_GREY, width=room)
    y += 26
    if not cmp.differences:
        writer.put(page, _MARGIN, y, tr("No differences found"), 13, True)
        y += 20
    for kind in KINDS:
        count = sum(d.kind == kind for d in cmp.differences)
        if count:
            draw_mark(page, kind, pymupdf.Rect(_MARGIN + 2, y - 8, _MARGIN + 22, y + 2))
            writer.put(page, _MARGIN + 32, y, tr("{kind}: {count}", kind=kind_label(kind), count=count), 10.5)
            y += 17
    if cmp.appearance_only:
        y += 6
        writer.put(page, _MARGIN, y, tr("Some pages have no text; they were compared by appearance only."),
                   9, color=_GREY, width=room)
        y += 14
    y += 14
    for number, d in enumerate(cmp.differences, 1):
        if y > _PAGE_H - _MARGIN - 20:
            page, y = new_page()
        draw_mark(page, d.kind, pymupdf.Rect(_MARGIN + 2, y - 7, _MARGIN + 14, y + 1))
        head = f"{number}.  {kind_label(d.kind)}  ·  {page_label(d)}"
        writer.put(page, _MARGIN + 24, y, head, 10, True, width=room - 24)
        writer.put(page, _MARGIN + 24, y + 13, describe(d, 160), 9.5, color=_GREY, width=room - 24)
        y += 31


def _side_page(writer: _Writer, cmp: Comparison, sources, row: int, found: list[Difference],
               names: tuple[str, str]) -> None:
    page = writer.out.new_page(width=_PAGE_H, height=_PAGE_W)  # landscape
    margin, gap, top = 24, 18, 46
    column = (page.rect.width - 2 * margin - gap) / 2
    height = page.rect.height - top - margin
    for side, (src, pno, name) in enumerate(zip(sources, cmp.rows[row], names)):
        x = margin + side * (column + gap)
        caption = name if pno is None else tr("{name}, page {page}", name=name, page=pno + 1)
        writer.put(page, x, 30, caption, 10, True, width=column)
        if pno is None:
            box = pymupdf.Rect(x, top, x + column, top + height)
            page.draw_rect(box, color=_GREY, width=0.8, dashes="[5 4] 0")
            writer.put(page, x + 14, top + height / 2, tr("No matching page in this file"), 11, color=_GREY,
                       width=column - 28)
            continue
        source = src[pno]
        w, h, turn = source.rect.width, source.rect.height, source.rotation
        scale = min(column / w, height / h)
        x += (column - w * scale) / 2
        box = pymupdf.Rect(x, top, x + w * scale, top + h * scale)
        # show_pdf_page ignores /Rotate, and remove_rotation() misplaces cropped pages: show the
        # unrotated page and turn it here.
        source.set_rotation(0)
        try:
            page.show_pdf_page(box, src, pno, rotate=-turn)
        except ValueError:  # a page with no content at all
            pass
        page.draw_rect(box, color=(0.75, 0.75, 0.73), width=0.5)
        for d in found:
            for r in (d.left_rects if side == 0 else d.right_rects):
                mark = pymupdf.Rect(box.x0 + r.x0 * scale, box.y0 + r.y0 * scale,
                                    box.x0 + r.x1 * scale, box.y0 + r.y1 * scale)
                draw_mark(page, d.kind, mark)


def report_steps(cmp: Comparison, left_name: str, right_name: str):
    """Build the report of a finished comparison. Yields the progress (0..1); returns the PDF bytes."""
    by_row: dict[int, list[Difference]] = {}
    for d in cmp.differences:
        by_row.setdefault(d.row, []).append(d)
    sources = []
    out = pymupdf.open()
    try:
        for doc in (cmp.left, cmp.right):
            # A private copy: annotations and form values become page content (show_pdf_page skips
            # them otherwise), and pages can be un-rotated.
            copy = pymupdf.open("pdf", doc.tobytes(encryption=pymupdf.PDF_ENCRYPT_NONE))
            sources.append(copy)
            yield 0.05 * len(sources)
            copy.bake()
            yield 0.05 * len(sources)
        writer = _Writer(out)
        _summary(writer, cmp, left_name, right_name)
        yield 0.15
        for n, (row, found) in enumerate(by_row.items(), 1):
            _side_page(writer, cmp, sources, row, found, (left_name, right_name))
            yield 0.15 + 0.75 * n / len(by_row)
        for page in out:
            fonts.fix_space_mapping(out, page)
            yield 0.9
        try:
            out.subset_fonts()  # or every report carries whole Arial files
        except Exception:
            pass  # a source font MuPDF cannot subset: keep the bigger file
        yield 0.95
        data = out.tobytes(garbage=1, deflate=True)  # higher levels take seconds on long reports
        yield 1.0
        return data
    finally:
        out.close()
        for copy in sources:
            copy.close()


def report_pdf(cmp: Comparison, left_name: str, right_name: str) -> bytes:
    steps = report_steps(cmp, left_name, right_name)
    while True:
        try:
            next(steps)
        except StopIteration as stop:
            return stop.value
