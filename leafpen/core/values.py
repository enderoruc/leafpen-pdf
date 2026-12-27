"""Numbers and dates written as text: "1.234,56 ₺", "(12.50)", "%20", "12 Mart 2026".

"1.234" is a thousand in Turkey and a little more than one in England, and "03/04/2026" is two different days. A
column is therefore looked at as a whole, then the table, then the document. What stays unclear, and everything
that only looks like a number (phone numbers, IBANs, "00123"), is left as text: a wrong number is worse than none.
"""
from __future__ import annotations

import datetime
import re
from collections import Counter
from dataclasses import dataclass, field

_SIGNS = {"₺": "₺", "$": "$", "€": "€", "£": "£", "¥": "¥", "₹": "₹", "₽": "₽"}
_CODES = ("TL", "TRY", "USD", "EUR", "GBP", "CHF", "JPY")
_MONEY = "|".join([*(re.escape(s) for s in _SIGNS), *(rf"{c}\b" for c in _CODES)])
_NUMBER = re.compile(rf"^(?P<open>\()?\s*(?P<sign>[-+−–])?\s*(?P<lead>{_MONEY}|%)?\s*(?P<sign2>[-+−–])?\s*"
                     rf"(?P<digits>\d[\d.,' ]*?|[.,]\d+)\s*(?P<tail>{_MONEY}|%)?\s*(?P<sign3>[-−–])?\s*(?P<close>\))?$")
# With a decimal comma, with a decimal point, and whole numbers that fit both.
_COMMA = re.compile(r"^(?:\d{1,3}(?:\.\d{3})+|\d{1,3}(?: \d{3})+|\d+)?(?:,\d+)?$")
_POINT = re.compile(r"^(?:\d{1,3}(?:[,']\d{3})+|\d{1,3}(?: \d{3})+|\d+)?(?:\.\d+)?$")
_MONTHS = {name: i % 12 + 1 for i, name in enumerate(
    "ocak şubat mart nisan mayıs haziran temmuz ağustos eylül ekim kasım aralık "
    "january february march april may june july august september october november december".split())}
_MONTHS |= {name[:3]: number for name, number in _MONTHS.items()} | {"sept": 9}
_TURKISH_MONTHS = set("ocak şubat mart nisan mayıs haziran temmuz ağustos eylül ekim kasım aralık oca şub nis haz tem ağu "
                      "eyl eki kas ara".split())
_TIME = r"(?:[ ,]+(\d{1,2}):(\d{2})(?::(\d{2}))?)?"
_NUMERIC_DATE = re.compile(rf"^(\d{{1,2}})([./-])(\d{{1,2}})\2(\d{{4}}|\d{{2}}){_TIME}$")
_ISO_DATE = re.compile(rf"^(\d{{4}})([-./])(\d{{1,2}})\2(\d{{1,2}})(?:T(?=\d))?{_TIME}$")
_DAY_FIRST = re.compile(rf"^(\d{{1,2}})\.?[ -]([^\W\d_]{{3,9}})\.?[ -],?\s*(\d{{4}}){_TIME}$")
_MONTH_FIRST = re.compile(rf"^([^\W\d_]{{3,9}})\.? (\d{{1,2}}),? (\d{{4}}){_TIME}$")
_CLOCK = re.compile(r"^([01]?\d|2[0-3]):([0-5]\d)(?::([0-5]\d))?$")
_NAMES_ONLY = re.compile(
    r"\b(?:no|nr|num|numara\w*|number|id|kod\w*|code|iban|tel\w*|phone|gsm|fax|faks|tckn?|vkn|hesap|account|posta kodu|zip|"
    r"barkod|barcode|seri|serial|sicil|plaka|dekont|referans|ref|reference|sku|isbn)\b|numaras", re.I)
_EPOCH = datetime.date(1899, 12, 30).toordinal()


@dataclass(frozen=True)
class Value:
    """A number as Excel holds it, with the format that shows it as it was printed."""
    number: float | int
    format: str


@dataclass
class Habits:
    """How numbers and dates are written: "," or "." before the decimals, "dmy" or "mdy"; "" while unknown."""
    decimal: str = ""
    order: str = ""
    votes: Counter = field(default_factory=Counter)

    def settle(self, fallback: "Habits | None" = None) -> "Habits":
        def pick(a: str, b: str, other: str) -> str:
            if fallback and other and fallback.votes[other]:  # a single "10.30" does not outweigh the document
                self.votes[other] += 1
            if self.votes[a] == self.votes[b]:
                return other
            return a if self.votes[a] > self.votes[b] else b

        self.decimal = pick(",", ".", fallback.decimal if fallback else "")
        self.order = pick("dmy", "mdy", fallback.order if fallback else "")
        return self


def _clean(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def habits(texts, fallback: Habits | None = None) -> Habits:
    """What these texts show about the way they are written."""
    found = Habits()
    for text in texts:
        text = _clean(text)
        if len(text) > 40:
            continue
        m = _NUMERIC_DATE.match(text)
        if m:
            first, second = int(m.group(1)), int(m.group(3))
            if first > 12 >= second or m.group(2) == ".":
                found.votes["dmy"] += 1
            elif second > 12 >= first:
                found.votes["mdy"] += 1
            continue
        m = _NUMBER.match(text)
        if m:
            digits = m.group("digits")
            comma, point = bool(_COMMA.match(digits)), bool(_POINT.match(digits))
            if comma != point:
                found.votes["," if comma else "."] += 1
    return found.settle(fallback)


def usual(turkish: bool) -> Habits:
    """What to expect from the language alone."""
    return Habits(",", "dmy") if turkish else Habits(".", "")


def is_name(header: str) -> bool:
    """The numbers under this heading are names of things: they are not calculated with."""
    return bool(_NAMES_ONLY.search(header))


def parse(text: str, how: Habits, names: bool = False) -> Value | None:
    """The number or date a text stands for; None if it is better left as text."""
    text = _clean(text)
    if not text or len(text) > 40:
        return None
    return _date(text, how) or _clock(text) or _number(text, how, names)


def _decimals(count: int) -> str:
    return "." + "0" * min(count, 10) if count else ""


def _number(text: str, how: Habits, names: bool) -> Value | None:
    m = _NUMBER.match(text)
    if not m or bool(m.group("open")) != bool(m.group("close")) or (m.group("lead") and m.group("tail")):
        return None
    signs = [s for s in (m.group("sign"), m.group("sign2"), m.group("sign3")) if s]
    if len(signs) > 1 or (signs and m.group("open")):
        return None
    digits = m.group("digits").strip()
    mark = m.group("lead") or m.group("tail") or ""
    comma, point = bool(_COMMA.match(digits)), bool(_POINT.match(digits))
    if not comma and not point:
        return None
    if comma and point and not re.search("[.,]", digits):
        decimal = ""
    elif comma and point:  # "1.234": only the rest of the document can tell what the point is
        if not how.decimal:
            return None
        decimal = how.decimal
    else:
        decimal = "," if comma else "."
        if how.decimal and how.decimal != decimal:
            return None
    whole, _, rest = digits.partition(decimal) if decimal else (digits, "", "")
    grouped = bool(re.search(r"[.,' ]", whole))
    plain = re.sub(r"\D", "", whole)
    if " " in whole and not rest:  # rather a phone number
        return None
    if len(plain) > 1 and plain[0] == "0" or len(plain) + len(rest) > 15:
        return None
    if not grouped and not rest and not mark and len(plain) >= (5 if names else 10):
        return None
    if names and grouped and not rest and not mark:
        return None
    if m.group("sign") == "+" and not rest and not mark:
        return None
    if m.group("open") and not (rest or grouped or mark):  # "(3)" is a footnote
        return None
    number: float | int = float(f"{plain or 0}.{rest}") if rest else int(plain)
    if m.group("open") or any(s in "-−–" for s in signs):
        number = -number
    shape = ("#,##0" if grouped else "0") + _decimals(len(rest))
    if mark == "%":
        number = round(number / 100, len(rest) + 2)
        shape = "%" + shape if m.group("lead") else shape + "%"
    elif mark:
        sign = f'"{_SIGNS.get(mark, mark)}"'
        near = f"{sign} " if mark in _CODES else sign
        shape = near + shape if m.group("lead") else f"{shape} {sign}"
    if m.group("open"):
        shape = f"{shape};({shape})"
    return Value(number, shape)


def _clock(text: str) -> Value | None:
    m = _CLOCK.match(text)
    if not m:
        return None
    h, minute, s = (int(g or 0) for g in m.groups())
    return Value((h * 3600 + minute * 60 + s) / 86400, "hh:mm:ss" if m.group(3) else "hh:mm")


def _date(text: str, how: Habits) -> Value | None:
    time: tuple = ()
    if m := _NUMERIC_DATE.match(text):
        a, mark, b, year, *time = m.groups()
        a, b = int(a), int(b)
        order = how.order or ("dmy" if mark == "." or a > 12 else "mdy" if b > 12 else "")
        if not order:
            return None
        day, month = (a, b) if order == "dmy" else (b, a)
        if len(year) == 2 and mark == "-":
            return None
        shape = f"dd\\{mark}mm\\{mark}" if order == "dmy" else f"mm\\{mark}dd\\{mark}"
        shape += "yyyy" if len(year) == 4 else "yy"
        year = int(year) if len(year) == 4 else 2000 + int(year) - (100 if int(year) > 60 else 0)
    elif m := _ISO_DATE.match(text):
        year, mark, month, day, *time = m.groups()
        year, month, day, shape = int(year), int(month), int(day), f"yyyy\\{mark}mm\\{mark}dd"
    elif (m := _DAY_FIRST.match(text)) or (n := _MONTH_FIRST.match(text)):
        day, name, year, *time = m.groups() if m else (n.group(2), n.group(1), *n.groups()[2:])
        name = name.replace("İ", "i").replace("I", "ı" if name.upper() in ("KASIM", "ARALIK", "MAYIS") else "i").lower()
        if name not in _MONTHS:
            return None
        year, month, day = int(year), _MONTHS[name], int(day)
        language = "[$-41F]" if name in _TURKISH_MONTHS else "[$-409]"
        length = "mmm" if len(name) <= 3 and name != "may" else "mmmm"
        shape = f"{language}d {length} yyyy" if m else f"{language}{length} d, yyyy"
    else:
        return None
    try:
        serial: float = datetime.date(year, month, day).toordinal() - _EPOCH
    except ValueError:
        return None
    if not 61 <= serial < 150000:  # Excel counts a day too many before March 1900
        return None
    if time and time[0]:
        h, minute, s = (int(g or 0) for g in time)
        if h > 23 or minute > 59 or s > 59:
            return None
        serial += (h * 3600 + minute * 60 + s) / 86400
        shape += " hh:mm:ss" if time[2] else " hh:mm"
    return Value(serial, shape)
