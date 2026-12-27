"""Takes the text off a page: the page without its letters, and every letter as a loose piece.

Used by effects on screen only; the document is never changed (the work happens on a copy of the page).
"""
from __future__ import annotations

from dataclasses import dataclass, field

import pymupdf
from PIL import Image, ImageChops

from . import reading

# More pieces than this are not animated one by one: the text then comes off in words, and after that in lines.
MAX_PIECES = 2200
UNITS = ("letters", "words", "lines")
_FAINT = 14  # pixel differences up to this do not count as ink


@dataclass
class Piece:
    x: float  # center of its picture, in pixels
    y: float
    shape: tuple  # pieces with the same shape share a picture


@dataclass
class LooseText:
    width: int
    height: int
    bare: bytes  # RGB pixels of the page without its text, as shown on screen
    pieces: list[Piece] = field(default_factory=list)
    shapes: dict[tuple, tuple[int, int, bytes]] = field(default_factory=dict)  # width, height, RGBA pixels


def _single_page(doc: pymupdf.Document, pno: int) -> pymupdf.Document:
    """A copy of the page on which everything, comments and form fields included, is plain page content."""
    copy = pymupdf.open()
    copy.insert_pdf(doc, from_page=pno, to_page=pno, links=False)
    copy.bake()  # otherwise removing the text would remove whole text boxes
    return copy


def _remove_text(doc: pymupdf.Document) -> None:
    page = doc[0]
    page.add_redact_annot((page.rect + (-9, -9, 9, 9)) * page.derotation_matrix, fill=False)
    page.apply_redactions(images=pymupdf.PDF_REDACT_IMAGE_NONE, graphics=pymupdf.PDF_REDACT_LINE_ART_NONE,
                          text=pymupdf.PDF_REDACT_TEXT_REMOVE)


def _render(doc: pymupdf.Document, scale: float, mode: str) -> Image.Image:
    pix = doc[0].get_pixmap(matrix=pymupdf.Matrix(scale, scale), alpha=False)
    pixels = reading.recolor(mode, pix.width, pix.height, pix.samples)
    return Image.frombytes("RGB", (pix.width, pix.height), pixels)


def _char_box(char: dict, size: float, direction: tuple[float, float]) -> pymupdf.Rect:
    """The box of a character without the font's extra line height, which would reach into the next line."""
    box = pymupdf.Rect(char["bbox"])
    x, y = char["origin"]
    ux, uy = direction
    up, down = 0.98 * size, 0.3 * size
    if abs(uy) < 1e-3:
        top, bottom = (y - up, y + down) if ux > 0 else (y - down, y + up)
        box.y0, box.y1 = max(box.y0, top), min(box.y1, bottom)
    elif abs(ux) < 1e-3:
        left, right = (x - down, x + up) if uy < 0 else (x - up, x + down)
        box.x0, box.x1 = max(box.x0, left), min(box.x1, right)
    return box


def _spans(page: pymupdf.Page):
    """(shape key, color, [(character, box, origin)]) for every line and run of text, in page space."""
    flags = pymupdf.TEXTFLAGS_RAWDICT & ~pymupdf.TEXT_PRESERVE_IMAGES
    for block in page.get_text("rawdict", flags=flags)["blocks"]:
        for line in block.get("lines", ()):
            runs = []
            for span in line["spans"]:
                c = span["color"]
                style = (span["font"], round(span["size"], 1), c, tuple(round(v, 2) for v in line["dir"]))
                runs.append((style, (c >> 16 & 255, c >> 8 & 255, c & 255),
                             [(ch["c"], _char_box(ch, span["size"], line["dir"]), pymupdf.Point(ch["origin"]))
                              for ch in span["chars"]]))
            yield runs


def _units(lines, unit: str):
    """(shape key, color, box, a fixed point of the shape) of every letter, word or line."""
    serial = 0
    for runs in lines:
        if unit == "letters":
            for style, color, chars in runs:
                for ch, box, origin in chars:
                    if not ch.isspace():
                        yield (style, ch), color, box, origin
            continue
        group: list = []
        for style, color, chars in [*runs, (None, None, [(" ", None, None)])]:
            for ch, box, _origin in chars:
                if not ch.isspace():
                    if group and group[1] == color:
                        group[2] |= box
                        continue
                    if not group:
                        group = [style, color, pymupdf.Rect(box)]
                        continue
                elif not group or (unit == "lines" and style is not None):
                    continue
                serial += 1
                yield (group[0], serial), group[1], group[2], group[2].tl
                group = [style, color, pymupdf.Rect(box)] if not ch.isspace() else []


def extract(doc: pymupdf.Document, pno: int, scale: float, mode: str = reading.NORMAL,
            limit: int = MAX_PIECES) -> LooseText:
    """Separate the text of a page from the rest, at `scale` pixels per point and in the colors of `mode`."""
    with _single_page(doc, pno) as copy:
        page = copy[0]
        lines = list(_spans(page))
        m = page.rotation_matrix * pymupdf.Matrix(scale, scale)
        full = _render(copy, scale, mode)
        _remove_text(copy)
        bare = _render(copy, scale, mode)
    out = LooseText(full.width, full.height, bare.tobytes())
    # One number per pixel for how much ink is there: the difference between the page with and without text.
    ink = ImageChops.difference(full, bare).convert("L", (1 / 3, 1 / 3, 1 / 3, 0))
    solid = ink.point([0] * _FAINT + [255] * (256 - _FAINT))
    for unit in UNITS:
        units = list(_units(lines, unit))
        if len(units) <= limit:
            break
    colors: dict[tuple, tuple] = {}
    middles: dict[tuple, pymupdf.Point] = {}  # from the fixed point of a shape to the center of its picture
    for key, color, box, origin in units:
        r = box * m
        x0, y0 = max(0, round(r.x0)), max(0, round(r.y0))
        x1, y1 = min(full.width, round(r.x1)), min(full.height, round(r.y1))
        if x1 <= x0 or y1 <= y0:
            continue
        tight = solid.crop((x0, y0, x1, y1)).getbbox()
        if tight is None:  # invisible text, or text that belongs to a picture
            continue
        spot = (x0 + tight[0], y0 + tight[1], x0 + tight[2], y0 + tight[3])
        if key not in out.shapes:
            middles[key] = pymupdf.Point((spot[0] + spot[2]) / 2, (spot[1] + spot[3]) / 2) - origin * m
            if color not in colors:
                colors[color] = reading.recolor_one(mode, color)
            out.shapes[key] = _cut(ink, bare, spot, colors[color])
        middle = origin * m + middles[key]
        out.pieces.append(Piece(middle.x, middle.y, key))
    return out


def _cut(ink: Image.Image, bare: Image.Image, box, color: tuple[int, int, int]) -> tuple[int, int, bytes]:
    """The letter in `box` as a picture with a transparent background."""
    back = bare.crop(box).resize((1, 1), Image.Resampling.BOX).getpixel((0, 0))
    full = max(1.0, sum(abs(a - b) for a, b in zip(color, back)) / 3)  # the difference where ink covers fully
    picture = Image.new("RGBA", (box[2] - box[0], box[3] - box[1]), color)
    picture.putalpha(ink.crop(box).point([min(255, round(v * 255 / full)) for v in range(256)]))
    return picture.width, picture.height, picture.tobytes()
