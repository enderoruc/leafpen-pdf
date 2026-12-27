"""Writes the tables of a `layout.Layout` as an Excel workbook (.xlsx).

Numbers and dates become real ones where their meaning is certain (see `values`). Everything else is written as a
plain string, never as a formula, whatever the PDF says: a cell that reads "=cmd|..." only shows those letters.
"""
from __future__ import annotations

import io
import math
import re
import zipfile
from dataclasses import dataclass, field, replace

from . import layout as lay, values
from .layout import Layout, Para, Table
from .pageread import WHITE, Source, Style
from .to_word import escape

MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
_HEAD = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
_MAIN = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
_REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_MAX_ROWS, _MAX_COLS, _MAX_TEXT = 1048576, 16384, 32767
_WIDEST = 60  # characters; longer texts are wrapped
_GRID = 0xBFBFBF  # color of the lines when the PDF shows none


@dataclass(frozen=True)
class _Look:
    """How a cell looks. Each different one becomes a cell format."""
    bold: bool = False
    italic: bool = False
    underline: bool = False
    color: int = 0
    fill: int | None = None
    lines: tuple = (None,) * 4  # color of the top, left, bottom and right line
    align: str = ""
    valign: str = "center"
    wrap: bool = False
    format: str = "General"
    quoted: bool = False  # stays text when somebody edits the cell


@dataclass
class _Entry:
    text: str = ""
    value: values.Value | None = None
    look: _Look = _Look()


@dataclass
class _Sheet:
    name: str
    entries: dict[tuple[int, int], _Entry] = field(default_factory=dict)
    merged: list[tuple[int, int, int, int]] = field(default_factory=list)  # row, column, last row, last column
    widths: dict[int, float] = field(default_factory=dict)
    heights: dict[int, float] = field(default_factory=dict)
    rows: int = 0
    frozen: int = 0


@dataclass
class _Found:
    table: Table
    title: str
    page: int


# ---- finding the tables --------------------------------------------------------------------------------------

def _usable(table: Table) -> bool:
    filled = [c for c in table.cells if c.text.strip()]
    return not table.layout and len(filled) > 1 and len({c.col for c in filled}) > 1


def _title(above: list) -> str:
    """The line above a table, if it can be its name."""
    for block in reversed(above[-2:]):
        if not isinstance(block, Para):
            return ""
        text = " ".join(block.text.split())
        if not text:
            continue
        named = block.heading or block.style.bold or block.align == "center" or text.endswith(":")
        return text.rstrip(":") if named and block.lines == 1 and len(text) <= 60 and not block.tabs and not block.marker \
            and text[-1] not in ".;," else ""
    return ""


def tables(layout: Layout) -> list[_Found]:
    """The tables in reading order; one that goes on over several pages is one table."""
    found: list[_Found] = []

    def search(blocks: list, page: int) -> None:
        for i, block in enumerate(blocks):
            if not isinstance(block, Table):
                continue
            if _usable(block):
                found.append(_Found(block, _title(blocks[:i]), page))
            else:
                for cell in sorted(block.cells, key=lambda c: (c.row, c.col)):
                    search(cell.blocks, page)

    last = None  # what the page before ended with
    for flow in layout.pages:
        columns = [column for band in flow.bands for column in band.columns if column]
        first = columns[0][0] if columns else None
        joined = isinstance(last, Table) and isinstance(first, Table) and lay.goes_on(last, first)
        if joined:
            lay.append_table(last, first)
            columns[0] = columns[0][1:]
        for column in columns:
            search(column, flow.number)
        rest = [column for column in columns if column]
        if rest:
            last = rest[-1][-1]
        elif not joined:
            last = None
    return found


# ---- values --------------------------------------------------------------------------------------------------

def _text(cell) -> str:
    """The text of a cell with the numbers and bullets of its lists."""
    return "\n".join(f"{b.marker} {b.text}" if b.marker else b.text for b in cell.blocks if isinstance(b, Para)).strip()


def _texts(table: Table) -> list[str]:
    return [_text(c) for c in table.cells]


def _is_figure(text: str) -> bool:
    """Digits and signs only."""
    return len(text) <= 60 and any(ch.isdigit() for ch in text) and not any(ch.isalpha() for ch in text)


def _head_rows(table: Table) -> int:
    """How many rows at the top are headings."""
    rows = len(table.ys) - 1
    if table.header_rows:
        return min(table.header_rows, rows - 1)

    def marked(row: int) -> bool:
        cells = [c for c in table.cells if c.row <= row < c.row + c.rows and c.text.strip()]
        if not cells or any(_is_figure(c.text) and len(re.sub(r"\D", "", c.text)) != 4 for c in cells):
            return False
        return all(_style(c).bold for c in cells) or all(c.fill not in (None, WHITE) for c in cells)

    def plain(row: int) -> bool:
        cells = [c for c in table.cells if c.row == row and c.text.strip()]
        return any(re.search(r"\d", c.text) for c in cells) and not all(_style(c).bold for c in cells)

    count = 0
    while count < min(3, rows - 1) and marked(count):
        count += 1
    if count == 0 and rows > 2:
        first = [c.text for c in table.cells if c.row == 0]
        if all(first) and not any(re.search(r"\d", t) for t in first) and plain(1) and plain(2):
            count = 1
    return count


def _style(cell) -> Style:
    for block in cell.blocks:
        if isinstance(block, Para) and block.text.strip():
            return block.style
    return Style()


def _align(cell) -> str:
    aligns = {b.align for b in cell.blocks if isinstance(b, Para) and b.text.strip()}
    return aligns.pop() if len(aligns) == 1 and aligns <= {"center", "right"} else ""


def _entries(table: Table, head: int, document: values.Habits) -> dict[tuple[int, int], _Entry]:
    """The cells by row and column, numbers and dates understood column by column."""
    out: dict[tuple[int, int], _Entry] = {}
    whole = values.habits(_texts(table), document)
    below = [c for c in table.cells if c.row >= head]
    for col in {c.col for c in table.cells}:
        cells = [c for c in below if c.col == col]
        how = values.habits([c.text for c in cells], whole)
        title = " ".join(c.text for c in table.cells if c.row < head and c.col <= col < c.col + c.cols)
        names = values.is_name(title)
        plain = [t for c in cells if re.fullmatch(r"\d+", t := c.text.strip())]
        coded = names and all(len(t) > 3 for t in plain) or any(len(t) > 1 and t[0] == "0" for t in plain)
        for cell in cells:
            text = _text(cell)
            beside = " ".join(c.text for c in below if c.row == cell.row and c.col + c.cols == col) if col else ""
            value = values.parse(text, how, names or values.is_name(beside) and len(beside) < 40)
            if value and coded and text in plain:
                value = None
            out[cell.row, col] = _Entry(text, value)
    for cell in table.cells:
        if cell.row < head:
            out[cell.row, cell.col] = _Entry(_text(cell))
    return out


# ---- sheets --------------------------------------------------------------------------------------------------

def _length(text: str) -> float:
    """Width of the longest line, in digits of the standard font."""
    return max((sum(1.25 if ch.isupper() or ch in "mwMW%@" else 0.6 if ch in "ilıjtfr.,:;'| " else 1.0 for ch in line)
                for line in text.split("\n")), default=0)


def _put(sheet: _Sheet, table: Table, top: int, document: values.Habits) -> int:
    """Write a table on a sheet from the given row on. Returns the number of its heading rows."""
    head = _head_rows(table)
    entries = _entries(table, head, document)
    ruled = any(any(c.borders) for c in table.cells)
    size = next((_style(c).size for c in table.cells if c.text.strip()), 10)
    needs: dict[int, float] = {}
    usual = {}  # a column is aligned as most of it: single cells only seem to differ
    for col in {c.col for c in table.cells}:
        aligns = [_align(c) for c in table.cells if c.col == col and c.row >= head and c.cols == 1 and c.text.strip()]
        usual[col] = max(set(aligns), key=aligns.count) if aligns else ""
    for cell in table.cells:
        entry = entries[cell.row, cell.col]
        row, col = top + cell.row, cell.col
        if row + cell.rows > _MAX_ROWS or col + cell.cols > _MAX_COLS:
            continue
        style = _style(cell)
        text = entry.text[:_MAX_TEXT]
        wrapped = "\n" in text or any(isinstance(b, Para) and b.lines > 1 for b in cell.blocks)
        lines = tuple(line[1] if line else None for line in cell.borders)
        if not ruled and cell.row == head - 1:
            lines = (None, None, _GRID, None)
        align = usual[col] if cell.row >= head and cell.cols == 1 else _align(cell)
        entry.text = text
        if not align and entry.value and re.search("[ydh]", entry.value.format):
            align = "left"  # as printed; Excel would put dates to the right
        entry.look = _Look(style.bold, style.italic, style.underline and not style.link, style.color,
                           None if cell.fill == WHITE else cell.fill, lines, align,
                           "center" if cell.row < head or not wrapped and cell.valign != "top" else "top",
                           wrapped, entry.value.format if entry.value else "General",
                           not entry.value and text[:1] in tuple("=+-@"))
        sheet.entries[row, col] = entry
        if cell.cols > 1 or cell.rows > 1:
            sheet.merged.append((row, col, row + cell.rows - 1, col + cell.cols - 1))
            for r in range(cell.rows):
                for c in range(cell.cols):
                    if r or c:
                        sheet.entries.setdefault((row + r, col + c), _Entry(look=replace(entry.look, format="General")))
        if cell.cols == 1:
            bold = 1.1 if style.bold else 1.0
            if wrapped:
                printed = (table.xs[cell.col + 1] - table.xs[cell.col]) / (0.5 * size)
                word = max((_length(w) for w in text.split()), default=0)
                need = min(_length(text), max(printed, word)) * bold
            else:
                need = _length(text) * bold
            needs[col] = max(needs.get(col, 0), need + 2)
    for col, need in needs.items():
        sheet.widths[col] = max(sheet.widths.get(col, 0), min(need, _WIDEST))
    for cell in table.cells:  # Excel fits neither the width nor the height of merged cells itself
        text = entries[cell.row, cell.col].text
        across = [cell.col + i for i in range(cell.cols)]
        if cell.cols < 2 or not text or any(c >= _MAX_COLS for c in across):
            continue
        wide = sum(sheet.widths.get(c, 9) for c in across)
        need = min(_length(text) + 2, _WIDEST)
        if need > wide:
            for c in across:
                sheet.widths[c] = sheet.widths.get(c, 9) * need / wide
            wide = need
        count = sum(math.ceil((_length(line) + 1) / wide) for line in text.split("\n"))
        if count > 1 and cell.rows == 1:
            row, entry = top + cell.row, entries[cell.row, cell.col]
            entry.look = replace(entry.look, wrap=True)
            sheet.heights[row] = max(sheet.heights.get(row, 0), min(15 * count, 400))
    sheet.rows = max(sheet.rows, top + len(table.ys) - 1)
    return head


def _name(wanted: str, used: set[str], fallback: str) -> str:
    """A sheet name Excel accepts and that is not taken."""
    name = re.sub(r"[\[\]:*?/\\\x00-\x1f]", " ", wanted)
    name = " ".join(name.split())[:31].strip(" '")
    if not name or name.lower() == "history":
        name = fallback[:31]
    base, number = name, 2
    while name.casefold() in used:
        tail = f" ({number})"
        name = base[:31 - len(tail)] + tail
        number += 1
    used.add(name.casefold())
    return name


def write(layout: Layout, per_page: bool = False, turkish: bool = False, page_name: str = "Page {number}",
          table_name: str = "Table {number}") -> tuple[bytes | None, int]:
    """The tables as the bytes of an .xlsx file, and how many there are; None if there is no table."""
    found = tables(layout)
    if not found:
        return None, 0
    document = values.habits([t for f in found for t in _texts(f.table)]
                             + [w for p in lay.top_paragraphs(layout) for w in re.split(r"[\s()]+", p.text)],
                             values.usual(turkish))
    sheets: list[_Sheet] = []
    used: set[str] = set()
    if per_page:
        for page in dict.fromkeys(f.page for f in found):
            name = page_name.format(number=page + 1)
            sheet = _Sheet(_name(name, used, name))
            for f in (f for f in found if f.page == page):
                top = sheet.rows + 1 if sheet.rows else 0
                if f.title:
                    sheet.entries[top, 0] = _Entry(f.title, look=_Look(bold=True, quoted=f.title[0] in "=+-@"))
                    top += 1
                _put(sheet, f.table, top, document)
            sheets.append(sheet)
    else:
        for i, f in enumerate(found):
            sheet = _Sheet(_name(f.title, used, table_name.format(number=i + 1)))
            head = _put(sheet, f.table, 0, document)
            sheet.frozen = head if sheet.rows > head + 5 else 0
            sheets.append(sheet)
    return _package(sheets), len(found)


def write_lines(source: Source, pages: list[int], turkish: bool = False, name: str = "Text",
                progress=None) -> bytes | None:
    """For documents without tables: every line of text in a row, its parts in columns; None if there is no text."""
    rows: list[list[str]] = []
    for i, pno in enumerate(pages):
        raw, canvas = source.read(pno)
        canvas.close()
        if rows and raw.segs and not raw.scanned:
            rows.append([])
        rows += [[seg.text for seg in row] for row in lay._rows(raw.segs) if not raw.scanned]
        if progress:
            progress(i + 1, len(pages))
    if not any(rows):
        return None
    how = values.habits([t for row in rows for t in row], values.usual(turkish))
    sheet = _Sheet(name, rows=len(rows))
    for r, row in enumerate(rows[:_MAX_ROWS]):
        for c, text in enumerate(row[:_MAX_COLS]):
            value = values.parse(text, how, c > 0 and values.is_name(row[c - 1]))
            look = _Look(format=value.format if value else "General", quoted=not value and text[:1] in tuple("=+-@"))
            sheet.entries[r, c] = _Entry(text[:_MAX_TEXT], value, look)
            if len(row) > 1:
                sheet.widths[c] = max(sheet.widths.get(c, 0), min(_length(text) + 2, _WIDEST))
    return _package([sheet])


# ---- the package --------------------------------------------------------------------------------------------

def _letters(col: int) -> str:
    out = ""
    col += 1
    while col:
        col, rest = divmod(col - 1, 26)
        out = chr(65 + rest) + out
    return out


class _Formats:
    """styles.xml: fonts, fills, borders and number formats, each written once."""

    def __init__(self):
        self.fonts = ['<font><sz val="11"/><color theme="1"/><name val="Calibri"/><family val="2"/></font>']
        self.fills = ['<fill><patternFill patternType="none"/></fill>', '<fill><patternFill patternType="gray125"/></fill>']
        self.borders = ["<border><left/><right/><top/><bottom/><diagonal/></border>"]
        self.numbers: list[str] = []
        self.cells = ['<xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>']
        self._known: dict[_Look, int] = {}

    @staticmethod
    def _index(items: list[str], item: str) -> int:
        if item not in items:
            items.append(item)
        return items.index(item)

    def get(self, look: _Look) -> int:
        if look not in self._known:
            self._known[look] = self._add(look)
        return self._known[look]

    def _add(self, look: _Look) -> int:
        marks = "".join(f"<{tag}/>" for tag, on in (("b", look.bold), ("i", look.italic), ("u", look.underline)) if on)
        color = f'rgb="FF{look.color & 0xFFFFFF:06X}"' if look.color else 'theme="1"'
        font = self._index(self.fonts, f'<font>{marks}<sz val="11"/><color {color}/><name val="Calibri"/>'
                                       f'<family val="2"/></font>')
        fill = 0 if look.fill is None else self._index(
            self.fills, f'<fill><patternFill patternType="solid"><fgColor rgb="FF{look.fill & 0xFFFFFF:06X}"/>'
                        f'<bgColor indexed="64"/></patternFill></fill>')
        top, left, bottom, right = (
            "/>" if c is None else f' style="thin"><color rgb="FF{c & 0xFFFFFF:06X}"/></{side}>'
            for c, side in zip(look.lines, ("top", "left", "bottom", "right")))
        border = self._index(self.borders, f"<border><left{left}<right{right}<top{top}<bottom{bottom}<diagonal/></border>")
        number = 0 if look.format == "General" else 164 + self._index(self.numbers, look.format)
        places = "".join([f' horizontal="{look.align}"' if look.align else "", f' vertical="{look.valign}"',
                          ' wrapText="1"' if look.wrap else ""])
        return self._index(self.cells, (
            f'<xf numFmtId="{number}" fontId="{font}" fillId="{fill}" borderId="{border}" xfId="0"'
            f'{' quotePrefix="1"' if look.quoted else ""} applyNumberFormat="1" applyFont="1" '
            f'applyFill="1" applyBorder="1" applyAlignment="1"><alignment{places}/></xf>'))

    def xml(self) -> str:
        def part(tag: str, items: list[str]) -> str:
            return f'<{tag} count="{len(items)}">{"".join(items)}</{tag}>' if items else ""

        numbers = [f'<numFmt numFmtId="{164 + i}" formatCode="{escape(code)}"/>' for i, code in enumerate(self.numbers)]
        return (f'{_HEAD}<styleSheet xmlns="{_MAIN}">{part("numFmts", numbers)}{part("fonts", self.fonts)}'
                f'{part("fills", self.fills)}{part("borders", self.borders)}'
                '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>'
                f'{part("cellXfs", self.cells)}'
                '<cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles></styleSheet>')


def _sheet_xml(sheet: _Sheet, formats: _Formats, strings: dict[str, int], first: bool) -> str:
    rows: dict[int, list[str]] = {}
    looks_like_numbers = []
    last_col = 0
    for (r, c), entry in sorted(sheet.entries.items()):
        at = f"{_letters(c)}{r + 1}"
        last_col = max(last_col, c)
        style = formats.get(entry.look)
        if entry.value:
            xml = f'<c r="{at}" s="{style}"><v>{entry.value.number!r}</v></c>'
        elif entry.text:
            index = strings.setdefault(entry.text, len(strings))
            xml = f'<c r="{at}" s="{style}" t="s"><v>{index}</v></c>'
            if entry.text[0].isdigit() or _is_figure(entry.text):
                looks_like_numbers.append(at)
        else:
            xml = f'<c r="{at}" s="{style}"/>'
        rows.setdefault(r, []).append(xml)
    data = "".join(
        f'<row r="{r + 1}"' + (f' ht="{sheet.heights[r]:.0f}" customHeight="1"' if r in sheet.heights else "")
        + f'>{"".join(cells)}</row>' for r, cells in sorted(rows.items()))
    pane = (f'<pane ySplit="{sheet.frozen}" topLeftCell="A{sheet.frozen + 1}" activePane="bottomLeft" state="frozen"/>'
            f'<selection pane="bottomLeft"/>' if sheet.frozen else "")
    cols = "".join(f'<col min="{c + 1}" max="{c + 1}" width="{max(w, 4):.2f}" customWidth="1"/>'
                   for c, w in sorted(sheet.widths.items()))
    merged = "".join(f'<mergeCell ref="{_letters(c)}{r + 1}:{_letters(c1)}{r1 + 1}"/>' for r, c, r1, c1 in sheet.merged)
    # no green corners on numbers that are text on purpose
    ignored = "".join(f'<ignoredError sqref="{" ".join(looks_like_numbers[i:i + 200])}" numberStoredAsText="1"/>'
                      for i in range(0, len(looks_like_numbers), 200))
    landscape = sum(sheet.widths.values()) > 95
    return (f'{_HEAD}<worksheet xmlns="{_MAIN}"><sheetPr><pageSetUpPr fitToPage="1"/></sheetPr>'
            f'<dimension ref="A1:{_letters(last_col)}{max(sheet.rows, 1)}"/>'
            f'<sheetViews><sheetView {'tabSelected="1" ' if first else ""}workbookViewId="0">'
            f'{pane}</sheetView></sheetViews><sheetFormatPr defaultRowHeight="15"/>'
            f'{f"<cols>{cols}</cols>" if cols else ""}<sheetData>{data}</sheetData>'
            f'{f"<mergeCells>{merged}</mergeCells>" if merged else ""}'
            '<pageMargins left="0.7" right="0.7" top="0.75" bottom="0.75" header="0.3" footer="0.3"/>'
            f'<pageSetup paperSize="9" orientation="{"landscape" if landscape else "portrait"}" fitToHeight="0"/>'
            f'{f"<ignoredErrors>{ignored}</ignoredErrors>" if ignored else ""}</worksheet>')


def _quoted(name: str) -> str:
    return "'" + name.replace("'", "''") + "'"


def _package(sheets: list[_Sheet]) -> bytes:
    formats, strings = _Formats(), {}
    parts = {f"xl/worksheets/sheet{i}.xml": _sheet_xml(sheet, formats, strings, i == 1)
             for i, sheet in enumerate(sheets, 1)}
    kind = "application/vnd.openxmlformats-officedocument.spreadsheetml."
    package = "http://schemas.openxmlformats.org/package/2006/"
    titles = "".join(
        f'<definedName name="_xlnm.Print_Titles" localSheetId="{i}">'
        f"{escape(_quoted(s.name))}!$1:${s.frozen}</definedName>"
        for i, s in enumerate(sheets) if s.frozen)
    parts["xl/workbook.xml"] = (
        f'{_HEAD}<workbook xmlns="{_MAIN}" xmlns:r="{_REL}"><bookViews><workbookView/></bookViews><sheets>'
        + "".join(f'<sheet name="{escape(s.name)}" sheetId="{i}" r:id="rId{i}"/>' for i, s in enumerate(sheets, 1))
        + f'</sheets>{f"<definedNames>{titles}</definedNames>" if titles else ""}</workbook>')
    count = len(sheets)
    parts["xl/_rels/workbook.xml.rels"] = (
        f'{_HEAD}<Relationships xmlns="{package}relationships">'
        + "".join(f'<Relationship Id="rId{i}" Type="{_REL}/worksheet" Target="worksheets/sheet{i}.xml"/>'
                  for i in range(1, count + 1))
        + f'<Relationship Id="rId{count + 1}" Type="{_REL}/styles" Target="styles.xml"/>'
          f'<Relationship Id="rId{count + 2}" Type="{_REL}/sharedStrings" Target="sharedStrings.xml"/></Relationships>')
    parts["xl/styles.xml"] = formats.xml()
    parts["xl/sharedStrings.xml"] = (
        f'{_HEAD}<sst xmlns="{_MAIN}" uniqueCount="{len(strings)}">'
        + "".join(f'<si><t xml:space="preserve">{escape(text)}</t></si>' for text in strings) + "</sst>")
    content = (
        f'{_HEAD}<Types xmlns="{package}content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        f'<Override PartName="/xl/workbook.xml" ContentType="{kind}sheet.main+xml"/>'
        f'<Override PartName="/xl/styles.xml" ContentType="{kind}styles+xml"/>'
        f'<Override PartName="/xl/sharedStrings.xml" ContentType="{kind}sharedStrings+xml"/>'
        + "".join(f'<Override PartName="/xl/worksheets/sheet{i}.xml" ContentType="{kind}worksheet+xml"/>'
                  for i in range(1, count + 1)) + "</Types>")
    root = (f'{_HEAD}<Relationships xmlns="{package}relationships"><Relationship Id="rId1" '
            f'Type="{_REL}/officeDocument" Target="xl/workbook.xml"/></Relationships>')
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", content)
        z.writestr("_rels/.rels", root)
        for name, xml in parts.items():
            z.writestr(name, xml)
    return out.getvalue()
