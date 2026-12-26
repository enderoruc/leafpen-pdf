import json
import math
import os
import time

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QEvent, QPointF, Qt  # noqa: E402
from PySide6.QtGui import QColor, QKeyEvent, QMouseEvent, QPixmap, QPointingDevice  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox, QWidget  # noqa: E402

from leafpen.core import handwriting as hw  # noqa: E402
from leafpen.ui import celebration, handwriting as ui  # noqa: E402

from .hand_sample import sample_hand  # noqa: E402

STEM = [[(0.0, -0.45), (0.02, -0.2), (0.05, 0.0)]]


@pytest.fixture(scope="module")
def hand():
    return sample_hand()


@pytest.fixture
def app(tmp_path, monkeypatch):
    application = QApplication.instance() or QApplication([])
    monkeypatch.setattr(ui, "hand_path", lambda: tmp_path / "hand.json")  # never the real handwriting
    yield application
    for widget in application.topLevelWidgets():  # none may outlive the application
        widget.close()
        widget.deleteLater()
    application.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def _xs(written):
    return [x for s in written.strokes for x, _ in s]


# ---- engine ----------------------------------------------------------------

def test_sample_hand_has_every_character(hand):
    assert not hand.missing("".join(hw.CHARSETS.values()))
    assert len(hw.required()) == 74
    assert all(len(hand.variants(c)) == 2 for c in "etaoinshrdlu")


def test_same_seed_same_writing(hand):
    a = hw.compose(hand, "Merhaba dünya", 20, 300, seed=4)
    assert a.strokes == hw.compose(hand, "Merhaba dünya", 20, 300, seed=4).strokes
    assert a.strokes != hw.compose(hand, "Merhaba dünya", 20, 300, seed=5).strokes


def test_one_version_never_looks_the_same_twice():
    hand = hw.Hand()
    hand.add_variant("l", [[(0, -0.7), (0.05, -0.3), (0.1, 0), (0.2, -0.1)]])
    first, second = hw.compose(hand, "ll", 40, 300, join=False).strokes
    shift = second[0][0] - first[0][0]
    drift = max(math.dist((x + shift, y), min(second, key=lambda q: math.dist((x + shift, y), q)))
                for x, y in first)
    assert drift > 0.4


def test_points_are_close_together(hand):
    for stroke in hw.compose(hand, "hello world", 24, 300).strokes:
        assert len(stroke) >= 2
        assert max(math.dist(a, b) for a, b in zip(stroke, stroke[1:])) < 1.0


def test_wraps_on_words_and_keeps_newlines(hand):
    one = hw.compose(hand, "word", 20, 400)
    many = hw.compose(hand, "word " * 20, 20, 200)
    assert many.height > one.height * 3 and max(_xs(many)) <= 202 and not many.broken
    blank = hw.compose(hand, "a\n\nb", 20, 400)
    assert blank.height == pytest.approx(one.height + 2 * 1.45 * 20)


def test_long_word_is_broken(hand):
    written = hw.compose(hand, "m" * 60, 20, 150)
    assert written.broken and max(_xs(written)) <= 153 and written.height > 60


def test_alignment(hand):
    right = hw.compose(hand, "hi", 20, 300, align="right")
    center = hw.compose(hand, "hi", 20, 300, align="center")
    assert min(_xs(right)) > min(_xs(center)) > 100 and max(_xs(right)) == pytest.approx(300, abs=6)


def test_letters_are_joined_only_when_asked(hand):
    joined = hw.compose(hand, "minimum", 30, 500, seed=1)
    apart = hw.compose(hand, "minimum", 30, 500, seed=1, join=False)
    assert len(joined.strokes) < len(apart.strokes)
    for text in ("AB", "12"):
        apart = hw.compose(hand, text, 30, 500, join=False)
        assert len(hw.compose(hand, text, 30, 500).strokes) == len(apart.strokes)


def test_missing_letters_are_reported_and_leave_a_gap(hand):
    empty = hw.compose(hw.Hand(), "abc ab", 20, 300)
    assert empty.missing == ["a", "b", "c"] and not empty.strokes
    only_a = hw.Hand()
    only_a.add_variant("a", STEM)
    gap = hw.compose(only_a, "aba", 40, 300)
    assert gap.missing == ["b"]
    assert gap.strokes[1][0][0] - gap.strokes[0][-1][0] > 0.3 * 40


def test_turkish_letters_are_made_from_their_base(hand):
    plain = sample_hand(turkish=False)
    for char in "çğıöşüÇĞİÖŞÜ":
        assert plain.glyph_source(char) == "derived", char
    assert plain.glyph_source("a") == "own"
    assert hw.Hand().glyph_source("ğ") == "missing"
    assert not hw.compose(plain, "Çığ öşü İÜĞÖŞ", 20, 500).missing
    dotless = plain.dense("ı", 0.02)[0]
    assert len(dotless) == len(plain.variants("i")[0]) - 1
    assert len(plain.dense("ö", 0.02)[0]) == len(plain.variants("o")[0]) + 2
    assert min(y for s in plain.dense("ğ", 0.02)[0] for _, y in s) < -0.55


def test_punctuation_needs_no_drawing():
    written = hw.compose(hw.Hand(), ". , : ; - ' \" ! … — ’", 20, 500)
    assert not written.missing and written.strokes


def test_fit_size(hand):
    size = hw.fit_size(hand, "Ayşe Yılmaz", 120, 24, 40, seed=2)
    written = hw.compose(hand, "Ayşe Yılmaz", size, 120, seed=2)
    assert 4 < size < 40 and written.height <= 24 and written.width <= 120.5 and not written.broken
    assert hw.fit_size(hand, "a", 500, 200, 14) == 14


def test_variants_are_limited_and_cleared():
    hand = hw.Hand()
    assert all(hand.add_variant("a", STEM) for _ in range(hw.MAX_VARIANTS))
    assert not hand.add_variant("a", STEM) and not hand.add_variant("b", [])
    hand.remove_variant("a", 0)
    assert len(hand.variants("a")) == 4
    assert hand.set_variant("a", 0, [[(0, 0), (0.3, -0.3)]]) and hand.variants("a")[0][0][-1] == (0.3, -0.3)
    hand.clear("a")
    assert hand.is_empty and "a" in hand.missing()


def test_json_round_trip_and_simplification():
    hand = hw.Hand()
    hand.add_variant("ş", [[(0.5 + i / 1000, -0.2) for i in range(300)]])
    assert len(hand.variants("ş")[0][0]) == 2 and hand.variants("ş")[0][0][0][0] == 0
    assert hw.Hand.from_json(hand.to_json()).glyphs == hand.glyphs


def _file(glyphs):
    return json.dumps({"format": "leafpen-hand", "version": 1, "glyphs": glyphs})


@pytest.mark.parametrize("data", [
    "", "nonsense", "[]", "null", "[" * 100_000, _file([]), _file({}), '{"format":"x","glyphs":{}}',
    _file({"ab": [[[0, 0]]]}), _file({"a": [[[0, float("nan")]]]}), _file({"a": [[[0, 1e9]]]}),
    _file({"a": [[[0, True]]]}), _file({"a": [[["0", "0"]]]}), _file({"a": [[[0, 0, 1]]]}),
    _file({"a": [[[10 ** 400, 0]]]}), _file({"a": 5}), " " * (hw.MAX_BYTES + 1),
], ids=lambda d: repr(d[:60]))
def test_hostile_import_is_rejected(data):
    with pytest.raises(ValueError):
        hw.Hand.from_json(data)


def test_bad_entries_are_dropped():
    good = [[0, 0, 0.1, -0.2]]
    hand = hw.Hand.from_json(_file({"a": [good, "x", [[0]]] + [good] * 9, "\n": [good], "b": [[[0, 0]] * 100]}))
    assert list(hand.glyphs) == ["a"] and 1 <= len(hand.variants("a")) <= hw.MAX_VARIANTS


def test_damaged_file_is_kept_aside(tmp_path):
    path = tmp_path / "hand.json"
    path.write_text("{broken")
    hand = hw.Hand.load(path)
    assert hand.is_empty and hand.damaged.read_text() == "{broken" and not path.exists()
    path.write_text("{again")
    assert hw.Hand.load(path).damaged != hand.damaged and hand.damaged.read_text() == "{broken"
    assert hw.Hand.load(tmp_path / "none.json").damaged is None


def test_save_is_atomic(tmp_path, monkeypatch):
    path = tmp_path / "hand.json"
    hand = hw.Hand()
    hand.add_variant("a", STEM)
    hand.save(path)
    before = path.read_bytes()

    def fail(*_a):
        raise OSError("disk full")

    hand.add_variant("b", STEM)
    monkeypatch.setattr(os, "replace", fail)
    with pytest.raises(OSError):
        hand.save(path)
    assert path.read_bytes() == before and os.listdir(tmp_path) == ["hand.json"]


def test_a_thousand_characters_are_quick(hand):
    text = ("lorem ipsum dolor sit amet " * 40)[:1000]
    start = time.perf_counter()
    hw.compose(hand, text, 14, 500)
    assert time.perf_counter() - start < 1.5


# ---- sheet -------------------------------------------------------------------

def _mouse(widget, kind, x, y):
    held = Qt.MouseButton.NoButton if kind == QEvent.Type.MouseButtonRelease else Qt.MouseButton.LeftButton
    button = Qt.MouseButton.NoButton if kind == QEvent.Type.MouseMove else Qt.MouseButton.LeftButton
    pos = QPointF(x, y)
    QApplication.sendEvent(widget, QMouseEvent(kind, pos, widget.mapToGlobal(pos), button, held,
                                               Qt.KeyboardModifier.NoModifier))


def _draw(cell, points=((30, 40), (40, 60), (50, 84))):
    _mouse(cell, QEvent.Type.MouseButtonPress, *points[0])
    for p in points[1:]:
        _mouse(cell, QEvent.Type.MouseMove, *p)
    _mouse(cell, QEvent.Type.MouseButtonRelease, *points[-1])


def test_drawing_is_saved_and_can_be_continued(app, tmp_path):
    sheet = ui.HandwritingSheet()
    _draw(sheet.cells["a"])
    _draw(sheet.cells["a"], ((60, 40), (62, 84)))
    assert len(sheet.hand.variants("a")[0]) == 2 and "a" not in sheet.hand.missing()
    assert sheet.progress.value() == 1 and sheet.progress_label.text() == "1 of 74 letters"
    QTest.qWait(600)
    assert hw.Hand.load(tmp_path / "hand.json").glyphs == sheet.hand.glyphs
    _draw(sheet.cells["b"])
    sheet.accept()  # closing saves what the timer has not
    again = ui.HandwritingSheet()
    assert set(again.hand.glyphs) == {"a", "b"} and len(again.cells["a"].versions[0]) == 2


def test_versions_clear_and_undo(app):
    sheet = ui.HandwritingSheet()
    cell = sheet.cells["e"]
    _draw(cell)
    cell.add_button.click()
    _draw(cell)
    assert len(sheet.hand.variants("e")) == 2
    _mouse(cell, QEvent.Type.MouseButtonPress, 12, 110)     # the first dot
    assert cell.index == 0
    cell.clear_button.click()
    assert len(sheet.hand.variants("e")) == 1
    sheet.undo()
    assert len(sheet.hand.variants("e")) == 2
    sheet.undo()
    sheet.undo()
    assert not sheet.hand.variants("e")


def test_finger_draws_in_a_box(app):
    sheet = ui.HandwritingSheet()
    sheet.show()
    app.processEvents()
    cell = sheet.cells["a"]
    device = QTest.createTouchDevice(QPointingDevice.DeviceType.TouchScreen)
    QTest.touchEvent(cell, device).press(0, cell.rect().center() / 2, cell).commit()
    QTest.touchEvent(cell, device).move(0, cell.rect().center(), cell).commit()
    QTest.touchEvent(cell, device).release(0, cell.rect().center(), cell).commit()
    assert len(sheet.hand.variants("a")[0]) == 1
    sheet.close()


def test_missing_list_and_next_empty(app):
    sheet = ui.HandwritingSheet()
    sheet.show()
    app.processEvents()
    _draw(sheet.cells["a"])
    assert "b c" in sheet.missing_label.toolTip() and " a " not in sheet.missing_label.toolTip()
    sheet.next_empty()
    assert sheet.cells["b"].highlight
    sheet.go_to("7")
    assert sheet.tabs.currentIndex() == 2
    sheet.close()


def test_try_it_grows_with_the_letters(app):
    sheet = ui.HandwritingSheet()
    sheet.try_edit.setText("aaa")
    QTest.qWait(150)
    assert not sheet.strip.written.strokes
    _draw(sheet.cells["a"])
    QTest.qWait(150)
    assert sheet.strip.written.strokes


def test_export_import_delete(app, tmp_path, monkeypatch, hand):
    target = tmp_path / "export.json"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *_a: (str(target), ""))
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *_a: (str(target), ""))
    answer = [QMessageBox.StandardButton.No]
    monkeypatch.setattr(QMessageBox, "question", lambda *_a: answer[0])
    warnings = []
    monkeypatch.setattr(ui, "warn", lambda _p, text: warnings.append(text))
    sheet = ui.HandwritingSheet()
    _draw(sheet.cells["a"])
    sheet.export_hand()
    assert list(hw.Hand.load(target).glyphs) == ["a"]
    target.write_text(hand.to_json(), encoding="utf-8")
    sheet.import_hand()
    assert list(sheet.hand.glyphs) == ["a"]     # not replaced without a yes
    answer[0] = QMessageBox.StandardButton.Yes
    sheet.import_hand()
    assert not sheet.hand.missing() and sheet.cells["Z"].versions[0]
    assert (tmp_path / "hand.json").exists()
    target.write_text("junk")
    sheet.import_hand()
    assert warnings and not sheet.hand.missing()
    answer[0] = QMessageBox.StandardButton.No
    sheet.delete_hand()
    assert (tmp_path / "hand.json").exists()
    answer[0] = QMessageBox.StandardButton.Yes
    sheet.delete_hand()
    sheet.accept()
    assert sheet.hand.is_empty and not (tmp_path / "hand.json").exists()


# ---- text dialog -------------------------------------------------------------

def test_text_dialog(app, hand):
    dialog = ui.HandwritingTextDialog(None, hand, 300, None, 1.0, 18, QColor("#1c2b5e"))
    assert not dialog.ok_button.isEnabled()
    dialog.text.setPlainText("Hello ♥")
    dialog.accept()     # before the debounce timer has fired
    assert dialog.written.strokes and dialog.written.missing == ["♥"] and not dialog.warning.isHidden()
    assert dialog.written.strokes == hw.compose(hand, "Hello ♥", 18, 300, **dialog.options()).strokes
    assert dialog.color.name() == "#1c2b5e" and dialog.pen_width == pytest.approx(1.1, abs=0.05)
    first = dialog.written.strokes
    dialog.reroll()
    assert dialog.written.strokes != first


def test_text_dialog_remembers_options(app, hand):
    dialog = ui.HandwritingTextDialog(None, hand, 300, None, 1.0, 18, QColor("#111111"), "hi")
    dialog.restore({"size": "24", "color": "#c01c28", "pen": "2", "slant": "10", "liveliness": 80,
                    "join": "false"})
    assert dialog.settings() == {"size": 24.0, "color": "#c01c28", "pen": 2.0, "slant": 10, "liveliness": 80,
                                 "join": False}
    assert dialog.pen_width == 2.0
    dialog.restore({"size": "nan", "color": "zzz", "slant": None})
    assert dialog.size.value() == 24 and dialog.color.name() == "#c01c28"


def test_text_dialog_fits_a_form_field(app, hand):
    dialog = ui.HandwritingTextDialog(None, hand, 120, 22, 1.0, 30, QColor("#111111"),
                                      "a rather long name", fit=True)
    assert dialog.written.height <= 22 and dialog.written.width <= 121 and dialog.size_used < 30


# ---- live writing --------------------------------------------------------------

def _writer(app, hand, monkeypatch, animations=True, duration=None):
    monkeypatch.setattr(celebration, "animations_enabled", lambda: animations)
    host = QWidget()
    host.resize(300, 120)
    host.show()
    before = QPixmap(300, 120)
    before.fill(Qt.GlobalColor.white)
    strokes = [[QPointF(x + 10, y + 10) for x, y in s] for s in hw.compose(hand, "hello you", 30, 280).strokes]
    writer = ui.HandWriter(host, before, strokes, QColor("black"), 2, duration)
    done = []
    writer.finished.connect(lambda: done.append(True))
    return host, writer, done


def _dark(image):
    return sum(image.pixelColor(x, y).lightness() < 100 for x in range(0, 300, 2) for y in range(0, 120, 2))


def test_writer_runs_to_the_end(app, hand, monkeypatch):
    host, writer, done = _writer(app, hand, monkeypatch, duration=0.2)
    QTest.qWait(700)
    assert done == [True]


def test_writer_progresses(app, hand, monkeypatch):
    host, writer, _done = _writer(app, hand, monkeypatch)
    assert 2.5 <= writer.duration <= 6
    amounts = []
    for share in (0.0, 0.5, 1.0):
        writer.seek(writer.duration * share)
        amounts.append(_dark(writer.frame()))
    assert amounts[0] < amounts[1] < amounts[2]
    writer.finish()


@pytest.mark.parametrize("how", ["click", "key"])
def test_writer_ends_at_once(app, hand, monkeypatch, how):
    host, writer, done = _writer(app, hand, monkeypatch)
    if how == "click":
        _mouse(writer, QEvent.Type.MouseButtonPress, 5, 5)
    else:
        QApplication.sendEvent(writer, QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_A,
                                                 Qt.KeyboardModifier.NoModifier))
    assert done == [True] and writer.isHidden() and _dark(writer.frame()) > 50


def test_writer_only_fades_when_animations_are_off(app, hand, monkeypatch):
    host, writer, done = _writer(app, hand, monkeypatch, animations=False)
    assert writer.duration == ui.HandWriter.FADE
    QTest.qWait(600)
    assert done == [True]
