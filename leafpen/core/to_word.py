"""Writes a `layout.Layout` as a Word document (.docx).

The aim is a document that is pleasant to edit: real paragraphs, headings, lists and tables on the same pages as
the PDF, with one style for the running text and only differences from it written at each place. Everything comes
from an untrusted PDF, so every text goes through `_text` and nothing in the document can run or load anything.
"""
from __future__ import annotations

import hashlib
import io
import re
import statistics
import zipfile
from collections import Counter
from dataclasses import dataclass, field, replace

from . import fontnames, layout as lay, links
from .layout import COUNT_FIELD, PAGE_FIELD, Layout, PageFlow, Para, Rule, Table
from .pageread import Picture, Style, Turned, printable

MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
_NS = ('xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" '
       'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" '
       'xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing" '
       'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
       'xmlns:pic="http://schemas.openxmlformats.org/drawingml/2006/picture" '
       'xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006" '
       'xmlns:wps="http://schemas.microsoft.com/office/word/2010/wordprocessingShape"')
_REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/"
_HEAD = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
_LATIN_BULLETS = "•▪■□●○◦·–—-*o"
_MAX_PAGE = 1584  # points; Word allows no larger pages


def escape(text: str) -> str:
    return (printable(text).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;"))


def _tw(points: float) -> int:
    """Twentieths of a point."""
    return round(points * 20)


def _emu(points: float) -> int:
    return round(points * 12700)


def _hex(color: int) -> str:
    return f"{color & 0xFFFFFF:06X}"


# ---- paragraphs as they are written ----------------------------------------------------------------------------

@dataclass
class _P:
    """A paragraph of the document being put together; what comes after it may still change it."""
    content: str = ""
    style: str = ""  # style id; "" is the normal text
    mark: Style | None = None  # style of the paragraph mark
    align: str = "left"
    left: float = 0.0
    right: float = 0.0
    first: float = 0.0
    tabs: list[tuple[float, str, bool]] = field(default_factory=list)
    before: float = 0.0
    after: float = 0.0
    line: float | None = None  # multiple of the font's line height
    exact: float | None = None  # or a fixed height
    page_break: bool = False
    column_break: bool = False
    keep_next: bool = False
    number: tuple[int, int] | None = None  # list id, level
    list_indent: bool = False  # the indents are those of the list
    borders: str = ""
    anchors: str = ""  # drawings that belong to the page
    marks: str = ""  # bookmarks
    section: str = ""
    picture: bool = False
    single: tuple[float, float] | None = None  # (line height, part of `line` above 1) if it is one line long

    @property
    def is_text(self) -> bool:
        return self.exact is None


@dataclass
class _Face:
    """Heights of a line of text, in points."""
    line: float
    descent: float

    def above(self, multiple: float) -> float:
        return min(multiple, 1) * self.line - self.descent

    def below(self, multiple: float) -> float:
        return self.descent + max(multiple - 1, 0) * self.line


def _face(font: str, generic: str, size: float) -> _Face:
    m = fontnames.metrics(font, generic)
    return _Face(m.line * size, m.descent * size)


# ---- the package --------------------------------------------------------------------------------------------------

class _Part:
    """A part of the package with its links to others."""

    def __init__(self, package: "_Package"):
        self.package = package
        self.rels: list[tuple[str, str, bool]] = []

    def rel(self, kind: str, target: str, external: bool = False) -> str:
        entry = (kind, target, external)
        if entry not in self.rels:
            self.rels.append(entry)
        return f"rId{self.rels.index(entry) + 1}"

    def rels_xml(self) -> str:
        rows = "".join(f'<Relationship Id="rId{i}" Type="{_REL}{kind}" Target="{escape(target)}"'
                       f'{" TargetMode=" + chr(34) + "External" + chr(34) if external else ""}/>'
                       for i, (kind, target, external) in enumerate(self.rels, 1))
        return (f'{_HEAD}<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                f"{rows}</Relationships>")


class _Package:
    def __init__(self):
        self.media: dict[str, tuple[str, bytes]] = {}
        self.drawings = 0

    def add_picture(self, picture: Picture) -> str:
        digest = hashlib.sha1(picture.data).hexdigest()
        if digest not in self.media:
            self.media[digest] = (f"media/image{len(self.media) + 1}.{picture.ext}", picture.data)
        return self.media[digest][0]

    def next_id(self) -> int:
        self.drawings += 1
        return self.drawings


# ---- the document ---------------------------------------------------------------------------------------------------

class _Writer:
    def __init__(self, layout: Layout):
        self.layout = layout
        self.package = _Package()
        self.body = layout.body
        self.fonts: Counter = Counter()
        self.lists: dict[int, list[Para]] = {}
        self.normal_face = _face(self.body.font, self.body.generic, self.body.size)
        multiple = layout.body_pitch * self.body.size / self.normal_face.line
        self.normal_line = _round_line(multiple)
        self.shown = {f.number: i for i, f in enumerate(layout.pages)}
        self.targets: set[int] = set()
        self.headings: dict[int, tuple[Style, str]] = {}
        everything = [*self._blocks(), *lay.walk(layout.header), *lay.walk(layout.footer)]
        for p in everything:
            if p.list_id:
                self.lists.setdefault(p.list_id, []).append(p)
            for _, style in p.runs:
                m = re.fullmatch(r"#(\d+)", style.link)
                if m and int(m.group(1)) in self.shown:
                    self.targets.add(int(m.group(1)))
        for level in range(1, 5):
            mine = [p for p in everything if p.heading == level]
            if mine:
                count = Counter(self._plain(p.style) for p in mine)
                self.headings[level] = (count.most_common(1)[0][0], Counter(p.align for p in mine).most_common(1)[0][0])
        self.list_shapes = {k: self._list_shape(v) for k, v in self.lists.items()}
        text = "".join(p.text for p in everything)[:200_000]
        letters = sum(c.isalpha() for c in text)
        self.turkish = letters > 40 and sum(c in "ğışİĞŞ" for c in text) > 0.012 * letters

    def _blocks(self):
        for flow in self.layout.pages:
            for band in flow.bands:
                for column in band.columns:
                    yield from lay.walk(column)

    @staticmethod
    def _plain(style: Style) -> Style:
        return replace(style, underline=False, strike=False, back=None, rise=0, link="")

    # ---- runs ------------------------------------------------------------------------------------------------

    def run_props(self, style: Style, base: Style) -> str:
        out = []
        self.fonts[style.font, style.generic] += 1
        if style.font != base.font:
            name = escape(style.font)
            out.append(f'<w:rFonts w:ascii="{name}" w:hAnsi="{name}" w:eastAsia="{name}" w:cs="{name}"/>')
        for tag, on, was in (("b", style.bold, base.bold), ("i", style.italic, base.italic)):
            if on != was:
                value = "" if on else ' w:val="0"'
                out.append(f"<w:{tag}{value}/><w:{tag}Cs{value}/>")
        if style.strike:
            out.append("<w:strike/>")
        if style.color != base.color:
            out.append(f'<w:color w:val="{_hex(style.color)}"/>')
        if _half(style.size) != _half(base.size):
            out.append(f'<w:sz w:val="{_half(style.size)}"/><w:szCs w:val="{_half(style.size)}"/>')
        if style.underline:
            out.append('<w:u w:val="single"/>')
        if style.back is not None:
            out.append(f'<w:shd w:val="clear" w:color="auto" w:fill="{_hex(style.back)}"/>')
        if style.rise:
            out.append(f'<w:vertAlign w:val="{"superscript" if style.rise > 0 else "subscript"}"/>')
        return f"<w:rPr>{''.join(out)}</w:rPr>" if out else ""

    def runs(self, para: Para, base: Style, part: _Part, fields: bool = False) -> str:
        out = []
        for text, style in para.runs:
            props = self.run_props(style, base)
            xml = self._run(text, props, fields)
            if not xml:
                continue
            target = self._target(style.link, part)
            out.append(f"<w:hyperlink {target}>{xml}</w:hyperlink>" if target else xml)
        return "".join(out)

    def _run(self, text: str, props: str, fields: bool) -> str:
        out = []
        for piece in re.split(f"([\t\n{PAGE_FIELD}{COUNT_FIELD}])", text):
            if not piece:
                continue
            if piece == "\t":
                out.append(f"<w:r>{props}<w:tab/></w:r>")
            elif piece == "\n":
                out.append(f"<w:r>{props}<w:br/></w:r>")
            elif piece in (PAGE_FIELD, COUNT_FIELD):
                if fields:
                    name = "PAGE" if piece == PAGE_FIELD else "NUMPAGES"
                    out.append(f'<w:r>{props}<w:fldChar w:fldCharType="begin"/></w:r><w:r>{props}<w:instrText '
                               f'xml:space="preserve"> {name} </w:instrText></w:r><w:r>{props}<w:fldChar '
                               f'w:fldCharType="separate"/></w:r><w:r>{props}<w:t>1</w:t></w:r><w:r>{props}'
                               f'<w:fldChar w:fldCharType="end"/></w:r>')
            elif escape(piece):
                out.append(f'<w:r>{props}<w:t xml:space="preserve">{escape(piece)}</w:t></w:r>')
        return "".join(out)

    def _target(self, link: str, part: _Part) -> str:
        m = re.fullmatch(r"#(\d+)", link)
        if m:
            return f'w:anchor="Page{int(m.group(1)) + 1}"' if int(m.group(1)) in self.shown else ""
        safe = links.web_url(link) if link else None
        return f'r:id="{part.rel("hyperlink", bytes(safe.toEncoded()).decode(), True)}"' if safe else ""

    # ---- paragraphs ------------------------------------------------------------------------------------------

    def paragraph(self, p: Para, part: _Part, cell: bool = False, fields: bool = False) -> tuple[_P, float, float]:
        """The paragraph with the heights from its first baseline to its top and from its last one to its bottom."""
        style, base = "", self.body
        if p.heading in self.headings:
            style, base = f"Heading{p.heading}", self.headings[p.heading][0]
        main = p.style
        face = _face(main.font, main.generic, p.size)
        if p.lines > 1 and p.pitch:
            multiple = _round_line(p.pitch / face.line)
        elif not cell and not p.heading and abs(p.size - self.body.size) < 0.6:
            multiple = max(self.normal_line, 1.0) if self.normal_line > 0.95 else self.normal_line
        else:
            multiple = 1.0
        out = _P(self.runs(p, base, part, fields), style, replace(self._plain(main), size=p.size), p.align, p.left, p.right,
                 p.first, list(p.tabs), line=multiple, keep_next=bool(p.heading))
        if p.lines == 1:
            out.single = (face.line, max(multiple - 1, 0))
        if p.list_id and p.list_id in self.list_shapes:
            out.number = (p.list_id, p.level)
            left, first = self.list_shapes[p.list_id][:2]
            if p.lines == 1 or abs(p.left - left) < 1.5 and abs(p.first - first) < 1.5:
                out.list_indent = True
        return out, face.above(multiple), face.below(multiple)

    def props(self, p: _P) -> str:
        """The w:pPr of a paragraph, in the order the format asks for."""
        out = []
        if p.style:
            out.append(f'<w:pStyle w:val="{p.style}"/>')
        if p.keep_next and not p.style:
            out.append("<w:keepNext/>")
        if p.page_break:
            out.append("<w:pageBreakBefore/>")
        if p.number:
            out.append(f'<w:numPr><w:ilvl w:val="{p.number[1]}"/><w:numId w:val="{p.number[0]}"/></w:numPr>')
        out.append(p.borders)
        if p.tabs:
            stops = "".join(f'<w:tab w:val="{kind}"{" w:leader=" + chr(34) + "dot" + chr(34) if dots else ""} '
                            f'w:pos="{max(_tw(pos), 1)}"/>' for pos, kind, dots in sorted(p.tabs)[:40])
            out.append(f"<w:tabs>{stops}</w:tabs>")
        if p.exact is not None:
            out.append(f'<w:spacing w:before="0" w:after="0" w:line="{max(_tw(p.exact), 20)}" w:lineRule="exact"/>')
        else:
            before, after = _tw(p.before) // 5 * 5, _tw(p.after) // 5 * 5
            line = round((p.line or 1.0) * 240)
            spacing = f' w:before="{before}"' if before != self._default(p, "before") else ""
            spacing += f' w:after="{after}"' if after != self._default(p, "after") else ""
            spacing += f' w:line="{line}" w:lineRule="auto"' if line != self._default(p, "line") else ""
            if spacing:
                out.append(f"<w:spacing{spacing}/>")
        if not p.list_indent and (p.left or p.right or p.first or p.number):
            ind = f' w:left="{_tw(p.left)}"' if p.left or p.number else ""
            ind += f' w:right="{_tw(p.right)}"' if p.right else ""
            ind += f' w:hanging="{_tw(-p.first)}"' if p.first < 0 else f' w:firstLine="{_tw(p.first)}"' \
                if p.first > 0 or p.number else ""
            out.append(f"<w:ind{ind}/>")
        usual = self.headings[int(p.style[-1])][1] if p.style.startswith("Heading") else "left"
        if p.align != usual:
            out.append(f'<w:jc w:val="{"both" if p.align == "justify" else p.align}"/>')
        if p.exact is not None:
            out.append('<w:rPr><w:sz w:val="2"/><w:szCs w:val="2"/></w:rPr>')
        elif p.mark is not None:
            base = self.headings[int(p.style[-1])][0] if p.style.startswith("Heading") else self.body
            out.append(self.run_props(p.mark, base))
        out.append(p.section)
        text = "".join(out)
        return f"<w:pPr>{text}</w:pPr>" if text else ""

    def _default(self, p: _P, what: str) -> int:
        if what == "line":
            return 240 if p.style else round(self.normal_line * 240)
        return 0 if p.style or what == "before" else self.normal_after

    normal_after = 0

    def xml(self, p: _P) -> str:
        lead = '<w:r><w:br w:type="column"/></w:r>' if p.column_break else ""
        return f"<w:p>{self.props(p)}{p.marks}{p.anchors}{lead}{p.content}</w:p>"

    # ---- a column of blocks ----------------------------------------------------------------------------------

    def blocks(self, blocks: list, x0: float, x1: float, y: float, part: _Part, out: list, cell: bool = False,
               fields: bool = False) -> float:
        """Write blocks below each other; `y` is where the last one ended. Returns where these end."""
        for i, block in enumerate(blocks):
            after = blocks[i + 1] if i + 1 < len(blocks) else None
            y = self.block(block, after, x0, x1, y, part, out, cell, fields)
        return y

    def block(self, block, after, x0: float, x1: float, y: float, part: _Part, out: list, cell: bool = False,
              fields: bool = False) -> float:
        if isinstance(block, Para):
            p, above, below = self.paragraph(block, part, cell, fields)
            if block.lines == 1:
                _give_room(p, block, x0, x1)
            top = block.base0 - above
            overlap = y - top
            last = out[-1] if out and isinstance(out[-1], _P) else None
            if overlap > 0.2 and last is not None and last.picture:
                last.mark, last.picture = replace(self.body, size=1), False  # no room for letters below the picture
                y -= self.normal_face.descent
                overlap = y - top
            if overlap > 0.2 and last is not None and last.single and last.single[1] > 0:
                height, extra = last.single  # a line with less space below it is as good
                less = min(extra, overlap / height)
                last.line, last.single = last.line - less, (height, extra - less)
                y -= less * height
                overlap = y - top
            if overlap > 0.2 and p.single and p.line > 0.8:
                less = min(overlap / p.single[0], p.line - 0.8)
                below -= p.single[0] * (max(p.line - 1, 0) - max(p.line - less - 1, 0))
                top += p.single[0] * (min(p.line, 1) - min(p.line - less, 1))
                p.line -= less
            self._space(out, p, max(top - y, 0))
            out.append(p)
            return max(top, y) + above_to_below(block, above, below)
        if isinstance(block, Rule):
            return self._rule(block, x0, x1, y, out)
        if isinstance(block, Picture):
            return self._picture(block, x0, x1, y, part, out, cell)
        if isinstance(block, Table):
            return self._table(block, x0, y, part, out, fields)
        return y

    @staticmethod
    def _space(out: list, p: _P, gap: float) -> None:
        """Space goes below the paragraph above, as people set it."""
        last = out[-1] if out and isinstance(out[-1], _P) else None
        if last is not None and last.is_text and (not p.style or last.section):
            last.after += gap
        else:
            p.before += gap

    def _rule(self, rule: Rule, x0: float, x1: float, y: float, out: list) -> float:
        size = min(max(round((rule.width or 0.5) * 8), 2), 96)
        gap = rule.rect.y0 - y
        last = out[-1] if out and isinstance(out[-1], _P) else None
        border = f'w:val="single" w:sz="{size}" w:color="{_hex(rule.color)}"'
        if last is not None and last.is_text and not last.borders and not last.section and -4 < gap <= 24 and last.content \
                and abs(last.left + min(last.first, 0) - rule.left) < 3 and abs(max(last.right, 0) - rule.right) < 3 \
                and not last.number:
            last.borders = f'<w:pBdr><w:bottom {border} w:space="{max(round(gap), 0)}"/></w:pBdr>'
            return max(rule.rect.y0, y) + size / 8
        p = _P(left=rule.left, right=rule.right, exact=max(gap, 1) if gap > 2 else 1,
               borders=f'<w:pBdr><w:bottom {border} w:space="0"/></w:pBdr>')
        out.append(p)
        return y + p.exact + size / 8

    def _picture(self, picture: Picture, x0: float, x1: float, y: float, part: _Part, out: list, cell: bool) -> float:
        rect = picture.rect
        width, height = rect.width, rect.height
        room = x1 - x0 + (0 if cell else 20)
        if cell and width > room > 5:
            width, height = room, height * room / width
        p = _P(self._inline(picture, width, height, part), line=1.0, picture=True)
        left, right = rect.x0 - x0, x1 - rect.x0 - width
        if left > 4 and abs(left - right) < max(6, 0.03 * (x1 - x0)):
            p.align = "center"
        elif left > 4 and abs(right) < 4:
            p.align = "right"
        elif abs(left) > 1:
            p.left = left
        self._space(out, p, max(rect.y0 - y, 0))
        out.append(p)
        return max(rect.y0, y) + height + self.normal_face.descent

    # ---- tables ------------------------------------------------------------------------------------------------

    def _table(self, table: Table, x0: float, y: float, part: _Part, out: list, fields: bool) -> float:
        gap = table.rect.y0 - y
        last = out[-1] if out else None
        if isinstance(last, _P) and last.is_text and not last.section:
            last.after += max(gap, 0)
        elif isinstance(last, (str, _P)) or gap > 3:
            out.append(_P(exact=min(max(gap, 1), 1500)))  # tables that touch would become one
        out.append(self.table(table, x0, part, fields))
        return max(y, table.rect.y0) + table.ys[-1] - table.ys[0]

    def table(self, table: Table, x0: float, part: _Part, fields: bool = False) -> str:
        columns = len(table.xs) - 1
        widths = [max(_tw(b) - _tw(a), 20) for a, b in zip(table.xs, table.xs[1:])]
        pad = _tw(table.pad)
        borders = {tuple(c.borders) for c in table.cells}
        same = len(borders) == 1 and all(next(iter(borders)))
        side = {b for c in table.cells for b in c.borders}
        same = same or (len(side) == 1 and None not in side)
        head = ""
        if same:
            width, color = next(iter(side))
            head = "<w:tblBorders>" + "".join(f"<w:{s} {_border(width, color)}/>" for s in
                                               ("top", "left", "bottom", "right", "insideH", "insideV")) + "</w:tblBorders>"
        padding = self._padding(table)
        rows = []
        for r in range(len(table.ys) - 1):
            cells = sorted((c for c in table.cells if c.row <= r < c.row + c.rows), key=lambda c: c.col)
            row, at = [], 0
            for c in cells:
                if c.col < at:
                    continue
                if c.col > at:
                    row.append(self._empty_cell(sum(widths[at:c.col]), c.col - at))
                row.append(self._cell(table, c, r, sum(widths[c.col:c.col + c.cols]), padding, same, part, fields))
                at = c.col + c.cols
            if at < columns:
                row.append(self._empty_cell(sum(widths[at:]), columns - at))
            height = table.ys[r + 1] - table.ys[r]
            props = "<w:cantSplit/>" if height < 200 else ""
            line = max((b[0] for c in cells for b in c.borders[::2] if b), default=0)
            height -= padding + line  # Word adds both to the height that is asked for
            props += f'<w:trHeight w:val="{max(_tw(height), 1)}" w:hRule="atLeast"/>'
            props += "<w:tblHeader/>" if r < table.header_rows else ""
            rows.append(f"<w:tr><w:trPr>{props}</w:trPr>{''.join(row)}</w:tr>")
        grid = "".join(f'<w:gridCol w:w="{w}"/>' for w in widths)
        margins = (f'<w:tblCellMar><w:top w:w="{_tw(padding)}" w:type="dxa"/><w:left w:w="{pad}" w:type="dxa"/>'
                   f'<w:bottom w:w="0" w:type="dxa"/><w:right w:w="{pad}" w:type="dxa"/></w:tblCellMar>')
        return (f'<w:tbl><w:tblPr><w:tblW w:w="{sum(widths)}" w:type="dxa"/><w:tblInd w:w="{_tw(table.xs[0] - x0)}" '
                f'w:type="dxa"/>{head}<w:tblLayout w:type="fixed"/>{margins}</w:tblPr><w:tblGrid>{grid}</w:tblGrid>'
                f"{''.join(rows)}</w:tbl>")

    def _padding(self, table: Table) -> float:
        """The usual space above the text of a cell."""
        gaps, free = [], []
        for c in table.cells:
            if c.blocks:
                top, bottom = _top(c.blocks[0]), _bottom(c.blocks[-1])
                free.append(c.rect.height - bottom + top)
                if isinstance(c.blocks[0], Para) and c.valign == "top":
                    gaps.append(top - c.rect.y0)
        return min(max(min(statistics.median(gaps), min(free)), 0), 12) if gaps else 0

    @staticmethod
    def _empty_cell(width: int, span: int) -> str:
        grid = f'<w:gridSpan w:val="{span}"/>' if span > 1 else ""
        return f'<w:tc><w:tcPr><w:tcW w:w="{width}" w:type="dxa"/>{grid}</w:tcPr><w:p/></w:tc>'

    def _cell(self, table: Table, c, row: int, width: int, padding: float, same: bool, part: _Part, fields: bool) -> str:
        props = f'<w:tcW w:w="{width}" w:type="dxa"/>'
        if c.cols > 1:
            props += f'<w:gridSpan w:val="{c.cols}"/>'
        if c.rows > 1:
            props += '<w:vMerge w:val="restart"/>' if row == c.row else "<w:vMerge/>"
        if not same and any(c.borders):
            sides = "".join(f"<w:{name} {_border(*b)}/>" for name, b in zip(("top", "left", "bottom", "right"), c.borders) if b)
            props += f"<w:tcBorders>{sides}</w:tcBorders>"
        if c.fill is not None:
            props += f'<w:shd w:val="clear" w:color="auto" w:fill="{_hex(c.fill)}"/>'
        if c.valign != "top":
            props += f'<w:vAlign w:val="{c.valign}"/>'
        content: list = []
        if row == c.row:
            x0, x1 = c.rect.x0 + table.pad, c.rect.x1 - table.pad
            top = c.rect.y0 + padding
            if c.valign != "top" and c.blocks:  # its place follows from the cell
                top = c.blocks[0].base0 - 0.9 * c.blocks[0].size if isinstance(c.blocks[0], Para) else c.blocks[0].rect.y0
                top += 2
            self.blocks(c.blocks, x0, x1, top, part, content, True, fields)
            first = content[0] if content else None
            if isinstance(first, _P) and (first.before < 1.5 or c.valign != "top"):
                first.before = 0
        if not content or isinstance(content[-1], str):
            content.append(_P(exact=1) if content else _P(mark=self._cell_mark(table, c), line=1.0))
        text = "".join(b if isinstance(b, str) else self.xml(b) for b in content)
        return f"<w:tc><w:tcPr>{props}</w:tcPr>{text}</w:tc>"

    def _cell_mark(self, table: Table, cell) -> Style:
        """An empty cell gets the text style of its neighbours, so that rows keep their height."""
        near = [b for c in table.cells if c.row == cell.row for b in c.blocks if isinstance(b, Para)]
        near = near or [b for c in table.cells for b in c.blocks if isinstance(b, Para)]
        size = min(near[0].style.size if near else self.body.size, max((cell.rect.height - 1) / 1.25, 1))
        return replace(self._plain(near[0].style if near else self.body), size=size)

    # ---- drawings ----------------------------------------------------------------------------------------------

    def _graphic(self, picture: Picture, width: float, height: float, part: _Part, number: int) -> str:
        rid = part.rel("image", self.package.add_picture(picture))
        return ('<a:graphic><a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/picture"><pic:pic>'
                f'<pic:nvPicPr><pic:cNvPr id="{number}" name="Picture {number}"/><pic:cNvPicPr/></pic:nvPicPr>'
                f'<pic:blipFill><a:blip r:embed="{rid}"/><a:stretch><a:fillRect/></a:stretch></pic:blipFill>'
                f'<pic:spPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="{_emu(width)}" cy="{_emu(height)}"/></a:xfrm>'
                '<a:prstGeom prst="rect"><a:avLst/></a:prstGeom></pic:spPr></pic:pic></a:graphicData></a:graphic>')

    def _inline(self, picture: Picture, width: float, height: float, part: _Part) -> str:
        number = self.package.next_id()
        return (f'<w:r><w:drawing><wp:inline distT="0" distB="0" distL="0" distR="0"><wp:extent cx="{_emu(width)}" '
                f'cy="{_emu(height)}"/><wp:docPr id="{number}" name="Picture {number}"/>'
                f"{self._graphic(picture, width, height, part, number)}</wp:inline></w:drawing></w:r>")

    def anchored(self, picture: Picture, part: _Part, behind: bool = True) -> str:
        """A picture at its place on the page, under the text."""
        number, r = self.package.next_id(), picture.rect
        return (f"<w:r><w:drawing>{_anchor(r.x0, r.y0, r.width, r.height, number, behind)}"
                f'<wp:docPr id="{number}" name="Picture {number}"/><wp:cNvGraphicFramePr/>'
                f"{self._graphic(picture, r.width, r.height, part, number)}</wp:anchor></w:drawing></w:r>")

    def turned(self, t: Turned) -> str:
        """Text that does not run from left to right, as a turned text box at its place."""
        number = self.package.next_id()
        width, height = 1.08 * t.length + t.style.size, 1.5 * t.style.size  # other fonts may need more room
        props = self.run_props(t.style, self.body)
        text = (f'<w:p><w:pPr><w:spacing w:before="0" w:after="0" w:line="240" w:lineRule="auto"/><w:jc w:val="center"/>'
                f"</w:pPr>{self._run(t.text, props, False)}</w:p>")
        angle = round(t.angle * 60000) % 21600000
        x, y = t.center.x - width / 2, t.center.y - height / 2
        return (f'<w:r><mc:AlternateContent><mc:Choice Requires="wps"><w:drawing>'
                f"{_anchor(x, y, width, height, number, False)}"
                f'<wp:docPr id="{number}" name="Text {number}"/><wp:cNvGraphicFramePr/><a:graphic><a:graphicData '
                'uri="http://schemas.microsoft.com/office/word/2010/wordprocessingShape"><wps:wsp><wps:cNvSpPr txBox="1"/>'
                f'<wps:spPr><a:xfrm rot="{angle}"><a:off x="0" y="0"/><a:ext cx="{_emu(width)}" cy="{_emu(height)}"/>'
                '</a:xfrm><a:prstGeom prst="rect"><a:avLst/></a:prstGeom><a:noFill/></wps:spPr><wps:txbx>'
                f'<w:txbxContent>{text}</w:txbxContent></wps:txbx><wps:bodyPr wrap="none" lIns="0" tIns="0" rIns="0" '
                'bIns="0" anchor="ctr"/></wps:wsp></a:graphicData></a:graphic></wp:anchor></w:drawing></mc:Choice>'
                "<mc:Fallback/></mc:AlternateContent></w:r>")

    # ---- lists ---------------------------------------------------------------------------------------------------

    @staticmethod
    def _list_shape(paras: list[Para]) -> tuple[float, float]:
        """The usual (left, first) of the items; long ones show it best."""
        shapes = [(round(p.left, 1), round(p.first, 1)) for p in paras if p.lines > 1] \
            or [(round(p.left, 1), round(p.first, 1)) for p in paras]
        return Counter(shapes).most_common(1)[0][0]

    def numbering_xml(self) -> str:
        abstract, nums = [], []
        for list_id, paras in self.lists.items():
            first = paras[0]
            left, indent = self.list_shapes[list_id]
            mark = first.marker_style or first.style
            if first.number is None:
                bullet, font = first.marker, mark.font
                if bullet == "•" and font == "Symbol":
                    bullet = "\uf0b7"  # as Word writes it
                elif bullet not in _LATIN_BULLETS:
                    font = "Segoe UI Symbol"
                elif font in ("Symbol", "Wingdings"):
                    font = "Arial"
                kind, text, start = "bullet", bullet, 1
                props = f'<w:rFonts w:ascii="{escape(font)}" w:hAnsi="{escape(font)}" w:cs="{escape(font)}" w:hint="default"/>'
            else:
                kind, before, start = first.number
                text = f"{before}%{first.level + 1}{first.marker[-1]}" if not first.marker[-1].isalnum() \
                    else f"{before}%{first.level + 1}"
                props = ""
                if mark.font != self.body.font:
                    props += f'<w:rFonts w:ascii="{escape(mark.font)}" w:hAnsi="{escape(mark.font)}"/>'
            if mark.bold:
                props += "<w:b/>"
            if mark.color != self.body.color:
                props += f'<w:color w:val="{_hex(mark.color)}"/>'
            if _half(mark.size) != _half(self.body.size) and first.number:
                props += f'<w:sz w:val="{_half(mark.size)}"/>'
            levels = []
            for level in range(9):
                shift = 18 * (level - first.level)
                ind = f'w:left="{max(_tw(left + shift), 0)}" ' + (
                    f'w:hanging="{_tw(-indent)}"' if indent < 0 else f'w:firstLine="{_tw(indent)}"')
                suffix = '<w:suff w:val="space"/>' if indent >= 0 else ""
                label = text if level == first.level else (text if kind == "bullet" else f"%{level + 1}.")
                levels.append(f'<w:lvl w:ilvl="{level}"><w:start w:val="{start if level == first.level else 1}"/>'
                              f'<w:numFmt w:val="{kind}"/>{suffix}<w:lvlText w:val="{escape(label)}"/><w:lvlJc '
                              f'w:val="left"/><w:pPr><w:ind {ind}/></w:pPr><w:rPr>{props}</w:rPr></w:lvl>')
            abstract.append(f'<w:abstractNum w:abstractNumId="{list_id}"><w:multiLevelType w:val="multilevel"/>'
                            f"{''.join(levels)}</w:abstractNum>")
            nums.append(f'<w:num w:numId="{list_id}"><w:abstractNumId w:val="{list_id}"/></w:num>')
        return f"{_HEAD}<w:numbering {_NS}>{''.join(abstract)}{''.join(nums)}</w:numbering>"

    # ---- the whole ---------------------------------------------------------------------------------------------------

    def write(self) -> bytes:
        document = _Part(self.package)
        document.rel("styles", "styles.xml")
        document.rel("settings", "settings.xml")
        document.rel("fontTable", "fontTable.xml")
        if self.lists:
            document.rel("numbering", "numbering.xml")
        margins = {}
        for key, blocks, tag in (("header", self.layout.header, "hdr"), ("footer", self.layout.footer, "ftr")):
            if blocks:
                margins[key] = self._margin(key, blocks, tag, document)
        self.margins = margins
        body = _Body(self, document).write()
        parts = {"word/document.xml": f"{_HEAD}<w:document {_NS}><w:body>{body}</w:body></w:document>"}
        parts["word/_rels/document.xml.rels"] = document.rels_xml()
        for key, (part, xml, _rid) in margins.items():
            parts[f"word/{key}1.xml"] = xml
            if part.rels:
                parts[f"word/_rels/{key}1.xml.rels"] = part.rels_xml()
        if self.lists:
            parts["word/numbering.xml"] = self.numbering_xml()
        parts["word/styles.xml"] = self.styles_xml()
        parts["word/settings.xml"] = (
            f'{_HEAD}<w:settings {_NS}><w:zoom w:percent="100"/><w:defaultTabStop w:val="708"/>'
            '<w:characterSpacingControl w:val="doNotCompress"/><w:compat><w:compatSetting w:name="compatibilityMode" '
            'w:uri="http://schemas.microsoft.com/office/word" w:val="15"/></w:compat></w:settings>')
        parts["word/fontTable.xml"] = self.fonts_xml()
        return _zip(parts, self.package.media.values(), list(margins))

    def _margin(self, key: str, blocks: list, tag: str, document: _Part) -> tuple[_Part, str, str]:
        part = _Part(self.package)
        first = self.layout.pages[0]
        out: list = []
        self.blocks(blocks, first.left, first.right, _top(blocks[0]), part, out, fields=True)
        if not out or isinstance(out[-1], str):
            out.append(_P(exact=1))
        text = "".join(b if isinstance(b, str) else self.xml(b) for b in out)
        return part, f"{_HEAD}<w:{tag} {_NS}>{text}</w:{tag}>", document.rel(key, f"{key}1.xml")

    def styles_xml(self) -> str:
        body = self.body
        name = escape(body.font)
        color = f'<w:color w:val="{_hex(body.color)}"/>' if body.color else ""
        language = '<w:lang w:val="tr-TR"/>' if self.turkish else ""
        out = [f'<w:docDefaults><w:rPrDefault><w:rPr><w:rFonts w:ascii="{name}" w:hAnsi="{name}" w:eastAsia="{name}" '
               f'w:cs="{name}"/>{color}<w:sz w:val="{_half(body.size)}"/><w:szCs w:val="{_half(body.size)}"/>{language}'
               "</w:rPr></w:rPrDefault><w:pPrDefault/></w:docDefaults>",
               '<w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name w:val="Normal"/><w:qFormat/><w:pPr>'
               f'<w:spacing w:before="0" w:after="{self.normal_after}" w:line="{round(self.normal_line * 240)}" '
               'w:lineRule="auto"/></w:pPr></w:style>',
               '<w:style w:type="character" w:default="1" w:styleId="DefaultParagraphFont"><w:name '
               'w:val="Default Paragraph Font"/><w:uiPriority w:val="1"/><w:semiHidden/></w:style>',
               '<w:style w:type="table" w:default="1" w:styleId="TableNormal"><w:name w:val="Normal Table"/><w:uiPriority '
               'w:val="99"/><w:semiHidden/><w:tblPr><w:tblInd w:w="0" w:type="dxa"/><w:tblCellMar><w:top w:w="0" '
               'w:type="dxa"/><w:left w:w="108" w:type="dxa"/><w:bottom w:w="0" w:type="dxa"/><w:right w:w="108" '
               'w:type="dxa"/></w:tblCellMar></w:tblPr></w:style>',
               '<w:style w:type="numbering" w:default="1" w:styleId="NoList"><w:name w:val="No List"/><w:semiHidden/>'
               "</w:style>"]
        for level, (style, align) in self.headings.items():
            jc = f'<w:jc w:val="{"both" if align == "justify" else align}"/>' if align != "left" else ""
            out.append(f'<w:style w:type="paragraph" w:styleId="Heading{level}"><w:name w:val="heading {level}"/><w:basedOn '
                       'w:val="Normal"/><w:next w:val="Normal"/><w:uiPriority w:val="9"/><w:qFormat/><w:pPr><w:keepNext/>'
                       f'<w:spacing w:before="0" w:after="0" w:line="240" w:lineRule="auto"/>{jc}<w:outlineLvl '
                       f'w:val="{level - 1}"/></w:pPr>{self.run_props(style, body)}</w:style>')
        return f"{_HEAD}<w:styles {_NS}>{''.join(out)}</w:styles>"

    def fonts_xml(self) -> str:
        """Tells Word what a font is like, for computers that do not have it."""
        self.fonts[self.body.font, self.body.generic] += 1
        out = []
        for name, generic in dict(self.fonts):
            if any(f'w:name="{escape(name)}"' in o for o in out) or not escape(name):
                continue
            other = {"serif": "Times New Roman", "mono": "Courier New"}.get(generic, "Arial")
            alt = "" if fontnames.is_installed(name) else f'<w:altName w:val="{other}"/>'
            family = {"serif": "roman", "mono": "modern"}.get(generic, "swiss")
            pitch = "fixed" if generic == "mono" else "variable"
            out.append(f'<w:font w:name="{escape(name)}">{alt}<w:family w:val="{family}"/><w:pitch w:val="{pitch}"/></w:font>')
        return f"{_HEAD}<w:fonts {_NS}>{''.join(out)}</w:fonts>"


def above_to_below(block: Para, above: float, below: float) -> float:
    return above + block.base1 - block.base0 + below


def _half(size: float) -> int:
    """Half points, as Word counts font sizes."""
    return min(max(round(size * 2), 2), 3276)


def _round_line(multiple: float) -> float:
    """A line distance people would have set, if it is one."""
    for usual in (1.0, 1.08, 1.15, 1.5, 2.0):
        if abs(multiple - usual) < 0.012:
            return usual
    return min(max(round(multiple, 3), 0.7), 6)


def _border(width: float, color: int) -> str:
    return f'w:val="single" w:sz="{min(max(round(width * 8), 2), 96)}" w:space="0" w:color="{_hex(color)}"'


def _give_room(p: _P, block: Para, x0: float, x1: float) -> None:
    """A single line that just fits its cell may be a hair wider in Word: let it use the padding."""
    if x1 - x0 - (block.rect.x1 - block.rect.x0) - max(p.left, 0) - max(p.right, 0) > 4 or p.tabs:
        return
    if p.align == "right":
        p.left -= 2.5
    elif p.align == "center":
        p.left, p.right = p.left - 2, p.right - 2
    else:
        p.right -= 2.5


def _anchor(x: float, y: float, width: float, height: float, number: int, behind: bool) -> str:
    return (f'<wp:anchor distT="0" distB="0" distL="0" distR="0" simplePos="0" relativeHeight="{number * 1024}" '
            f'behindDoc="{int(behind)}" locked="0" layoutInCell="0" allowOverlap="1"><wp:simplePos x="0" y="0"/>'
            f'<wp:positionH relativeFrom="page"><wp:posOffset>{_emu(x)}</wp:posOffset></wp:positionH><wp:positionV '
            f'relativeFrom="page"><wp:posOffset>{_emu(y)}</wp:posOffset></wp:positionV><wp:extent cx="{_emu(width)}" '
            f'cy="{_emu(height)}"/><wp:wrapNone/>')


def _top(block) -> float:
    """Where a block starts, before its text is measured."""
    if isinstance(block, Para):
        main = block.style
        return block.base0 - _face(main.font, main.generic, block.size).above(1)
    return block.rect.y0


def _bottom(block) -> float:
    if isinstance(block, Para):
        main = block.style
        return block.base1 + _face(main.font, main.generic, block.size).below(1)
    return block.rect.y1


# ---- pages, columns and sections ---------------------------------------------------------------------------------------

@dataclass
class _Shape:
    """Page size and columns of a section."""
    width: float
    height: float
    left: float
    right: float  # x of the right side of the text
    columns: list[tuple[float, float]]
    bottom: float = 0.0  # y

    def fits(self, other: "_Shape") -> bool:
        return (abs(self.width - other.width) < 1 and abs(self.height - other.height) < 1
                and len(self.columns) == len(other.columns)
                and all(abs(a[0] - b[0]) < 4 for a, b in zip(self.columns, other.columns)))


class _Body:
    def __init__(self, writer: _Writer, part: _Part):
        self.w, self.part = writer, part
        self.out: list = []
        self.gaps: dict[str, list[float]] = {}  # what paragraphs that open a page without a break need
        self.waiting: list[tuple[_P, str]] = []
        self.sections = 0
        layout = writer.layout
        self.tops: dict[tuple[int, int], float] = {}
        self.ends: dict[tuple[int, int], float] = {}
        for flow in layout.pages:
            blocks = [b for band in flow.bands for column in band.columns for b in column]
            if blocks:
                size = self.size(flow)
                first = [column[0] for column in flow.bands[0].columns if column]
                self.tops[size] = min(self.tops.get(size, 1e9), *(_top(b) for b in first))
                self.ends[size] = max(self.ends.get(size, 0), *(_bottom(b) for b in blocks))

    @staticmethod
    def size(flow: PageFlow) -> tuple[int, int]:
        return round(flow.width), round(flow.height)

    def write(self) -> str:
        shape: _Shape | None = None
        kind = "nextPage"  # how the running section starts
        before: PageFlow | None = None
        for number, flow in enumerate(self.w.layout.pages):
            size = self.size(flow)
            top = max(self.tops.get(size, 72), 0)
            fresh = True  # nothing of this page is written yet
            anchors = [self.w.anchored(p, self.part) for p in flow.behind]
            anchors += [self.w.turned(t) for t in flow.turned[:200]]
            bands = [b for b in flow.bands if any(b.columns)] or [lay.Band([[]], [(flow.left, flow.right)])]
            for band in bands:
                new = _Shape(flow.width, flow.height, flow.left, flow.right, list(band.edges), self.ends.get(size, 0))
                first = next((b for column in band.columns for b in column), None)
                sudden = fresh and before is not None and (anchors or first is None or self._breaks(before, first))
                joined = fresh and before is not None and shape is not None and shape.fits(new) and self._join(band)
                started = False
                if shape is None:
                    shape, started = new, True
                elif not shape.fits(new):
                    self._end_section(shape, kind)
                    kind = "nextPage" if fresh else "continuous"
                    shape, started, sudden = new, True, False
                y = top if fresh else self.y
                self._band(band, y, flow, fresh and sudden and not joined, anchors if fresh else [],
                           fresh and not started and not sudden and not joined, fresh)
                fresh = False
            before = flow
            self._mark(flow)
        self._fill_gaps()
        if not self.out or not isinstance(self.out[-1], _P):
            self.out.append(_P(exact=1))
        last = self._section(shape or _Shape(595, 842, 72, 523, [(72, 523)], 770), kind)
        self._set_normal()
        return "".join(b if isinstance(b, str) else self.w.xml(b) for b in self.out) + last

    # ---- from page to page -----------------------------------------------------------------------------------------

    def _breaks(self, before: PageFlow, first) -> bool:
        """The page before was left before it was full, so a break belongs there."""
        last = [column[-1] for band in before.bands[-1:] for column in band.columns[-1:] if column]
        if not last or before.scanned or isinstance(last[0], Para) and last[0].heading:  # it would go along to the next page
            return True
        return self.ends[self.size(before)] - _bottom(last[0]) > self._needs(first) + 2

    def _needs(self, block) -> float:
        """The room at the end of a page without which a block goes to the next one."""
        if isinstance(block, Para):
            pitch = block.pitch or 1.2 * block.size
            return pitch * min(block.lines, 2) + (3 * self.w.layout.body.size if block.heading else 0) + 0.4 * block.size
        return block.ys[1] - block.ys[0] if isinstance(block, Table) else block.rect.height

    def _join(self, band: lay.Band) -> bool:
        """Continue the last paragraph or table of the page before with the first of this one."""
        if not band.columns[0] or not self.last_blocks:
            return False
        last, first = self.last_blocks[-1], band.columns[0][0]
        if isinstance(last, Table) and isinstance(first, Table) and len(self.last_blocks) and lay.goes_on(last, first) \
                and self._at_end(last):
            lay.append_table(last, first)
            self.out[-1] = self.w.table(last, self.last_x, self.part)
            self._continue_at(band, first)
            return True
        if isinstance(last, Para) and isinstance(first, Para) and lay.continues(last, first):
            self._extend(last, first)
            self._continue_at(band, first)
            return True
        return False

    def _at_end(self, table: Table) -> bool:
        return table.page in self.w.shown

    def _continue_at(self, band: lay.Band, first) -> None:
        self.carried = _bottom(first)
        band.columns[0] = band.columns[0][1:]

    def _extend(self, last: Para, first: Para) -> None:
        lay.join_paragraphs(last, first)
        old = next(b for b in reversed(self.out) if isinstance(b, _P) and b.is_text)
        new, _, _ = self.w.paragraph(last, self.part)
        old.content, old.line, old.align, old.single = new.content, new.line, new.align, None

    last_blocks: list = []
    last_x = 0.0
    carried: float | None = None
    y = 0.0

    # ---- one part of a page ------------------------------------------------------------------------------------------

    def _band(self, band: lay.Band, y: float, flow: PageFlow, page_break: bool, anchors: list[str], natural: bool,
              fresh_page: bool) -> None:
        w, out = self.w, self.out
        if self.carried is not None:
            y, self.carried = self.carried, None
            page_break = natural = False
        bottom = y
        columns = band.columns
        if not any(columns) and not anchors and not page_break and out:
            self.y = y
            return
        for k, column in enumerate(columns):
            at = y if k == 0 else band.top if len(columns) > 1 and k else y
            column_break = fall = False
            if k:
                at = min((_top(c[0]) for c in columns if c), default=y)
                if self.last_blocks and column and isinstance(self.last_blocks[-1], Para) and isinstance(column[0], Para) \
                        and lay.continues(self.last_blocks[-1], column[0]):
                    first = column[0]
                    self._extend(self.last_blocks[-1], first)
                    at, column = _bottom(first), column[1:]
                elif column and columns[k - 1]:  # a full column goes over to the next one by itself
                    room = self.ends[self.size(flow)] - _bottom(columns[k - 1][-1])
                    column_break = room > self._needs(column[0]) + 2
                    fall = not column_break
            start = len(out)
            x0, x1 = band.edges[k]
            holder = None
            breaks = k == 0 and (page_break or fresh_page and not natural and bool(out)) or column_break
            gap = _top(column[0]) - at if column else 0
            if (breaks or anchors) and not (column and isinstance(column[0], Para)) or breaks and gap > 6:
                holder = _P(exact=min(max(gap, 1), 1500))  # Word leaves out space above the first text of a page
                out.append(holder)
                at += holder.exact
            sealed = _Sealed() if fresh_page and k == 0 or column_break or anchors or fall else None
            if sealed and holder is None:
                out.append(sealed)
            at = w.blocks(column, x0, x1, at, self.part, out)
            if sealed in out:
                out.remove(sealed)
            fresh = out[start] if len(out) > start and isinstance(out[start], _P) else None
            if fresh is not None:
                fresh.page_break = page_break and k == 0
                fresh.column_break = column_break
                fresh.anchors, anchors = "".join(anchors), []
                if (natural and k == 0 or fall) and column and isinstance(column[0], Para):
                    self.waiting.append((fresh, _kind(column[0])))
                    fresh.before = 0
            self._note(column, out[start:])
            if column:
                self.last_blocks, self.last_x = column, x0
            bottom = max(bottom, at)
        self.y = bottom

    def _note(self, column: list, written: list) -> None:
        """Remember the usual space above each kind of paragraph."""
        paras = [p for p in written if isinstance(p, _P) and p.is_text]
        if len(paras) == len(column):
            for i in range(1, len(column)):
                if isinstance(column[i], Para) and isinstance(column[i - 1], Para):
                    self.gaps.setdefault(_kind(column[i]), []).append(paras[i].before + paras[i - 1].after)

    def _fill_gaps(self) -> None:
        for p, kind in self.waiting:
            known = self.gaps.get(kind)
            if known:
                p.before = statistics.median(known)

    def _mark(self, flow: PageFlow) -> None:
        """A bookmark at the top of a page that links lead to."""
        if flow.number not in self.w.targets:
            return
        first = next((b for b in self.out[self.marked:] if isinstance(b, _P)), None) \
            or next((b for b in reversed(self.out) if isinstance(b, _P)), None)
        if first is not None:
            number = flow.number + 1
            first.marks += f'<w:bookmarkStart w:id="{number}" w:name="Page{number}"/><w:bookmarkEnd w:id="{number}"/>'
        self.marked = len(self.out)

    marked = 0

    # ---- sections ---------------------------------------------------------------------------------------------------------

    def _end_section(self, shape: _Shape, kind: str) -> None:
        if not self.out or not isinstance(self.out[-1], _P) or self.out[-1].section:
            self.out.append(_P(exact=1))
        self.out[-1].section = self._section(shape, kind)
        self.last_blocks = []

    def _section(self, shape: _Shape, kind: str) -> str:
        layout, w = self.w.layout, self.w
        width, height = min(shape.width, _MAX_PAGE), min(shape.height, _MAX_PAGE)
        size = (round(shape.width), round(shape.height))
        top = min(max(self.tops.get(size, 72), 0), height - 40)
        slack = 0.6 * w.normal_face.line * w.normal_line
        bottom = max(height - self.ends.get(size, height - 72) - slack, 0)
        bottom = min(bottom, max(height - top - 40, 0), 108)
        refs = "".join(f'<w:{key}Reference w:type="default" r:id="{rid}"/>' for key, (_p, _x, rid) in w.margins.items())
        header = _top(layout.header[0]) if layout.header else min(36, top)
        first = layout.pages[0] if layout.pages else None
        footer = first.height - _bottom(layout.footer[-1]) if layout.footer and first else min(36, bottom)
        if first and size != (round(first.width), round(first.height)):  # must not push the text of such a page away
            if layout.footer:
                footer = min(footer, bottom - 1.3 * (_bottom(layout.footer[-1]) - _top(layout.footer[0])) - 2)
            if layout.header:
                header = min(header, top - 1.3 * (_bottom(layout.header[-1]) - _top(layout.header[0])) - 2)
        out = [refs, f'<w:type w:val="{kind}"/>',
               f'<w:pgSz w:w="{_tw(width)}" w:h="{_tw(height)}"{" w:orient=" + chr(34) + "landscape" + chr(34) if width > height else ""}/>',
               f'<w:pgMar w:top="{_tw(top)}" w:right="{max(_tw(width - shape.right), 0)}" w:bottom="{_tw(bottom)}" '
               f'w:left="{max(_tw(shape.left), 0)}" w:header="{max(_tw(header), 0)}" w:footer="{max(_tw(footer), 0)}" '
               'w:gutter="0"/>']
        if self.sections == 0 and layout.page_offset and layout.page_offset + 1 >= 0:
            out.append(f'<w:pgNumType w:start="{layout.page_offset + 1}"/>')
        out.append(_columns(shape))
        if self.sections == 0 and layout.first_differs and w.margins:
            out.append("<w:titlePg/>")
        self.sections += 1
        return f"<w:sectPr>{''.join(out)}</w:sectPr>"

    def _set_normal(self) -> None:
        """The space below most paragraphs of running text becomes part of the normal style."""
        plain = [_tw(p.after) // 5 * 5 for p in self.out if isinstance(p, _P) and p.is_text and not p.style and not p.section]
        if plain:
            value, count = Counter(plain).most_common(1)[0]
            if count > 1:
                self.w.normal_after = value


class _Sealed:
    """Stands before the first paragraph of a page, so that its space is not given to the page before."""


def _kind(p: Para) -> str:
    return f"h{p.heading}" if p.heading else "list" if p.list_id else "text"


def _columns(shape: _Shape) -> str:
    n = len(shape.columns)
    if n == 1:
        return '<w:cols w:space="708"/>'
    starts = [a for a, _ in shape.columns]
    steps = [b - a for a, b in zip(starts, starts[1:])]
    if max(steps) - min(steps) < 4:
        step = sum(steps) / len(steps)
        width = shape.right - shape.left - step * (n - 1)
        if 0 < step - width < 90 and all(b - a < width + 3 for a, b in shape.columns):
            return f'<w:cols w:num="{n}" w:space="{_tw(step - width)}"/>'
    cols = []
    for i, (a, b) in enumerate(shape.columns):
        after = starts[i + 1] if i + 1 < n else None
        room = after - a if after is not None else shape.right - a
        space = min(max(room - (b - a), 6), 36) if after is not None else 0
        cols.append(f'<w:col w:w="{max(_tw(room - space), 20)}" w:space="{_tw(space)}"/>')
    return f'<w:cols w:num="{n}" w:equalWidth="0">{"".join(cols)}</w:cols>'


def _zip(parts: dict[str, str], media, margins: list[str]) -> bytes:
    types = {"document": "document.main", "styles": "styles", "settings": "settings", "fontTable": "fontTable",
             "numbering": "numbering"}
    main = "application/vnd.openxmlformats-officedocument.wordprocessingml."
    overrides = "".join(f'<Override PartName="/word/{name}.xml" ContentType="{main}{kind}+xml"/>'
                        for name, kind in types.items() if f"word/{name}.xml" in parts)
    overrides += "".join(f'<Override PartName="/word/{m}1.xml" ContentType="{main}{m}+xml"/>' for m in margins)
    content = (f'{_HEAD}<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
               '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
               '<Default Extension="xml" ContentType="application/xml"/><Default Extension="png" ContentType="image/png"/>'
               f'<Default Extension="jpeg" ContentType="image/jpeg"/>{overrides}</Types>')
    root = (f'{_HEAD}<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship '
            f'Id="rId1" Type="{_REL}officeDocument" Target="word/document.xml"/></Relationships>')
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", content)
        z.writestr("_rels/.rels", root)
        for name, xml in parts.items():
            z.writestr(name, xml)
        for name, data in media:
            z.writestr(f"word/{name}", data, zipfile.ZIP_STORED)
    return out.getvalue()


def write(layout: Layout) -> bytes:
    """The layout as the bytes of a .docx file."""
    return _Writer(layout).write()
