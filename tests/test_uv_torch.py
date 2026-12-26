"""The UV torch: light, glowing ink, and the tools to write and remove it."""
import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QPoint, Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QDialogButtonBox, QWidget  # noqa: E402

from leafpen.core.document import PdfDocument  # noqa: E402
from leafpen.core.invisible_ink import InkStroke, InkText  # noqa: E402
from leafpen.ui import uv_torch  # noqa: E402
from leafpen.ui.page_view import PageView  # noqa: E402

from .conftest import make_pdf  # noqa: E402

LEFT, NONE = Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier


@pytest.fixture
def torch():
    app = QApplication.instance() or QApplication([])
    view = PageView()
    view.resize(700, 500)
    view.show()
    view.set_document(PdfDocument(make_pdf()))
    app.processEvents()
    items = []
    overlay = uv_torch.TorchOverlay(view, lambda pno: items if pno == 0 else [], motion=False, seed=1)
    overlay.items = items
    overlay.log = []
    overlay.written.connect(lambda pno, item: overlay.log.append((pno, item)))
    overlay.erased.connect(lambda pno, index: overlay.log.append((pno, index)))
    overlay.show()
    yield overlay
    overlay.end()
    view.close()
    view.deleteLater()


def _on_page(torch, x, y) -> QPoint:
    page = torch.view._pages[0]
    return page.mapTo(torch.view.viewport(), QPoint(round(x * torch.view.zoom), round(y * torch.view.zoom)))


def _glow(torch, box) -> int:
    """Bright greenish pixels in a display rect of the page."""
    picture, dpr = torch.picture(), torch.devicePixelRatioF()
    a, b = _on_page(torch, *box[:2]) * dpr, _on_page(torch, *box[2:]) * dpr
    return sum(c.green() > 170 and c.green() > c.red() + 20
               for x in range(a.x(), b.x()) for y in range(a.y(), b.y()) for c in [picture.pixelColor(x, y)])


def test_ink_glows_only_in_the_light(torch):
    torch.items.append(InkText(60, 200, "secret", 24, 0))
    torch.refresh()
    box = (55, 170, 150, 215)
    QTest.mouseMove(torch, _on_page(torch, 380, 20))
    QTest.qWait(1800)  # the first glance and the afterglow are over
    dark = _glow(torch, box)
    for step in range(3):
        QTest.mouseMove(torch, _on_page(torch, 98 + step, 195))
        QTest.qWait(150)
    assert _glow(torch, box) > dark + 60


def test_write_draw_and_erase(torch):
    torch.set_tool(uv_torch.WRITE)
    QTest.mouseClick(torch, LEFT, NONE, _on_page(torch, 100, 150))
    QTest.keyClicks(torch, "gug")  # g and u are shortcuts elsewhere
    QTest.keyClick(torch, Qt.Key.Key_Backspace)
    QTest.keyClick(torch, Qt.Key.Key_Return)
    pno, text = torch.log.pop()
    assert pno == 0 and isinstance(text, InkText) and text.text == "gu"
    assert abs(text.x - 100) < 12 and abs(text.y - 150) < 24

    torch.set_tool(uv_torch.DRAW)
    QTest.mousePress(torch, LEFT, NONE, _on_page(torch, 200, 200))
    for i in range(1, 9):
        QTest.mouseMove(torch, _on_page(torch, 200 + i * 6, 200 + i * 3))
    QTest.mouseRelease(torch, LEFT, NONE, _on_page(torch, 250, 225))
    pno, stroke = torch.log.pop()
    assert isinstance(stroke, InkStroke) and len(stroke.points) >= 3
    assert abs(stroke.points[0][0] - 200) < 2 and abs(stroke.points[-1][0] - 250) < 4

    torch.items += [text, stroke]
    torch.refresh()
    torch.set_tool(uv_torch.ERASE)
    QTest.mouseClick(torch, LEFT, NONE, _on_page(torch, stroke.points[3][0], stroke.points[3][1]))
    assert torch.log == [(0, 1)]


def test_escape_first_ends_typing_then_the_torch(torch):
    torch.set_tool(uv_torch.WRITE)
    QTest.mouseClick(torch, LEFT, NONE, _on_page(torch, 100, 150))
    QTest.keyClick(torch, Qt.Key.Key_Escape)
    assert not torch.log and torch._closing is None
    ended = []
    torch.finished.connect(lambda: ended.append(True))
    QTest.keyClick(torch, Qt.Key.Key_Escape)
    QTest.qWait(700)
    assert ended == [True]


def test_ctrl_z_asks_for_undo(torch):
    asked = []
    torch.undoRequested.connect(lambda: asked.append(True))
    QTest.keyClick(torch, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
    assert asked == [True]


def test_bar_says_what_the_ink_is():
    QApplication.instance() or QApplication([])
    parent = QWidget()
    bar = uv_torch.TorchBar(parent)
    texts = []
    for protected, locked in ((False, False), (True, False), (True, True), (False, True)):
        bar.set_state(protected, locked)
        texts.append(bar.lock_btn.text())
    assert texts[0] == "Hidden, not secret" and "technical tools" in _tip(bar, False, False)
    assert texts[1] == "With password" and texts[2] == texts[3] == "Locked ink: unlock…"
    parent.deleteLater()


def _tip(bar, protected, locked):
    bar.set_state(protected, locked)
    return bar.lock_btn.toolTip()


def test_password_dialog():
    QApplication.instance() or QApplication([])
    new = uv_torch.InkPasswordDialog(None, False)
    ok = new.findChild(QDialogButtonBox).button(QDialogButtonBox.StandardButton.Ok)
    assert not ok.isEnabled()
    new.edit.setText("abc")
    new.again.setText("abd")
    assert not ok.isEnabled()
    new.again.setText("abc")
    assert ok.isEnabled() and new.password() == "abc"
    unlock = uv_torch.InkPasswordDialog(None, True, lambda p: p == "right")
    unlock.edit.setText("wrong")
    unlock.accept()
    assert unlock.result() == 0 and unlock.problem.text()
    unlock.edit.setText("right")
    unlock.accept()
    assert unlock.result() == 1
