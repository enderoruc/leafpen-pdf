"""From the font names inside a PDF to the font families Word knows, and how tall their lines are.

A PDF names a font "ABCDEF+TimesNewRomanPS-BoldMT"; Word wants "Times New Roman" and bold. Families that are
installed are matched by name; for the others the name is made readable and Word picks a substitute.
"""
from __future__ import annotations

import os
import re
import struct
from dataclasses import dataclass
from functools import lru_cache

from . import fonts

_STYLE_WORD = r"(?:Bold|Italic|Oblique|Regular|Normal|Roman|Book|Black|Heavy|Medium|Light|Semibold|SemiBold|DemiBold|Demi)"
_GENERIC = {"sans": "Arial", "serif": "Times New Roman", "mono": "Courier New"}
# Fonts of other systems with the same letter widths as a Windows font.
_TWINS = {"helvetica": "Arial", "helveticaneue": "Arial", "arial": "Arial", "liberationsans": "Arial", "arimo": "Arial",
          "nimbussans": "Arial", "nimbussansl": "Arial", "nimbussanl": "Arial", "freesans": "Arial",
          "times": "Times New Roman", "timesnewroman": "Times New Roman", "liberationserif": "Times New Roman",
          "tinos": "Times New Roman", "nimbusromno9l": "Times New Roman", "nimbusroman": "Times New Roman",
          "freeserif": "Times New Roman", "timesroman": "Times New Roman",
          "courier": "Courier New", "couriernew": "Courier New", "liberationmono": "Courier New",
          "cousine": "Courier New", "nimbusmonl": "Courier New", "freemono": "Courier New",
          "texgyreheros": "Arial", "texgyretermes": "Times New Roman", "texgyrecursor": "Courier New",
          "carlito": "Calibri", "caladea": "Cambria", "symbol": "Symbol", "zapfdingbats": "Segoe UI Symbol"}
_SANS = re.compile(r"sans|heros|gothic|grotes[kq]|roboto|lato$|montserrat|gill|futura|frutiger|myriad|univers|avenir|"
                   r"^inter$|ubuntu|poppins|raleway|nunito|oswald")
# Names that say nothing about the font: made up by PDF writers.
_NAMELESS = re.compile(r"^(?:cidfont.*|type3.*|unnamed.*|tt\d.*|f\d+|t\d.*|c\d.*|g\d.*|r\d.*|font\d*|[a-z]{0,2}\d*|.*\.tmp)$")


@dataclass(frozen=True)
class Face:
    family: str  # as Word shows it
    bold: bool
    italic: bool
    generic: str  # "sans" | "serif" | "mono"


@dataclass(frozen=True)
class Metrics:
    """Parts of the font size."""
    line: float  # height of a single-spaced line
    descent: float


def _squash(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", name.lower())


@lru_cache(maxsize=1)
def _installed() -> dict[str, tuple[str, str]]:
    """Squashed face name -> (face name, file), as Windows lists its fonts."""
    try:
        import winreg
    except ImportError:
        return {}
    found: dict[str, tuple[str, str]] = {}
    folder = os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts")
    for root in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
        try:
            with winreg.OpenKey(root, r"SOFTWARE\Microsoft\Windows NT\CurrentVersion\Fonts") as key:
                for i in range(winreg.QueryInfoKey(key)[1]):
                    label, file, _ = winreg.EnumValue(key, i)
                    if not isinstance(file, str) or not file.lower().endswith((".ttf", ".otf", ".ttc")):
                        continue
                    for name in re.sub(r"\s*\(.*?\)$", "", label).split(" & "):  # a .ttc holds several
                        found.setdefault(_squash(name), (name.strip(), os.path.join(folder, file)))
        except OSError:
            continue
    return found


def _split(name: str) -> tuple[str, str]:
    """("TimesNewRoman", "BoldItalic") of a PDF font name."""
    name = re.sub(r"^[A-Z]{6}\+", "", name)
    base, _, style = name.replace(",", "-", 1).partition("-")
    base = re.sub(r"(?:PS)?MT$|PS$", "", base)
    m = re.match(rf"^(.+?)({_STYLE_WORD}+)$", base)
    if m and not style and _squash(base) not in _TWINS and _squash(base) not in _installed():
        base, style = m.groups()
    return base, re.sub(r"(?:PS)?MT$|PS$", "", style)


@lru_cache(maxsize=512)
def face(name: str, flags: int = 0) -> Face:
    """`name` and `flags` as MuPDF reports them for a span."""
    generic, bold, italic = fonts.classify(name, flags)
    base, style = _split(name)
    squashed = _squash(base)
    if generic == "serif" and _SANS.search(squashed):  # the flags in the file are often wrong
        generic = "sans"
    installed = _installed()
    weight = re.sub(r"(?i)bold(?=italic|oblique|$)(?<!semibold)(?<!demibold)|italic|oblique|regular|normal|roman|book",
                    "", style)
    if weight and squashed + _squash(weight) in installed:  # "Segoe UI Semibold" is a family of its own
        return Face(installed[squashed + _squash(weight)][0], bool(re.search(r"(?i)(?<!semi)(?<!demi)bold", style)),
                    italic, generic)
    twin = _TWINS.get(squashed) or _TWINS.get(re.sub(r"(regu|medi|bold|ital)+$", "", squashed))
    if twin:
        return Face(twin, bold, italic, "mono" if twin == "Courier New" else
                    "serif" if twin in ("Times New Roman", "Cambria") else "sans" if twin != "Symbol" else generic)
    if re.match(r"(cm|sf|ec|lm)(r|bx|ti|sl|roman|rm)\w*\d", squashed):  # the fonts of LaTeX
        return Face("Times New Roman", bold or "bx" in squashed, italic or squashed[2:4] in ("ti", "sl"), "serif")
    if not squashed or _NAMELESS.match(squashed) or not re.search(r"[A-Za-z]{3}", base):
        return Face(_GENERIC[generic], bold, italic, generic)
    if squashed in installed:
        return Face(installed[squashed][0], bold or bool(re.search(r"(?i)semibold|demi", style)), italic, generic)
    readable = re.sub(r"(?<=[a-z])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])", " ", base).replace("_", " ").strip()
    readable = readable.replace("Deja Vu", "DejaVu").replace("Te X ", "TeX ")
    return Face(readable[:31], bold, italic, generic)


def is_installed(family: str) -> bool:
    return _squash(family) in _installed()


def _read_metrics(path: str) -> Metrics | None:
    with open(path, "rb") as f:
        head = f.read(16)
        start = struct.unpack(">I", head[12:16])[0] if head[:4] == b"ttcf" else 0
        f.seek(start)
        count = struct.unpack(">4xH6x", f.read(12))[0]
        tables = {}
        for _ in range(min(count, 64)):
            tag, _sum, offset, length = struct.unpack(">4sIII", f.read(16))
            tables[tag] = (offset, length)

        def read(tag: bytes, at: int, fmt: str):
            f.seek(tables[tag][0] + at)
            return struct.unpack(fmt, f.read(struct.calcsize(fmt)))

        units = read(b"head", 18, ">H")[0]
        up, down, gap = read(b"hhea", 4, ">hhh")
        win_up, win_down = read(b"OS/2", 74, ">HH")
    if not units:
        return None
    line = max(win_up + win_down, up - down + max(gap, 0)) / units
    return Metrics(line, max(-down, 0) / units) if 0.5 < line < 4 else None


@lru_cache(maxsize=256)
def metrics(family: str, generic: str = "sans") -> Metrics:
    """Line height of a family, as Word spaces it; of its substitute if it is not installed."""
    for name in (family, _GENERIC.get(generic, "Arial"), "Arial"):
        entry = _installed().get(_squash(name))
        if entry:
            try:
                found = _read_metrics(entry[1])
            except (OSError, struct.error, KeyError):
                found = None
            if found:
                return found
    return Metrics(1.15, 0.21)
