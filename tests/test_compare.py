import os

import pymupdf
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox  # noqa: E402

from leafpen.core import compare, fonts  # noqa: E402
from leafpen.core.document import PdfDocument  # noqa: E402
from leafpen.ui import compare_window  # noqa: E402
from leafpen.ui.compare_window import CompareWindow  # noqa: E402

from .conftest import make_pdf  # noqa: E402
from .test_main_window import window  # noqa: E402,F401

TOPICS = ("apples pears plums cherries", "trains ships planes bicycles", "violins drums flutes horns",
          "granite marble slate basalt", "herons otters badgers foxes")


def _doc(pages, rotation=0, cropbox=None) -> PdfDocument:
    """A document with these pages, each a list of lines; None is a blank page."""
    out = pymupdf.open()
    for lines in pages:
        data = make_pdf(rotation=rotation, cropbox=cropbox, text_lines=lines or ())
        with pymupdf.open("pdf", data) as one:
            out.insert_pdf(one)
    return PdfDocument(out.tobytes())


def _page(topic: int) -> list[str]:
    return [f"Chapter {topic}", TOPICS[topic], f"More about {TOPICS[topic]} here"]


def _compare(left, right) -> compare.Comparison:
    return compare.Comparison(left, right).run()


def _scan(box) -> PdfDocument:
    """A page that is only a picture."""
    with pymupdf.open() as art:
        page = art.new_page(width=400, height=300)
        page.draw_rect((20, 20, 380, 280), color=(0, 0, 0))
        page.draw_rect(box, fill=(0, 0, 0))
        picture = page.get_pixmap().tobytes("png")
    out = pymupdf.open()
    out.new_page(width=400, height=300).insert_image((0, 0, 400, 300), stream=picture)
    return PdfDocument(out.tobytes())


def test_identical_files_have_no_differences():
    cmp = _compare(_doc([_page(0), _page(1)]), _doc([_page(0), _page(1)]))
    assert cmp.rows == [(0, 0), (1, 1)]
    assert cmp.differences == [] and cmp.done


def test_one_changed_word():
    cmp = _compare(_doc([["The fee is 500 dollars"]]), _doc([["The fee is 750 dollars"]]))
    [d] = cmp.differences
    assert (d.kind, d.left_text, d.right_text) == ("changed", "500", "750")
    assert len(d.left_rects) == len(d.right_rects) == 1


def test_neighbouring_changes_are_one_difference():
    cmp = _compare(_doc([["pay red a blue now"]]), _doc([["pay green a yellow now"]]))
    [d] = cmp.differences
    assert (d.left_text, d.right_text) == ("red a blue", "green a yellow")


def test_line_added_and_removed():
    short, long = ["First line", "Third line"], ["First line", "A whole new sentence", "Third line"]
    [added] = _compare(_doc([short]), _doc([long])).differences
    assert (added.kind, added.right_text, added.left_rects) == ("added", "A whole new sentence", [])
    [removed] = _compare(_doc([long]), _doc([short])).differences
    assert (removed.kind, removed.left_text, removed.right_rects) == ("removed", "A whole new sentence", [])


@pytest.mark.parametrize("at", [0, 2])
def test_inserted_and_removed_page(at):
    base = [_page(0), _page(1), _page(2)]
    more = base[:at] + [_page(3)] + base[at:]
    cmp = _compare(_doc(base), _doc(more))
    assert [d.kind for d in cmp.differences] == ["page_added"]
    assert cmp.differences[0].right_page == at and (None, at) in cmp.rows
    assert [d.kind for d in _compare(_doc(more), _doc(base)).differences] == ["page_removed"]


def test_edited_page_next_to_an_inserted_one():
    edited = [_page(1)[0], _page(1)[1], "Less about that here"]
    cmp = _compare(_doc([_page(0), _page(1), _page(2)]), _doc([_page(0), _page(3), edited, _page(2)]))
    assert cmp.rows == [(0, 0), (None, 1), (1, 2), (2, 3)]
    assert {d.kind for d in cmp.differences} == {"page_added", "changed"}


def test_unrelated_pages_are_not_paired():
    cmp = _compare(_doc([_page(0)]), _doc([["completely different words only"]]))
    assert cmp.rows == [(0, None), (None, 0)]


@pytest.mark.parametrize("rotation", [0, 90, 180, 270])
def test_rotated_and_cropped_rects_are_display_coordinates(rotation):
    crop = (30, 20, 380, 280)
    cmp = _compare(_doc([["alpha beta gamma"]], rotation, crop), _doc([["alpha BETA gamma"]], rotation, crop))
    [d] = cmp.differences
    page = cmp.left[0]
    hit = page.search_for("beta")[0] * page.rotation_matrix
    assert abs(d.left_rects[0] & hit) > 0.8 * abs(hit)

    # The report puts the mark on the word too, although it has to turn the page itself.
    report = pymupdf.open("pdf", compare.report_pdf(cmp, "a.pdf", "b.pdf"))[1]
    for word in ("beta", "BETA"):
        boxes = [dr["rect"] for dr in report.get_drawings() if dr.get("fill")]
        assert any(box.contains((hit_.tl + hit_.br) / 2) for hit_ in report.search_for(word) for box in boxes)


def test_cropped_away_words_are_ignored():
    crop = (0, 0, 400, 100)
    lines = ["visible words", "", "", "", "hidden words here"]
    changed = ["visible words", "", "", "", "other hidden text"]
    assert _compare(_doc([lines], cropbox=crop), _doc([changed], cropbox=crop)).differences == []


def test_rewriting_a_line_with_the_same_words_is_no_text_difference():
    left = _doc([["First line of text", "Second line ğüşıöç İ", "Third line"]])
    right = _doc([["First line of text", "Second line ğüşıöç İ", "Third line"]])
    right.replace_line(right.text_lines(0)[0], "First line of text")  # now last in the content stream
    assert _compare(left, right).differences == []


def test_reading_order_only_is_no_difference():
    def doc(order):
        out = pymupdf.open()
        page = out.new_page(width=400, height=300)
        for x, y, text in order:
            page.insert_text((x, y), text, fontsize=10)
        return PdfDocument(out.tobytes())

    lines = [(x, 40 + 14 * i, f"{side} column line {i}") for i in range(5) for x, side in ((30, "a"), (220, "b"))]
    assert _compare(doc(lines), doc(sorted(lines, reverse=True))).differences == []
    # A change in one column stays one difference; the other column does not come between.
    longer = [(x, y, t + " and more" if t == "a column line 2" else t) for x, y, t in lines]
    [d] = _compare(doc(lines), doc(longer)).differences
    assert (d.kind, d.right_text) == ("added", "and more")


def test_scanned_pages_are_compared_by_appearance():
    same = _compare(_scan((50, 50, 90, 90)), _scan((50, 50, 90, 90)))
    assert same.differences == [] and same.appearance_only == {0}
    cmp = _compare(_scan((50, 50, 90, 90)), _scan((250, 150, 290, 190)))
    [d] = cmp.differences
    assert d.kind == "visual" and d.left_rects[0].contains(pymupdf.Rect(60, 60, 280, 180))


def test_a_drawing_added_to_a_text_page_is_visual():
    right = _doc([_page(0)])
    right.add_shape(0, "rect", pymupdf.Rect(200, 150, 300, 200), width=3)
    [d] = _compare(_doc([_page(0)]), right).differences
    assert d.kind == "visual" and d.right_rects[0].intersects(pymupdf.Rect(200, 150, 300, 200))


def test_large_gap_stays_banded():
    a = [compare._Page([compare._Word("x", pymupdf.Rect())], i, frozenset({(f"p{i}", 1), ("x", 1)}), None)
         for i in range(500)]
    steps = compare._align(a, a[:250] + a[260:])
    while True:
        try:
            next(steps)
        except StopIteration as stop:
            pairs = stop.value
            break
    assert sum(i is not None and j is not None for i, j in pairs) == 490


def test_report():
    left = _doc([["Çalışma ğüşıöç İ eski"], *[_page(i) for i in range(3)]])
    right = _doc([["Çalışma ğüşıöç İ yeni"], *[_page(i) for i in range(3)], _page(4)])
    cmp = _compare(left, right)
    steps = compare.report_steps(cmp, "eski İş.pdf", "yeni.pdf")
    fractions = []
    while True:
        try:
            fractions.append(next(steps))
        except StopIteration as stop:
            data = stop.value
            break
    assert fractions == sorted(fractions)
    report = pymupdf.open("pdf", data)
    assert report.page_count == 3  # summary + the two rows that differ
    if fonts.font_file():
        assert "eski İş.pdf" in report[0].get_text() and "ğüşıöç İ" in report[1].get_text()


def test_long_summary_continues_on_more_pages():
    left = _doc([[f"row {i} old{i}" for i in range(14)]] * 3)
    right = _doc([[f"row {i} new{i}" for i in range(14)]] * 3)
    report = pymupdf.open("pdf", compare.report_pdf(_compare(left, right), "a.pdf", "b.pdf"))
    assert report.page_count > 4


# ---- window -----------------------------------------------------------------


@pytest.fixture
def make_window():
    app = QApplication.instance() or QApplication([])
    windows = []

    def make(left, right):
        w = compare_window.CompareWindow(left, right, "left.pdf", "right.pdf")
        windows.append(w)
        w.show()
        app.processEvents()
        return w

    yield make
    for w in windows:
        try:
            w.close()
        except RuntimeError:
            pass  # already deleted
    app.processEvents()


def _wait(window):
    for _ in range(2000):
        if not window.busy:
            return
        QApplication.processEvents()
    raise AssertionError("still busy")


def test_window_lists_and_steps_through_differences(make_window):
    w = make_window(_doc([["one two three"], _page(0)]), _doc([["one 2 three"], _page(0), _page(1)]))
    _wait(w)
    assert w.list.count() == 2 and w.current == 0 and w.counter.text() == "1 of 2"
    w.next_difference()
    assert w.current == 1 and w.counter.text() == "2 of 2" and w.canvas.verticalScrollBar().value() > 0
    w.next_difference()
    assert w.current == 0
    w.previous_difference()
    assert w.current == w.list.currentRow() == 1
    zoom = w.canvas.zoom
    w.canvas.zoom_in()
    assert w.canvas.zoom > zoom and not w.canvas.fit_width
    w.canvas.fit()
    assert w.canvas.zoom == pytest.approx(zoom)
    assert not w.canvas.grab().isNull()


def test_window_without_differences(make_window):
    w = make_window(_doc([_page(0)]), _doc([_page(0)]))
    _wait(w)
    assert w.list.isHidden() and w.empty.text() == "No differences found" and w.note.isHidden()
    assert w.save_button.isEnabled() and not w.next_button.isEnabled()


def test_window_saves_report_but_not_over_a_source(make_window, tmp_path, monkeypatch):
    source = tmp_path / "left.pdf"
    original = make_pdf()
    source.write_bytes(original)
    w = make_window(PdfDocument.open(str(source)), _doc([_page(0)]))
    _wait(w)
    warnings = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *a: warnings.append(a[2]))
    for target in (source, tmp_path / "report.pdf"):
        monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, t=target: (str(t), ""))
        w.save_report()
        _wait(w)
    assert len(warnings) == 1 and source.read_bytes() == original
    assert pymupdf.open(str(tmp_path / "report.pdf")).page_count >= 1


def test_closing_midway(make_window, monkeypatch):
    monkeypatch.setattr(compare_window, "SLICE_S", 0)  # one step per timer tick
    left, right = _doc([_page(i) for i in range(5)]), _doc([_page(i) for i in range(5)])
    w = make_window(left, right)
    closed = []
    w.closed.connect(lambda: closed.append(True))
    assert w.busy and not w.save_button.isEnabled()
    w.close()
    for _ in range(5):
        QApplication.processEvents()
    assert closed == [True] and left._doc.is_closed and right._doc.is_closed


# ---- from the main window ----------------------------------------------------------------------

def test_the_main_window_compares_the_shown_document_as_it_is_now(window, tmp_path, monkeypatch):  # noqa: F811
    path = tmp_path / "a.pdf"
    path.write_bytes(make_pdf(2))
    window.open_path(str(path))
    window._run(lambda: window.doc.add_text(0, 60, 150, "Henüz kaydedilmedi"), [0])
    monkeypatch.setattr(compare_window.QFileDialog, "getOpenFileName", lambda *_a, **_k: (str(path), ""))
    monkeypatch.setattr(CompareWindow, "show", lambda self: None)
    window.compare()
    shown = window._compare_windows[0]
    assert [d.left_text for d in shown.comparison.run().differences] == ["Henüz kaydedilmedi"]
    assert window.doc.dirty and shown.documents[0] is not window.doc
    window._restarting = True
    window.close()  # takes the comparison with it
    assert window._compare_windows == []


def test_cancelling_the_file_choice_compares_nothing(window, monkeypatch):  # noqa: F811
    monkeypatch.setattr(compare_window.QFileDialog, "getOpenFileName", lambda *_a, **_k: ("", ""))
    window.compare()
    assert window._compare_windows == []


def test_repeated_pages_are_matched_by_their_place():
    form = ["Name", "Date", "Signature line"]
    left = _doc([form, form, None, form, None, _page(1)])
    right = _doc([form, ["Name", "Date", "Signed by Ali"], None, form, None, _page(1)])
    cmp = _compare(left, right)
    assert cmp.rows == [(i, i) for i in range(6)] and [d.left_page for d in cmp.differences] == [1]
