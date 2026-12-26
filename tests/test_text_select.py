import os

import pymupdf
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QEvent, QPointF, Qt  # noqa: E402
from PySide6.QtGui import QMouseEvent  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from leafpen.core import fonts  # noqa: E402
from leafpen.core.document import PdfDocument  # noqa: E402
from leafpen.ui.page_view import Tool  # noqa: E402

from .conftest import make_pdf  # noqa: E402
from .test_main_window import _mouse, window  # noqa: E402,F401


def _pdf(lines, size=12, width=400, height=500):
    """A page with (x, y, text) lines, written in this order."""
    doc = pymupdf.open()
    page = doc.new_page(width=width, height=height)
    for x, y, text in lines:
        page.insert_text((x, y), text, fontsize=size, **fonts.font_args("sans"))
    fonts.fix_space_mapping(doc, page)
    return PdfDocument(doc.tobytes())


def _all(doc, pno=0):
    t = doc.page_text(pno)
    return t.text(t.start(), t.end())


# ---- reading order and copied text -----------------------------------------------------------

def test_wrapped_lines_are_joined_and_real_breaks_kept():
    doc = _pdf([(40, 60, "Bu paragraf satır sonunda sarıldığı için tek"), (40, 75, "parça olarak kopyalanır."),
                (40, 90, "Kısa satır"), (40, 105, "Başka kısa satır"),
                (40, 140, "Tire ile bölünen kelime de birleştirilme-"), (40, 155, "lidir.")])
    assert _all(doc) == ("Bu paragraf satır sonunda sarıldığı için tek parça olarak kopyalanır.\nKısa satır\n"
                         "Başka kısa satır\nTire ile bölünen kelime de birleştirilmelidir.")


def test_list_items_stay_on_their_own_lines():
    doc = _pdf([(40, 60, "1. İlk madde uzunca bir satırdır"), (40, 75, "2. İkinci madde uzunca bir satır"),
                (40, 90, "• Üçüncü madde de uzunca bir satır")])
    assert _all(doc).count("\n") == 2


def test_an_edited_line_is_read_in_its_place():
    doc = _pdf([(40, 60 + 15 * i, f"satır {i}") for i in range(5)])
    for i in (2, 0):
        doc.replace_line(doc.text_lines(0)[i], f"yeni {i}")
    assert _all(doc).split("\n") == ["yeni 0", "satır 1", "yeni 2", "satır 3", "satır 4"]


def test_columns_are_read_one_after_the_other():
    left, right = [(40, 80 + 15 * i, f"sol {i} metni") for i in range(4)], [(230, 80 + 15 * i, f"sağ {i} metni")
                                                                          for i in range(4)]
    doc = _pdf([(40, 40, "Sayfanın her iki sütununu kaplayan uzun bir başlık satırı")] + left + right)
    doc.replace_line(doc.text_lines(0)[1], "SOL 0")  # the first line of the left column
    lines = _all(doc).split("\n")
    assert lines[0].startswith("Sayfanın") and lines[1:] == ["SOL 0"] + [t for *_, t in left[1:] + right]


def test_table_cells_are_separated_by_tabs():
    rows = [("Ad", "Yaş", "Şehir"), ("Ali", "30", "İzmir"), ("Ayşe", "25", "Bursa")]
    doc = _pdf([(40 + 100 * c, 60 + 20 * r, cell) for r, row in enumerate(rows) for c, cell in enumerate(row)])
    assert _all(doc) == "\n".join("\t".join(row) for row in rows)
    cell = next(t for t in doc.text_lines(0) if t.text.startswith("Ali") or t.text == "30")
    if cell.text == "30":  # cells are separate lines in the file
        doc.replace_line(cell, "31")
        assert "Ali\t31\tİzmir" in _all(doc)


@pytest.mark.parametrize("rotation", [0, 90, 180, 270])
@pytest.mark.parametrize("cropbox", [None, (30, 20, 380, 280)])
def test_selection_matches_the_page_as_seen(rotation, cropbox):
    doc = PdfDocument(make_pdf(rotation=rotation, cropbox=cropbox))
    line = next(t for t in doc.text_lines(0) if t.text.startswith("İkinci"))
    text = doc.page_text(0)
    y = (line.rect.y0 + line.rect.y1) / 2
    a, b = text.position(line.rect.x0 - 5, y), text.position(line.rect.x1 + 5, y)
    assert text.text(a, b) == "İkinci satır burada"
    (rect,) = text.rects(a, b)
    assert all(abs(p - q) < 1.5 for p, q in zip(rect, line.rect))
    start, end = text.word(line.rect.x0 + 3, y)
    assert text.text(start, end) == "İkinci"
    # the ink of the line is inside the rect: dark pixels are found where the selection is drawn
    pix = doc.render(0, 1)
    assert any(sum(pix.pixel(px, py)) < 300 for px in range(int(rect.x0), int(rect.x1))
               for py in range(int(rect.y0), int(rect.y1)))


def test_text_outside_the_crop_is_not_selected():
    doc = _pdf([(40, 60, "görünen"), (40, 400, "gizli")])
    doc.crop_pages([0], pymupdf.Rect(20, 20, 380, 200))
    assert _all(doc) == "görünen"


def test_position_past_the_end_of_a_line():
    doc = _pdf([(40, 60, "uzun bir satır burada duruyor"), (40, 75, "kısa"), (40, 90, "yine uzun bir satır burada")])
    text = doc.page_text(0)
    assert text.position(350, 71) == (1, 4)
    assert text.position(200, 480) == text.end() and text.position(200, 5) == (0, 0)
    assert text.word(300, 300) is None and PdfDocument(_blank()).page_text(0).position(10, 10) is None


def _blank():
    doc = pymupdf.open()
    doc.new_page()
    return doc.tobytes()


# ---- in the window ---------------------------------------------------------------------------------

@pytest.fixture
def opened(window, tmp_path):  # noqa: F811
    path = tmp_path / "doc.pdf"
    path.write_bytes(make_pdf(pages=3))
    assert window.open_path(str(path))
    QApplication.clipboard().clear()
    QApplication.processEvents()
    return window


def _point(window, pno, line, x):  # noqa: F811
    r, z = window.doc.text_lines(pno)[line].rect, window.view.zoom
    return (r.x0 + x * r.width) * z, (r.y0 + r.y1) / 2 * z


def _drag(window, start, end, page=0):  # noqa: F811
    w = window.view._pages[page]
    _mouse(w, QEvent.Type.MouseButtonPress, *start)
    _mouse(w, QEvent.Type.MouseMove, *end)
    _mouse(w, QEvent.Type.MouseButtonRelease, *end)


def test_dragging_over_text_selects_and_copies(opened):
    _drag(opened, _point(opened, 0, 0, -0.005), _point(opened, 0, 1, 1.02))
    assert opened.act_copy.isEnabled()
    opened.view._pages[0].grab()  # the selection paints
    opened.view.setFocus()
    QTest.keyClick(opened.view, Qt.Key.Key_C, Qt.KeyboardModifier.ControlModifier)
    assert QApplication.clipboard().text() == "Birinci satır ğüşıöç\nİkinci satır burada"


def test_dragging_elsewhere_still_pans(opened):
    opened.view.set_zoom(2)
    bar = opened.view.verticalScrollBar()
    bar.setValue(200)
    _drag(opened, (300, 500), (300, 400))
    assert bar.value() == 300 and opened.view.text_select.is_empty()


def test_the_cursor_shows_what_dragging_does(opened):
    page = opened.view._pages[0]
    _mouse(page, QEvent.Type.MouseMove, *_point(opened, 0, 0, 0.5))
    assert page.cursor().shape() == Qt.CursorShape.IBeamCursor
    _mouse(page, QEvent.Type.MouseMove, 300, 250)
    assert page.cursor().shape() == Qt.CursorShape.OpenHandCursor


def test_double_click_a_word_and_triple_click_a_line(opened):
    page, at = opened.view._pages[0], _point(opened, 0, 1, 0.02)
    _mouse(page, QEvent.Type.MouseButtonDblClick, *at)
    assert opened.view.text_select.text() == "İkinci"
    _mouse(page, QEvent.Type.MouseButtonRelease, *at)
    _mouse(page, QEvent.Type.MouseButtonPress, *at)
    _mouse(page, QEvent.Type.MouseButtonRelease, *at)
    assert opened.view.text_select.text() == "İkinci satır burada"


def test_selecting_across_pages(opened):
    page, target = opened.view._pages[0], opened.view._pages[1]
    x, y = _point(opened, 1, 0, 0.99)
    end = page.mapFrom(opened.view._container, target.mapTo(opened.view._container, QPointF(x, y)))
    _drag(opened, _point(opened, 0, 1, -0.005), (end.x(), end.y()))
    assert opened.view.text_select.text().split("\n")[0] == "İkinci satır burada"
    assert opened.view.text_select.text().split("\n")[1].startswith("Birinci satır")
    opened.highlight_text()
    assert [len(list(p.annots())) for p in opened.doc._doc] == [1, 1, 0]
    opened.undo()
    assert not opened.doc.dirty


def test_select_all_takes_the_current_page(opened):
    opened._set_tool(Tool.PEN)
    opened.view.setFocus()
    QTest.keyClick(opened.view, Qt.Key.Key_A, Qt.KeyboardModifier.ControlModifier)
    assert opened.view.tool == Tool.BROWSE
    assert opened.view.text_select.text() == "Birinci satır ğüşıöç\nİkinci satır burada"
    opened._set_tool(Tool.BROWSE)  # Esc
    assert opened.view.text_select.is_empty() and not opened.act_copy.isEnabled()


def test_ctrl_a_in_the_search_field_stays_there(opened):
    opened.find()
    opened.find_bar.set_text("satır")
    opened.find_bar.edit.setFocus()
    QTest.keyClick(opened.find_bar.edit, Qt.Key.Key_A, Qt.KeyboardModifier.ControlModifier)
    assert opened.find_bar.edit.selectedText() == "satır" and opened.view.text_select.is_empty()


def test_right_click_menu(opened):
    r = opened.doc.text_lines(0)[0].rect
    menu = opened._text_menu(0, r.x0 + 3, (r.y0 + r.y1) / 2)
    actions = {a.text(): a for a in menu.actions() if a.text()}
    assert opened.view.text_select.text() == "Birinci" and all(a.isEnabled() for a in actions.values())
    actions["Search for this"].trigger()
    assert opened.find_bar.isVisible() and len(opened._hits) == 3
    empty = opened._text_menu(0, 300, 250)
    assert [a.isEnabled() for a in empty.actions() if a.text()] == [False, False, False, True]


def test_highlight_covers_the_selection_only(opened):
    r = opened.doc.text_lines(0)[0].rect
    opened.view.text_select.select_word(0, r.x0 + 3, (r.y0 + r.y1) / 2)
    (_, (area,)), = opened.view.text_select.areas()
    opened.highlight_text()
    page = opened.doc._doc[0]
    annot = next(page.annots())
    assert annot.type[1] == "Highlight" and annot.rect.width < area.width + 8


def test_no_copy_permission_is_respected(window, tmp_path):  # noqa: F811
    path = tmp_path / "locked.pdf"
    path.write_bytes(PdfDocument(make_pdf()).protected_bytes("", {"print"}, "owner"))
    window.open_path(str(path))
    QApplication.clipboard().setText("before")
    window.select_all()
    window.copy_text()
    assert QApplication.clipboard().text() == "before" and "permission" in window.statusBar().currentMessage()
    window._run(lambda: window.doc.rotate_pages([0], 90))
    window.undo()  # reads the document again
    assert not window.doc.can_copy
    r = window.doc.text_lines(0)[0].rect
    assert not window._text_menu(0, r.x0 + 3, (r.y0 + r.y1) / 2).actions()[0].isEnabled()


def test_shift_click_extends(opened):
    page = opened.view._pages[0]
    _drag(opened, _point(opened, 0, 0, -0.005), _point(opened, 0, 0, 0.2))
    pos = QPointF(*_point(opened, 0, 1, 1.02))
    QApplication.sendEvent(page, QMouseEvent(QEvent.Type.MouseButtonPress, pos, page.mapToGlobal(pos),
                                             Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton,
                                             Qt.KeyboardModifier.ShiftModifier))
    _mouse(page, QEvent.Type.MouseButtonRelease, pos.x(), pos.y())
    assert opened.view.text_select.text().endswith("burada")
