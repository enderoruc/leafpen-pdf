"""The playful modes inside the main window."""
import json
import os

import pymupdf
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QPoint, Qt  # noqa: E402
from PySide6.QtGui import QColor  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

from leafpen.core.document import PdfDocument  # noqa: E402
from leafpen.core.invisible_ink import InkText  # noqa: E402
from leafpen.ui import celebration, clip, fun, handwriting, uv_torch  # noqa: E402
from leafpen.ui.page_view import Tool  # noqa: E402

from .conftest import make_pdf  # noqa: E402
from .hand_sample import sample_hand  # noqa: E402
from .test_main_window import _open, window  # noqa: E402, F401

SECRET = InkText(60, 150, "secret", 24, 0)
Button = QMessageBox.StandardButton


@pytest.fixture(autouse=True)
def private(tmp_path, monkeypatch):
    """Never the real handwriting; animations on whatever this computer is set to; no open question boxes."""
    monkeypatch.setattr(handwriting, "hand_path", lambda: tmp_path / "hand.json")
    monkeypatch.setattr(celebration, "animations_enabled", lambda: True)
    monkeypatch.setattr(QMessageBox, "question", lambda *_a: pytest.fail("unexpected question"))


def _answer(monkeypatch, answer, asked=None):
    monkeypatch.setattr(QMessageBox, "question",
                        lambda _p, _t, text, *_a: (asked.append(text) if asked is not None else None, answer)[1])


def _wait(condition, seconds=6):
    for _ in range(round(seconds * 50)):
        if condition():
            return
        QTest.qWait(20)
    assert condition()


def _record(window, count=30):  # noqa: F811
    """As if the recorder had been running for two seconds already."""
    recorder = window.fun.recorder
    worker, start = recorder._worker, recorder._capture
    for _ in range(count):
        start()
        QTest.qWait(66)
    worker.flush()


def _comments(window) -> int:  # noqa: F811
    page = window.doc._doc[0]  # held on to, or its annotations are gone
    return len(list(page.annots()))


def _ink_box(window) -> pymupdf.Rect:  # noqa: F811
    """What the pen strokes cover; the frame of the annotation is larger."""
    page = window.doc._doc[0]
    points = [p for a in page.annots() for stroke in a.vertices for p in stroke]
    xs, ys = [p[0] for p in points], [p[1] for p in points]
    return pymupdf.Rect(min(xs), min(ys), max(xs), max(ys))


# ---- where to find it ----------------------------------------------------------


def test_menu_and_palette(window, tmp_path):  # noqa: F811
    actions = {a.shortcut().toString(): a for a in (window.fun.act_gravity, window.fun.act_torch,
                                                    window.tool_actions[Tool.HANDWRITING], window.fun.act_clip)}
    assert set(actions) == {"G", "U", "W", "Ctrl+Shift+G"}
    assert not any(a.isEnabled() for a in actions.values())
    _open(window, tmp_path)
    assert all(a.isEnabled() for a in actions.values()) and not window.fun.act_remove_ink.isEnabled()
    menu = next(a.menu() for a in window.menuBar().actions() if a.text() == "F&un")
    assert set(actions.values()) <= set(menu.actions())


def test_panel_cards_start_the_modes(window, tmp_path):  # noqa: F811
    panel = fun.FunPanel(window.fun)
    assert [c.isEnabled() for c in panel.cards] == [False, False, True, False]
    _open(window, tmp_path)
    panel = fun.FunPanel(window.fun)
    panel.show()
    assert all(c.isEnabled() and not c.grab().isNull() for c in panel.cards)
    panel.cards[0].click()
    QApplication.processEvents()
    assert window.fun.gravity is not None and not panel.isVisible()


# ---- gravity ---------------------------------------------------------------------


def test_gravity_and_back_without_changing_the_document(window, tmp_path):  # noqa: F811
    _open(window, tmp_path)
    data = window.doc._doc.tobytes(no_new_id=True)
    window.fun.act_gravity.trigger()
    overlay = window.fun.gravity
    assert window.fun.recorder.recording and window.fun.badge is not None
    _record(window)
    window.undo()  # only puts the letters back
    assert overlay.state == "back"
    _wait(lambda: window.fun.gravity is None)
    assert window.doc._doc.tobytes(no_new_id=True) == data and not window.doc.dirty
    assert not window.fun.recorder.recording and window.fun.badge is None
    assert window.fun.offer is not None and window.fun.offer.isVisible()


def test_escape_and_choosing_a_tool_end_a_mode(window, tmp_path):  # noqa: F811
    _open(window, tmp_path)
    window.fun.act_gravity.trigger()
    window._set_tool(Tool.PEN)
    assert window.fun.gravity.state == "back"


@pytest.mark.parametrize("mode", ["act_gravity", "act_torch"])
def test_a_change_or_another_document_ends_the_mode(window, tmp_path, mode):  # noqa: F811
    _open(window, tmp_path)
    getattr(window.fun, mode).trigger()
    window._run(lambda: window.doc.rotate_pages([0], 90))
    assert window.fun.gravity is None and window.fun.torch is None
    getattr(window.fun, mode).trigger()
    window.doc._saved_state = window.doc._state
    other = tmp_path / "other.pdf"
    other.write_bytes(make_pdf(text_lines=("other",)))
    window._confirm_discard = lambda: True
    assert window.open_path(str(other))
    QApplication.processEvents()
    assert window.fun.gravity is None and window.fun.torch is None
    assert not window.fun.recorder.has_clip and window.fun.offer is None  # no pictures of the old document


def test_a_page_without_letters_gets_a_message(window, tmp_path):  # noqa: F811
    doc = pymupdf.open()
    doc.new_page()
    path = tmp_path / "empty.pdf"
    path.write_bytes(doc.tobytes())
    window.open_path(str(path))
    window.fun.act_gravity.trigger()
    assert window.fun.gravity is None and "no letters" in window.statusBar().currentMessage()


def test_switched_off_animations_are_asked_about_once(window, tmp_path, monkeypatch):  # noqa: F811
    _open(window, tmp_path)
    monkeypatch.setattr(celebration, "animations_enabled", lambda: False)
    asked = []
    _answer(monkeypatch, Button.No, asked)
    window.fun.act_gravity.trigger()
    assert window.fun.gravity is None and len(asked) == 1
    _answer(monkeypatch, Button.Yes, asked)
    window.fun.act_gravity.trigger()
    assert window.fun.gravity is not None
    window.fun.stop()
    window.fun.act_gravity.trigger()
    assert len(asked) == 2


# ---- invisible ink -----------------------------------------------------------------


def test_writing_ink_keeps_the_torch_on(window, tmp_path):  # noqa: F811
    path = _open(window, tmp_path)
    window.fun.act_torch.trigger()
    torch = window.fun.torch
    torch.written.emit(0, SECRET)
    assert window.fun.torch is torch and torch._items and window.doc.dirty
    assert window.fun._ink_btn.isVisible()
    torch.undoRequested.emit()
    assert window.fun.torch is torch and not window.doc.ink_pages()
    torch.written.emit(0, SECRET)
    torch.erased.emit(0, 0)
    assert not window.doc.ink_pages()
    torch.written.emit(0, SECRET)
    window.fun.toggle_torch()
    _wait(lambda: window.fun.torch is None)
    assert window.fun.torch_bar is None
    window.save()
    assert PdfDocument(path.read_bytes()).ink_items(0)[0][0].text == "secret"


def test_opening_a_file_with_ink_gives_a_hint(window, tmp_path):  # noqa: F811
    doc = PdfDocument(make_pdf())
    doc.add_ink_items(0, [SECRET])
    path = tmp_path / "ink.pdf"
    path.write_bytes(doc._doc.tobytes())
    window.open_path(str(path))
    assert window.fun._ink_btn.isVisible() and "invisible ink" in window.statusBar().currentMessage()


def test_password(window, tmp_path, monkeypatch):  # noqa: F811
    _open(window, tmp_path)
    window.fun.act_torch.trigger()
    monkeypatch.setattr(uv_torch.InkPasswordDialog, "exec", lambda self: True)
    monkeypatch.setattr(uv_torch.InkPasswordDialog, "password", lambda self: "word")
    window.fun.torch_bar.lockRequested.emit()
    window.fun.torch.written.emit(0, SECRET)
    assert window.fun.torch._items and window.doc.ink_items(0) == ([], 1)
    window.fun.stop()
    window.fun._ink_password = None  # as after reopening the file
    window.fun.act_torch.trigger()
    assert not window.fun.torch._items and "unlock" in window.fun.torch_bar.lock_btn.text()
    window.fun.torch_bar.lockRequested.emit()
    assert window.fun.torch._items
    _answer(monkeypatch, Button.Yes)
    window.fun.torch_bar.lockRequested.emit()
    assert window.fun._ink_password is None


def test_remove_all_ink_can_be_undone(window, tmp_path, monkeypatch):  # noqa: F811
    _open(window, tmp_path)
    window._run(lambda: window.doc.add_ink_items(0, [SECRET]))
    window._run(lambda: window.doc.add_ink_items(2, [SECRET], "word"))
    _answer(monkeypatch, Button.Yes)
    window.fun.act_remove_ink.trigger()
    assert not window.doc.ink_pages() and not window.fun._ink_btn.isVisible()
    window.undo()
    assert window.doc.ink_pages() == [0, 2]


def test_smaller_copy_asks_about_ink(window, tmp_path, monkeypatch):  # noqa: F811
    _open(window, tmp_path)
    assert window.fun.keep_ink_in_copy() is True  # nothing to ask
    window._run(lambda: window.doc.add_ink_items(0, [SECRET]))
    for answer, keep in ((Button.Yes, False), (Button.No, True), (Button.Cancel, None)):
        _answer(monkeypatch, answer)
        assert window.fun.keep_ink_in_copy() is keep


# ---- handwriting ---------------------------------------------------------------------


def _type(monkeypatch, text, seen=None):
    def run(dialog):
        if seen is not None:
            seen.append(dialog)
        dialog.text.setPlainText(text)
        dialog.accept()
        return bool(dialog.written.strokes)
    monkeypatch.setattr(handwriting.HandwritingTextDialog, "exec", run)


def test_writing_on_the_page_is_one_undoable_object(window, tmp_path, monkeypatch):  # noqa: F811
    _open(window, tmp_path)
    sample_hand().save(handwriting.hand_path())
    _type(monkeypatch, "Hello there")
    window.tool_actions[Tool.HANDWRITING].trigger()
    window._on_rect(0, pymupdf.Rect(60, 120, 340, 220))
    writer = window.fun.writer
    assert writer is not None and _comments(window) == 1
    writer.finish()
    assert window.fun.writer is None and window.view.tool == Tool.SELECT and window.fun.offer is None
    selected = window.view.selection
    assert selected.subtype == "Ink" and selected.movable and selected.resizable
    assert pymupdf.Rect(59, 119, 341, 221).contains(_ink_box(window))
    assert json.loads(window.settings.value("handwriting"))["size"] == 20
    window.undo()
    assert _comments(window) == 0


def test_a_form_field_is_filled_inside_its_frame(window, tmp_path, monkeypatch):  # noqa: F811
    doc = pymupdf.open(stream=make_pdf())
    field = pymupdf.Widget()
    field.field_type, field.field_name = pymupdf.PDF_WIDGET_TYPE_TEXT, "name"
    frame = field.rect = pymupdf.Rect(100, 150, 260, 176)
    doc[0].add_widget(field)
    path = tmp_path / "form.pdf"
    path.write_bytes(doc.tobytes())
    window.open_path(str(path))
    sample_hand().save(handwriting.hand_path())
    seen = []
    _type(monkeypatch, "Ada Lovelace", seen)
    window.view.set_tool(Tool.HANDWRITING)
    window._on_rect(0, pymupdf.Rect(150, 160, 151, 161))
    window.fun.writer.finish()
    assert seen[0].fit
    assert (frame + (-1, -1, 1, 1)).contains(_ink_box(window))


def test_text_that_leaves_the_page_is_refused(window, tmp_path, monkeypatch):  # noqa: F811
    _open(window, tmp_path)
    sample_hand().save(handwriting.hand_path())
    warned = []
    monkeypatch.setattr(fun.dialogs, "warn", lambda _p, text: warned.append(text))
    _type(monkeypatch, "word " * 300)
    window.fun.write_at(0, pymupdf.Rect(60, 100, 160, 200))
    assert warned and window.fun.writer is None and _comments(window) == 0


def test_without_handwriting_the_sheet_comes_first(window, tmp_path, monkeypatch):  # noqa: F811
    _open(window, tmp_path)
    opened = []
    monkeypatch.setattr(handwriting.HandwritingSheet, "exec", lambda self: opened.append(True))
    window.tool_actions[Tool.HANDWRITING].trigger()
    assert opened == [True] and window.view.tool == Tool.BROWSE


# ---- clips -----------------------------------------------------------------------------


def test_recording_by_hand_survives_modes_and_edits(window, tmp_path, monkeypatch):  # noqa: F811
    _open(window, tmp_path)
    dialogs = []
    monkeypatch.setattr(clip.ClipDialog, "exec", lambda self: dialogs.append(self))
    window.fun.act_clip.trigger()
    assert window.fun.recorder.recording and window.fun.act_record.isChecked()
    window.fun.act_gravity.trigger()
    window._run(lambda: window.doc.rotate_pages([0], 90))
    assert window.fun.gravity is None and window.fun.recorder.recording
    _record(window, 20)
    window.fun.act_clip.trigger()
    assert dialogs and not window.fun.recorder.recording and not window.fun.act_record.isChecked()
    window.fun._doc = None  # what the next refresh sees after another document was opened
    window.fun.refresh()
    assert not window.fun.recorder.has_clip


def test_everything_that_says_something_is_covered(window, tmp_path):  # noqa: F811
    _open(window, tmp_path)
    window.doc._doc[0].add_freetext_annot(pymupdf.Rect(40, 200, 200, 230), "private note")
    areas = window.fun._readable_areas()
    zoom, corner = window.view.zoom, window.view._pages[0].mapTo(window.view.viewport(), QPoint(0, 0))
    for word in window.doc._doc[0].get_text("words"):
        x, y = corner.x() + (word[0] + word[2]) / 2 * zoom, corner.y() + (word[1] + word[3]) / 2 * zoom
        assert y > window.view.viewport().height() or any(a.contains(x, y) for a in areas)
    assert any(a.contains(corner.x() + 120 * zoom, corner.y() + 215 * zoom) for a in areas)
    window.fun.act_gravity.trigger()
    before = len(window.fun._readable_areas())
    window.fun.gravity.scattered_pages = lambda: [0]
    window.fun._areas.clear()
    assert len(window.fun._readable_areas()) < before


def test_colors_of_the_writing_follow_the_reading_mode(window, tmp_path):  # noqa: F811
    _open(window, tmp_path)
    window.view.set_reading_mode("night")
    assert window.view.screen_color(QColor("#111111")).lightness() > 150


def test_keys_reach_the_modes(window, tmp_path):  # noqa: F811
    _open(window, tmp_path)
    window.fun.act_gravity.trigger()
    QTest.keyClick(window.fun.gravity, Qt.Key.Key_Escape)
    assert window.fun.gravity.state == "back"
