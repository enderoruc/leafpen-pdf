"""Gravity mode: taking the letters off a page, the physics, and the overlay."""
import os
import time

import pymupdf
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QEvent, QPoint, Qt  # noqa: E402
from PySide6.QtGui import QKeyEvent  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from leafpen.core import loose  # noqa: E402
from leafpen.core.document import PdfDocument  # noqa: E402
from leafpen.core.pile import Pile  # noqa: E402
from leafpen.ui import gravity  # noqa: E402
from leafpen.ui.page_view import PageView  # noqa: E402

from .conftest import make_pdf  # noqa: E402

LETTERS = sum(not c.isspace() for line in ("Birinci satır ğüşıöç", "İkinci satır burada") for c in line)


def _ink(pixels: bytes) -> int:
    return sum(v < 128 for v in pixels[::3])


# ---- the letters ---------------------------------------------------------------


@pytest.mark.parametrize("rotation", [0, 90, 180, 270])
def test_every_letter_comes_off_and_the_document_stays(rotation):
    doc = PdfDocument(make_pdf(rotation=rotation))
    before, revision = doc._doc.tobytes(no_new_id=True), doc.revision
    text = doc.loose_text(0, 1.5)
    assert len(text.pieces) == LETTERS
    assert _ink(text.bare) == 0
    assert (doc.revision, doc.can_undo()) == (revision, False)
    assert doc._doc.tobytes(no_new_id=True) == before


def test_pieces_put_back_together_look_like_the_page():
    from PIL import Image, ImageChops

    doc = PdfDocument(make_pdf())
    text = doc.loose_text(0, 2.0)
    page = Image.frombytes("RGB", (text.width, text.height), text.bare)
    for piece in text.pieces:
        w, h, data = text.shapes[piece.shape]
        letter = Image.frombytes("RGBA", (w, h), data)
        page.paste(letter, (round(piece.x - w / 2), round(piece.y - h / 2)), letter)
    pix = doc._doc[0].get_pixmap(matrix=pymupdf.Matrix(2, 2), alpha=False)
    real = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
    off = ImageChops.difference(page, real).convert("L").histogram()
    ink = real.convert("L").histogram()
    # not zero: equal letters share one picture, although they lie differently between the pixels
    assert sum(off[90:]) < 0.15 * sum(ink[:128])


def test_dark_reading_colors_have_light_letters():
    text = PdfDocument(make_pdf()).loose_text(0, 1.0, "night")
    assert sum(text.bare[:3]) < 200
    w, h, data = max(text.shapes.values(), key=lambda s: s[0] * s[1])
    solid = [data[i:i + 3] for i in range(0, len(data), 4) if data[i + 3] > 200]
    assert solid and min(sum(p) for p in solid) > 400


def test_many_letters_fall_as_words_then_lines():
    doc = PdfDocument(make_pdf())
    assert len(doc.loose_text(0, 1.0, limit=20).pieces) == 6
    assert len(doc.loose_text(0, 1.0, limit=3).pieces) == 2


def test_pages_without_text_and_with_comments():
    empty = pymupdf.open()
    empty.new_page()
    assert not PdfDocument(empty.tobytes()).loose_text(0, 1.0).pieces
    doc = PdfDocument(make_pdf())
    doc._doc[0].add_freetext_annot(pymupdf.Rect(40, 150, 300, 200), "note")
    assert len(doc.loose_text(0, 1.0).pieces) == LETTERS + 4
    assert len(list(doc._doc[0].annots())) == 1


# ---- the physics ----------------------------------------------------------------


def _pile(count, width=6, seed=1):
    pile = Pile([(30 + i * 37 % 340, 20 + i // 20 * 12, width, 9) for i in range(count)], seed=seed)
    pile.set_box(0, -200, 400, 600)
    for i in range(count):
        pile.release(i, 0, 0, i % 5 - 2)
    return pile


@pytest.mark.parametrize("count, width", [(200, 6), (150, 30), (1000, 6)])
def test_letters_pile_up_inside_the_box_and_come_to_rest(count, width):
    pile = _pile(count, width)
    for _ in range(600):
        pile.frame()
    assert all(-1 <= x <= 401 and y <= 601 for x, y, _a in pile.now)
    assert min(y for _x, y, _a in pile.now) > 300  # nothing hangs in the air
    tops = sorted(y for _x, y, _a in pile.now)
    assert tops[len(tops) // 10] < 590  # it is a pile, not one flat line
    assert pile.awake < len(pile.x) * 0.6


def test_only_released_letters_move_and_everything_can_be_pushed():
    pile = Pile([(50, 50, 6, 9), (150, 50, 6, 9)], seed=1)
    pile.set_box(0, 0, 300, 300)
    pile.release(0)
    for _ in range(200):
        pile.frame()
    assert pile.now[1][:2] == (150, 50) and pile.now[0][1] > 280
    for push in (lambda: pile.burst(50, 300, 100, 20), lambda: pile.jolt(8, -8),
                 lambda: pile.stir(pile.now[0][0] - 5, 290, 12, -4, 60), lambda: pile.gather(120, 150, 400)):
        x, y, _a = pile.now[0]
        push()
        for _ in range(4):
            pile.frame()
        assert abs(pile.now[0][0] - x) + abs(pile.now[0][1] - y) > 2


# ---- the overlay -----------------------------------------------------------------


@pytest.fixture
def view():
    app = QApplication.instance() or QApplication([])
    v = PageView()
    v.resize(700, 500)
    v.show()
    app.processEvents()
    yield v
    v.close()
    v.deleteLater()


def _load(view, data):
    doc = PdfDocument(data)
    view.set_document(doc)
    QApplication.processEvents()
    return doc


class _Time:
    """Stands in for the clock, so that a test does not wait."""

    def __init__(self):
        self.ms = 0

    def elapsed(self):
        return self.ms

    def nsecsElapsed(self):
        return self.ms * 1_000_000


def _run(overlay, seconds):
    for _ in range(round(seconds * 60)):
        overlay._clock.ms += 17
        overlay._tick()


def _start(view, doc):
    overlay = gravity.start(view, doc, seed=1)
    overlay._timer.stop()
    overlay._clock = _Time()
    return overlay


@pytest.mark.parametrize("mode", ["normal", "night"])
def test_fall_and_return_leave_no_trace(view, mode):
    doc = _load(view, make_pdf(pages=2, rotation=90))
    view.set_reading_mode(mode)
    before = view.viewport().grab().toImage()
    overlay = _start(view, doc)
    ended = []
    overlay.finished.connect(lambda: ended.append(True))
    _run(overlay, 3)
    assert overlay.state == "loose" and all(all(p.pile.free) for p in overlay._pages[:1])
    assert overlay.picture() != before and overlay.scattered_pages()
    overlay.put_back()
    _run(overlay, 1.4)
    assert overlay.scattered_pages() == []
    _run(overlay, 0.18)  # just before the overlay goes away the picture is the page again
    now = overlay.picture().convertToFormat(before.format())
    page = view._pages[0].geometry()
    different = sum(abs(now.pixelColor(x, y).lightness() - before.pixelColor(x, y).lightness()) > 90
                    for x in range(page.left(), page.right()) for y in range(page.top(), page.bottom()))
    assert different < 200  # of some 2,000 dark pixels; letters lie on whole pixels while loose
    _run(overlay, 0.3)
    assert ended == [True]
    assert view.viewport().grab().toImage() == before and doc.revision == 0


def _press(widget, key, modifiers=Qt.KeyboardModifier.NoModifier):
    for kind in (QEvent.Type.ShortcutOverride, QEvent.Type.KeyPress):
        event = QKeyEvent(kind, key, modifiers)
        if kind == QEvent.Type.ShortcutOverride:
            event.ignore()  # as Qt sends it: accepting it keeps the key from the window's shortcuts
        QApplication.sendEvent(widget, event)
        assert event.isAccepted()


@pytest.mark.parametrize("key, modifiers", [(Qt.Key.Key_G, Qt.KeyboardModifier.NoModifier),
                                            (Qt.Key.Key_Escape, Qt.KeyboardModifier.NoModifier),
                                            (Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)])
def test_keys_put_the_letters_back(view, key, modifiers):
    overlay = _start(view, _load(view, make_pdf()))
    _run(overlay, 1.5)
    _press(overlay, key, modifiers)
    assert overlay.state == "back"
    overlay.drop_again()
    assert overlay.state == "shiver"
    overlay.end()


def test_window_moves_shake_and_resizing_moves_the_floor(view):
    overlay = _start(view, _load(view, make_pdf()))
    _run(overlay, 5)
    page = overlay._pages[0]
    still = page.pile.now
    view.window().move(view.window().pos() + QPoint(40, 0))
    QApplication.processEvents()
    _run(overlay, 0.2)
    assert page.pile.now != still
    floor = page.pile.floor
    view.resize(700, 250)
    QApplication.processEvents()
    assert page.pile.floor < floor
    overlay.end()


def test_nothing_to_drop(view):
    empty = pymupdf.open()
    empty.new_page()
    assert gravity.start(view, _load(view, empty.tobytes())) is None


def test_two_thousand_letters_are_quick_enough(view):
    """60 pictures a second leave 16 ms; the limit is generous because test computers are busy."""
    line = "the quick brown fox jumps over the lazy dog and runs away from it at once "
    doc = pymupdf.open()
    page = doc.new_page(width=600, height=460)
    for i in range(36):
        page.insert_text((20, 20 + i * 12), line, fontsize=11)
    view.resize(1000, 720)
    overlay = _start(view, _load(view, doc.tobytes()))
    assert sum(len(p.keys) for p in overlay._pages) > 1900
    _run(overlay, 1.0)
    times = []
    for _ in range(90):
        overlay._clock.ms += 17
        started = time.perf_counter()
        overlay._tick()
        times.append((time.perf_counter() - started) * 1000)
    overlay.end()
    print(f"median {sorted(times)[45]:.1f} ms, slowest tenth {sorted(times)[81]:.1f} ms")
    assert sorted(times)[45] < 40
