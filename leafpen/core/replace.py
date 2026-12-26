"""Find and replace: rewrites the lines with matches, word by word.

Words before a match stay exactly where they are and words after it move along; columns further right are not
touched. The whole line is written again, with the fonts that line editing uses, so that it stays one piece of
text for searching and editing. Every page is compared with what it should contain afterwards; a match that
cannot be replaced cleanly is left as it was and reported.
"""
from __future__ import annotations

import unicodedata
from collections import Counter
from dataclasses import dataclass, field

import pymupdf

from . import fonts, richtext
from .richtext import TextStyle

# Why a match stays as it is.
FIT = "fit"  # no room on the line
KIND = "kind"  # vertical, right-to-left or invisible text, or text of a form field or annotation
MARKS = "marks"  # the page has redaction marks that are not applied yet
RISK = "risk"  # other text would change too

_COLUMN_GAP = 1.3  # em; a wider gap in a line separates table cells
_OWN_TEXT = {pymupdf.PDF_ANNOT_FREE_TEXT, pymupdf.PDF_ANNOT_STAMP, pymupdf.PDF_ANNOT_WIDGET}


@dataclass
class Result:
    replaced: int = 0
    skipped: Counter = field(default_factory=Counter)  # reason -> matches
    pages: list[int] = field(default_factory=list)  # changed pages
    end: tuple[int, pymupdf.Rect] | None = None  # page and display rect of the last new text


@dataclass
class _Char:
    c: str
    rect: pymupdf.Rect  # display coordinates
    x: float  # display baseline start
    y: float
    style: TextStyle


@dataclass
class _Edit:
    """The changes to one stretch of a line."""
    count: int  # matches
    erase: pymupdf.Rect  # display coordinates
    write: list[tuple[float, float, str, TextStyle]]  # display baseline start, text, style
    removed: str
    end: pymupdf.Rect  # where the last replacement is


def _key(text: str) -> Counter:
    """The characters of a text, for comparing: spaces do not count and ligatures equal their letters."""
    return Counter(c for c in unicodedata.normalize("NFKC", text) if not c.isspace() and c != "\u00ad")


def _lines(page: pymupdf.Page, span_style) -> list[tuple[bool, list[_Char]]]:
    """(can be edited, characters) of every text line."""
    m = page.rotation_matrix
    out = []
    for block in page.get_text("rawdict")["blocks"]:
        for line in block.get("lines", ()):
            ux, uy = line["dir"]
            level = ux * m.a + uy * m.c > 0 and abs(ux * m.b + uy * m.d) <= 1e-3
            visible, chars = True, []
            for span in line["spans"]:
                style = span_style(span)
                visible = visible and span.get("alpha", 255) > 0  # e.g. the text layer behind a scan
                for c in span["chars"]:
                    origin = pymupdf.Point(c["origin"]) * m
                    chars.append(_Char(c["c"], pymupdf.Rect(c["bbox"]) * m, origin.x, origin.y, style))
            rtl = any(unicodedata.bidirectional(c.c[:1]) in ("R", "AL") for c in chars if c.c)
            out.append((level and visible and not rtl, chars))
    return out


def _matches(chars: list[_Char], needle: str, fold) -> list[tuple[int, int]]:
    hay, found = fold("".join(c.c for c in chars)), []
    at = hay.find(needle)
    while at >= 0:
        found.append((at, at + len(needle)))
        at = hay.find(needle, at + len(needle))
    return found


def _rect(chars: list[_Char]) -> pymupdf.Rect:
    rects = [c.rect for c in chars]
    return pymupdf.Rect(min(r.x0 for r in rects), min(r.y0 for r in rects),
                        max(r.x1 for r in rects), max(r.y1 for r in rects))


def _stretches(chars: list[_Char]) -> list[tuple[int, int]]:
    """Split a line at gaps that look like column borders: (start, end) indexes."""
    parts, start, last = [], 0, None
    for i, c in enumerate(chars):
        if c.c.isspace():
            continue
        if last is not None and c.rect.x0 - chars[last].rect.x1 > _COLUMN_GAP * max(c.style.size, 1):
            parts.append((start, last + 1))
            start = i
        last = i
    return parts + [(start, len(chars))]


def _words(chars: list[_Char]) -> list[list[_Char]]:
    """Pieces that are written at once: a word in one style, with the space after it."""
    words: list[list[_Char]] = []
    for c in chars:
        last = words[-1][-1] if words else None
        if last is None or c.style != last.style or (last.c.isspace() and not c.c.isspace()):
            words.append([])
        words[-1].append(c)
    return [w for w in words if not all(c.c.isspace() for c in w)]


def _join(chars: list[_Char]) -> str:
    return "".join(c.c for c in chars)


def _first_writable(chars: list[_Char], stop: int) -> int:
    """Where rewriting can start: after the last symbol our fonts do not have, such as a decorative bullet."""
    for i in range(stop - 1, -1, -1):
        c = chars[i]
        if not c.c.isspace() and not richtext.has_glyph(c.c, c.style):
            return i + 1
    return 0


def _erase_rect(chars: list[_Char]) -> pymupdf.Rect:
    """An area that touches these characters but not their neighbours."""
    r, inset = _rect(chars), 0.2
    return pymupdf.Rect(r.x0 + inset * chars[0].rect.width, r.y0 + r.height * 0.25,
                        r.x1 - inset * chars[-1].rect.width, r.y1 - r.height * 0.25)


def _merge(write: list[tuple[float, float, str, TextStyle]]) -> list[tuple[float, float, str, TextStyle]]:
    """Join pieces that would end up in the same place if written as one."""
    out, end = [], 0.0
    for x, y, text, style in write:
        width = richtext.measure(text, style)
        if out and style == out[-1][3] and abs(y - out[-1][1]) < 0.05 and abs(end - x) < 0.15:
            out[-1] = (*out[-1][:2], out[-1][2] + text, style)
            end += width
        else:
            out.append((x, y, text, style))
            end = x + width
    return out


def _plan_stretch(chars: list[_Char], matches: list[tuple[int, int]], text: str, right: float) -> _Edit | None:
    """Replace matches in `chars` (one stretch). `right` is where the free space ends. None if it does not fit."""
    shift = 0.0
    before = chars[_first_writable(chars, matches[0][0]):matches[0][0]]
    erased = list(before)
    write, end = [(w[0].x, w[0].y, _join(w), w[0].style) for w in _words(before)], pymupdf.Rect()
    for n, (a, b) in enumerate(matches):
        old, style = chars[a:b], chars[a].style
        x, width = old[0].x + shift, richtext.measure(text, style)
        end = pymupdf.Rect(x, _rect(old).y0, x + width, _rect(old).y1)
        after = chars[b:matches[n + 1][0] if n + 1 < len(matches) else len(chars)]
        if text:
            write.append((x, old[0].y, text + " " * bool(after and after[0].c.isspace()), style))
        old_end = after[0].x if after else old[-1].rect.x1
        shift = x + width - old_end
        if abs(shift) < 0.3:  # the same width: the rest can stay in place
            shift = 0.0
        write += [(w[0].x + shift, w[0].y, _join(w), w[0].style) for w in _words(after)]
        erased += old + after
    if write:
        new_end = max(x + richtext.measure(t.rstrip(), s) for x, _y, t, s in write)
        old_end = _rect(chars).x1
        if new_end > max(right, old_end) + 0.5:
            return None
    write = _merge(write)
    return _Edit(len(matches), _erase_rect([c for c in erased if not c.c.isspace()]), write, _join(erased), end)


def _plan_page(page: pymupdf.Page, needle: str, text: str, only: pymupdf.Rect | None, fold, span_style,
               skipped: Counter) -> list[_Edit]:
    if needle not in fold(page.get_text()):  # most pages of a long document
        return []
    lines = _lines(page, span_style)
    wanted = []
    for i, (editable, chars) in enumerate(lines):
        found = _matches(chars, needle, fold)
        if only is not None:  # text drawn twice for a bold look is replaced together
            found = [(a, b) for a, b in found
                     if max(abs(p - q) for p, q in zip(_rect(chars[a:b]), only)) < 1]
        if found:
            wanted.append((i, editable, chars, found))
    if not wanted:
        return []
    if next(page.annots(types=[pymupdf.PDF_ANNOT_REDACT]), None) is not None:
        skipped[MARKS] += sum(len(found) for *_, found in wanted)
        return []
    own = [a.rect for a in page.annots(types=list(_OWN_TEXT))] + [w.rect for w in page.widgets()]
    own = [r * page.rotation_matrix for r in own]
    boxes = [_rect(chars) if chars else pymupdf.Rect() for _editable, chars in lines]
    edits = []
    for i, editable, chars, found in wanted:
        middle = _rect(chars[found[0][0]:found[-1][1]])
        middle = pymupdf.Point((middle.x0 + middle.x1) / 2, (middle.y0 + middle.y1) / 2)
        if not editable or any(middle in r for r in own):
            skipped[KIND] += len(found)
            continue
        for start, stop in _stretches(chars):
            inside = [(a - start, b - start) for a, b in found if start <= a < stop]
            if not inside:
                continue
            part = chars[start:stop]
            if inside[-1][1] > len(part):  # a match across a column gap
                skipped[KIND] += len(inside)
                continue
            box = _rect(part)
            right = page.rect.width - 2
            for j, (_ok, others) in enumerate(lines):
                if boxes[j].x1 < box.x1 - 0.5 or boxes[j].y1 <= box.y0 or boxes[j].y0 >= box.y1:
                    continue
                for c in others[stop:] if j == i else others:
                    if (not c.c.isspace() and c.rect.x0 >= box.x1 - 0.5
                            and min(c.rect.y1, box.y1) - max(c.rect.y0, box.y0) > 0.3 * box.height):
                        right = min(right, c.rect.x0 - 0.25 * part[0].style.size)
            edit = _plan_stretch(part, inside, text, right)
            if edit is None:
                skipped[FIT] += len(inside)
            else:
                edits.append(edit)
    return edits


def _page_text(page: pymupdf.Page) -> list[tuple[str, float, float]]:
    m = page.rotation_matrix
    return [(c["c"], *(pymupdf.Point(c["origin"]) * m)) for b in page.get_text("rawdict")["blocks"]
            for line in b.get("lines", ()) for s in line["spans"] for c in s["chars"]]


def _apply(page: pymupdf.Page, edits: list[_Edit]) -> bool:
    """Write the edits. Returns False if the page does not contain exactly what it should afterwards."""
    expected = _key("".join(c for c, *_ in _page_text(page)))
    m = page.derotation_matrix
    for edit in edits:
        page.add_redact_annot(edit.erase * m, fill=False)
        expected.subtract(_key(edit.removed))
        expected.update(_key("".join(t for _x, _y, t, _s in edit.write)))
    page.apply_redactions(images=pymupdf.PDF_REDACT_IMAGE_NONE, graphics=pymupdf.PDF_REDACT_LINE_ART_NONE)
    shape = page.new_shape()  # written at once: page.insert_text is slow for hundreds of words
    for edit in edits:
        for x, y, text, st in edit.write:
            shape.insert_text(pymupdf.Point(x, y) * m, text, fontsize=st.size, color=st.color, rotate=page.rotation,
                              **fonts.font_args(st.family, st.bold, st.italic))
    shape.commit()
    fonts.fix_space_mapping(page.parent, page)
    now = _page_text(page)
    if _key("".join(c for c, *_ in now)) != +expected:
        return False
    placed = {(round(x + dx), round(y + dy)) for _c, x, y in now for dx in (-1, 0, 1) for dy in (-1, 0, 1)}
    return all((round(x), round(y)) in placed for e in edits for x, y, t, _s in e.write if not t[0].isspace())


def _safe_edits(doc: pymupdf.Document, pno: int, edits: list[_Edit]) -> list[_Edit]:
    """The edits of a page that work one at a time, tried on copies of the page."""
    good = []
    for edit in edits:
        with pymupdf.open() as copy:
            copy.insert_pdf(doc, from_page=pno, to_page=pno)
            if _apply(copy[0], [edit]):
                good.append(edit)
    return good


class _NothingLeft(Exception):
    pass


def run(document, query: str, text: str, only=None) -> Result:
    """Replace every match of `query` in a PdfDocument, or just the search hit `only`, as one undo step."""
    from .document import _span_style, fold  # document.py imports this module

    needle = fold(" ".join(query.split()))
    text = " ".join(text.splitlines())
    result = Result()
    if not needle:
        return result
    plans: dict[int, list[_Edit]] = {}
    for pno in [only.page] if only is not None else range(document.page_count):
        edits = _plan_page(document._doc[pno], needle, text, only.rect if only is not None else None, fold,
                           _span_style, result.skipped)
        if edits:
            plans[pno] = edits
    if not plans:
        return result
    try:
        with document._edit():
            before = document._snapshot()
            tried: set[int] = set()
            while bad := [pno for pno, edits in plans.items() if not _apply(document._doc[pno], edits)]:
                document._restore(before)
                for pno in bad:
                    # First keep the edits that work alone; if they fail together, leave the page as it is.
                    good = [] if pno in tried else _safe_edits(document._doc, pno, plans[pno])
                    tried.add(pno)
                    result.skipped[RISK] += sum(e.count for e in plans[pno]) - sum(e.count for e in good)
                    plans[pno] = good
                plans = {pno: edits for pno, edits in plans.items() if edits}
            if not plans:
                raise _NothingLeft
    except _NothingLeft:
        return result
    result.replaced = sum(e.count for edits in plans.values() for e in edits)
    result.pages = list(plans)
    last = result.pages[-1]
    result.end = last, plans[last][-1].end
    return result
