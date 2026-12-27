"""PDF to Excel: tables, real numbers and dates, and nothing that Excel would run."""
import datetime
import io
import xml.etree.ElementTree as ET
import zipfile

import pytest

from leafpen.core import layout, pageread, to_excel, values
from leafpen.core.values import habits, parse, usual

from .test_to_word import LOREM, new_doc, parts, prose, table_doc

M = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
TR, EN = usual(True), usual(False)


def day(y, m, d):
    return datetime.date(y, m, d).toordinal() - datetime.date(1899, 12, 30).toordinal()


@pytest.mark.parametrize("text, how, number", [
    ("1.234,56", TR, 1234.56), ("1,234.56", EN, 1234.56), ("1.234", TR, 1234), ("1.234", EN, 1.234), ("1,234", EN, 1234),
    ("12,50 ₺", TR, 12.5), ("$1,234.56", EN, 1234.56), ("1.234,56 TL", TR, 1234.56), ("-4.500,00", TR, -4500),
    ("(99.50)", EN, -99.5), ("%20", TR, 0.2), ("12.5%", EN, 0.125), ("0", TR, 0),
    ("12.03.2026", TR, day(2026, 3, 12)), ("12 Mart 2026", TR, day(2026, 3, 12)), ("2026-03-12", EN, day(2026, 3, 12)),
    ("March 5, 2026", EN, day(2026, 3, 5)), ("5 Mayıs 2026", TR, day(2026, 5, 5)), ("31/12/2026", EN, day(2026, 12, 31)),
])
def test_numbers_and_dates(text, how, number):
    assert parse(text, how).number == pytest.approx(number)


@pytest.mark.parametrize("text", [
    "00123", "0212 555 01 02", "555 123 45 67", "+90 212 555 01 02", "TR33 0006 1005 1978 6457 8413 26", "12345678901",
    "1.2.3", "(3)", "=1+1", "-", "", "31.02.2026", "12-34", "1e5", "10:75", "A-17"])
def test_what_only_looks_like_a_number_stays_text(text):
    assert parse(text, TR) is None and parse(text, EN) is None


def test_unclear_dates_and_points_need_the_rest_of_the_document():
    assert parse("03/04/2026", EN) is None and parse("1.234", values.Habits()) is None
    assert parse("03/04/2026", habits(["12/31/2025"], EN)).number == day(2026, 3, 4)
    assert habits(["1.234,56", "2.000,00", "10.30"]).decimal == ","


def excel(doc, **kwargs):
    source = pageread.Source(doc.tobytes())
    try:
        return to_excel.write(layout.read(source, list(range(source.doc.page_count))), **kwargs)
    finally:
        source.close()


def cells(data, sheet=1) -> dict:
    xml = parts(data)
    strings = ["".join(t.text or "" for t in si.iter(M + "t")) for si in xml["xl/sharedStrings.xml"]]
    assert not list(xml[f"xl/worksheets/sheet{sheet}.xml"].iter(M + "f"))
    return {c.get("r"): strings[int(v.text)] if c.get("t") == "s" else float(v.text)
            for c in xml[f"xl/worksheets/sheet{sheet}.xml"].iter(M + "c") if (v := c.find(M + "v")) is not None}


def names(data):
    return [s.get("name") for s in parts(data)["xl/workbook.xml"].iter(M + "sheet")]


def test_a_table_with_amounts():
    data, count = excel(table_doc([["Sipariş No", "Tarih", "Tutar"], ["12345", "02.01.2026", "1.234,56"],
                                   ["12346", "03.01.2026", "-12,00"]]), turkish=True)
    assert count == 1
    got = cells(data)
    assert got["A1"] == "Sipariş No" and got["A2"] == "12345"  # an order number is a name
    assert got["B2"] == day(2026, 1, 2) and got["C2"] == 1234.56 and got["C3"] == -12
    formats = [f.get("formatCode") for f in parts(data)["xl/styles.xml"].iter(M + "numFmt")]
    assert "#,##0.00" in formats


def test_nothing_becomes_a_formula():
    bad = ["=HYPERLINK(1)", "+1+cmd|x", "@SUM(1)"]
    data, _ = excel(table_doc([["a", "b", "c"], bad, ["-1+2", "<f>1</f>", "&amp;"]]))
    got = cells(data)
    assert [got["A2"], got["B2"], got["C2"]] == bad and got["B3"] == "<f>1</f>"
    assert sum(x.get("quotePrefix") == "1" for x in parts(data)["xl/styles.xml"].iter(M + "xf")) >= 1


def test_a_table_over_two_pages_is_one_sheet():
    row = [f"Satır {i}" for i in range(40)]
    doc = table_doc([["Ad", "Adet", "Tutar"], *[[r, str(i), "1,50"] for i, r in enumerate(row[:34])]], top=60)
    more = table_doc([["Ad", "Adet", "Tutar"], *[[r, str(i + 34), "1,50"] for i, r in enumerate(row[34:])]], top=60)
    doc.insert_pdf(more)
    data, count = excel(doc, turkish=True)
    assert count == 1 and names(data) == ["Table 1"]
    got = cells(data)
    assert got["A41"] == "Satır 39" and list(got.values()).count("Ad") == 1


def test_one_sheet_per_page():
    doc = table_doc([["a", "b", "c"], ["1", "2", "3"]])
    doc.insert_pdf(table_doc([["d", "e", "f"], ["4", "5", "6"]], top=400))
    data, count = excel(doc, per_page=True, page_name="Sayfa {number}")
    assert count == 2 and names(data) == ["Sayfa 1", "Sayfa 2"]


def test_sheet_names():
    used = set()
    assert to_excel._name("a/b:[c]*?", used, "x") == "a b c"
    assert to_excel._name("A B C", used, "x") == "A B C (2)"
    assert to_excel._name("'''", used, "Tablo 1") == "Tablo 1"
    assert len(to_excel._name("u" * 50, used, "x")) == 31 and len(to_excel._name("u" * 50, used, "x")) == 31


def test_text_without_a_table():
    doc = new_doc(prose(72, 90, 450, LOREM * 2))
    assert excel(doc) == (None, 0)
    source = pageread.Source(doc.tobytes())
    got = cells(to_excel.write_lines(source, [0], True))
    assert got["A1"].startswith("Yönetim kurulumuz") and len(got) > 3
    assert to_excel.write_lines(pageread.Source(new_doc([]).tobytes()), [0]) is None


def test_the_package_is_complete():
    data, _ = excel(table_doc([["a", "b", "c"], ["1", "2", "3"]]))
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        listed = {p.get("PartName", "").lstrip("/") for p in ET.fromstring(z.read("[Content_Types].xml"))} - {""}
        assert listed <= set(z.namelist())
