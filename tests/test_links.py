import os

import pymupdf
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QEvent, Qt  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from leafpen.core import links as core  # noqa: E402
from leafpen.core.document import PdfDocument  # noqa: E402
from leafpen.ui import links  # noqa: E402
from leafpen.ui.page_view import Tool  # noqa: E402

from .test_main_window import _mouse, window  # noqa: E402,F401

RECT = pymupdf.Rect(60, 80, 160, 100)


def _doc(pages=3, rotation=0, crop=None, media=None):
    doc = pymupdf.open()
    for i in range(pages):
        page = doc.new_page(width=400, height=600)
        page.insert_text((60, 95), f"Sayfa {i + 1} metni burada")
        if media:
            doc.xref_set_key(page.xref, "MediaBox", media)
            page = doc[i]
        if crop:
            page.set_cropbox(crop)
        page.set_rotation(rotation)
    return PdfDocument(doc.tobytes())


def _raw(doc, *actions):
    """A document with links written as given, 30 points apart."""
    page = doc[0]
    refs = []
    for i, action in enumerate(actions):
        xref = doc.get_new_xref()
        doc.update_object(xref, f"<</Type/Annot/Subtype/Link/Rect[50 {500 - 30 * i} 150 {520 - 30 * i}]{action}>>")
        refs.append(f"{xref} 0 R")
    doc.xref_set_key(page.xref, "Annots", f"[{' '.join(refs)}]")
    return PdfDocument(doc.tobytes())


def _near(a, b, tolerance=0.1):
    return all(abs(x - y) < tolerance for x, y in zip(a, b))


# ---- addresses ---------------------------------------------------------------------------------

@pytest.mark.parametrize("typed, full", [
    ("example.com", "https://example.com"), (" http://a.b/x?y=1 ", "http://a.b/x?y=1"),
    ("ad@ornek.com", "mailto:ad@ornek.com"), ("mailto:a@b.c?subject=x", "mailto:a@b.c?subject=x"),
    ("localhost:8080/x", "https://localhost:8080/x"), ("münchen.de/ğ", "https://xn--mnchen-3ya.de/%C4%9F"),
    ("https://a.b/(x)", "https://a.b/(x)")])
def test_typed_addresses_are_completed(typed, full):
    assert core.complete_address(typed) == full


@pytest.mark.parametrize("typed", ["", "   ", "two words", "file:///C:/x.exe", "javascript:alert(1)", "ftp://a.b",
                                   "C:\\x.exe", "https://", "mailto:", "mailto:a@b.c?attach=C:/secret.txt",
                                   "data:text/html,x", "ms-settings:x"])
def test_other_addresses_are_refused(typed):
    assert core.complete_address(typed) is None


# ---- reading -----------------------------------------------------------------------------------

def test_only_web_and_page_links_can_be_followed():
    doc = pymupdf.open()
    for _ in range(3):
        doc.new_page(width=400, height=600)
    target = doc[2].xref
    read = _raw(doc, "/A<</S/URI/URI(https://a.b/x)>>", "/A<</S/URI/URI(file:///C:/x.exe)>>",
                "/A<</S/Launch/F(calc.exe)>>", "/A<</S/JavaScript/JS(app.alert\\(1\\))>>",
                f"/Dest[{target} 0 R/XYZ 10 450 null]", "/A<</S/GoToR/F(o.pdf)/D[0/Fit]>>",
                "/A<</S/URI/URI(www.ornek.com)>>", "/A<</S/Launch/F(www.exe)>>",
                "/A<</S/URI/URI(javascript:alert\\(1\\))>>").links(0)
    by_row = {round((k.rect.y0 - 80) / 30): k for k in read}
    assert len(read) == 9 and all(k.xref for k in read)
    assert by_row[0].uri == "https://a.b/x" and by_row[6].uri == "https://www.ornek.com"
    assert by_row[4].target == 2 and _near(by_row[4].point, (10, 150))
    for row in (1, 2, 3, 5, 7, 8):
        assert by_row[row].other and not by_row[row].uri and by_row[row].target == -1, row


def test_named_places_are_resolved():
    doc = pymupdf.open()
    for _ in range(2):
        doc.new_page(width=400, height=600)
    target = doc[1].xref
    doc.xref_set_key(doc.pdf_catalog(), "Dests", f"<</chap[{target} 0 R/XYZ 0 200 null]>>")
    link = _raw(doc, "/Dest/chap").links(0)[0]
    assert link.target == 1 and _near(link.point, (0, 400))


# ---- writing -----------------------------------------------------------------------------------

@pytest.mark.parametrize("rotation", [0, 90, 180, 270])
@pytest.mark.parametrize("crop, media", [(None, None), (pymupdf.Rect(30, 50, 330, 480), None),
                                         (None, "[100 200 500 800]")])
def test_links_land_where_they_were_drawn(rotation, crop, media):
    doc = _doc(rotation=rotation, crop=crop, media=media)
    doc.add_links([(0, [RECT])], target=2)
    doc.add_links([(0, [RECT + (0, 40, 0, 40)])], uri="https://a.b/(x)?q=1")
    page, web = sorted(PdfDocument(doc._doc.tobytes()).links(0), key=lambda k: k.uri)
    assert _near(page.rect, RECT) and page.target == 2 and _near(page.point, (0, 0))
    assert _near(web.rect, RECT + (0, 40, 0, 40)) and web.uri == "https://a.b/(x)?q=1"


def test_changing_and_removing_links():
    doc = _doc()
    doc.add_links([(0, [RECT, RECT + (0, 50, 0, 50)])], uri="https://a.b")
    first, second = doc.links(0)
    doc.change_link(first, target=1)
    first, second = doc.links(0)
    assert (first.uri, first.target) == ("", 1) and second.uri == "https://a.b"
    doc.delete_link(first)
    assert [k.uri for k in doc.links(0)] == ["https://a.b"]
    doc.undo()
    assert len(doc.links(0)) == 2
    doc.undo()
    doc.undo()
    assert not doc.dirty and doc.links(0) == []


def test_other_annotations_stay_when_the_list_is_a_separate_object():
    source = _doc()
    source.add_note(0, 200, 200, "not")
    raw = source._doc
    page = raw[0]
    shared = raw.get_new_xref()
    raw.update_object(shared, raw.xref_get_key(page.xref, "Annots")[1])
    raw.xref_set_key(page.xref, "Annots", f"{shared} 0 R")
    doc = PdfDocument(raw.tobytes())
    doc.add_links([(0, [RECT])], uri="https://a.b")
    doc.delete_link(doc.links(0)[0])
    assert doc.note_at(0, 205, 205) and doc.links(0) == []


def test_links_in_a_protected_document():
    doc = PdfDocument(_doc().protected_bytes("gizli", {"print"}), password="gizli")
    doc.add_links([(0, [RECT])], uri="https://a.b/x")
    again = PdfDocument(doc._snapshot(), password="gizli")
    assert again.links(0)[0].uri == "https://a.b/x"


# ---- window ------------------------------------------------------------------------------------

@pytest.fixture
def opened(window, tmp_path, monkeypatch):  # noqa: F811
    doc = _doc()
    doc.add_links([(0, [RECT])], target=2)
    doc.add_links([(0, [RECT + (0, 100, 0, 100)])], uri="https://a.b/x")
    path = tmp_path / "links.pdf"
    doc.save(str(path))
    window.open_path(str(path))
    window.opened_urls = []
    monkeypatch.setattr(links, "open_url", lambda url: window.opened_urls.append(url.toString()))
    # A dialog a test does not expect must fail it, not wait for an answer.
    for dialog in (links.OpenLinkDialog, links.LinkDialog):
        monkeypatch.setattr(dialog, "exec", lambda self: pytest.fail(f"unexpected {type(self).__name__}"))
    window.view.set_zoom(1)
    return window


def _click(window, x, y, to=None):  # noqa: F811
    page = window.view._pages[0]
    z = window.view.zoom
    end = to or (x, y)
    _mouse(page, QEvent.Type.MouseButtonPress, x * z, y * z)
    if to:
        _mouse(page, QEvent.Type.MouseMove, end[0] * z, end[1] * z)
    _mouse(page, QEvent.Type.MouseButtonRelease, end[0] * z, end[1] * z)


def test_a_page_link_jumps(opened):
    _click(opened, 100, 90)
    assert opened.view.current_page() == 2


def test_dragging_over_a_link_selects_text_instead(opened):
    _click(opened, 62, 91, to=(150, 91))
    assert opened.view.current_page() == 0 and not opened.view.text_select.is_empty()


@pytest.mark.parametrize("answer", [True, False])
def test_a_web_link_asks_first(opened, monkeypatch, answer):
    asked = []
    monkeypatch.setattr(links.OpenLinkDialog, "exec", lambda self: asked.append(self.address.toPlainText()) or answer)
    _click(opened, 100, 190)
    assert asked == ["https://a.b/x"] and opened.opened_urls == (["https://a.b/x"] if answer else [])


def test_blocked_links_never_open(opened):
    links.follow(opened, core.Link(0, RECT, 5, other="calc.exe"))
    links.follow(opened, core.Link(0, RECT, 5, uri="file:///C:/x.exe"))
    assert opened.opened_urls == [] and opened.statusBar().currentMessage()


def test_hovering_shows_the_target(opened):
    page = opened.view._pages[0]
    _mouse(page, QEvent.Type.MouseMove, 100, 190)
    assert page.cursor().shape() == Qt.CursorShape.PointingHandCursor and page.toolTip() == "https://a.b/x"
    _mouse(page, QEvent.Type.MouseMove, 300, 400)
    assert page.cursor().shape() == Qt.CursorShape.OpenHandCursor and page.toolTip() == ""


def _answer(monkeypatch, fill):
    def run(dlg):
        fill(dlg)
        if not dlg.removed:
            dlg._check()
        return dlg.result()
    monkeypatch.setattr(links.LinkDialog, "exec", run)


def test_the_link_tool_adds_edits_and_removes(opened, monkeypatch):
    opened._set_tool(Tool.LINK)
    opened.view._pages[0].grab()  # the outlines paint
    _answer(monkeypatch, lambda dlg: dlg.address.setText("ornek.com"))
    _click(opened, 60, 300, to=(160, 330))
    assert opened.doc.links(0)[2].uri == "https://ornek.com"
    _answer(monkeypatch, lambda dlg: (dlg.to_page.setChecked(True), dlg.page.setValue(2)))
    _click(opened, 100, 310)
    assert opened.doc.links(0)[2].target == 1
    _answer(monkeypatch, lambda dlg: dlg._remove())
    _click(opened, 100, 310)
    assert len(opened.doc.links(0)) == 2
    for _ in range(3):
        opened.undo()
    assert not opened.doc.dirty


def test_a_wrong_address_keeps_the_dialog_open(opened):
    dlg = links.LinkDialog(opened, 3)
    dlg.address.setText("file:///C:/x.exe")
    dlg._check()
    assert dlg.result() == 0 and not dlg.error.isHidden()


def test_the_page_menu(opened, monkeypatch):
    menu = opened._text_menu(0, 100, 190)
    next(a for a in menu.actions() if a.text() == "Copy link address").trigger()
    assert QApplication.clipboard().text() == "https://a.b/x"
    _answer(monkeypatch, lambda dlg: dlg.address.setText("ornek.com"))
    opened.view.text_select.select_page(1)
    r = opened.view.text_select.areas()[0][1][0]
    next(a for a in opened._text_menu(1, r.x0 + 5, r.y0 + 5).actions() if a.text() == "Add link…").trigger()
    assert [k.uri for k in opened.doc.links(1)] == ["https://ornek.com"]
