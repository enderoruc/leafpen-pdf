"""Links on pages: reading, writing, and deciding which web addresses may be opened.

PyMuPDF reads link areas correctly but writes them wrongly on pages that are both rotated and cropped, so
link annotations are written here as raw PDF objects.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

import pymupdf
from PySide6.QtCore import QUrl, QUrlQuery

WEB_SCHEMES = ("http", "https", "mailto")
_ADDRESS_ATTACHES = {"attach", "attachment"}  # some mail programs attach local files named in a mailto link


@dataclass
class Link:
    page: int
    rect: pymupdf.Rect  # display coordinates
    xref: int  # 0: written inline in the page, so it cannot be changed
    uri: str = ""  # a web address as it is in the file; see `web_url`
    target: int = -1  # the page it jumps to
    point: tuple[float, float] | None = None  # display position on the target page
    other: str = ""  # what it does instead (a file, a program, a script): shown, never done


def web_url(address: str) -> QUrl | None:
    """The address as a URL that is safe to hand to the browser or mail program, else None."""
    url = QUrl(address.strip(), QUrl.ParsingMode.TolerantMode)
    scheme = url.scheme().lower()
    if not url.isValid() or scheme not in WEB_SCHEMES or any(ord(c) < 32 for c in address.strip()):
        return None
    if scheme == "mailto":
        names = {name.lower() for name, _ in QUrlQuery(url).queryItems()}
        return url if "@" in url.path() and not names & _ADDRESS_ATTACHES else None
    return url if url.host() else None


def complete_address(text: str) -> str | None:
    """What the user typed as a full address: "example.com" and "a@b.com" are enough. None if it is not one."""
    text = text.strip()
    if not text or any(c.isspace() for c in text):
        return None
    if re.match(r"[^@/:?]+@[^@/:?]+\.[^@/:?]+$", text):
        text = "mailto:" + text
    elif not re.match(r"[a-z][a-z0-9+.-]*:(?!\d)", text, re.I):  # "localhost:8080" has a port, not a scheme
        text = "https://" + text
    url = web_url(text)
    return shown(url) if url is not None else None


def shown(url: QUrl) -> str:
    """The address exactly as it is opened: look-alike letters in the site name appear as "xn--"."""
    return bytes(url.toEncoded(QUrl.ComponentFormattingOption.FullyEncoded)).decode("ascii")


def _to_pdf(page: pymupdf.Page) -> pymupdf.Matrix:
    """Display coordinates -> coordinates in the PDF file."""
    crop, media = page.cropbox, page.mediabox
    return page.derotation_matrix * pymupdf.Matrix(1, 0, 0, -1, crop.x0, media.y1 - crop.y0)


def _link_xrefs(page: pymupdf.Page) -> list[tuple[int, pymupdf.Rect]]:
    """(xref, display rect) of the link annotations."""
    doc, to_display = page.parent, ~_to_pdf(page)
    found = []
    for xref, kind, *_ in page.annot_xrefs():
        if kind != pymupdf.PDF_ANNOT_LINK:
            continue
        numbers = re.findall(r"[-+]?\d*\.?\d+", doc.xref_get_key(xref, "Rect")[1])
        if len(numbers) == 4:
            found.append((xref, pymupdf.Rect([float(n) for n in numbers]).normalize() * to_display))
    return found


def read(page: pymupdf.Page) -> list[Link]:
    doc, links, known = page.parent, [], _link_xrefs(page)
    for item in page.get_links():
        rect = pymupdf.Rect(item["from"]).normalize()
        # MuPDF leaves out links it does not understand, so its own xrefs can be missing: match the areas.
        match = next((k for k in known if max(abs(a - b) for a, b in zip(k[1], rect)) < 0.5), None)
        if match:
            known.remove(match)
        link = Link(page.number, rect, match[0] if match else 0)
        kind, target = item["kind"], item.get("page", -1)
        if kind in (pymupdf.LINK_GOTO, pymupdf.LINK_NAMED) and isinstance(target, int) and 0 <= target < len(doc):
            link.target = target
            to = item.get("to")
            if to is not None:
                point = pymupdf.Point(to)
                if kind == pymupdf.LINK_NAMED:  # a named place comes in PDF coordinates
                    point = point * ~_to_pdf(doc[target])
                link.point = (point.x, point.y)
        elif kind == pymupdf.LINK_URI:
            link.uri = item.get("uri", "")
        else:
            link.other = str(item.get("file") or item.get("nameddest") or item.get("name") or "?")
            if link.xref and doc.xref_get_key(link.xref, "A/S")[1] == "/URI" and link.other.lower().startswith("www."):
                link.uri, link.other = "https://" + link.other, ""  # an address without its "https://"
        if link.uri and web_url(link.uri) is None:
            link.uri, link.other = "", link.uri
        links.append(link)
    links += [Link(page.number, rect, xref, other="?") for xref, rect in known]  # scripts and the like
    return links


def _action(doc: pymupdf.Document, uri: str, target: int) -> dict[str, str]:
    """The keys of a link annotation that say where it leads."""
    keys = {"A": "null", "Dest": "null", "PA": "null", "AA": "null"}
    if uri:
        keys["A"] = f"<</S/URI/URI{pymupdf.get_pdf_str(uri)}>>"
    else:
        page = doc[target]
        top = pymupdf.Point(0, 0) * _to_pdf(page)
        keys["Dest"] = f"[{page.xref} 0 R/XYZ {top.x:g} {top.y:g} null]"
    return keys


def add(page: pymupdf.Page, rect: pymupdf.Rect, uri: str, target: int) -> None:
    """Add a link over a display rect. The document must be read again before `read` shows it."""
    doc = page.parent
    r = (pymupdf.Rect(rect) * _to_pdf(page)).normalize()
    keys = "".join(f"/{k} {v}" for k, v in _action(doc, uri, target).items() if v != "null")
    xref = doc.get_new_xref()
    doc.update_object(xref, f"<</Type/Annot/Subtype/Link/F 4/Border[0 0 0]"
                            f"/Rect[{r.x0:.2f} {r.y0:.2f} {r.x1:.2f} {r.y1:.2f}]{keys}>>")
    _set_annots(page, lambda items: f"{items} {xref} 0 R")


def change(doc: pymupdf.Document, xref: int, uri: str, target: int) -> None:
    for key, value in _action(doc, uri, target).items():
        doc.xref_set_key(xref, key, value)


def remove(page: pymupdf.Page, xref: int) -> None:
    _set_annots(page, lambda items: re.sub(rf"(?<!\d){xref} \d+ R\b", "", items))


def _set_annots(page: pymupdf.Page, edit) -> None:
    """Change the text inside the brackets of the page's annotation list."""
    doc = page.parent
    kind, value = doc.xref_get_key(page.xref, "Annots")
    if kind == "xref":  # the list is an object of its own
        xref = int(value.split()[0])
        items = doc.xref_object(xref, compressed=True).strip()
        doc.update_object(xref, f"[{edit(items[1:-1])}]")
    else:
        doc.xref_set_key(page.xref, "Annots", f"[{edit(value[1:-1] if kind == 'array' else '')}]")
