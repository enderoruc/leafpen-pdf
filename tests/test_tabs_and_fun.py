"""The playful modes belong to the document they were started on, also with several tabs open."""
import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

from leafpen.core.document import PdfDocument  # noqa: E402
from leafpen.ui import handwriting  # noqa: E402
from leafpen.ui.page_view import Tool  # noqa: E402

from .conftest import make_pdf  # noqa: E402
from .hand_sample import sample_hand  # noqa: E402
from .test_fun import SECRET, _comments, _type, private  # noqa: E402, F401
from .test_main_window import window  # noqa: E402, F401


@pytest.fixture
def two(window, tmp_path):  # noqa: F811
    """a.pdf has invisible ink, b.pdf is shown."""
    doc = PdfDocument(make_pdf(pages=2))
    doc.add_ink_items(0, [SECRET])
    (tmp_path / "a.pdf").write_bytes(doc._doc.tobytes())
    (tmp_path / "b.pdf").write_bytes(make_pdf(pages=2))
    assert window.open_path(str(tmp_path / "a.pdf")) and window.open_path(str(tmp_path / "b.pdf"))
    QApplication.processEvents()
    return window, *window.tabs.tabs()


@pytest.mark.parametrize("mode", ["gravity", "torch"])
def test_switching_tabs_ends_a_mode(two, mode):
    window, a, _b = two
    getattr(window.fun, f"toggle_{mode}")()
    assert getattr(window.fun, mode) is not None
    window.tabs.select(a)
    assert getattr(window.fun, mode) is None and window.doc is a.doc
    assert not window.fun.recorder.recording and not a.doc.dirty


@pytest.mark.parametrize("mode", ["gravity", "torch"])
def test_closing_the_last_tab_ends_a_mode(two, mode):
    window, a, b = two
    assert window.close_tab(a)
    getattr(window.fun, f"toggle_{mode}")()
    assert window.close_tab(b)
    QApplication.processEvents()
    assert getattr(window.fun, mode) is None and window.doc is None and window.start.isVisible()
    window.fun.toggle_gravity()  # nothing to play with
    assert window.fun.gravity is None


def test_ink_sign_and_password_follow_the_tab(two):
    window, a, b = two
    assert not window.fun._ink_btn.isVisible() and not window.fun.act_remove_ink.isEnabled()
    window.tabs.select(a)
    assert window.fun._ink_btn.isVisible() and window.fun.act_remove_ink.isEnabled()
    window.fun._ink_password = "for a"
    window.tabs.select(b)
    assert not window.fun._ink_btn.isVisible() and window.fun._ink_password is None


def test_opening_a_file_with_ink_gives_a_hint_only_once(two, tmp_path):
    window, a, b = two
    assert window.close_tab(a) and window.open_path(str(tmp_path / "a.pdf"))
    assert "U" in window.statusBar().currentMessage()
    window.tabs.select(b)
    window.statusBar().clearMessage()
    window.tabs.select(window.tabs.tabs()[1])
    assert window.statusBar().currentMessage() == ""


def test_writing_that_is_still_appearing_stays_with_its_document(two, monkeypatch):
    window, a, b = two
    sample_hand().save(handwriting.hand_path())
    _type(monkeypatch, "Ali")
    window._set_tool(Tool.HANDWRITING)
    window.fun.write_at(0, window.doc._doc[0].rect + (60, 150, -200, -400))
    assert window.fun.writer is not None and b.doc.dirty
    window.tabs.select(a)
    assert window.fun.writer is None and not a.doc.dirty and _comments(window) == 0
    window.tabs.select(b)
    assert _comments(window) == 1
    window.undo()
    assert _comments(window) == 0


def test_cancelled_close_keeps_the_document_and_ends_the_mode(two, monkeypatch):
    window, _a, b = two
    window._run(lambda: window.doc.rotate_pages([0], 90))
    monkeypatch.setattr(QMessageBox, "question", lambda *_a: QMessageBox.StandardButton.Cancel)
    window.fun.toggle_gravity()
    assert not window.close_tab(b)
    assert window.doc is b.doc and window.fun.gravity is None and b.doc.dirty


def test_no_two_commands_share_a_key(window):  # noqa: F811
    keys = [s.toString() for a in window.actions() for s in a.shortcuts()]
    assert sorted(keys) == sorted(set(keys))
