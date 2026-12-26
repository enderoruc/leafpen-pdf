"""Presentation navigation and input, and the leaf celebration."""
import os
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QElapsedTimer, QEvent, QPoint, QPointF, Qt  # noqa: E402
from PySide6.QtGui import QKeyEvent, QWheelEvent  # noqa: E402
from PySide6.QtWidgets import QApplication, QWidget  # noqa: E402

from leafpen.core.document import PdfDocument  # noqa: E402
from leafpen.ui import celebration  # noqa: E402
from leafpen.ui.presentation import PresentationWindow  # noqa: E402

SAMPLE = Path(__file__).resolve().parents[1] / "samples" / "sample-en.pdf"


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def show(app):
    doc = PdfDocument.open(str(SAMPLE))
    while doc.page_count < 12:
        doc._doc.new_page()
    window = PresentationWindow(doc, 0)
    window.resize(800, 600)
    seen = []
    window.closed.connect(seen.append)
    window.seen = seen
    yield window
    window.close()


def press(window, key, text=""):
    window.keyPressEvent(QKeyEvent(QEvent.Type.KeyPress, key, Qt.KeyboardModifier.NoModifier, text))


def wheel(window, delta):
    window.wheelEvent(QWheelEvent(QPointF(10, 10), QPointF(10, 10), QPoint(), QPoint(0, delta),
                                  Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier,
                                  Qt.ScrollPhase.NoScrollPhase, False))


def test_keys_and_bounds(show):
    last = show.doc.page_count - 1
    press(show, Qt.Key.Key_Left)
    assert show.page == 0
    for key in (Qt.Key.Key_Right, Qt.Key.Key_Down, Qt.Key.Key_Space, Qt.Key.Key_PageDown, Qt.Key.Key_Return):
        press(show, key)
    assert show.page == 5
    for key in (Qt.Key.Key_Left, Qt.Key.Key_Up, Qt.Key.Key_Backspace, Qt.Key.Key_PageUp):
        press(show, key)
    assert show.page == 1
    press(show, Qt.Key.Key_End)
    assert show.page == last
    press(show, Qt.Key.Key_Right)
    assert show.page == last
    press(show, Qt.Key.Key_Home)
    assert show.page == 0


def test_digits_jump(show):
    press(show, Qt.Key.Key_1, "1")
    press(show, Qt.Key.Key_1, "1")
    assert show.page == 0
    press(show, Qt.Key.Key_Return)
    assert show.page == 10
    press(show, Qt.Key.Key_9, "9")
    press(show, Qt.Key.Key_9, "9")
    press(show, Qt.Key.Key_Enter)
    assert show.page == show.doc.page_count - 1
    press(show, Qt.Key.Key_3, "3")
    press(show, Qt.Key.Key_Left)  # any other key drops the number
    press(show, Qt.Key.Key_Return)
    assert show.page == show.doc.page_count - 1


def test_wheel_accumulates(show):
    for _ in range(7):
        wheel(show, -15)
    assert show.page == 0
    wheel(show, -15)
    assert show.page == 1
    wheel(show, -240)
    assert show.page == 3
    wheel(show, -60)
    wheel(show, 120)  # turning back drops the half notch
    assert show.page == 2


def test_black_screen_laser_and_painting(show):
    show.grab()
    press(show, Qt.Key.Key_B, "b")
    assert show.black
    assert show.grab().toImage().pixelColor(400, 300) == Qt.GlobalColor.black
    press(show, Qt.Key.Key_Right)
    assert not show.black
    press(show, Qt.Key.Key_L, "l")
    assert show.laser and show.cursor().shape() == Qt.CursorShape.BlankCursor
    show.grab()
    press(show, Qt.Key.Key_L, "l")
    assert not show.laser


@pytest.mark.parametrize("key", [Qt.Key.Key_Escape, Qt.Key.Key_F5, None])
def test_closed_once_and_timers_stop(show, key):
    press(show, Qt.Key.Key_Right)
    if key is None:
        show.close()
    else:
        press(show, key)
    show.close()
    assert show.seen == [1]
    assert not any(t.isActive() for t in (show._tick, show._idle, show._prerender, show._forget))


def wait(app, ms):
    clock = QElapsedTimer()
    clock.start()
    while clock.elapsed() < ms:
        app.processEvents()


def overlays(parent):
    return [w for w in parent.children() if isinstance(w, celebration._Leaves)]


def test_celebration_follows_resize_and_cleans_up(app, monkeypatch):
    monkeypatch.setattr(celebration, "animations_enabled", lambda: True)
    host = QWidget()
    host.resize(400, 300)
    host.show()
    leaves = celebration.celebrate(host)
    assert leaves.testAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
    host.resize(500, 350)
    wait(app, 50)
    assert leaves.size() == host.size()
    host.close()  # closed midway: it still finishes and goes away
    wait(app, int(celebration.DURATION * 1000) + 200)
    assert not overlays(host)
    celebration.celebrate(host)
    host.deleteLater()
    wait(app, 100)


def test_animations_off(app, monkeypatch):
    monkeypatch.setattr(celebration, "animations_enabled", lambda: False)
    host = QWidget()
    assert celebration.celebrate(host) is None
    assert not overlays(host)
