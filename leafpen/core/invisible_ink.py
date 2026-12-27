"""Invisible ink: writing and drawings that only Leafpen shows, kept in a page's private data.

A page holds `/PieceInfo << /Leafpen << /LastModified (D:...) /Private N 0 R >> >>`, N being a Flate stream of
JSON. Items are stored in unrotated page space relative to the MediaBox top-left, so /Rotate and cropping do
not move them. MuPDF's `insert_pdf` drops page private data, so extracted, split and inserted pages carry no
invisible ink (moving, deleting other pages, saving, encrypting and compressing keep it).

Everything read from a file is untrusted: sizes are bounded and whatever does not fit the format is ignored.
Each size limit holds for the open items and for every locked blob separately when reading.
"""
from __future__ import annotations

import base64
import json
import math
import os
import unicodedata
import zlib
from collections import OrderedDict
from dataclasses import dataclass, field, replace

import pymupdf
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt

from ..i18n import tr


@dataclass
class InkStroke:
    points: list[tuple[float, float]]
    width: float


@dataclass
class InkText:
    x: float  # left end of the first baseline
    y: float
    text: str  # may contain "\n"
    size: float
    angle: float = 0.0  # degrees clockwise


Item = InkStroke | InkText


class InkError(ValueError):
    """The message is user-facing."""


@dataclass
class Blob:
    salt: bytes
    nonce: bytes
    data: bytes


@dataclass
class PageInk:
    """What a page stores: open items (in stored coordinates) and encrypted blobs."""
    items: list[Item] = field(default_factory=list)
    locked: list[Blob] = field(default_factory=list)


MAX_STREAM = 1 << 20  # bytes as stored
MAX_JSON = 4 << 20  # bytes after decompression
MAX_ITEMS = 400
MAX_POINTS = 40000
MAX_TEXT = 2000
MAX_LOCKED = 8
MAX_COORD = 20000.0
_WIDTHS = (0.1, 200.0)
_SIZES = (1.0, 1000.0)

# scrypt cost; fixed here and never read from a file, which could otherwise ask for any amount of memory.
_SCRYPT_N, _SCRYPT_R, _SCRYPT_P = 2**15, 8, 1
_SALT_LEN, _NONCE_LEN, _TAG_LEN = 16, 12, 16
_AAD = b"leafpen-ink-v1"
# A hostile file could name thousands of salts, each costing a derivation; real documents have a handful.
_MAX_SALTS = 64
_KEY_CACHE_SIZE = 128
_keys: OrderedDict[tuple[bytes, bytes], bytes] = OrderedDict()


def _too_much() -> InkError:
    return InkError(tr("There is too much invisible ink on this page."))


# ---- validation ----------------------------------------------------------------

def _number(value) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        value = float(value)
    except OverflowError:
        return None
    return value if math.isfinite(value) else None


def _coord(value) -> float | None:
    value = _number(value)
    return value if value is not None and abs(value) <= MAX_COORD else None


def _clamp(value, low_high: tuple[float, float]) -> float | None:
    value = _number(value)
    return None if value is None else min(max(value, low_high[0]), low_high[1])


def _clean_text(text: str) -> str:
    """Without control characters (except newlines) and lone surrogates, which cannot be encoded."""
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    return "".join(c for c in text if c == "\n" or unicodedata.category(c) not in ("Cc", "Cs"))


def _checked(item: Item) -> Item | None:
    """A sanitised copy, or None if the item is unusable. Lengths are the caller's business."""
    if isinstance(item, InkStroke):
        width = _clamp(item.width, _WIDTHS)
        points = [(_coord(x), _coord(y)) for x, y in item.points]
        if width is None or not points or any(x is None or y is None for x, y in points):
            return None
        return InkStroke(points, width)
    x, y, angle = _coord(item.x), _coord(item.y), _number(item.angle)
    size = _clamp(item.size, _SIZES)
    if x is None or y is None or angle is None or size is None or not isinstance(item.text, str):
        return None
    text = _clean_text(item.text)
    return InkText(x, y, text, size, angle % 360) if text.strip() else None


def _decode_item(raw) -> Item | None:
    try:
        if raw["t"] == "s":
            flat = raw["p"]
            if not isinstance(flat, list) or len(flat) % 2 or len(flat) > 2 * MAX_POINTS:
                return None
            return _checked(InkStroke(list(zip(flat[::2], flat[1::2])), raw["w"]))
        if raw["t"] == "t":
            if not isinstance(raw["text"], str) or len(raw["text"]) > MAX_TEXT:
                return None
            return _checked(InkText(raw["x"], raw["y"], raw["text"], raw["s"], raw.get("a", 0.0)))
    except (KeyError, TypeError, ValueError, AttributeError):
        pass
    return None


def _decode_items(raw) -> list[Item]:
    items: list[Item] = []
    points = 0
    for entry in raw if isinstance(raw, list) else []:
        if len(items) >= MAX_ITEMS:
            break
        item = _decode_item(entry)
        if item is None:
            continue
        if isinstance(item, InkStroke):
            if points + len(item.points) > MAX_POINTS:
                continue
            points += len(item.points)
        items.append(item)
    return items


def _encode_item(item: Item) -> dict:
    if isinstance(item, InkStroke):
        return {"t": "s", "w": round(item.width, 3), "p": [round(v, 3) for p in item.points for v in p]}
    return {"t": "t", "x": round(item.x, 3), "y": round(item.y, 3), "s": round(item.size, 3),
            "a": round(item.angle, 3), "text": item.text}


def _check_limits(items: list[Item]) -> None:
    if (len(items) > MAX_ITEMS
            or sum(len(i.points) for i in items if isinstance(i, InkStroke)) > MAX_POINTS
            or any(isinstance(i, InkText) and len(i.text) > MAX_TEXT for i in items)):
        raise _too_much()


def _json_bytes(value) -> bytes:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode("utf-8")


def _parse_json(data: bytes):
    try:
        return json.loads(data.decode("utf-8"))
    except (ValueError, RecursionError):
        return None


# ---- encryption ----------------------------------------------------------------

def _password_bytes(password: str) -> bytes:
    return unicodedata.normalize("NFC", password).encode("utf-8", "surrogatepass")


def _key(password: str, salt: bytes) -> bytes:
    cache_key = (_password_bytes(password), salt)
    key = _keys.get(cache_key)
    if key is None:
        key = Scrypt(salt=salt, length=32, n=_SCRYPT_N, r=_SCRYPT_R, p=_SCRYPT_P).derive(cache_key[0])
        _keys[cache_key] = key
        while len(_keys) > _KEY_CACHE_SIZE:
            _keys.popitem(last=False)
    _keys.move_to_end(cache_key)
    return key


def _open_blob(blob: Blob, password: str) -> list[Item] | None:
    """The items in the blob, or None if the password does not open it."""
    try:
        plain = AESGCM(_key(password, blob.salt)).decrypt(blob.nonce, blob.data, _AAD)
    except Exception:  # InvalidTag, or data the cipher rejects
        return None
    return _decode_items(_parse_json(plain))


def _seal(items: list[Item], password: str, salt: bytes) -> Blob:
    nonce = os.urandom(_NONCE_LEN)
    plain = _json_bytes([_encode_item(i) for i in items])
    return Blob(salt, nonce, AESGCM(_key(password, salt)).encrypt(nonce, plain, _AAD))


# ---- the PDF side ----------------------------------------------------------------

def _get(doc: pymupdf.Document, xref: int, key: str) -> tuple[str, str]:
    try:
        return doc.xref_get_key(xref, key)
    except Exception:  # damaged or dangling objects
        return "null", "null"


def has_data(doc: pymupdf.Document, pno: int) -> bool:
    """The page has a Leafpen entry, readable or not."""
    try:
        xref = doc.page_xref(pno)
    except Exception:
        return False
    return _get(doc, xref, "PieceInfo/Leafpen")[0] != "null"


def _stream_bytes(doc: pymupdf.Document, pno: int) -> bytes | None:
    kind, value = _get(doc, doc.page_xref(pno), "PieceInfo/Leafpen/Private")
    if kind != "xref":
        return None
    xref = int(value.split()[0])
    if not 0 < xref < doc.xref_length() or not doc.xref_is_stream(xref):
        return None
    filters = _get(doc, xref, "Filter")
    if filters not in (("null", "null"), ("name", "/FlateDecode"), ("array", "[/FlateDecode]")):
        return None
    if _get(doc, xref, "DecodeParms")[0] != "null":
        return None
    raw = doc.xref_stream_raw(xref)  # already decrypted in password protected files
    if raw is None or len(raw) > MAX_STREAM:
        return None
    if filters[0] == "null":
        return raw
    # Not xref_stream: it would expand a decompression bomb without limit.
    inflater = zlib.decompressobj()
    data = inflater.decompress(raw, MAX_JSON + 1)
    return data if inflater.eof and len(data) <= MAX_JSON else None


def _decode_blob(raw) -> Blob | None:
    try:
        salt, nonce, data = (base64.b64decode(raw[k], validate=True) for k in ("salt", "nonce", "data"))
    except (KeyError, TypeError, ValueError):
        return None
    if len(salt) != _SALT_LEN or len(nonce) != _NONCE_LEN or len(data) < _TAG_LEN:
        return None
    return Blob(salt, nonce, data)


def read_page(doc: pymupdf.Document, pno: int) -> PageInk:
    """What the page stores; empty for anything missing or malformed. Never raises."""
    try:
        data = _stream_bytes(doc, pno) if has_data(doc, pno) else None
        value = _parse_json(data) if data is not None else None
        if not isinstance(value, dict) or type(value.get("v")) is not int or value["v"] != 1:
            return PageInk()
        locked = value.get("locked")
        blobs = [b for b in map(_decode_blob, locked if isinstance(locked, list) else []) if b]
        return PageInk(_decode_items(value.get("items")), blobs[:MAX_LOCKED])
    except Exception:  # hostile files must never break the app
        return PageInk()


def _piece_info(doc: pymupdf.Document, xref: int) -> str | None:
    """The page's PieceInfo dictionary as source, also when it is an object of its own."""
    kind, value = _get(doc, xref, "PieceInfo")
    if kind == "xref":
        try:
            value = doc.xref_object(int(value.split()[0]), compressed=True)
        except Exception:
            return None
    return value if value.startswith("<<") else None


def _own_info(doc: pymupdf.Document, xref: int) -> str:
    """Make PieceInfo a dictionary inside the page and return it. An indirect one is copied, not edited:
    other pages may share it."""
    source = _piece_info(doc, xref) or "<<>>"
    if _get(doc, xref, "PieceInfo")[0] != "dict":
        doc.xref_set_key(xref, "PieceInfo", source)
    return source


def remove_page(doc: pymupdf.Document, pno: int) -> bool:
    """Unlink the page's Leafpen entry; the stream goes at the next garbage-collected save."""
    if not has_data(doc, pno):
        return False
    xref = doc.page_xref(pno)
    stamp = _get(doc, xref, "PieceInfo/Leafpen/LastModified")
    _own_info(doc, xref)
    doc.xref_set_key(xref, "PieceInfo/Leafpen", "null")
    # Other applications' entries stay; a PieceInfo that held only ours goes away.
    probe = doc.get_new_xref()
    doc.update_object(probe, _piece_info(doc, xref) or "<<>>")
    empty = all(doc.xref_get_key(probe, k)[0] == "null" for k in doc.xref_get_keys(probe))
    doc.update_object(probe, "null")
    if empty:
        doc.xref_set_key(xref, "PieceInfo", "null")
    if stamp[0] == "string" and _get(doc, xref, "LastModified") == stamp:  # the date we added
        doc.xref_set_key(xref, "LastModified", "null")
    return True


def remove_all(doc: pymupdf.Document, pages: list[int] | None = None) -> int:
    """Remove all invisible ink from the pages (default: all). Returns how many pages had some."""
    pages = range(doc.page_count) if pages is None else sorted(set(pages))
    return sum(remove_page(doc, pno) for pno in pages)


def write_page(doc: pymupdf.Document, pno: int, ink: PageInk) -> None:
    """Replace what the page stores."""
    if not ink.items and not ink.locked:
        remove_page(doc, pno)
        return
    b64 = lambda b: base64.b64encode(b).decode("ascii")  # noqa: E731
    data = _json_bytes({"v": 1, "items": [_encode_item(i) for i in ink.items],
                        "locked": [{"salt": b64(b.salt), "nonce": b64(b.nonce), "data": b64(b.data)}
                                   for b in ink.locked]})
    packed = zlib.compress(data, 9)
    if len(data) > MAX_JSON or len(packed) > MAX_STREAM:
        raise _too_much()
    # Always a new object: an old one may be shared with another page after a deduplicating save.
    stream = doc.get_new_xref()
    doc.update_object(stream, "<<>>")
    doc.update_stream(stream, packed, new=True, compress=False)
    doc.xref_set_key(stream, "Filter", "/FlateDecode")

    xref = doc.page_xref(pno)
    now = pymupdf.get_pdf_str(pymupdf.get_pdf_now())
    # The PDF spec wants a date on a page with PieceInfo; one set by another application is left alone.
    page_date = _get(doc, xref, "LastModified")
    ours = page_date[0] == "null" or page_date == _get(doc, xref, "PieceInfo/Leafpen/LastModified")
    _own_info(doc, xref)
    doc.xref_set_key(xref, "PieceInfo/Leafpen", f"<</LastModified{now}/Private {stream} 0 R>>")
    if ours:
        doc.xref_set_key(xref, "LastModified", now)


def ink_pages(doc: pymupdf.Document) -> list[int]:
    """Pages with readable open ink or locked blobs."""
    found = []
    for pno in range(doc.page_count):
        if has_data(doc, pno):
            ink = read_page(doc, pno)
            if ink.items or ink.locked:
                found.append(pno)
    return found


def _document_salts(doc: pymupdf.Document, password: str):
    """(salt, blobs using it) over the whole document, salts with a known key first, capped."""
    salts: dict[bytes, list[Blob]] = {}
    for pno in range(doc.page_count):
        if has_data(doc, pno):
            for blob in read_page(doc, pno).locked:
                salts.setdefault(blob.salt, []).append(blob)
    secret = _password_bytes(password)
    return sorted(salts.items(), key=lambda s: (secret, s[0]) not in _keys)[:_MAX_SALTS]


def _find_salt(doc: pymupdf.Document, password: str) -> bytes | None:
    """The salt of some blob the password opens, so that one derivation serves the whole document."""
    for salt, blobs in _document_salts(doc, password):
        if any(_open_blob(blob, password) is not None for blob in blobs):
            return salt
    return None


def password_opens(doc: pymupdf.Document, password: str) -> bool:
    return bool(password) and _find_salt(doc, password) is not None


# ---- display coordinates ---------------------------------------------------------

def _mapped(item: Item, point, turn: float) -> Item:
    if isinstance(item, InkStroke):
        return InkStroke([point(x, y) for x, y in item.points], item.width)
    x, y = point(item.x, item.y)
    return replace(item, x=x, y=y, angle=(item.angle + turn) % 360)


def _offset(page: pymupdf.Page) -> tuple[float, float]:
    """Where MuPDF's page space (the CropBox) starts, measured from the MediaBox top-left."""
    return page.cropbox.x0 - page.mediabox.x0, page.cropbox.y0


def _to_display(page: pymupdf.Page, items: list[Item]) -> list[Item]:
    dx, dy = _offset(page)
    m = page.rotation_matrix

    def point(x: float, y: float) -> tuple[float, float]:
        p = pymupdf.Point(x - dx, y - dy) * m
        return p.x, p.y

    return [_mapped(i, point, page.rotation) for i in items]


def _to_stored(page: pymupdf.Page, items: list[Item]) -> list[Item]:
    dx, dy = _offset(page)
    m = page.derotation_matrix

    def point(x: float, y: float) -> tuple[float, float]:
        p = pymupdf.Point(x, y) * m
        return p.x + dx, p.y + dy

    out = []
    for item in items:
        item = _checked(item)  # before the matrix, which cannot take junk
        if item is not None:
            item = _checked(_mapped(item, point, -page.rotation))
        if item is not None:
            out.append(item)
    return out


# ---- operations ------------------------------------------------------------------

def _visible(ink: PageInk, password: str | None) -> tuple[list[tuple[int, list[Item]]], int]:
    """[(blob index or -1 for the open items, items)] and the number of blobs that stay closed."""
    groups, closed = [(-1, ink.items)], 0
    for index, blob in enumerate(ink.locked):
        items = _open_blob(blob, password) if password else None
        if items is None:
            closed += 1
        else:
            groups.append((index, items))
    return groups, closed


def page_items(doc: pymupdf.Document, pno: int, password: str | None = None) -> tuple[list[Item], int]:
    page = doc[pno]
    groups, closed = _visible(read_page(doc, pno), password)
    return _to_display(page, [item for _, items in groups for item in items]), closed


def with_items(doc: pymupdf.Document, pno: int, items: list[Item], password: str | None = None) -> PageInk | None:
    """The page's data with `items` (display coordinates) added, or None if there is nothing to add."""
    new = _to_stored(doc[pno], items)
    if not new:
        return None
    ink = read_page(doc, pno)
    if not password:
        ink.items = ink.items + new
        _check_limits(ink.items)
        return ink
    groups, _ = _visible(ink, password)
    _check_limits([item for _, group in groups for item in group] + new)
    if len(groups) > 1:
        index, old = groups[1]
        ink.locked[index] = _seal(old + new, password, ink.locked[index].salt)
    else:
        if len(ink.locked) >= MAX_LOCKED:
            raise _too_much()
        salt = _find_salt(doc, password) or os.urandom(_SALT_LEN)
        ink.locked.append(_seal(new, password, salt))
    return ink


def without_item(doc: pymupdf.Document, pno: int, index: int, password: str | None = None) -> PageInk:
    """The page's data without item `index` of the list `page_items` returns."""
    ink = read_page(doc, pno)
    groups, _ = _visible(ink, password)
    if index >= 0:
        for where, items in groups:
            if index < len(items):
                rest = items[:index] + items[index + 1:]
                if where < 0:
                    ink.items = rest
                elif rest:
                    ink.locked[where] = _seal(rest, password, ink.locked[where].salt)
                else:
                    del ink.locked[where]
                return ink
            index -= len(items)
    raise IndexError("no such invisible ink item")
