import os

import pymupdf
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QMessageBox  # noqa: E402

from leafpen.core import fonts, replace  # noqa: E402
from leafpen.core.document import PdfDocument  # noqa: E402

from .test_main_window import window  # noqa: E402,F401


def _pdf(*pages, rotation=0, crop=None):
    """One page per list of (x, y, text) items."""
    doc = pymupdf.open()
    for items in pages:
        page = doc.new_page(width=400, height=500)
        for x, y, text in items:
            page.insert_text((x, y), text, fontsize=12, **fonts.font_args("sans"))
        fonts.fix_space_mapping(doc, page)
        if crop:
            page.set_cropbox(crop)
        page.set_rotation(rotation)
    return PdfDocument(doc.tobytes())


def _texts(doc, pno=0):
    """The lines of a page; pieces written separately on one line are joined."""
    rows = {}
    for line in doc.text_lines(pno):
        rows.setdefault(round(line.base.y), []).append(line)
    return [" ".join(" ".join(t.text for t in sorted(row, key=lambda t: t.rect.x0)).split())
            for _y, row in sorted(rows.items())]


def _chars(doc, pno=0):
    return {(c, round(x, 1), round(y, 1)) for c, x, y in replace._page_text(doc._doc[pno]) if not c.isspace()}


def test_replaces_everywhere_as_one_step():
    doc = _pdf([(40, 60, "Ali Veli Ali'nin evi ali"), (40, 90, "Başka satır")], [(40, 60, "Son ALİ burada")])
    result = doc.replace_text("ali", "Mehmet")
    assert (result.replaced, result.pages, sum(result.skipped.values())) == (4, [0, 1], 0)
    assert _texts(doc) == ["Mehmet Veli Mehmet'nin evi Mehmet", "Başka satır"]
    assert _texts(doc, 1) == ["Son Mehmet burada"]
    assert doc.search("Mehmet Veli Mehmet'nin")  # still one line of text
    doc.undo()
    assert not doc.dirty and doc.search("ali'nin")


def test_text_before_the_match_and_other_lines_do_not_move():
    doc = _pdf([(40, 60, "Önce gelen kelime sonra"), (40, 75, "Alttaki satır"), (40, 45, "Üstteki satır")])
    before = _chars(doc)
    doc.replace_text("kelime", "çok daha uzun bir şey")
    kept = {c for c in before if c[2] != 60 or c[1] < doc.text_lines(0)[1].rect.x0 + 60}
    assert kept <= _chars(doc) and "çok daha uzun bir şey sonra" in _texts(doc)[1]


def test_a_replacement_of_the_same_width_leaves_the_rest_alone():
    doc = _pdf([(40, 60, "Yıl 2025 sonunda biter")])
    before = _chars(doc)
    doc.replace_text("2025", "2026")
    assert _texts(doc) == ["Yıl 2026 sonunda biter"]
    assert len(before - _chars(doc)) <= 4


def test_the_line_stays_one_piece_of_text():
    source = pymupdf.open()
    source.new_page(width=400, height=500).insert_text((40, 60), "Birinci taraf (hizmet veren) burada", fontsize=12)
    doc = PdfDocument(source.tobytes())  # written in Helvetica, not in one of our fonts
    doc.replace_text("hizmet", "destek")
    assert [t.text for t in doc.text_lines(0)] == ["Birinci taraf (destek veren) burada"]
    assert doc.search("taraf (destek veren)")


def test_symbols_our_fonts_lack_are_not_rewritten():
    source = pymupdf.open()
    page = source.new_page(width=400, height=500)
    page.insert_text((40, 60), "\u2714", fontsize=12, fontname="zadb")
    page.insert_text((53, 60), "eski madde", fontsize=12, **fonts.font_args("sans"))
    doc = PdfDocument(source.tobytes())
    before = _chars(doc)
    result = doc.replace_text("eski", "yeni")
    assert result.replaced == 1 and {c for c in before if c[1] < 50} <= _chars(doc)


def test_table_columns_stay_in_place():
    doc = _pdf([(40, 60, "Ali"), (140, 60, "30"), (240, 60, "Bursa")])
    before = _chars(doc)
    assert doc.replace_text("Ali", "Mehmet").replaced == 1
    assert {c for c in before if c[1] > 130} <= _chars(doc)
    result = doc.replace_text("Mehmet", "Çok uzun bir ad soyad yazısı")
    assert result.replaced == 0 and result.skipped == {replace.FIT: 1}
    assert _texts(doc) == ["Mehmet 30 Bursa"]


def test_nothing_changes_when_nothing_fits():
    doc = _pdf([(40, 60, "Satır sonu burada")])
    result = doc.replace_text("burada", "x" * 80)
    assert result.skipped == {replace.FIT: 1} and not doc.dirty and not doc.can_undo()


def test_deleting_the_matches():
    doc = _pdf([(40, 60, "Bu çok güzel çok iyi"), (40, 90, "çok")])
    assert doc.replace_text("çok ", "").replaced == 3
    assert "".join(_texts(doc)).replace(" ", "") == "Bugüzeliyi"


def test_style_of_the_match_is_kept():
    source = pymupdf.open()
    page = source.new_page(width=400, height=500)
    page.insert_text((40, 60), "Normal ", fontsize=12, **fonts.font_args("sans"))
    page.insert_text((84, 60), "kalın", fontsize=12, color=(1, 0, 0), **fonts.font_args("serif", True))
    doc = PdfDocument(source.tobytes())
    doc.replace_text("kalın", "koyu")
    spans = [s for b in doc._doc[0].get_text("dict")["blocks"] for l in b["lines"] for s in l["spans"]]
    new = next(s for s in spans if "koyu" in s["text"])
    assert "Bold" in new["font"] and "Times" in new["font"] and new["color"] == 0xFF0000 and new["size"] == 12


@pytest.mark.parametrize("rotation", [0, 90, 180, 270])
@pytest.mark.parametrize("crop", [None, pymupdf.Rect(20, 30, 380, 470)])
def test_rotated_and_cropped_pages(rotation, crop):
    doc = _pdf([(60, 80, "Eski metin burada")], rotation=0, crop=crop)
    # Text that reads normally for the viewer on a rotated page.
    doc._doc[0].set_rotation(rotation)
    doc.add_text(0, 60, 200, "Yatay eski yazı")
    result = doc.replace_text("eski", "yeni ve uzun")
    if rotation == 0:
        assert result.replaced == 2
    else:  # the first line is on its side or upside down now
        assert result.replaced == 1 and result.skipped == {replace.KIND: 1}
    line = next(t for t in _texts(doc) if t.startswith("Yatay"))
    assert line == "Yatay yeni ve uzun yazı"


def test_text_that_cannot_be_edited_is_reported():
    doc = _pdf([(40, 60, "kelime")], [(40, 60, "kelime")], [])
    doc.mark_redactions([(1, pymupdf.Rect(200, 200, 250, 250))])
    page = doc._doc[2]
    page.insert_text((40, 60), "kelime", render_mode=3)  # the text layer of a scan
    page.insert_text((40, 200), "kelime", rotate=90)
    page.add_freetext_annot(pymupdf.Rect(40, 300, 200, 330), "kelime")
    doc.add_form_field(2, pymupdf.Rect(40, 350, 200, 370), "text", "alan")
    doc.set_form_values({"alan": "kelime"})
    result = doc.replace_text("kelime", "sözcük")
    assert result.replaced == 1 and result.skipped == {replace.MARKS: 1, replace.KIND: 4}
    assert doc.form_fields()[0].value == "kelime"


def test_a_match_that_would_damage_other_text_is_left_alone():
    source = _pdf([(40, 60, "iyi satır eski"), (40, 200, "eski")])._doc
    source[0].insert_text((42, 200), "ÜST", fontsize=12, **fonts.font_args("sans"))  # printed over the word
    doc = PdfDocument(source.tobytes())
    result = doc.replace_text("eski", "yeni")
    assert result.replaced == 1 and result.skipped[replace.RISK] + result.skipped[replace.FIT] == 1
    assert "iyi satır yeni" in _texts(doc) and doc.search("eski") and doc.search("ÜST")


def test_text_drawn_twice_is_replaced_in_both():
    source = _pdf([(40, 60, "kalın görünen")])._doc
    source[0].insert_text((40.3, 60), "kalın görünen", fontsize=12, **fonts.font_args("sans"))
    doc = PdfDocument(source.tobytes())
    assert doc.replace_text("kalın", "koyu", only=doc.search("kalın")[0]).replaced == 2
    assert not doc.search("kalın")


def test_the_file_does_not_grow_with_every_page():
    doc = _pdf(*[[(40, 60, f"Sayfa {i} eski")] for i in range(12)])
    size = len(doc._snapshot())
    assert doc.replace_text("eski", "yeni").replaced == 12
    assert len(doc._snapshot()) < size + 1_500_000


# ---- window ------------------------------------------------------------------------------------

@pytest.fixture
def opened(window, tmp_path, monkeypatch):  # noqa: F811
    path = tmp_path / "a.pdf"
    _pdf([(40, 60, "bir a iki a"), (40, 90, "üç a")], [(40, 60, "a dört")]).save(str(path))
    window.open_path(str(path))
    window.told = []
    monkeypatch.setattr(QMessageBox, "information", lambda *args: window.told.append(args[2]))
    window.find(replace=True)
    window.find_bar.set_text("a")
    window._search("a")
    return window


def test_replace_one_moves_on_even_if_the_new_text_contains_the_query(opened):
    bar = opened.find_bar
    bar.replacement.setText("aa")
    assert len(opened._hits) == 4
    for _ in range(4):
        bar.replace_one.click()
    assert _texts(opened.doc) == ["bir aa iki aa", "üç aa"] and _texts(opened.doc, 1) == ["aa dört"]
    opened.undo()
    assert _texts(opened.doc, 1) == ["a dört"]


def test_replace_all_reports_and_undoes_in_one_step(opened):
    bar = opened.find_bar
    bar.replacement.setText("b")
    bar.replace_all.click()
    assert opened._hits == [] and not bar.replace_all.isEnabled() and opened.told == []
    assert "4" in opened.statusBar().currentMessage()
    opened.undo()
    assert not opened.doc.dirty and len(opened._hits) == 4
    bar.replacement.setText("x" * 70)
    bar.replace_all.click()
    assert len(opened.told) == 1 and "4" in opened.told[0] and not opened.doc.dirty


def test_replace_does_not_use_matches_of_an_older_query(opened):
    opened.find_bar.edit.setText("dört")  # typed, not searched yet
    opened.find_bar.replacement.setText("beş")
    opened.find_bar.replace_all.click()
    assert not opened.doc.dirty and len(opened._hits) == 1
    opened.find_bar.replace_all.click()
    assert _texts(opened.doc, 1) == ["a beş"]


def test_escape_in_the_replacement_closes_the_bar(opened):
    opened.find_bar.replacement.setFocus()
    QTest.keyClick(opened.find_bar.replacement, Qt.Key.Key_Escape)
    assert not opened.find_bar.isVisible()
