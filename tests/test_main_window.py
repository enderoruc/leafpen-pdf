import os

import pymupdf
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QPointF, QSettings, Qt  # noqa: E402
from PySide6.QtGui import QColor, QMouseEvent  # noqa: E402
from PySide6.QtCore import QEvent  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from leafpen.core import reading  # noqa: E402
from leafpen.ui import main_window, theme  # noqa: E402
from leafpen.ui.page_view import Tool  # noqa: E402

from .conftest import make_pdf  # noqa: E402


@pytest.fixture
def window(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    ini = str(tmp_path / "settings.ini")  # never the real settings
    monkeypatch.setattr(main_window, "QSettings", lambda *_a: QSettings(ini, QSettings.Format.IniFormat))
    monkeypatch.setattr(main_window.MainWindow, "_follow_moved_folder", lambda self: None)
    style, palette, sheet = app.style().objectName(), app.palette(), app.styleSheet()
    w = main_window.MainWindow()
    w.show()
    app.processEvents()
    yield w
    w._confirm_discard = lambda: True
    w.close()
    w.deleteLater()
    app.setStyle(style)
    app.setPalette(palette)
    app.setStyleSheet(sheet)


def _open(window, tmp_path, pages=3):
    path = tmp_path / "doc.pdf"
    path.write_bytes(make_pdf(pages=pages))
    assert window.open_path(str(path))
    QApplication.processEvents()
    return path


def _mouse(widget, kind, x, y):
    held = Qt.MouseButton.NoButton if kind == QEvent.Type.MouseButtonRelease else Qt.MouseButton.LeftButton
    button = Qt.MouseButton.NoButton if kind == QEvent.Type.MouseMove else Qt.MouseButton.LeftButton
    pos = QPointF(x, y)
    QApplication.sendEvent(widget, QMouseEvent(kind, pos, widget.mapToGlobal(pos), button, held,
                                               Qt.KeyboardModifier.NoModifier))


def _square_stroke(window, hold: bool):
    page = window.view._pages[0]
    _mouse(page, QEvent.Type.MouseButtonPress, 50, 50)
    side = [(50 + i, 50) for i in range(0, 121, 4)] + [(170, 50 + i) for i in range(0, 121, 4)]
    side += [(170 - i, 170) for i in range(0, 121, 4)] + [(50, 170 - i) for i in range(0, 119, 4)]
    for x, y in side:
        _mouse(page, QEvent.Type.MouseMove, x, y)
    if hold:
        page._snap_stroke()  # what the hold timer does
    return page


def _annots(window):
    return [a.type[1] for a in window.doc._doc[0].annots()]


def test_start_page_gives_way_to_the_document(window, tmp_path):
    assert window.start.isVisible() and not window.view.isVisible()
    assert not window.tools_bar.isVisible() and not window.pages_dock.isVisible()
    _open(window, tmp_path)
    assert window.view.isVisible() and not window.start.isVisible()
    assert window.tools_bar.isVisible() and window.pages_dock.isVisible()


def test_page_counter_shows_the_first_page_after_opening(window, tmp_path):
    _open(window, tmp_path, pages=5)
    assert window.view.current_page() == 0
    assert "1 / 5" in window.page_label.text()
    _open(window, tmp_path, pages=3)
    assert "1 / 3" in window.page_label.text()


def test_first_document_fits_the_width_like_later_ones(window, tmp_path):
    window.resize(700, 600)  # narrow enough to stay below the zoom limit
    _open(window, tmp_path)
    first = window.view.zoom
    _open(window, tmp_path)
    assert first == pytest.approx(window.view.zoom, abs=0.02)


def test_page_counter_follows_scrolling_and_zoom(window, tmp_path):
    _open(window, tmp_path, pages=5)
    window.view.go_to(3)
    assert window.view.current_page() == 3
    window.view.set_zoom(window.view.zoom * 1.5)
    assert "/ 5" in window.page_label.text()


def test_highlight_uses_the_chosen_color(window, tmp_path):
    _open(window, tmp_path)
    window._set_tool(Tool.HIGHLIGHT)
    assert window.highlight_strip.isVisible()
    window.highlight_strip._choose(QColor("#93c5fd"))
    window._on_rect(0, pymupdf.Rect(30, 45, 300, 65))
    annot = next(window.doc._doc[0].annots())
    assert annot.colors["stroke"] == pytest.approx([0x93 / 255, 0xc5 / 255, 0xfd / 255], abs=0.01)
    window._set_tool(Tool.BROWSE)
    assert not window.highlight_strip.isVisible()


def test_held_pen_stroke_becomes_a_shape(window, tmp_path):
    _open(window, tmp_path)
    window._set_tool(Tool.PEN)
    page = _square_stroke(window, hold=True)
    assert page._shape is not None and page._shape.kind == "rect"
    page.grab()  # the preview paints
    _mouse(page, QEvent.Type.MouseButtonRelease, 50, 52)
    assert _annots(window) == ["Square"]


def test_pen_stroke_without_holding_stays_freehand(window, tmp_path):
    _open(window, tmp_path)
    window._set_tool(Tool.PEN)
    page = _square_stroke(window, hold=False)
    _mouse(page, QEvent.Type.MouseButtonRelease, 50, 52)
    assert _annots(window) == ["Ink"]


def test_moving_on_after_the_snap_resumes_the_stroke(window, tmp_path):
    _open(window, tmp_path)
    window._set_tool(Tool.PEN)
    page = _square_stroke(window, hold=True)
    _mouse(page, QEvent.Type.MouseMove, 52, 54)
    assert page._shape is not None  # a small tremble keeps the shape
    _mouse(page, QEvent.Type.MouseMove, 120, 120)
    assert page._shape is None
    _mouse(page, QEvent.Type.MouseButtonRelease, 120, 120)
    assert _annots(window) == ["Ink"]


def test_sticker_tool_places_the_chosen_sticker(window, tmp_path):
    _open(window, tmp_path)
    window.settings.setValue("sticker", "heart")
    window._set_tool(Tool.STICKER)
    window._on_rect(0, pymupdf.Rect(200, 150, 200, 150))
    obj = window.doc.object_at(0, 200, 150)
    assert obj.sticker == "heart"
    assert main_window._object_props(obj) == {"opacity"}
    window._on_object_activated(obj)  # must not open the stamp text dialog


def test_reading_mode_changes_the_screen_only(window, tmp_path):
    path = _open(window, tmp_path)
    window._set_reading_mode(reading.NIGHT)
    assert window.view.page_image(0).pixelColor(2, 2).lightness() < 60
    assert not window.doc.dirty
    assert window.doc.render(0, 1).pixel(2, 2) == (255, 255, 255)  # printing and export use this
    assert path.read_bytes() == window.doc.disk_bytes
    window._set_reading_mode(reading.NORMAL)
    assert window.view.page_image(0).pixelColor(2, 2) == QColor("white")


@pytest.mark.parametrize("rgb", [(220, 30, 30), (30, 160, 60), (30, 60, 220)])
def test_night_mode_keeps_hues(rgb):
    before, after = QColor(*rgb), QColor(*reading.recolor_one(reading.NIGHT, rgb))
    turn = abs(before.hue() - after.hue())
    assert min(turn, 360 - turn) < 30


def test_themes_apply_live_and_are_remembered(window, tmp_path):
    _open(window, tmp_path)
    for name in theme.THEMES:
        window._set_theme(name)
        assert theme.current().name == name
        assert window.settings.value("theme") == name
        window.grab()


@pytest.mark.parametrize("preference, dark, expected", [
    ("system", True, "forest"), ("system", False, "paper"), ("night", False, "night"), ("garbage", True, "forest")])
def test_theme_preference(preference, dark, expected):
    assert theme.resolve(preference, dark).name == expected


@pytest.mark.parametrize("name", theme.THEMES)
def test_theme_text_is_readable(name):
    def luminance(code):
        parts = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in QColor(code).getRgbF()[:3]]
        return 0.2126 * parts[0] + 0.7152 * parts[1] + 0.0722 * parts[2]

    def contrast(a, b):
        hi, lo = sorted((luminance(a), luminance(b)), reverse=True)
        return (hi + 0.05) / (lo + 0.05)

    t = theme.THEMES[name]
    for back in (t.window, t.panel, t.card):
        assert contrast(t.text, back) >= 7
        assert contrast(t.muted, back) >= 4.5
    assert contrast(t.on_accent, t.accent) >= 4.5


def test_damaged_settings_do_not_break_the_window(window):
    for value in ("not json", "[1, 2]", "{}", None):
        window.settings.setValue("saved_stamps", value)
        assert window._saved_stamps() == []
    window.settings.setValue("highlight_color", "nonsense")
    assert window._highlight_color().isValid()


def test_unknown_stored_sticker_falls_back(window, tmp_path):
    _open(window, tmp_path)
    window.settings.setValue("sticker", "no such sticker")
    window._set_tool(Tool.STICKER)
    window._on_rect(0, pymupdf.Rect(200, 150, 200, 150))
    assert window.doc.object_at(0, 200, 150).sticker == "star"


def test_start_page_tasks(window, tmp_path, monkeypatch):
    calls = []
    for name in ("merge_pdfs", "images_to_pdf", "split_pdf", "protect_pdf"):
        monkeypatch.setattr(window, name, lambda n=name: calls.append(n))
    monkeypatch.setattr(window, "open_dialog", lambda: False)
    for task in ("merge", "images", "split", "protect"):
        window._start_action(task)
    assert calls == ["merge_pdfs", "images_to_pdf"]  # the others need a document
    monkeypatch.setattr(window, "open_dialog", lambda: True)
    window._start_action("split")
    window._start_action("protect")
    assert calls[2:] == ["split_pdf", "protect_pdf"]


def test_presentation_returns_to_the_last_page(window, tmp_path):
    _open(window, tmp_path, pages=5)
    window.present()
    window._presentation.go_to(3)
    window._presentation.close()
    assert window._presentation is None
    assert window.view.current_page() == 3
