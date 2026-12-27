"""PDF to Word: the text comes out as an editable document, whatever the PDF contains."""
import io
import xml.etree.ElementTree as ET
import zipfile

import pymupdf
import pytest

from leafpen.core import fonts, invisible_ink, layout, pageread, to_word
from leafpen.core.document import PdfDocument

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
LOREM = ("Yönetim kurulumuz bu yıl içinde şirketimizin bütün şubelerinde çalışma saatlerini yeniden düzenlemeye "
         "karar vermiştir ve bu değişiklik mart ayından itibaren uygulanacaktır. Sorularınız için bize yazın. ")


def new_doc(*pages, width=595, height=842):
    """A PDF; each page is a list of (x, y, text, size, font)."""
    doc = pymupdf.open()
    for lines in pages:
        page = doc.new_page(width=width, height=height)
        for x, y, text, size, font in lines:
            page.insert_text((x, y), text, fontsize=size, **fonts.font_args(font))
        fonts.fix_space_mapping(doc, page)
    return doc


def prose(x, y, width, text, size=11):
    """Lines of a wrapped paragraph."""
    font = pymupdf.Font(fontfile=fonts.font_args("sans")["fontfile"])
    lines, line = [], ""
    for word in text.split():
        if font.text_length(f"{line} {word}".strip(), size) > width:
            lines.append(line)
            line = word
        else:
            line = f"{line} {word}".strip()
    return [(x, y + i * size * 1.3, t, size, "sans") for i, t in enumerate([*lines, line])]


def convert(doc, pages=None):
    source = pageread.Source(doc if isinstance(doc, bytes) else doc.tobytes())
    try:
        return to_word.write(layout.read(source, pages or list(range(source.doc.page_count))))
    finally:
        source.close()


def parts(data) -> dict[str, ET.Element]:
    """Every XML part of the package; a broken one raises."""
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        assert z.testzip() is None
        return {n: ET.fromstring(z.read(n)) for n in z.namelist() if n.endswith((".xml", ".rels"))}


def paragraphs(data, part="word/document.xml"):
    out = []
    for p in parts(data)[part].iter(W + "p"):
        text = "".join(t.text or "" if t.tag == W + "t" else "\t" for t in p.iter() if t.tag in (W + "t", W + "tab")
                       and not (t.tag == W + "tab" and t.get(W + "val")))
        if text.strip():
            out.append(text)
    return out


def test_wrapped_lines_become_one_paragraph_and_headings_get_a_style():
    lines = [(72, 90, "Duyuru", 20, "sans"), *prose(72, 130, 450, LOREM * 2), *prose(72, 260, 450, LOREM)]
    data = convert(new_doc(lines))
    texts = paragraphs(data)
    assert texts == ["Duyuru", (LOREM * 2).strip(), LOREM.strip()]
    heading = next(parts(data)["word/document.xml"].iter(W + "pStyle"))
    assert heading.get(W + "val").startswith("Heading")


def test_the_package_is_complete():
    data = convert(new_doc(prose(72, 90, 450, LOREM)))
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        names = set(z.namelist())
    found = parts(data)
    for part in found["[Content_Types].xml"]:
        if part.get("PartName"):
            assert part.get("PartName").lstrip("/") in names
    for name, xml in found.items():
        if name.endswith(".rels"):
            base = "" if name.startswith("_rels") else "word/"
            for rel in xml:
                assert rel.get("TargetMode") == "External" or base + rel.get("Target") in names


def test_a_word_split_at_the_line_end_is_joined():
    data = convert(new_doc([(72, 100, "Bu uzun satırın sonunda bölünen kelime çalış-", 11, "sans"),
                            (72, 114, "malar diye devam eder ve burada satır biter ki", 11, "sans"),
                            (72, 128, "paragraf kapansın.", 11, "sans")]))
    assert "çalışmalar diye" in paragraphs(data)[0]


def test_lists_are_real_lists():
    lines = [(72, 90, "Yapılacaklar", 11, "sans")]
    for i, text in enumerate(("Formu doldurun", "İmzalayın", "Gönderin")):
        lines += [(80, 110 + 15 * i, f"{i + 1}.", 11, "sans"), (98, 110 + 15 * i, text, 11, "sans")]
    data = convert(new_doc(lines))
    assert paragraphs(data)[1:] == ["Formu doldurun", "İmzalayın", "Gönderin"]
    assert len(list(parts(data)["word/document.xml"].iter(W + "numPr"))) == 3
    assert "word/numbering.xml" in parts(data)


def table_doc(rows, xs=(72, 200, 320, 440), top=100, height=20):
    doc = new_doc([(xs[j] + 4, top + i * height + 14, t, 10, "sans")
                   for i, row in enumerate(rows) for j, t in enumerate(row)])
    for i in range(len(rows)):
        for j in range(len(xs) - 1):
            doc[0].draw_rect((xs[j], top + i * height, xs[j + 1], top + (i + 1) * height), width=0.7)
    return doc


def test_ruled_table():
    data = convert(table_doc([["Ürün", "Adet", "Tutar"], ["Gül", "3", "45,00"], ["Lale", "5", "60,00"]]))
    tables = list(parts(data)["word/document.xml"].iter(W + "tbl"))
    assert len(tables) == 1
    rows = [["".join(t.text for t in c.iter(W + "t")) for c in r.iter(W + "tc")] for r in tables[0].iter(W + "tr")]
    assert rows == [["Ürün", "Adet", "Tutar"], ["Gül", "3", "45,00"], ["Lale", "5", "60,00"]]


def test_two_columns_are_read_one_after_the_other():
    left = "Sol sütun burada başlar ve " + LOREM * 3 + "sol biter."
    right = "Sağ sütun burada başlar ve " + LOREM * 3 + "sağ biter."
    data = convert(new_doc(prose(60, 90, 220, left) + prose(320, 90, 220, right)))
    text = " ".join(paragraphs(data))
    assert text.index("sol biter") < text.index("Sağ sütun")
    assert any(c.get(W + "num") == "2" for c in parts(data)["word/document.xml"].iter(W + "cols"))


def test_repeated_header_and_page_numbers_leave_the_body():
    pages = [[(72, 40, "Örnek Şirket", 9, "sans"), (290, 810, str(i + 1), 9, "sans"),
              *prose(72, 100, 450, f"Bölüm {'abcd'[i]} " + LOREM * 6)] for i in range(4)]
    data = convert(new_doc(*pages))
    assert not any("Örnek Şirket" in t for t in paragraphs(data))
    assert paragraphs(data, "word/header1.xml") == ["Örnek Şirket"]
    assert b"PAGE" in ET.tostring(parts(data)["word/footer1.xml"])


@pytest.mark.parametrize("rotation", [90, 180, 270])
def test_rotated_pages_come_out_upright(rotation):
    doc = pymupdf.open()
    page = doc.new_page(width=400, height=300)
    page.set_rotation(rotation)
    page.insert_text(pymupdf.Point(40, 60) * page.derotation_matrix, "Birinci satır", fontsize=12, rotate=rotation,
                     **fonts.font_args("sans"))
    assert paragraphs(convert(doc)) == ["Birinci satır"]
    size = next(parts(convert(doc))["word/document.xml"].iter(W + "pgSz"))
    assert (int(size.get(W + "w")), int(size.get(W + "h"))) == tuple(round(20 * v) for v in (page.rect.width, page.rect.height))


def test_a_scan_becomes_a_picture():
    doc = pymupdf.open()
    page = doc.new_page(width=300, height=400)
    pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 60, 80), False)
    pix.set_rect(pix.irect, (120, 130, 140))
    page.insert_image(page.rect, pixmap=pix)
    source = pageread.Source(doc.tobytes())
    flow = layout.read(source, [0])
    assert flow.pages[0].scanned
    with zipfile.ZipFile(io.BytesIO(to_word.write(flow))) as z:
        assert any(n.startswith("word/media/") for n in z.namelist())


def test_hostile_text_and_links_stay_harmless():
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((72, 100), '</w:t><w:evil/> & "]]>" <script>', fontsize=11)
    page.insert_text((72, 140), "click me", fontsize=11)
    page.insert_link({"kind": pymupdf.LINK_URI, "from": pymupdf.Rect(70, 128, 130, 145), "uri": "file:///c:/windows/x.exe"})
    data = convert(doc)
    assert '</w:t><w:evil/> & "]]>" <script>' in paragraphs(data)
    raw = b"".join(ET.tostring(x) for x in parts(data).values())
    assert b"windows/x.exe" not in raw
    assert not [e for e in parts(data)["word/document.xml"].iter() if e.tag.endswith("}evil")]
    assert to_word.escape("a\x00\x0b\ud800<") == "a&lt;"


def test_invisible_ink_is_left_out():
    doc = PdfDocument(new_doc([(72, 100, "Görünen metin", 11, "sans")]).tobytes())
    doc.add_ink_items(0, [invisible_ink.InkText(72, 200, "gizli sözler", 14)])
    data = convert(doc.recovery_bytes())
    assert paragraphs(data) == ["Görünen metin"]


def test_an_empty_page_and_a_page_choice():
    doc = new_doc([], [(72, 100, "ikinci", 11, "sans")], [(72, 100, "üçüncü", 11, "sans")])
    assert paragraphs(convert(doc, [0])) == []
    assert paragraphs(convert(doc, [2])) == ["üçüncü"]
