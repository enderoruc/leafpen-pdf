"""Sticker annotations, the sticker picker and saved stamps."""
import os

import pymupdf
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QWidget  # noqa: E402

from leafpen.core import stickers  # noqa: E402
from leafpen.core.document import PdfDocument  # noqa: E402

from .conftest import make_pdf  # noqa: E402

CROP = (50, 40, 350, 260)
BOX = pymupdf.Rect(40, 50, 120, 130)


def close(a, b, tol=1.0):
    return all(abs(x - y) <= tol for x, y in zip(a, b))


def blank(rotation=0, cropbox=None):
    return PdfDocument(make_pdf(rotation=rotation, cropbox=cropbox, text_lines=()))


def looks_like(doc, rect, name, opacity=1.0):
    """The page shows the sticker upright in `rect`: sampled pixels match its own picture."""
    page = doc.render(0, 1)
    side = round(rect.width)
    art = pymupdf.Pixmap(stickers.render_png(name, side))
    total = bad = 0
    for i in range(3, side - 3, 4):
        for j in range(3, side - 3, 4):
            *rgb, alpha = art.pixel(i, j)
            if alpha != 255:
                continue
            want = [c * opacity + 255 * (1 - opacity) for c in rgb]
            got = page.pixel(round(rect.x0) + i, round(rect.y0) + j)
            total += 1
            bad += any(abs(a - b) > 45 for a, b in zip(got, want))
    return total > 20 and bad / total < 0.08  # edges between colors differ a little


def only_sticker(doc):
    page = doc._doc[0]  # keep a reference: annotations only weakly reference their page
    (annot,) = list(page.annots())
    r = annot.rect * page.rotation_matrix
    return doc.object_at(0, (r.x0 + r.x1) / 2, (r.y0 + r.y1) / 2)


def test_every_sticker_renders_with_a_label():
    assert 12 <= len(stickers.STICKERS) <= 16
    assert list(stickers.labels()) == list(stickers.STICKERS)
    for name in stickers.STICKERS:
        pix = pymupdf.Pixmap(stickers.render_png(name, 64))
        assert (pix.width, pix.height, pix.alpha) == (64, 64, 1)
        assert pix.pixel(0, 0)[3] == 0 and pix.pixel(32, 32)[3] == 255, name


@pytest.mark.parametrize("cropbox", [None, CROP])
@pytest.mark.parametrize("rotation", [0, 90, 180, 270])
def test_sticker_is_upright_and_survives_save(tmp_path, rotation, cropbox):
    doc = blank(rotation, cropbox)
    doc.add_sticker(0, BOX, "thumbs_up")  # not symmetric, so a wrong rotation would show
    assert looks_like(doc, BOX, "thumbs_up")
    path = str(tmp_path / "s.pdf")
    doc.save(path)
    doc = PdfDocument.open(path)
    obj = only_sticker(doc)
    assert obj.sticker == "thumbs_up" and obj.subtype == "Stamp" and obj.movable and obj.resizable
    assert obj.stroke is None and close(obj.rect, BOX)
    assert looks_like(doc, BOX, "thumbs_up")


@pytest.mark.parametrize("rotation", [0, 90])
def test_move_resize_opacity_delete_undo(rotation):
    doc = blank(rotation)
    doc.add_sticker(0, pymupdf.Rect(20, 20, 140, 100), "flag")  # fitted: 80 square, centred
    obj = only_sticker(doc)
    assert close(obj.rect, pymupdf.Rect(40, 20, 120, 100))

    doc.transform_object(obj, obj.rect + (100, 50, 100, 50))
    obj = only_sticker(doc)
    assert close(obj.rect, pymupdf.Rect(140, 70, 220, 150)) and looks_like(doc, obj.rect, "flag")

    doc.style_object(obj, opacity=0.5)
    obj = only_sticker(doc)
    assert abs(obj.opacity - 0.5) < 0.01 and looks_like(doc, obj.rect, "flag", 0.5)

    doc.transform_object(obj, pymupdf.Rect(140, 70, 300, 200))  # corner drag: square, top-left fixed
    obj = only_sticker(doc)
    assert obj.sticker == "flag" and close(obj.rect, pymupdf.Rect(140, 70, 270, 200))
    assert abs(obj.opacity - 0.5) < 0.01 and looks_like(doc, obj.rect, "flag", 0.5)

    doc.delete_object(obj)
    assert not list(doc._doc[0].annots())
    doc.undo()
    assert only_sticker(doc).sticker == "flag"
    doc.undo()
    assert close(only_sticker(doc).rect, pymupdf.Rect(140, 70, 220, 150))
    doc.redo()
    assert close(only_sticker(doc).rect, pymupdf.Rect(140, 70, 270, 200))
    assert doc.delete_annot_at(0, 200, 130) and not list(doc._doc[0].annots())  # the eraser


@pytest.mark.parametrize("target, expected", [
    ((100, 100, 220, 180), (100, 80, 220, 200)),  # right handle
    ((100, 100, 180, 140), (120, 100, 160, 140)),  # bottom handle
    ((60, 60, 180, 180), (60, 60, 180, 180)),  # top-left handle
])
def test_resize_stays_square(target, expected):
    doc = blank()
    doc.add_sticker(0, pymupdf.Rect(100, 100, 180, 180), "star")
    doc.transform_object(only_sticker(doc), pymupdf.Rect(target))
    assert close(only_sticker(doc).rect, pymupdf.Rect(expected))


def test_colors_and_text_leave_a_sticker_alone():
    doc = blank()
    doc.add_sticker(0, BOX, "heart")
    obj = only_sticker(doc)
    revision = doc.revision
    doc.style_object(obj, stroke=(0, 0, 1), fill=(0, 1, 0), width=3)
    doc.set_stamp_text(obj, "METIN", (0, 0, 0))
    assert doc.revision == revision
    doc.style_object(obj, stroke=(0, 0, 1), opacity=0.8)
    assert only_sticker(doc).sticker == "heart" and looks_like(doc, BOX, "heart", 0.8)


@pytest.mark.parametrize("level", ["high", "medium", "low"])
def test_compressed_copy_keeps_stickers_and_stamps(level):
    doc = blank()
    doc.add_sticker(0, BOX, "smiley")
    doc.add_stamp(0, pymupdf.Rect(20, 150, 180, 200), "TASLAK")
    small = PdfDocument(doc.compressed_bytes(level))
    assert looks_like(small, BOX, "smiley")
    before, after = doc.render(0, 2), small.render(0, 2)
    assert before.samples == after.samples


@pytest.mark.parametrize("value", [pymupdf.get_pdf_str("../nope <x>"), "/Other", "42", "[1 2]"])
def test_unknown_sticker_name_is_harmless(value):
    doc = blank()
    doc.add_sticker(0, BOX, "star")
    doc._doc.xref_set_key(only_sticker(doc).xref, "LeafpenSticker", value)
    obj = only_sticker(doc)
    assert obj.sticker is not None and obj.movable
    doc.style_object(obj, stroke=(1, 0, 0), opacity=0.7)
    doc.set_stamp_text(only_sticker(doc), "X")
    doc.transform_object(only_sticker(doc), BOX + (20, 20, 60, 60))
    obj = only_sticker(doc)
    assert obj.sticker is not None and close(obj.rect, pymupdf.Rect(60, 70, 180, 190))
    assert looks_like(doc, obj.rect, "star", 0.7)  # the old picture, scaled
    doc.delete_object(obj)


def test_add_sticker_rejects_unknown_names():
    doc = blank()
    with pytest.raises(ValueError):
        doc.add_sticker(0, BOX, "nope")
    assert not doc.can_undo()


def test_text_stamps_are_unchanged():
    doc = blank()
    doc.add_stamp(0, pymupdf.Rect(20, 150, 180, 200), "TASLAK")
    obj = doc.object_at(0, 100, 175)
    assert obj.sticker is None and obj.stroke is not None
    doc.set_stamp_text(obj, "ONAY")
    assert doc.object_text(doc.object_at(0, 100, 175)) == "ONAY"


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


def test_picker_click_and_keyboard(app):
    from leafpen.ui.sticker_picker import StickerPicker
    anchor = QWidget()
    anchor.show()
    picker = StickerPicker(anchor)
    got = []
    picker.picked.connect(got.append)
    names = list(stickers.STICKERS)
    assert [b.accessibleName() for b in picker.buttons] == list(stickers.labels().values())

    picker.popup_below(anchor)
    picker.buttons[1].click()
    assert got == [names[1]] and not picker.isVisible()

    picker.popup_below(anchor)
    QTest.keyClick(picker.buttons[0], Qt.Key.Key_Right)
    QTest.keyClick(picker.buttons[1], Qt.Key.Key_Down)
    QTest.keyClick(picker.buttons[6], Qt.Key.Key_Return)
    assert got[-1] == names[6] and not picker.isVisible()

    picker.popup_below(anchor)
    QTest.keyClick(picker.buttons[0], Qt.Key.Key_Escape)
    assert not picker.isVisible() and len(got) == 2
    anchor.close()


def test_stamp_dialog_saved_stamps(app):
    from PySide6.QtGui import QColor
    from leafpen.ui.dialogs import StampDialog
    given = [("OKUNDU", "#0000ff"), ("", "#000000"), ("BOZUK", "nope"), ("OKUNDU", "#0000ff"), "junk"]
    dlg = StampDialog(None, "ONAY", QColor("#c81e1e"), given)
    assert dlg.saved == [("OKUNDU", "#0000ff")]
    assert not dlg.preview.pixmap().isNull()

    dlg.save_button.click()
    dlg.save_button.click()  # no duplicates
    assert dlg.saved == [("OKUNDU", "#0000ff"), ("ONAY", "#c81e1e")]
    dlg.text.setCurrentText("   ")
    dlg.save_button.click()
    assert len(dlg.saved) == 2 and dlg.preview.pixmap().isNull()

    dlg.chips.itemClicked.emit(dlg.chips.item(0))  # apply
    assert dlg.text.currentText() == "OKUNDU" and dlg.color.color.name() == "#0000ff"

    dlg.chips.setCurrentRow(0)
    dlg.remove_button.click()
    assert dlg.saved == [("ONAY", "#c81e1e")] and dlg.chips.count() == 1

    for i in range(30):
        dlg.text.setCurrentText(f"D{i}")
        dlg.save_button.click()
    assert len(dlg.saved) == 20 and not dlg.save_button.isEnabled()
    assert StampDialog(None, "A", QColor("red")).saved == []
