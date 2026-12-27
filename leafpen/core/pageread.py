"""What is drawn on a page, sorted into pieces of text, straight lines, colored areas, other drawings and pictures.

Every page is first copied upright onto a page of its own, so rotation and cropping are dealt with once. All
coordinates here are those of the page as the viewer sees it. `layout` turns these pieces into paragraphs,
tables and columns.
"""
from __future__ import annotations

import io
import math
import re
from dataclasses import dataclass, field, replace

import pymupdf
from PIL import Image

from . import fontnames, invisible_ink, links

_TEXT_FLAGS = pymupdf.TEXT_PRESERVE_WHITESPACE | pymupdf.TEXT_MEDIABOX_CLIP
_FILLED, _STROKED = 16, 32  # char_flags of a span: how its letters are painted
_MARKUP = {pymupdf.PDF_ANNOT_HIGHLIGHT: "highlight", pymupdf.PDF_ANNOT_UNDERLINE: "underline",
           pymupdf.PDF_ANNOT_SQUIGGLY: "underline", pymupdf.PDF_ANNOT_STRIKE_OUT: "strike"}
_DROPPED = (*_MARKUP, pymupdf.PDF_ANNOT_TEXT, pymupdf.PDF_ANNOT_POPUP, pymupdf.PDF_ANNOT_FILE_ATTACHMENT,
            pymupdf.PDF_ANNOT_REDACT)
THIN = 2.6  # points; a filled area this thin is a line
WHITE = 0xFFFFFF
MAX_DRAWINGS = 20000  # maps and technical drawings: beyond this a page is not searched for tables
MAX_IMAGES = 400  # per page
_PICTURE_DPI = 220
_MAX_PIXELS = 12_000_000

# Letters of the Symbol and Wingdings fonts, as MuPDF reports them, that have a real character.
_SYMBOLS = {0xF0B7: "•", 0xF0A7: "▪", 0xF0A8: "▫", 0xF0D8: "➢", 0xF0FC: "✓", 0xF0FB: "✗", 0xF06F: "□", 0xF0FE: "☑",
            0xF0FD: "☒", 0xF071: "❑", 0xF076: "❖", 0xF06E: "■", 0xF06C: "●", 0xF0E0: "→", 0xF02D: "–", 0xF0A3: "≤",
            0xF0B3: "≥", 0xF0B0: "°", 0xF0B1: "±", 0xF0D7: "×", 0xF0B4: "×", 0xF020: " "}


@dataclass(frozen=True)
class Style:
    font: str = "Arial"
    generic: str = "sans"
    size: float = 11.0
    bold: bool = False
    italic: bool = False
    color: int = 0  # 0xRRGGBB
    underline: bool = False
    strike: bool = False
    back: int | None = None  # color behind the letters
    rise: int = 0  # 1: superscript, -1: subscript
    link: str = ""  # an address, or "#<page>" for a place in the document


@dataclass
class Bit:
    """A word, or a part of one, in a single style."""
    text: str
    x0: float
    x1: float
    style: Style
    gap: bool = False  # a space before it
    base: float = 0.0  # its own baseline, which is not that of the line if it is raised or lowered


@dataclass
class Seg:
    """Words that stand next to each other on one line."""
    bits: list[Bit]
    base: float  # y of the baseline
    size: float
    marker: str = ""  # "•", "1.", "a)" in front of the text (which then starts after it)
    marker_x: float = 0.0
    marker_style: Style | None = None

    @property
    def x0(self) -> float:
        return self.bits[0].x0

    @property
    def x1(self) -> float:
        return self.bits[-1].x1

    @property
    def y0(self) -> float:
        return self.base - 0.78 * self.size

    @property
    def y1(self) -> float:
        return self.base + 0.22 * self.size

    @property
    def rect(self) -> pymupdf.Rect:
        return pymupdf.Rect(self.marker_x if self.marker else self.x0, self.y0, self.x1, self.y1)

    @property
    def text(self) -> str:
        return "".join((" " if b.gap and i else "") + b.text for i, b in enumerate(self.bits))

    @property
    def bold(self) -> bool:
        return all(b.style.bold for b in self.bits)


@dataclass
class Edge:
    """A straight horizontal or vertical line."""
    pos: float  # y of a horizontal, x of a vertical line
    a: float
    b: float
    width: float = 0.0  # 0: the invisible side of a colored area
    color: int = 0


@dataclass
class Fill:
    rect: pymupdf.Rect
    color: int


@dataclass
class Picture:
    rect: pymupdf.Rect
    data: bytes
    ext: str  # "png" | "jpeg"
    behind: bool = False  # drawn behind the text
    key: str = ""  # the same for the same picture


@dataclass
class Turned:
    """A line of text that does not run from left to right."""
    text: str
    style: Style
    center: pymupdf.Point
    length: float
    angle: float  # degrees clockwise


@dataclass
class RawPage:
    number: int  # in the source document
    width: float
    height: float
    segs: list[Seg] = field(default_factory=list)
    turned: list[Turned] = field(default_factory=list)
    across: list[Edge] = field(default_factory=list)  # horizontal lines
    down: list[Edge] = field(default_factory=list)
    fills: list[Fill] = field(default_factory=list)
    art: list[pymupdf.Rect] = field(default_factory=list)  # areas of all other drawings
    pictures: list[Picture] = field(default_factory=list)
    background: int = WHITE  # color of the whole page
    scanned: bool = False  # only a picture: there is no text to edit
    recognized: bool = False  # a scan whose text was recognized by another program


# ---- the document --------------------------------------------------------------------------------

class Source:
    """The document to convert: a private copy without invisible ink, with comments and forms drawn in."""

    def __init__(self, data: bytes, password: str | None = None):
        self.doc = pymupdf.open("pdf", data)
        if self.doc.needs_pass:
            self.doc.authenticate(password or "")
        invisible_ink.remove_all(self.doc)
        self.unapplied = False  # there are redaction marks that were never applied
        self._markup: dict[int, list[tuple[str, pymupdf.Rect, int]]] = {}
        self._links: dict[int, list[links.Link]] = {}
        for page in self.doc:
            self._links[page.number] = links.read(page)
        self._take_annotations()

    def close(self) -> None:
        self.doc.close()

    def _take_annotations(self) -> None:
        for page in self.doc:
            to_display = page.rotation_matrix
            for annot in list(page.annots() or ()):
                kind = annot.type[0]
                if kind not in _DROPPED:
                    continue
                self.unapplied = self.unapplied or kind == pymupdf.PDF_ANNOT_REDACT
                points = annot.vertices or []
                if kind in _MARKUP and len(points) >= 4:
                    color = _rgb(annot.colors.get("stroke") or (1, 0.9, 0))
                    for i in range(0, len(points) - 3, 4):
                        rect = pymupdf.Quad([pymupdf.Point(p) for p in points[i:i + 4]]).rect * to_display
                        self._markup.setdefault(page.number, []).append((_MARKUP[kind], rect, color))
                page.delete_annot(annot)
        try:
            self.doc.bake()
        except Exception:  # a broken form is left out rather than stopping the conversion
            pass

    def read(self, pno: int) -> "tuple[RawPage, Canvas]":
        page_links, markup = self._links.get(pno, []), self._markup.get(pno, [])
        canvas = Canvas(self.doc, pno)
        turn = canvas.sideways()
        if turn:  # a page that was scanned or printed sideways: turn it so that it can be read
            canvas.close()
            canvas = Canvas(self.doc, pno, turn)
            page_links = [replace(link, rect=canvas.moved(link.rect)) for link in page_links]
            markup = [(kind, canvas.moved(rect), color) for kind, rect, color in markup]
        return canvas.read(page_links, markup), canvas


def _rgb(color) -> int:
    """0xRRGGBB of a MuPDF color (gray, RGB or CMYK parts from 0 to 1)."""
    if color is None:
        return 0
    parts = [min(max(float(c), 0), 1) for c in color]
    if len(parts) == 1:
        parts *= 3
    elif len(parts) == 4:
        c, m, y, k = parts
        parts = [(1 - c) * (1 - k), (1 - m) * (1 - k), (1 - y) * (1 - k)]
    r, g, b = (round(p * 255) for p in parts[:3])
    return r << 16 | g << 8 | b


class Canvas:
    """One page, upright on a page of its own."""

    def __init__(self, source: pymupdf.Document, pno: int, extra: int = 0):
        page = source[pno]
        self.number = pno
        shown = page.rotation
        turn = (shown + extra) % 360
        self._moved = ~page.rotation_matrix
        page.set_rotation(turn)
        self._moved = self._moved * page.rotation_matrix
        rect = page.rect
        self.doc = pymupdf.open()
        self.page = self.doc.new_page(width=max(rect.width, 3), height=max(rect.height, 3))
        page.set_rotation(0)
        try:
            self.page.show_pdf_page(self.page.rect, source, pno, rotate=-turn, clip=page.rect)
        except ValueError:  # an empty page
            pass
        finally:
            page.set_rotation(shown)
        self._bare: pymupdf.Page | None = None

    def moved(self, rect: pymupdf.Rect) -> pymupdf.Rect:
        """A place on the page as the viewer shows it, on this one."""
        return pymupdf.Rect(rect) * self._moved

    def sideways(self) -> int:
        """How far to turn the page if nearly all of its text runs up, down or upside down, else 0."""
        count = {0: 0, 90: 0, 180: 0, 270: 0}
        for block in self.page.get_text("dict", flags=_TEXT_FLAGS)["blocks"]:
            for line in block.get("lines", ()):
                x, y = line["dir"]
                letters = sum(len(s["text"].strip()) for s in line["spans"])
                turn = 0 if x > 0.99 else 180 if x < -0.99 else 270 if y > 0.99 else 90 if y < -0.99 else None
                if turn is not None:
                    count[turn] += letters
        best = max(count, key=lambda k: count[k])
        return best if count[best] > 30 and count[best] > 0.85 * sum(count.values()) else 0

    def close(self) -> None:
        if self._bare is not None:
            self._bare.parent.close()
        self.doc.close()

    def read(self, page_links: list[links.Link], markup: list[tuple[str, pymupdf.Rect, int]]) -> RawPage:
        page = self.page
        raw = RawPage(self.number, page.rect.width, page.rect.height)
        shown, hidden = _read_text(page, raw.turned)
        images = page.get_image_info(xrefs=True)[:MAX_IMAGES]
        covered = max((_part(pymupdf.Rect(i["bbox"]) & page.rect, page.rect) for i in images), default=0)
        strips = sum(_part(pymupdf.Rect(i["bbox"]) & page.rect, page.rect) for i in images)
        letters = [c for c in shown if not c.text.isspace()]
        broken = sum(c.text == "\ufffd" or "\ue000" <= c.text <= "\uf8ff" for c in letters)
        if len(letters) > 20 and broken > 0.3 * len(letters):  # the font does not say what its letters mean
            letters = shown = []
            covered = 1
        if max(covered, strips) > 0.7 and len(letters) < 15 + 0.05 * len(hidden):
            real = sum(not c.text.isspace() for c in hidden)
            if real > 20:
                raw.recognized = True
                raw.segs = _segments(hidden, page_links, [])
            else:
                raw.scanned = True
                raw.turned.clear()
                raw.pictures = [self.picture(page.rect, dpi=200, photo=True)]
            return raw
        _read_drawings(page, raw)
        raw.segs = _segments(shown, page_links, markup)
        _take_text_lines(raw)
        raw.pictures = [p for i in images if (p := self._image(i)) is not None and not self._is_blank(p.rect)]
        return raw

    # ---- pictures ------------------------------------------------------------------------

    def bare(self) -> pymupdf.Page:
        """This page without its text."""
        if self._bare is None:
            doc = pymupdf.open("pdf", self.doc.tobytes())
            page = doc[0]
            page.add_redact_annot(page.rect, fill=False)
            page.apply_redactions(images=pymupdf.PDF_REDACT_IMAGE_NONE, graphics=pymupdf.PDF_REDACT_LINE_ART_NONE,
                                  text=pymupdf.PDF_REDACT_TEXT_REMOVE)
            self._bare = doc[0]
        return self._bare

    def picture(self, rect: pymupdf.Rect, text: bool = True, dpi: float = _PICTURE_DPI, photo: bool = False,
                behind: bool = False) -> Picture:
        """An area of the page as a picture."""
        page = self.page if text else self.bare()
        area = pymupdf.Rect(rect) & page.rect
        zoom = min(dpi / 72, math.sqrt(_MAX_PIXELS / max(area.width * area.height, 1)))
        pix = page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), clip=area, alpha=False)
        return Picture(area, *_encoded(pix, photo), behind=behind)

    def _is_blank(self, rect: pymupdf.Rect) -> bool:
        """Nothing but white can be seen there."""
        zoom = min(64 / rect.width, 64 / rect.height, 4)
        seen = self.page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), clip=rect, alpha=False).samples
        return seen.count(255) == len(seen)

    def _image(self, info: dict) -> Picture | None:
        full = pymupdf.Rect(info["bbox"])
        rect = full & self.page.rect
        if rect.is_empty or rect.width < 3 or rect.height < 3:
            return None
        key = f"{info.get('digest', b'').hex()}"
        a, b, c, d, _e, _f = info["transform"]
        upright = a > 0 and d > 0 and abs(b) < 0.01 * a and abs(c) < 0.01 * d
        whole = _part(rect, full) > 0.99
        if info["xref"] and upright and whole and not info.get("has-mask"):
            stored = self._stored(info["xref"], rect)
            if stored:
                return Picture(rect, *stored, key=key)
        dpi = min(max(72 * info["width"] / max(full.width, 1), 96), 300) if upright else _PICTURE_DPI
        made = self.picture(rect, text=False, dpi=dpi, photo=info["width"] * info["height"] > 60000)
        return replace(made, key=key)

    def _stored(self, xref: int, rect: pymupdf.Rect) -> tuple[bytes, str] | None:
        """The picture as it is in the file, if that is what the page shows: it may be cut, masked or recolored."""
        try:
            found = self.doc.extract_image(xref)
            if not found or found["ext"] not in ("jpeg", "jpg", "png") or found["width"] * found["height"] > 4 * _MAX_PIXELS:
                return None
            image = Image.open(io.BytesIO(found["image"]))
            if image.mode not in ("RGB", "L", "P", "1"):
                return None
            zoom = min(48 / rect.width, 48 / rect.height)
            pix = self.bare().get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), clip=rect, alpha=False)
            seen = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
            small = image.convert("RGB").resize(seen.size, Image.Resampling.BOX)
        except Exception:  # a damaged picture is drawn from the page instead
            return None
        a, b = seen.tobytes(), small.tobytes()
        if sum(abs(x - y) for x, y in zip(a, b)) / len(a) > 12:
            return None
        if max(image.size) * 72 / max(rect.width, rect.height) > 400:  # far more pixels than anyone sees
            return None
        return found["image"], "jpeg" if found["ext"] in ("jpg", "jpeg") else "png"


def _part(rect: pymupdf.Rect, of: pymupdf.Rect) -> float:
    return 0 if rect.is_empty else rect.width * rect.height / max(of.width * of.height, 1e-6)


def _encoded(pix: pymupdf.Pixmap, photo: bool) -> tuple[bytes, str]:
    if photo:
        return pix.tobytes("jpg", jpg_quality=88), "jpeg"
    image = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
    out = io.BytesIO()
    if image.getcolors(256) is not None:
        image = image.convert("P", palette=Image.Palette.ADAPTIVE)
    image.save(out, "PNG", optimize=True)
    return out.getvalue(), "png"


# ---- text ----------------------------------------------------------------------------------------

@dataclass
class _Char:
    text: str
    x0: float
    x1: float
    base: float
    style: Style
    line: int


def _clean(char: str) -> str:
    code = ord(char[0])
    if code in _SYMBOLS:
        return _SYMBOLS[code]
    return " " if char in "\t\u00a0\u2007\u202f\r\n" else char


def _read_text(page: pymupdf.Page, turned: list[Turned]) -> tuple[list[_Char], list[_Char]]:
    """The letters that are painted, and those that are there but cannot be seen."""
    shown: list[_Char] = []
    hidden: list[_Char] = []
    seen: dict[tuple, list[_Char]] = {}
    number = 0
    for block in page.get_text("rawdict", flags=_TEXT_FLAGS)["blocks"]:
        for line in block.get("lines", ()):
            number += 1
            ux, uy = line["dir"]
            level = ux > 0.999
            spans = line["spans"]
            if not level:
                _add_turned(spans, ux, uy, turned)
                continue
            for span in spans:
                size = round(span["size"], 2)
                if size < 1:
                    continue
                face = fontnames.face(span["font"], span["flags"])
                painted = span.get("char_flags", _FILLED) & (_FILLED | _STROKED) and span.get("alpha", 255) > 0
                style = Style(face.family, face.generic, size, face.bold, face.italic, span["color"] & WHITE)
                for c in span["chars"]:
                    x0, _y0, x1, _y1 = c["bbox"]
                    base = c["origin"][1]
                    if not (-1 < (x0 + x1) / 2 < page.rect.width + 1 and 0 < base < page.rect.height + size):
                        continue
                    char = _Char(_clean(c["c"]), x0, x1, base, style, number)
                    if not painted:
                        hidden.append(char)
                        continue
                    if not char.text.isspace():
                        # Some programs print a letter twice, slightly apart, to make it bold or to add a shadow.
                        cell = (char.text, round(x0 / 4), round(base / 4))
                        twin = next((o for dx in (-1, 0, 1) for dy in (-1, 0, 1)
                                     for o in seen.get((cell[0], cell[1] + dx, cell[2] + dy), ())
                                     if abs(o.x0 - x0) < 0.12 * size and abs(o.base - base) < 0.12 * size), None)
                        if twin is not None:
                            twin.style = replace(twin.style, bold=True)
                            continue
                        seen.setdefault(cell, []).append(char)
                    shown.append(char)
    return shown, hidden


def _add_turned(spans: list[dict], ux: float, uy: float, turned: list[Turned]) -> None:
    text = "".join(_clean(c["c"]) for s in spans for c in s["chars"]).strip()
    visible = [s for s in spans if s.get("char_flags", _FILLED) & (_FILLED | _STROKED) and s.get("alpha", 255) > 0]
    if not text or not visible:
        return
    span = max(visible, key=lambda s: len(s["chars"]))
    face = fontnames.face(span["font"], span["flags"])
    first, last = spans[0]["chars"][0], spans[-1]["chars"][-1]
    start = pymupdf.Point(first["origin"])
    end = pymupdf.Rect(last["bbox"])
    length = max((p.x - start.x) * ux + (p.y - start.y) * uy for p in (end.tl, end.tr, end.bl, end.br))
    if min(abs(ux), abs(uy)) > 0.05:  # the box around a slanted letter is wider than the letter
        length -= 0.5 * span["size"]
    length = max(length, 0.3 * span["size"])
    up = 0.28 * span["size"]  # from the baseline to the middle of the letters
    center = pymupdf.Point(start.x + ux * length / 2 + uy * up, start.y + uy * length / 2 - ux * up)
    turned.append(Turned(text, Style(face.family, face.generic, round(span["size"], 2), face.bold, face.italic,
                                     span["color"] & WHITE), center, length, math.degrees(math.atan2(uy, ux))))


def _segments(chars: list[_Char], page_links: list[links.Link], markup: list[tuple[str, pymupdf.Rect, int]]) -> list[Seg]:
    """Letters joined to words, and words to pieces of a line."""
    areas = [(l.rect, l.uri or f"#{l.target}") for l in page_links if l.uri or l.target >= 0]
    pieces: list[Seg] = []
    last: _Char | None = None  # the last letter that is not a space
    space = False
    for char in chars:
        if char.text.isspace():
            space = True
            continue
        style = _decorated(char, areas, markup)
        size = style.size
        joined = (last is not None and char.line == last.line and abs(char.base - last.base) < 0.5 * size
                  and -0.5 * size < char.x0 - last.x1 < 0.9 * max(size, last.style.size))
        if not joined:
            pieces.append(Seg([Bit(char.text, char.x0, char.x1, style, base=char.base)], char.base, size))
        else:
            bit = pieces[-1].bits[-1]
            if space or char.x0 - last.x1 > 0.22 * size or bit.style != style:
                pieces[-1].bits.append(Bit(char.text, char.x0, char.x1, style,
                                           space or char.x0 - last.x1 > 0.22 * size, char.base))
            else:
                bit.text += char.text
                bit.x1 = max(bit.x1, char.x1)
        last, space = char, False
        if joined and char.base != pieces[-1].base and size >= pieces[-1].size:
            pieces[-1].base = char.base
        pieces[-1].size = max(pieces[-1].size, size)
    return _join_rows(pieces)


def _decorated(char: _Char, areas, markup) -> Style:
    """The letter's style with the link and the marks of comments over it."""
    if not areas and not markup:
        return char.style
    style = char.style
    middle = pymupdf.Point((char.x0 + char.x1) / 2, char.base - 0.3 * style.size)
    for rect, target in areas:
        if middle in rect:
            style = replace(style, link=target)
            break
    for kind, rect, color in markup:
        if middle in rect:
            style = (replace(style, back=color) if kind == "highlight" else replace(style, underline=True)
                     if kind == "underline" else replace(style, strike=True))
    return style


def _join_rows(pieces: list[Seg]) -> list[Seg]:
    """Join pieces that stand directly next to each other, and mark raised and lowered letters."""
    pieces.sort(key=lambda s: (s.base, s.x0))
    out: list[Seg] = []
    for seg in pieces:
        best = None
        for other in reversed(out[-80:]):
            if seg.base - other.base > 1.2 * max(seg.size, other.size):
                break
            big = max(seg.size, other.size)
            level = abs(seg.base - other.base) <= 0.12 * big
            raised = abs(seg.base - other.base) <= 0.6 * big and min(seg.size, other.size) < 0.8 * big
            if not level and not raised:
                continue
            left, right = (other, seg) if other.x0 <= seg.x0 else (seg, other)
            gap = right.x0 - left.x1
            if -0.35 * big < gap < (0.9 if level else 0.3) * big:
                best = (other, left, right, gap)
                break
        if best is None:
            out.append(seg)
            continue
        other, left, right, gap = best
        right.bits[0].gap = gap > 0.18 * min(left.size, right.size)
        main = max((other, seg), key=lambda s: (s.size, s.x1 - s.x0))
        other.bits, other.base, other.size = left.bits + right.bits, main.base, main.size
    for seg in out:
        for bit in seg.bits:
            if bit.style.size < 0.8 * seg.size and len(seg.bits) > 1:
                lower = bit.base - seg.base
                if lower < -0.12 * seg.size or lower > 0.05 * seg.size:
                    bit.style = replace(bit.style, rise=-1 if lower > 0 else 1, size=seg.size)
    return out


# ---- drawings --------------------------------------------------------------------------------------

def _is_box(items: list, rect: pymupdf.Rect) -> bool:
    """A rectangle, also one with rounded corners or drawn as four lines."""
    lines = [i for i in items if i[0] == "l"]
    curves = [i for i in items if i[0] == "c"]
    if len(items) > 12 or len(lines) + len(curves) != len(items) or len(curves) not in (0, 4, 8) or len(lines) < 2:
        return False
    length = 0.0
    for _, p, q in lines:
        if min(abs(p.x - q.x), abs(p.y - q.y)) > 0.5:
            return False
        length += abs(p.x - q.x) + abs(p.y - q.y)
    if not curves and len(lines) < 3:
        return False
    return length > (0.6 if curves else 0.7) * 2 * (rect.width + rect.height)


def _read_drawings(page: pymupdf.Page, raw: RawPage) -> None:
    drawings = page.get_cdrawings()
    if len(drawings) > MAX_DRAWINGS:
        raw.art.append(page.rect)
        return
    limits = page.rect
    for d in drawings:
        full = pymupdf.Rect(d["rect"])
        rect = full & (limits + (-1, -1, 1, 1))
        if full.x1 < 0 or full.y1 < 0 or full.x0 > limits.x1 or full.y0 > limits.y1:
            continue
        fill = _rgb(d["fill"]) if d.get("fill") is not None and d.get("fill_opacity", 1) > 0.05 else None
        stroke = _rgb(d["color"]) if d.get("color") is not None and d.get("stroke_opacity", 1) > 0.05 else None
        if fill is not None and (d.get("fill_opacity") or 1) < 1:
            fill = _lighter(fill, d["fill_opacity"])
        width = d.get("width") or 0.5
        items = [(i[0], *(pymupdf.Point(p) for p in i[1:3])) if i[0] == "l" else i for i in d["items"]]
        boxes = [pymupdf.Rect(i[1]).normalize() for i in items if i[0] == "re"]
        boxes += [pymupdf.Quad(i[1]).rect for i in items if i[0] == "qu" and pymupdf.Quad(i[1]).is_rectangular
                  and abs(i[1][0][1] - i[1][1][1]) < 0.5]
        if len(boxes) != len(items):
            if min(rect.width, rect.height) <= THIN and fill is not None and stroke is None:
                boxes = [rect]
            elif all(i[0] == "l" and min(abs(i[1].x - i[2].x), abs(i[1].y - i[2].y)) < 0.7 for i in items) \
                    and stroke is not None and fill is None:
                for _, p, q in items:
                    _add_line(raw, p, q, width, stroke)
                continue
            elif _is_box(items, rect):
                boxes = [rect]
            else:
                if fill != WHITE or stroke not in (None, WHITE):
                    raw.art.append(rect if rect.width > 0 and rect.height > 0 else rect + (-0.5, -0.5, 0.5, 0.5))
                continue
        for box in boxes:
            _add_box(raw, box, fill, stroke, width)
    raw.across, raw.down = merge(raw.across), merge(raw.down)
    for f in raw.fills:
        if _part(f.rect & limits, limits) > 0.95:
            raw.background = f.color
    raw.fills = _visible_fills(raw.fills, limits, raw.background)
    for f in raw.fills:  # the padding of a colored cell is often drawn as strips of the same color
        r = f.rect + (-THIN, -THIN, THIN, THIN)
        raw.across = [e for e in raw.across if e.color != f.color or not (
            r.y0 <= e.pos <= r.y1 and e.a < f.rect.x1 and e.b > f.rect.x0)]
        raw.down = [e for e in raw.down if e.color != f.color or not (
            r.x0 <= e.pos <= r.x1 and e.a < f.rect.y1 and e.b > f.rect.y0)]


def _lighter(color: int, opacity: float) -> int:
    parts = [round(255 - (255 - (color >> s & 255)) * opacity) for s in (16, 8, 0)]
    return parts[0] << 16 | parts[1] << 8 | parts[2]


def _add_line(raw: RawPage, p: pymupdf.Point, q: pymupdf.Point, width: float, color: int) -> None:
    if color == WHITE:
        return
    if abs(p.y - q.y) <= abs(p.x - q.x):
        raw.across.append(Edge((p.y + q.y) / 2, min(p.x, q.x), max(p.x, q.x), width, color))
    else:
        raw.down.append(Edge((p.x + q.x) / 2, min(p.y, q.y), max(p.y, q.y), width, color))


def _add_box(raw: RawPage, box: pymupdf.Rect, fill: int | None, stroke: int | None, width: float) -> None:
    w, h = box.width, box.height
    if fill is not None and min(w, h) <= THIN:
        if fill == WHITE:
            return
        thin = min(w, h)
        if h <= w or max(w, h) <= THIN:
            raw.across.append(Edge((box.y0 + box.y1) / 2, box.x0, box.x1, thin, fill))
        if w < h or max(w, h) <= THIN:
            raw.down.append(Edge((box.x0 + box.x1) / 2, box.y0, box.y1, thin, fill))
        return
    if fill is not None:
        raw.fills.append(Fill(box, fill))
    if stroke is not None and stroke != WHITE:
        tl, tr, bl, br = box.tl, box.tr, box.bl, box.br
        for p, q in ((tl, tr), (bl, br), (tl, bl), (tr, br)):
            if p != q:
                _add_line(raw, p, q, width, stroke)


def _visible_fills(fills: list[Fill], limits: pymupdf.Rect, background: int) -> list[Fill]:
    """Without areas that change nothing: white on white, or a color inside the same color."""
    out: list[Fill] = []
    for f in fills:
        rect = f.rect & limits
        if rect.is_empty or _part(rect, limits) > 0.95:  # the background of the whole page
            continue
        under = next((o for o in reversed(out) if _part(o.rect & rect, rect) > 0.98), None)
        if f.color == (under.color if under else background):
            continue
        if len(out) < 4000:
            out.append(Fill(rect, f.color))
    return out


def merge(edges: list[Edge], tolerance: float = 1.0, gap: float = 2.5) -> list[Edge]:
    """Pieces of the same line joined, if they have the same color."""
    edges = sorted(edges, key=lambda e: e.pos)
    rows: list[list[Edge]] = []
    for e in edges:
        if rows and e.pos - rows[-1][-1].pos <= tolerance and e.pos - rows[-1][0].pos <= 2 * tolerance:
            rows[-1].append(e)
        else:
            rows.append([e])
    out = []
    for row in rows:
        pos = sum(e.pos * (e.b - e.a + 0.1) for e in row) / sum(e.b - e.a + 0.1 for e in row)
        current: Edge | None = None
        longest = 0.0
        for e in sorted(row, key=lambda e: e.a):
            if current is not None and e.a - current.b <= gap and (e.color == current.color or e.b <= current.b + 0.5
                                                                   or min(e.b - e.a, current.b - current.a) <= THIN):
                if e.b - e.a > longest:
                    current.color, current.width, longest = e.color, e.width or current.width, e.b - e.a
                current.b = max(current.b, e.b)
            else:
                current, longest = Edge(pos, e.a, e.b, e.width, e.color), e.b - e.a
                out.append(current)
    return out


def _take_text_lines(raw: RawPage) -> None:
    """Lines under and through words, and color behind them, become part of the text's style."""
    if not raw.segs:
        return
    rows = sorted(raw.segs, key=lambda s: s.base)
    used: list[Edge] = []
    for edge in raw.across:
        if any(abs(v.pos - x) < 3 and v.a - 2 <= edge.pos <= v.b + 2 for v in raw.down for x in (edge.a, edge.b)):
            continue  # the side of a box
        for kind, low, high in (("underline", -0.06, 0.27), ("strike", -0.45, -0.15)):
            near = [s for s in rows if low * s.size <= edge.pos - s.base <= high * s.size
                    and s.x1 > edge.a and s.x0 < edge.b]
            bits = [b for s in near for b in s.bits if (min(b.x1, edge.b) - max(b.x0, edge.a)) > 0.5 * (b.x1 - b.x0)]
            if not bits:
                continue
            covered = max(b.x1 for b in bits) - min(b.x0 for b in bits)
            inside = sum(b.x1 - b.x0 for b in bits)
            if covered > 0.8 * (edge.b - edge.a) - 3 and inside > 0.5 * (edge.b - edge.a):
                for b in bits:
                    b.style = replace(b.style, **{kind: True})
                used.append(edge)
                break
    raw.across = [e for e in raw.across if not any(e is u for u in used)]
    kept = []
    for f in raw.fills:
        bits = [(s, b) for s in rows if f.rect.y0 - 2 < s.y0 + 0.3 * s.size and s.y1 - 0.3 * s.size < f.rect.y1 + 2
                for b in s.bits if f.rect.x0 - 1.5 <= (b.x0 + b.x1) / 2 <= f.rect.x1 + 1.5]
        lines = {id(s) for s, _ in bits}
        if len(lines) == 1:
            seg = bits[0][0]
            width = max(b.x1 for _, b in bits) - min(b.x0 for _, b in bits)
            if f.rect.height < 1.5 * seg.size and f.rect.width < width + 0.8 * seg.size:
                for _, b in bits:
                    b.style = replace(b.style, back=f.color)
                continue
        kept.append(f)
    raw.fills = kept


def printable(text: str) -> str:
    """Text without the characters XML does not allow."""
    return re.sub(r"[^\t\n\x20-\ud7ff\ue000-\ufffd\U00010000-\U0010ffff]", "", text)
