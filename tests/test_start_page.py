"""The start page: signals, recent files, lazy thumbnails and theme changes."""
import datetime
import os

import pymupdf
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from leafpen.ui import start_page, theme  # noqa: E402
from leafpen.ui.start_page import StartPage, greeting  # noqa: E402


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def page(app):
    w = StartPage()
    w.resize(900, 700)
    yield w
    w.close()
    w.deleteLater()
    app.processEvents()


def settle(app, page):
    """Show the page and let it work through its thumbnail queue."""
    page.show()
    for _ in range(50):
        app.processEvents()
        if not page._queue:
            return
    raise AssertionError("thumbnails never finished")


def pdf(path, pages=1, **save):
    doc = pymupdf.open()
    for _ in range(pages):
        doc.new_page(width=300, height=400).insert_text((40, 60), "Hello")
    doc.save(str(path), **save)
    doc.close()
    return str(path)


def record(signal):
    got = []
    signal.connect(lambda *args: got.append(args))
    return got


def test_open_button_and_action_cards(app, page):
    opened, actions = record(page.openRequested), record(page.actionRequested)
    page.show()
    assert page.objectName() == "startPage"
    assert page.open_button.objectName() == "primaryButton"
    page.open_button.click()
    for card in page.action_cards.values():
        QTest.mouseClick(card, Qt.MouseButton.LeftButton)
    assert len(opened) == 1
    assert [a[0] for a in actions] == ["word", "excel", "office", "images", "merge", "split", "sign", "protect"]


@pytest.mark.parametrize("key", [Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space])
def test_keyboard_activates(app, page, tmp_path, key):
    path = pdf(tmp_path / "a.pdf")
    opened, actions, recent = (record(page.openRequested), record(page.actionRequested),
                               record(page.recentRequested))
    page.set_recent([path])
    settle(app, page)
    for widget in (page.open_button, page.action_cards["sign"], page._cards[0]):
        assert widget.focusPolicy() & Qt.FocusPolicy.TabFocus
        assert widget.accessibleName() or widget.text()
        QTest.keyClick(widget, key)
    assert (len(opened), actions, recent) == (1, [("sign",)], [(path,)])


def test_no_recent_files_shows_hint(app, page):
    page.set_recent([])
    page.show()
    assert page._hint.isVisible()
    assert not page._heading.isVisible() and not page._grid_host.isVisible()


def test_one_then_many_then_none(app, page, tmp_path):
    paths = [pdf(tmp_path / f"{i}.pdf") for i in range(10)]
    page.set_recent(paths[:1])
    settle(app, page)
    assert len(page._cards) == 1 and page._heading.isVisible() and not page._hint.isVisible()
    page.set_recent(paths)
    settle(app, page)
    assert [c.path for c in page._cards] == paths[:8]
    assert all(c.info.image is not None for c in page._cards)
    page.set_recent([])
    assert not page._cards and page._hint.isVisible()


def test_thumbnail_and_second_line(app, page, tmp_path, monkeypatch):
    path = pdf(tmp_path / "three.pdf", pages=3)
    page.set_recent([path])
    assert page._cards[0].info.image is None  # nothing is read while hidden
    settle(app, page)
    card = page._cards[0]
    assert card.info.image.width() == start_page.RENDER_WIDTH
    assert card.meta == "Today, 3 pages"
    os.remove(path)  # the file is not left locked
    tomorrow = datetime.datetime.now() + datetime.timedelta(days=1)
    monkeypatch.setattr(start_page, "_now", lambda: tomorrow)
    assert start_page._meta_text(card.info) == "Yesterday, 3 pages"


def test_cache_follows_the_file(app, page, tmp_path, monkeypatch):
    path = pdf(tmp_path / "a.pdf")
    reads = []
    real = start_page._read
    monkeypatch.setattr(start_page, "_read", lambda *a: reads.append(a) or real(*a))
    page.set_recent([path])
    settle(app, page)
    page.set_recent([path])
    settle(app, page)
    assert len(reads) == 1
    pdf(path, pages=2)
    page.set_recent([path])
    settle(app, page)
    assert len(reads) == 2 and page._cards[0].info.pages == 2


def test_bad_files_get_placeholders(app, page, tmp_path):
    corrupt = tmp_path / "corrupt.pdf"
    corrupt.write_bytes(b"%PDF-1.7 this is not really a pdf")
    empty = tmp_path / "empty.pdf"
    empty.write_bytes(b"")
    locked = pdf(tmp_path / "locked.pdf", encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw="x", owner_pw="y")
    page.set_recent([str(tmp_path / "missing.pdf"), str(corrupt), str(empty), locked, str(tmp_path)])
    settle(app, page)
    assert [c.info.icon for c in page._cards] == ["file", "file", "file", "lock", "file"]
    assert all(c.info.image is None for c in page._cards)
    assert page._cards[0].meta == ""
    assert page._cards[3].meta == "Today"
    page.grab()


def test_network_files_are_not_touched(app, page, monkeypatch):
    paths = [r"\\server\share\a.pdf", "//server/share/b.pdf", r"Z:\c.pdf"]

    def forbidden(*_args, **_kwargs):
        raise AssertionError("a network file was touched")

    monkeypatch.setattr(start_page, "_drive_type", lambda root: 4 if root == "Z:\\" else 3)
    page.set_recent(paths)
    with monkeypatch.context() as m:
        m.setattr(start_page.os, "stat", forbidden)
        m.setattr(start_page.pymupdf, "open", forbidden)
        settle(app, page)
    assert [(c.name, c.meta, c.info.image) for c in page._cards] == [
        ("a.pdf", "", None), ("b.pdf", "", None), ("c.pdf", "", None)]


def test_names_are_plain_text(app, page):
    path = r"C:\nowhere\R&D <b>x.pdf"
    page.set_recent([path])
    card = page._cards[0]
    assert card.text() == "R&&D <b>x.pdf" and card.accessibleName() == "R&D <b>x.pdf"
    assert "&lt;b&gt;" in card.toolTip() and "<b>" not in card.toolTip()


@pytest.mark.parametrize("hour, expected", [
    (5, "Good morning"), (11, "Good morning"), (12, "Good afternoon"), (17, "Good afternoon"),
    (18, "Good evening"), (21, "Good evening"), (22, "Hello, night owl"), (4, "Hello, night owl"),
])
def test_greeting_by_hour(hour, expected):
    assert greeting(hour) == expected


def test_theme_change_restyles_live(app, page):
    old_sheet = app.styleSheet()
    try:
        theme.apply(app, "forest")
        before = page._greeting.styleSheet()
        theme.apply(app, "paper")
        assert page._greeting.styleSheet() != before
        assert theme.THEMES["paper"].text in page._greeting.styleSheet()
    finally:
        theme.apply(app, "forest")
        app.setStyleSheet(old_sheet)
