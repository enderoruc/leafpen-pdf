import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QEvent, QPointF, Qt  # noqa: E402
from PySide6.QtGui import QMouseEvent  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

from leafpen.ui import dialogs  # noqa: E402
from leafpen.ui.page_view import Tool  # noqa: E402

from .conftest import make_pdf  # noqa: E402
from .test_main_window import window  # noqa: E402,F401


def _file(tmp_path, name, pages=3, **kwargs):
    path = tmp_path / name
    path.write_bytes(make_pdf(pages=pages, **kwargs))
    return str(path)


@pytest.fixture
def two(window, tmp_path):  # noqa: F811
    a, b = _file(tmp_path, "a.pdf", 6), _file(tmp_path, "b.pdf", 2)
    assert window.open_path(a) and window.open_path(b)
    QApplication.processEvents()
    return window, a, b


def _edit(window):
    window._run(lambda: window.doc.rotate_pages([0], 90))


def _names(window):
    return [t.name for t in window.tabs.tabs()]


def test_opening_adds_a_tab_and_reopening_switches_to_it(two):
    window, a, _b = two
    assert _names(window) == ["a.pdf", "b.pdf"]
    assert window.doc.page_count == 2 and window.tabs.isVisible()
    first = window.tabs.tabs()[0].doc
    assert window.open_path(a.upper())  # Windows file names ignore case
    assert _names(window) == ["a.pdf", "b.pdf"] and window.doc is first
    assert window.view.doc is first and window.thumbs.count() == 6


def test_every_tab_keeps_its_page_zoom_search_and_history(two):
    window, *_ = two
    a, b = window.tabs.tabs()
    window.tabs.select(a)
    window.view.set_zoom(0.8)
    window.view.go_to(4)
    window.find()
    window.find_bar.set_text("satır")
    window._search("satır")
    window._step_hit(1)
    assert window.view.current_page() == 4
    _edit(window)
    place, hits, index = window.view.verticalScrollBar().value(), len(window._hits), window._hit_index
    page = window.view.current_page()
    window.tabs.select(b)
    assert not window.find_bar.isVisible() and window._hits == [] and not window.act_undo.isEnabled()
    assert window.view.zoom != pytest.approx(0.8) and "1 / 2" in window.page_label.text()
    window.tabs.select(a)
    assert window.view.zoom == pytest.approx(0.8)
    assert window.view.verticalScrollBar().value() == place and window.view.current_page() == page
    assert window.find_bar.isVisible() and window.find_bar.edit.text() == "satır"
    assert (len(window._hits), window._hit_index) == (hits, index)
    assert window.act_undo.isEnabled()
    window.undo()
    assert not window.doc.dirty and window.view.doc is window.doc


def test_unsaved_changes_are_marked(two):
    window, *_ = two
    _edit(window)
    assert not window.tabs.bar.tabIcon(1).isNull() and window.tabs.bar.tabIcon(0).isNull()
    assert "•" in window.windowTitle()
    window.save()
    assert window.tabs.bar.tabIcon(1).isNull()


def test_keyboard(two):
    window, *_ = two
    a, b = window.tabs.tabs()
    for key, mods, expected in ((Qt.Key.Key_Tab, Qt.KeyboardModifier.ControlModifier, a),
                                (Qt.Key.Key_Backtab, Qt.KeyboardModifier.ControlModifier
                                 | Qt.KeyboardModifier.ShiftModifier, b)):
        QTest.keyClick(window.view, key, mods)
        assert window.tabs.current() is expected and window.doc is expected.doc
    QTest.keyClick(window.view, Qt.Key.Key_W, Qt.KeyboardModifier.ControlModifier)
    assert window.tabs.tabs() == [a] and window.doc is a.doc


def test_middle_click_closes(two):
    window, *_ = two
    bar, b = window.tabs.bar, window.tabs.tabs()[1]
    pos = QPointF(bar.tabRect(0).center())
    for kind in (QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonRelease):
        QApplication.sendEvent(bar, QMouseEvent(kind, pos, bar.mapToGlobal(pos), Qt.MouseButton.MiddleButton,
                                                Qt.MouseButton.MiddleButton, Qt.KeyboardModifier.NoModifier))
    assert window.tabs.tabs() == [b] and window.doc is b.doc


def test_reordering_keeps_documents_with_their_tabs(two):
    window, *_ = two
    a, b = window.tabs.tabs()
    window.tabs.bar.moveTab(0, 1)
    assert window.tabs.tabs() == [b, a] and window.doc is b.doc
    window.tabs.select(a)
    assert window.doc is a.doc and window.doc.page_count == 6


def test_closing_the_last_tab_returns_to_the_start_page(two):
    window, a, _b = two
    window.close_tab()
    window.close_tab()
    assert window.doc is None and window.start.isVisible() and not window.view.isVisible()
    for w in (window.tabs, window.tools_bar, window.pages_dock, window.bookmarks_dock, window.forms_dock):
        assert not w.isVisible()
    assert not window.act_save.isEnabled() and window.thumbs.count() == 0
    QApplication.processEvents()
    assert window.open_path(a) and window.tools_bar.isVisible() and window.view.isVisible()


def test_closing_asks_for_each_unsaved_document(two, monkeypatch):
    window, *_ = two
    a, b = window.tabs.tabs()
    _edit(window)
    window.tabs.select(a)
    _edit(window)
    asked, answers = [], [QMessageBox.StandardButton.Discard, QMessageBox.StandardButton.Cancel]
    monkeypatch.setattr(QMessageBox, "question", lambda _p, _t, text, *_a: (asked.append(text), answers.pop(0))[1])
    assert not window._confirm_close_all()
    assert "a.pdf" in asked[0] and "b.pdf" in asked[1] and window.doc is b.doc
    answers[:] = [QMessageBox.StandardButton.Cancel]
    assert not window.close_tab(a) and window.tabs.tabs() == [a, b]
    answers[:] = [QMessageBox.StandardButton.Save]
    assert window.close_tab(a) and window.tabs.tabs() == [b]


def test_a_file_changed_on_disk_is_read_again(two, tmp_path):
    window, a, _b = two
    _file(tmp_path, "a.pdf", 1)
    assert window.open_path(a)
    assert window.doc.page_count == 1 and sorted(_names(window)) == ["a.pdf", "b.pdf"]
    _edit(window)
    _file(tmp_path, "a.pdf", 4)
    assert window.open_path(a) and window.doc.dirty and window.doc.page_count == 1  # unsaved work stays


def test_a_file_open_in_another_tab_is_not_overwritten(two, monkeypatch):
    window, a, b = two
    said = []
    monkeypatch.setattr(dialogs, "warn", lambda _p, text, *_a: said.append(text))
    before = open(a, "rb").read()
    _edit(window)
    assert not window._save_to(a)
    assert said and open(a, "rb").read() == before and window.doc.path == b


def test_same_names_are_told_apart(window, tmp_path):  # noqa: F811
    for folder in ("ocak", "subat"):
        (tmp_path / folder).mkdir()
        window.open_path(_file(tmp_path / folder, "fatura.pdf"))
    assert [window.tabs.bar.tabText(i) for i in range(2)] == ["fatura.pdf (ocak)", "fatura.pdf (subat)"]


def test_an_open_text_box_is_applied_to_its_own_document(two):
    window, *_ = two
    a, b = window.tabs.tabs()
    window._set_tool(Tool.EDIT_TEXT)
    line = b.doc.text_lines(0)[0]
    window._on_click(0, line.rect.x0 + 2, line.rect.y0 + 4)
    window.view.inline.box.setPlainText("Yeni satır")
    window.tabs.select(a)
    assert window.view.inline is None and not a.doc.dirty
    assert "Yeni satır" in [t.text for t in b.doc.text_lines(0)]
