"""Invisible ink: page private data that only Leafpen shows."""
import base64
import json
import unicodedata
import zlib

import pymupdf
import pytest

from leafpen.core import invisible_ink
from leafpen.core.document import PdfDocument, PdfError
from leafpen.core.invisible_ink import InkStroke, InkText

from .conftest import make_pdf

SECRET = "GIZLI-hazine-çukurda"
STROKE = InkStroke([(50.0, 100.0), (90.0, 120.0), (130.0, 100.0)], 3.0)
TEXT = InkText(60.0, 150.0, f"{SECRET}\nikinci satır", 14.0, 0.0)
PASSWORD = "şifre-Ğ1"


def blank(pages=1, rotation=0, cropbox=None):
    return PdfDocument(make_pdf(pages=pages, rotation=rotation, cropbox=cropbox))


def same(a, b, tol=0.02):
    assert type(a) is type(b), (a, b)
    if isinstance(a, InkStroke):
        assert a.width == pytest.approx(b.width, abs=tol) and len(a.points) == len(b.points)
        for p, q in zip(a.points, b.points):
            assert p == pytest.approx(q, abs=tol)
    else:
        assert a.text == b.text
        assert (a.x, a.y, a.size) == pytest.approx((b.x, b.y, b.size), abs=tol)
        assert (a.angle - b.angle + 180) % 360 - 180 == pytest.approx(0, abs=tol)


def items_are(doc, pno, expected, password=None, closed=0):
    items, locked = doc.ink_items(pno, password)
    assert locked == closed and len(items) == len(expected), (items, locked)
    for got, want in zip(items, expected):
        same(got, want)


def all_bytes(data: bytes, password=None) -> bytes:
    """The raw file plus every decompressed stream and object."""
    doc = pymupdf.open("pdf", data)
    if doc.needs_pass:
        doc.authenticate(password)
    parts = [data]
    for xref in range(1, doc.xref_length()):
        parts.append(doc.xref_object(xref).encode("utf-8", "replace"))
        if doc.xref_is_stream(xref):
            parts.append(doc.xref_stream(xref))
    return b"".join(parts)


def saved(doc, tmp_path, name="ink.pdf") -> bytes:
    path = tmp_path / name
    doc.save(str(path))
    return path.read_bytes()


# ---- round trips --------------------------------------------------------------

def test_open_round_trip_save_reopen(tmp_path):
    doc = blank()
    doc.add_ink_items(0, [STROKE, TEXT])
    items_are(doc, 0, [STROKE, TEXT])
    assert doc.ink_pages() == [0]
    again = PdfDocument(saved(doc, tmp_path))
    items_are(again, 0, [STROKE, TEXT])
    assert again.ink_pages() == [0]


def test_locked_round_trip_and_wrong_password(tmp_path):
    doc = blank(2)
    doc.add_ink_items(0, [TEXT], PASSWORD)
    doc.add_ink_items(1, [STROKE], PASSWORD)
    doc.add_ink_items(0, [STROKE], PASSWORD)  # merged into the same blob
    data = saved(doc, tmp_path)
    assert SECRET.encode() not in all_bytes(data)
    again = PdfDocument(data)
    assert again.ink_pages() == [0, 1]
    items_are(again, 0, [], closed=1)
    items_are(again, 0, [], "wrong", closed=1)
    items_are(again, 0, [TEXT, STROKE], PASSWORD)
    assert again.ink_password_opens(PASSWORD)
    assert not again.ink_password_opens("wrong") and not again.ink_password_opens("")
    salts = {invisible_ink.read_page(again._doc, p).locked[0].salt for p in (0, 1)}
    assert len(salts) == 1  # one derivation for the whole document


def test_password_is_nfc_normalised():
    doc = blank()
    doc.add_ink_items(0, [TEXT], unicodedata.normalize("NFD", PASSWORD))
    items_are(doc, 0, [TEXT], unicodedata.normalize("NFC", PASSWORD))


def test_every_encryption_uses_a_new_nonce():
    doc = blank()
    doc.add_ink_items(0, [TEXT], PASSWORD)
    first = invisible_ink.read_page(doc._doc, 0).locked[0]
    doc.add_ink_items(0, [STROKE], PASSWORD)
    second = invisible_ink.read_page(doc._doc, 0).locked[0]
    assert first.salt == second.salt and first.nonce != second.nonce


def test_two_passwords_on_one_page_and_remove_item():
    doc = blank()
    other = InkText(10, 20, "başka", 10)
    doc.add_ink_items(0, [STROKE])
    doc.add_ink_items(0, [TEXT], "a")
    doc.add_ink_items(0, [other], "b")
    items_are(doc, 0, [STROKE], closed=2)
    items_are(doc, 0, [STROKE, TEXT], "a", closed=1)
    items_are(doc, 0, [STROKE, other], "b", closed=1)
    doc.remove_ink_item(0, 1, "a")  # the only item of that blob
    items_are(doc, 0, [STROKE], "a", closed=1)
    doc.remove_ink_item(0, 0, "b")  # the open one
    items_are(doc, 0, [other], "b")
    with pytest.raises(IndexError):
        doc.remove_ink_item(0, 5, "b")
    with pytest.raises(IndexError):
        doc.remove_ink_item(0, 0)  # closed items cannot be removed one by one
    doc.remove_ink_item(0, 0, "b")
    assert doc.ink_pages() == []


def test_adding_nothing_is_no_edit():
    doc = blank()
    doc.add_ink_items(0, [])
    doc.add_ink_items(0, [InkText(1, 1, " \x00 ", 10), InkStroke([], 2)])
    assert not doc.dirty and doc.ink_pages() == []


def test_control_characters_are_stripped():
    doc = blank()
    doc.add_ink_items(0, [InkText(10, 10, "a\x00b\tc\r\nd\x7f\ud800", 10)])
    assert doc.ink_items(0)[0][0].text == "abc\nd"


def test_undo_redo():
    doc = blank()
    doc.add_ink_items(0, [STROKE])
    doc.add_ink_items(0, [TEXT], PASSWORD)
    doc.undo()
    items_are(doc, 0, [STROKE], PASSWORD)
    doc.undo()
    assert doc.ink_pages() == [] and not doc.dirty
    doc.redo()
    doc.redo()
    assert doc.ink_pages() == [0]
    items_are(doc, 0, [STROKE, TEXT], PASSWORD)


# ---- pages and geometry -------------------------------------------------------

def test_move_and_delete_pages(tmp_path):
    doc = blank(3)
    doc.add_ink_items(0, [STROKE])
    doc.add_ink_items(1, [TEXT], PASSWORD)
    doc.move_pages([0], 3)
    assert doc.ink_pages() == [0, 2]
    items_are(doc, 2, [STROKE])
    items_are(doc, 0, [TEXT], PASSWORD)
    doc.delete_pages([0])
    assert doc.ink_pages() == [1]
    again = PdfDocument(saved(doc, tmp_path))
    items_are(again, 1, [STROKE])


def turned(item, size):
    """Where a display-space item goes when the page (old size `size`) turns 90 degrees clockwise."""
    _, h = size
    if isinstance(item, InkStroke):
        return InkStroke([(h - y, x) for x, y in item.points], item.width)
    return InkText(h - item.y, item.x, item.text, item.size, (item.angle + 90) % 360)


@pytest.mark.parametrize("password", [None, PASSWORD])
@pytest.mark.parametrize("cropbox", [None, (30, 20, 370, 280)])
@pytest.mark.parametrize("rotation", [0, 90, 180, 270])
def test_written_upright_and_turns_with_the_page(rotation, cropbox, password):
    doc = blank(rotation=rotation, cropbox=cropbox)
    written = [STROKE, InkText(60, 150, "üst", 14, 0), InkText(60, 180, "eğik", 14, 30)]
    doc.add_ink_items(0, written, password)
    items_are(doc, 0, written, password)  # upright for the viewer on a rotated page too
    expected = written
    for _ in range(4):
        expected = [turned(i, doc.page_size(0)) for i in expected]
        doc.rotate_pages([0], 90)
        items_are(doc, 0, expected, password)


def test_stored_relative_to_mediabox():
    doc = blank(rotation=90)
    doc.add_ink_items(0, [InkText(100, 50, "x", 10, 0)])
    item = invisible_ink.read_page(doc._doc, 0).items[0]
    assert (item.x, item.y, item.angle) == pytest.approx((50, 200, 270))


@pytest.mark.parametrize("rotation", [0, 90])
def test_crop_keeps_ink_in_place(rotation):
    doc = blank(rotation=rotation)
    doc.add_ink_items(0, [STROKE, TEXT])
    doc.crop_pages([0], pymupdf.Rect(20, 30, 250, 250))

    def shifted(item):
        if isinstance(item, InkStroke):
            return InkStroke([(x - 20, y - 30) for x, y in item.points], item.width)
        return InkText(item.x - 20, item.y - 30, item.text, item.size, item.angle)

    items_are(doc, 0, [shifted(STROKE), shifted(TEXT)])
    doc.reset_crop([0])
    items_are(doc, 0, [STROKE, TEXT])


def test_offset_mediabox():
    raw = pymupdf.open()
    page = raw.new_page(width=400, height=300)
    page.set_mediabox(pymupdf.Rect(100, 50, 500, 350))
    doc = PdfDocument(raw.tobytes())
    doc.add_ink_items(0, [STROKE])
    items_are(doc, 0, [STROKE])
    doc._doc[0].set_cropbox(pymupdf.Rect(130, 30, 450, 250))
    items_are(doc, 0, [InkStroke([(x - 30, y - 30) for x, y in STROKE.points], STROKE.width)])


# ---- invisible to everything else ----------------------------------------------

def test_invisible_to_rendering_and_text():
    doc = blank()
    page = doc._doc[0]
    before = (doc.render(0, 2).samples, page.get_text(), list(page.annots()), page.get_drawings())
    doc.add_ink_items(0, [STROKE, TEXT])
    doc.add_ink_items(0, [TEXT], PASSWORD)
    page = doc._doc[0]
    assert (doc.render(0, 2).samples, page.get_text(), list(page.annots()), page.get_drawings()) == before


def test_encrypted_documents(tmp_path):
    data = blank().protected_bytes("open", set())
    doc = PdfDocument(data, password="open")
    doc.add_ink_items(0, [TEXT])
    doc.add_ink_items(0, [STROKE], PASSWORD)
    out = saved(doc, tmp_path)
    assert SECRET.encode() not in out
    again = PdfDocument(out, password="open")
    assert again.is_encrypted
    items_are(again, 0, [TEXT, STROKE], PASSWORD)
    again.rotate_pages([0], 90)  # snapshot and restore of an encrypted document
    again.undo()
    items_are(again, 0, [TEXT, STROKE], PASSWORD)
    # A fresh document for each copy: writing with another encryption disturbs an open PyMuPDF document.
    for make, pw in ((lambda d: d.protected_bytes("new", set()), "new"), (lambda d: d.plain_bytes(), None),
                     (lambda d: d.compressed_bytes(), "open")):
        items_are(PdfDocument(make(PdfDocument(out, password="open")), password=pw), 0, [TEXT, STROKE], PASSWORD)


@pytest.mark.parametrize("password", [None, PASSWORD])
def test_compression_keeps_or_drops(password):
    doc = blank(2)
    doc.add_ink_items(1, [STROKE, TEXT], password)
    kept = PdfDocument(doc.compressed_bytes("low"))
    items_are(kept, 1, [STROKE, TEXT], password)
    dropped = doc.compressed_bytes("low", keep_ink=False)
    assert PdfDocument(dropped).ink_pages() == []
    assert SECRET.encode() not in all_bytes(dropped) and b'"locked"' not in all_bytes(dropped)
    assert doc.ink_pages() == [1]  # the open document is untouched


def test_extract_split_and_insert_drop_ink(tmp_path):
    doc = blank(2)
    doc.add_ink_items(0, [TEXT])
    doc.extract_pages([0], str(tmp_path / "x.pdf"))
    paths = doc.split([[0], [1]], str(tmp_path / "part"))
    for path in [str(tmp_path / "x.pdf"), *paths]:
        with open(path, "rb") as f:
            data = f.read()
        assert PdfDocument(data).ink_pages() == [] and SECRET.encode() not in all_bytes(data)
    saved(doc, tmp_path, "src.pdf")
    target = blank()
    target.insert_pdf(str(tmp_path / "src.pdf"), 1)
    assert target.ink_pages() == []


# ---- removal and redaction ----------------------------------------------------

def test_remove_all_leaves_nothing(tmp_path):
    doc = blank(3)
    doc.add_ink_items(0, [TEXT])
    doc.add_ink_items(2, [TEXT], PASSWORD)
    data = saved(doc, tmp_path, "with.pdf")
    assert SECRET.encode() in all_bytes(data)
    doc = PdfDocument(data)
    assert doc.remove_all_ink([1]) == 0 and not doc.dirty
    assert doc.remove_all_ink() == 2
    assert doc.ink_pages() == [] and doc.remove_all_ink() == 0
    data = saved(doc, tmp_path)
    everything = all_bytes(data)
    for needle in (SECRET.encode(), b'"locked"', b"Leafpen<", b"PieceInfo<"):
        assert needle not in everything, needle
    doc.undo()
    assert doc.ink_pages() == [0, 2] and not doc.can_undo()


def test_other_applications_piece_info_is_untouched():
    raw = pymupdf.open("pdf", make_pdf(2))
    shared = raw.get_new_xref()
    raw.update_object(shared, "<</Other<</LastModified(D:2001)/Private(keep \\(me\\))>>>>")
    raw.xref_set_key(raw.page_xref(0), "PieceInfo", f"{shared} 0 R")  # indirect and shared
    raw.xref_set_key(raw.page_xref(1), "PieceInfo", f"{shared} 0 R")
    raw.xref_set_key(raw.page_xref(0), "LastModified", "(D:2001)")
    doc = PdfDocument(raw.tobytes())

    def others(pno):
        d, x = doc._doc, doc._doc.page_xref(pno)
        return d.xref_get_key(x, "PieceInfo/Other/Private"), d.xref_get_key(x, "LastModified")

    before = others(0), others(1)
    doc.add_ink_items(0, [TEXT])
    assert (others(0), others(1)) == before and doc.ink_pages() == [0]
    doc.remove_all_ink()
    assert (others(0), others(1)) == before and doc.ink_pages() == []


def test_identical_pages_do_not_share_later_changes(tmp_path):
    doc = blank(2)
    doc.add_ink_items(0, [STROKE])
    doc.add_ink_items(1, [STROKE])
    doc = PdfDocument(saved(doc, tmp_path))
    doc.add_ink_items(0, [TEXT])
    items_are(doc, 0, [STROKE, TEXT])
    items_are(doc, 1, [STROKE])


def test_redaction_removes_ink_on_marked_pages(tmp_path):
    doc = blank(3)
    doc.add_ink_items(0, [TEXT])
    doc.add_ink_items(1, [STROKE])
    doc.add_ink_items(2, [TEXT], PASSWORD)
    assert not doc.redaction_removes_ink()
    doc.mark_redactions([(0, pymupdf.Rect(0, 0, 10, 10)), (2, pymupdf.Rect(0, 0, 10, 10))])
    assert doc.redaction_removes_ink()
    doc.apply_redactions()
    assert doc.ink_pages() == [1] and not doc.redaction_removes_ink()
    assert SECRET.encode() not in all_bytes(saved(doc, tmp_path))
    doc.undo()
    assert doc.ink_pages() == [0, 1, 2]


# ---- hostile data ---------------------------------------------------------------

def planted(payload: bytes, filt: str | None = "/FlateDecode", compress=True, extra=None) -> PdfDocument:
    """A file whose first page has `payload` as its private stream."""
    raw = pymupdf.open("pdf", make_pdf())
    xref = raw.get_new_xref()
    raw.update_object(xref, "<<>>")
    raw.update_stream(xref, zlib.compress(payload) if compress else payload, new=True, compress=False)
    raw.xref_set_key(xref, "Filter", filt or "null")
    for key, value in (extra or {}).items():
        raw.xref_set_key(xref, key, value)
    raw.xref_set_key(raw.page_xref(0), "PieceInfo", f"<</Leafpen<</Private {xref} 0 R>>>>")
    return PdfDocument(raw.tobytes())


def payload(items=(), locked=()) -> bytes:
    return json.dumps({"v": 1, "items": list(items), "locked": list(locked)}).encode()


GOOD = {"t": "t", "x": 1, "y": 2, "text": "iyi", "s": 10}
B64 = lambda n: base64.b64encode(bytes(n)).decode()  # noqa: E731


def assert_nothing(doc):
    assert doc.ink_items(0, "x") == ([], 0)
    assert doc.ink_pages() == [] and not doc.ink_password_opens("x")


@pytest.mark.parametrize("data", [
    b"", b"\xff\xfe\x00", b"{", b"null", b"[]", b"5", b'"v"', b"{}", b'{"v":2,"items":[]}', b'{"v":true}',
    b'{"v":1,"items":5,"locked":"x"}', b'{"v":1,"items":{"a":1}}',
    b"[" * 200000 + b"]" * 200000, b'{"v":1,"items":' + b"[" * 100000 + b"]" * 100000 + b"}",
    b'{"v":1,"items":[' + b"9" * 6000 + b"]}",
], ids=lambda d: repr(d[:40]))
def test_garbage_json(data):
    assert_nothing(planted(data))


@pytest.mark.parametrize("bad", [
    None, 5, "s", [], {}, {"t": "q"}, {"t": "s"}, {"t": "s", "w": 1, "p": []}, {"t": "s", "w": 1, "p": [1]},
    {"t": "s", "w": 1, "p": "12"}, {"t": "s", "w": "1", "p": [1, 2]}, {"t": "s", "w": True, "p": [1, 2]},
    {"t": "s", "w": 1, "p": [1, float("nan")]}, {"t": "s", "w": 1, "p": [float("inf"), 2]},
    {"t": "s", "w": 1, "p": [1, 10**400]}, {"t": "s", "w": 1, "p": [1, 20001]},
    {"t": "s", "w": 1, "p": [[1], [2]]}, {"t": "s", "w": 1, "p": [0] * (2 * invisible_ink.MAX_POINTS + 2)},
    {**GOOD, "x": None}, {**GOOD, "text": 5}, {**GOOD, "text": "x" * 2001}, {**GOOD, "s": float("nan")},
    {**GOOD, "a": "up"}, {**GOOD, "text": "\u0001"},
])
def test_invalid_items_are_dropped_valid_ones_kept(bad):
    items = planted(payload([bad, GOOD])).ink_items(0)[0]
    assert [i.text for i in items] == ["iyi"]


def test_limits_and_clamps_when_reading():
    doc = planted(payload([GOOD] * 500, [{"salt": B64(16), "nonce": B64(12), "data": B64(40)}] * 20))
    items, closed = doc.ink_items(0)
    assert len(items) == 400 and closed == 8
    stroke = {"t": "s", "w": 1e9, "p": [0, 0] * 15000}
    items = planted(payload([stroke] * 5)).ink_items(0)[0]
    assert len(items) == 2 and items[0].width == 200


@pytest.mark.parametrize("blob", [
    None, 5, {}, {"salt": 1, "nonce": 2, "data": 3}, {"salt": "!!", "nonce": B64(12), "data": B64(40)},
    {"salt": B64(8), "nonce": B64(12), "data": B64(40)}, {"salt": B64(16), "nonce": B64(8), "data": B64(40)},
    {"salt": B64(16), "nonce": B64(12), "data": B64(3)},
])
def test_invalid_blobs_are_dropped(blob):
    assert_nothing(planted(payload(locked=[blob])))


def test_cost_parameters_in_the_file_are_ignored():
    doc = blank()
    doc.add_ink_items(0, [TEXT], "x")
    blob = invisible_ink.read_page(doc._doc, 0).locked[0]
    raw = {k: base64.b64encode(getattr(blob, k)).decode() for k in ("salt", "nonce", "data")}
    hostile = planted(payload(locked=[{**raw, "n": 2**30, "r": 1000, "p": 1000}]))
    items_are(hostile, 0, [TEXT], "x")


@pytest.mark.parametrize("make", [
    lambda: planted(b'{"v":1,"items":[' + b" " * (64 << 20) + b"]}"),  # decompression bomb
    lambda: planted(payload([GOOD]) + b" " * (2 << 20), filt=None, compress=False),  # raw too large
    lambda: planted(payload([GOOD]), filt="/ASCIIHexDecode", compress=False),
    lambda: planted(payload([GOOD]), filt="[/FlateDecode /FlateDecode]"),
    lambda: planted(payload([GOOD]), extra={"DecodeParms": "<</Predictor 12>>"}),
    lambda: planted(b"not zlib", compress=False),
    lambda: planted(zlib.compress(payload([GOOD]))[:-8], compress=False),  # truncated
])
def test_hostile_streams(make):
    assert_nothing(make())


def test_unfiltered_and_array_filter_are_accepted():
    assert planted(payload([GOOD]), filt=None, compress=False).ink_pages() == [0]
    assert planted(payload([GOOD]), filt="[/FlateDecode]").ink_pages() == [0]


@pytest.mark.parametrize("piece", [
    "5", "[1 2]", "(text)", "/Name", "99999 0 R", "<<>>", "<</Leafpen 5>>", "<</Leafpen 99999 0 R>>",
    "<</Leafpen<</Private 99999 0 R>>>>", "<</Leafpen<</Private 0 0 R>>>>", "<</Leafpen<</Private(x)>>>>",
    "<</Leafpen<</Private PAGE 0 R>>>>", "<</Leafpen<</Private FONT 0 R>>>>", "<</Leafpen PAGE 0 R>>",
    "PAGE 0 R", "<</Leafpen[1]>>",
])
def test_hostile_structure(piece):
    raw = pymupdf.open("pdf", make_pdf())
    page = raw.page_xref(0)
    font = raw[0].get_fonts()[0][0]
    raw.xref_set_key(page, "PieceInfo", piece.replace("PAGE", str(page)).replace("FONT", str(font)))
    doc = PdfDocument(raw.tobytes())
    assert_nothing(doc)
    doc.remove_all_ink()
    doc.add_ink_items(0, [STROKE])  # still writable, without damaging what it pointed at
    items_are(doc, 0, [STROKE])
    assert "Birinci" in doc._doc[0].get_text()


# ---- limits when writing --------------------------------------------------------

@pytest.mark.parametrize("password", [None, "x"])
@pytest.mark.parametrize("items", [
    [TEXT] * 401,
    [InkStroke([(1, 1)] * 20001, 1)] * 2,
    [InkText(1, 1, "x" * 2001, 10)],
])
def test_too_much_ink(items, password):
    doc = blank()
    with pytest.raises(PdfError):
        doc.add_ink_items(0, items, password)
    assert not doc.dirty and doc.ink_pages() == []


def test_limit_counts_what_is_already_there():
    doc = blank()
    doc.add_ink_items(0, [STROKE] * 300)
    doc.add_ink_items(0, [STROKE] * 100, "x")
    with pytest.raises(PdfError):
        doc.add_ink_items(0, [STROKE], "x")
    with pytest.raises(PdfError):
        doc.add_ink_items(0, [STROKE] * 101)


def test_too_many_passwords_and_bytes():
    doc = blank()
    for n in range(8):
        doc.add_ink_items(0, [STROKE], str(n))
    with pytest.raises(PdfError):
        doc.add_ink_items(0, [STROKE], "nine")
    assert doc.ink_items(0)[1] == 8
    big = [InkText(1, 1, "".join(chr(0x4E00 + (i * 7919 + j * 31) % 20000) for j in range(2000)), 10)
           for i in range(400)]
    with pytest.raises(PdfError):
        blank().add_ink_items(0, big)


def test_ink_pages_is_quick_and_cached():
    raw = pymupdf.open()
    for _ in range(2000):
        raw.new_page()
    doc = PdfDocument(raw.tobytes())
    start = __import__("time").perf_counter()
    assert doc.ink_pages() == []
    assert __import__("time").perf_counter() - start < 1.0
    doc.add_ink_items(1999, [STROKE])
    assert doc.ink_pages() == [1999]
