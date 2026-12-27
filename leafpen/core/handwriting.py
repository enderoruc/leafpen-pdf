"""Your own handwriting: the letters you wrote, and any text written with them.

Units are em, the baseline is y = 0 and y grows down: x-height -0.45, capitals -0.70, descenders +0.25.
A variant is a list of strokes, a stroke a list of (x, y) points; x starts around 0.
"""
from __future__ import annotations

import json
import math
import os
import random
import shutil
import tempfile
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path

Point = tuple[float, float]
Stroke = list[Point]
Variant = list[Stroke]

X_HEIGHT, CAP_HEIGHT, DESCENDER = -0.45, -0.70, 0.25

CHARSETS = {
    "lowercase": "abcçdefgğhıijklmnoöpqrsştuüvwxyz",
    "uppercase": "ABCÇDEFGĞHIİJKLMNOÖPQRSŞTUÜVWXYZ",
    "digits": "0123456789",
    "punctuation": ".,;:!?'\"-()/+=&@%#*€₺$_",
}

MAX_VARIANTS = 5
MAX_BYTES = 4 * 1024 * 1024
MAX_GLYPHS = 500
MAX_STROKES = 64
MAX_POINTS = 2000           # in one stroke
MAX_TOTAL_POINTS = 200_000
LIMIT = 4.0                 # no coordinate of a letter is farther than this from the origin
MAX_TEXT = 20_000
SIMPLIFY = 0.0035

_FORMAT = "leafpen-hand"
_TYPED = str.maketrans({"’": "'", "‘": "'", "“": '"', "”": '"', "„": '"', "–": "-", "—": "-",
                        "−": "-",
                        "…": "...", "\u00a0": " ", "\t": "    "})


def required() -> str:
    """The letters and digits: what a complete handwriting has."""
    return CHARSETS["lowercase"] + CHARSETS["uppercase"] + CHARSETS["digits"]


# ---- curves ----------------------------------------------------------------

def simplify(points: Stroke, tolerance: float = SIMPLIFY) -> Stroke:
    """Ramer-Douglas-Peucker."""
    if len(points) < 3:
        return list(points)
    keep = [False] * len(points)
    keep[0] = keep[-1] = True
    stack = [(0, len(points) - 1)]
    while stack:
        a, b = stack.pop()
        (ax, ay), (bx, by) = points[a], points[b]
        dx, dy = bx - ax, by - ay
        length = dx * dx + dy * dy
        worst, index = tolerance * tolerance, None
        for i in range(a + 1, b):
            px, py = points[i][0] - ax, points[i][1] - ay
            t = max(0.0, min(1.0, (px * dx + py * dy) / length)) if length else 0.0
            d = (px - t * dx) ** 2 + (py - t * dy) ** 2
            if d > worst:
                worst, index = d, i
        if index is not None:
            keep[index] = True
            stack += [(a, index), (index, b)]
    return [p for p, k in zip(points, keep) if k]


def smooth_curve(points: Stroke, step: float) -> Stroke:
    """A centripetal Catmull-Rom curve through `points`, about `step` apart; sharp turns stay sharp."""
    pts = [points[0]] + [b for a, b in zip(points, points[1:]) if math.dist(a, b) > 1e-6]
    if len(pts) < 3:
        return _resample(pts, step)
    out, start = [pts[0]], 0
    for i in range(1, len(pts)):
        if i == len(pts) - 1 or _turn(pts[i - 1], pts[i], pts[i + 1]) > 1.75:
            _spline(pts[start:i + 1], step, out)
            start = i
    return out


def _turn(a: Point, b: Point, c: Point) -> float:
    ux, uy, vx, vy = b[0] - a[0], b[1] - a[1], c[0] - b[0], c[1] - b[1]
    return abs(math.atan2(ux * vy - uy * vx, ux * vx + uy * vy))


def _spline(pts: Stroke, step: float, out: Stroke) -> None:
    n = len(pts)
    for i in range(n - 1):
        (x1, y1), (x2, y2) = pts[i], pts[i + 1]
        x0, y0 = pts[i - 1] if i else (2 * x1 - x2, 2 * y1 - y2)
        x3, y3 = pts[i + 2] if i + 2 < n else (2 * x2 - x1, 2 * y2 - y1)
        d1 = math.sqrt(math.hypot(x1 - x0, y1 - y0)) or 1e-4
        d2 = math.sqrt(math.hypot(x2 - x1, y2 - y1)) or 1e-4
        d3 = math.sqrt(math.hypot(x3 - x2, y3 - y2)) or 1e-4
        m1x = x2 - x1 + d2 * ((x1 - x0) / d1 - (x2 - x0) / (d1 + d2))
        m1y = y2 - y1 + d2 * ((y1 - y0) / d1 - (y2 - y0) / (d1 + d2))
        m2x = x2 - x1 + d2 * ((x3 - x2) / d3 - (x3 - x1) / (d2 + d3))
        m2y = y2 - y1 + d2 * ((y3 - y2) / d3 - (y3 - y1) / (d2 + d3))
        count = max(1, math.ceil(math.hypot(x2 - x1, y2 - y1) / step))
        for k in range(1, count + 1):
            t = k / count
            t2, t3 = t * t, t * t * t
            a, b, c, d = 2 * t3 - 3 * t2 + 1, t3 - 2 * t2 + t, -2 * t3 + 3 * t2, t3 - t2
            out.append((a * x1 + b * m1x + c * x2 + d * m2x, a * y1 + b * m1y + c * y2 + d * m2y))


def _resample(points: Stroke, step: float) -> Stroke:
    """The same line with points about `step` apart; the ends stay."""
    if len(points) < 2:
        return list(points)
    lengths = [0.0]
    for a, b in zip(points, points[1:]):
        lengths.append(lengths[-1] + math.hypot(b[0] - a[0], b[1] - a[1]))
    total = lengths[-1]
    count = max(1, round(total / step))
    out, i = [points[0]], 0
    for k in range(1, count):
        s = total * k / count
        while lengths[i + 1] < s:
            i += 1
        (ax, ay), (bx, by) = points[i], points[i + 1]
        t = (s - lengths[i]) / (lengths[i + 1] - lengths[i] or 1.0)
        out.append((ax + (bx - ax) * t, ay + (by - ay) * t))
    out.append(points[-1])
    return out


def _length(stroke: Stroke) -> float:
    return sum(math.dist(a, b) for a, b in zip(stroke, stroke[1:]))


def _bounds(strokes: Variant) -> tuple[float, float, float, float]:
    xs = [x for s in strokes for x, _ in s]
    ys = [y for s in strokes for _, y in s]
    return min(xs), min(ys), max(xs), max(ys)


def normalize(strokes) -> Variant:
    """Clean, thinned strokes whose leftmost point is at x = 0; bad points and empty strokes are dropped."""
    out: Variant = []
    for stroke in list(strokes)[:MAX_STROKES]:
        points = []
        for p in list(stroke)[:MAX_POINTS * 4]:
            x, y = float(p[0]), float(p[1])
            if math.isfinite(x) and math.isfinite(y) and abs(x) <= LIMIT * 2 and abs(y) <= LIMIT:
                points.append((x, y))
        if points:
            out.append(simplify(points)[:MAX_POINTS])
    if not out:
        return []
    left = _bounds(out)[0]
    return [[(round(x - left, 4), round(y, 4)) for x, y in s] for s in out]


# ---- letters that can be made from others ----------------------------------

_MARKED = {"ç": ("c", "cedilla"), "ğ": ("g", "breve"), "ö": ("o", "dots"), "ş": ("s", "cedilla"),
           "ü": ("u", "dots"), "Ç": ("C", "cedilla"), "Ğ": ("G", "breve"), "Ö": ("O", "dots"),
           "Ş": ("S", "cedilla"), "Ü": ("U", "dots"), "İ": ("I", "dot")}

_DOT = [(0.0, -0.022), (0.014, -0.008)]
_COMMA = [(0.035, -0.03), (0.042, 0.015), (0.025, 0.07), (-0.005, 0.11)]
_SIGNS: dict[str, Variant] = {
    ".": [_DOT],
    ",": [_COMMA],
    ":": [[(0.04, -0.31), (0.052, -0.296)], _DOT],
    ";": [[(0.045, -0.31), (0.057, -0.296)], _COMMA],
    "-": [[(0.0, -0.245), (0.1, -0.258), (0.2, -0.26)]],
    "'": [[(0.035, -0.69), (0.022, -0.62), (0.005, -0.55)]],
    '"': [[(0.035, -0.69), (0.022, -0.62), (0.005, -0.55)], [(0.135, -0.69), (0.122, -0.62), (0.105, -0.55)]],
    "!": [[(0.085, -0.70), (0.06, -0.45), (0.03, -0.17)], _DOT],
    "/": [[(0.0, 0.04), (0.12, -0.33), (0.25, -0.70)]],
    "+": [[(0.0, -0.28), (0.14, -0.29), (0.29, -0.3)], [(0.165, -0.43), (0.15, -0.3), (0.13, -0.15)]],
    "=": [[(0.02, -0.34), (0.14, -0.35), (0.26, -0.36)], [(0.0, -0.19), (0.12, -0.2), (0.24, -0.21)]],
}


def _is_dot(stroke: Stroke) -> bool:
    x0, y0, x1, y1 = _bounds([stroke])
    return y1 < X_HEIGHT - 0.03 and max(x1 - x0, y1 - y0) < 0.18


def _mark(body: Variant, kind: str, char: str) -> Variant:
    """A small mark placed against the letter `body`, a little unsteady like a hand's."""
    rng = random.Random(ord(char))
    x0, top, x1, bottom = _bounds(body)

    def wobble(*points):
        return [(x + rng.uniform(-0.008, 0.008), y + rng.uniform(-0.008, 0.008)) for x, y in points]

    if kind == "cedilla":
        low = [x for s in body for x, y in s if y > bottom - 0.08]
        cx = (min(low) + max(low)) / 2
        y = bottom + 0.005
        return [wobble((cx + 0.015, y), (cx - 0.005, y + 0.06), (cx + 0.045, y + 0.085), (cx + 0.035, y + 0.135),
                       (cx - 0.005, y + 0.165), (cx - 0.055, y + 0.155))]
    high = [x for s in body for x, y in s if y < top + 0.15]
    cx = (min(high) + max(high)) / 2 + 0.015
    y = top - 0.13
    if kind == "breve":
        return [wobble((cx - 0.09, y - 0.035), (cx - 0.055, y + 0.02), (cx, y + 0.038), (cx + 0.055, y + 0.012),
                       (cx + 0.095, y - 0.045))]
    spots = (cx - 0.07, cx + 0.08) if kind == "dots" else (cx,)
    return [wobble((x, y), (x + 0.018, y + 0.016)) for x in spots]


# ---- the hand --------------------------------------------------------------

class Hand:
    """The letters someone wrote: up to `MAX_VARIANTS` versions of each character."""

    def __init__(self):
        self.glyphs: dict[str, list[Variant]] = {}
        self.damaged: Path | None = None    # where an unreadable file was put aside by `load`
        self.locked = False                 # an unreadable file that could not be put aside: never overwrite it
        self._dense: dict[tuple, list] = {}

    @property
    def is_empty(self) -> bool:
        return not self.glyphs

    def variants(self, char: str) -> list[Variant]:
        return self.glyphs.get(char, [])

    def set_variants(self, char: str, variants: list) -> None:
        cleaned = [v for v in (normalize(v) for v in variants) if v][:MAX_VARIANTS]
        if cleaned:
            self.glyphs[char] = cleaned
        else:
            self.glyphs.pop(char, None)
        self._dense.clear()

    def add_variant(self, char: str, strokes) -> bool:
        """False when the strokes are empty or the character already has every version."""
        current = self.variants(char)
        if len(current) >= MAX_VARIANTS or not normalize(strokes):
            return False
        self.set_variants(char, current + [strokes])
        return True

    def set_variant(self, char: str, index: int, strokes) -> bool:
        current = list(self.variants(char))
        if not 0 <= index < len(current):
            return False
        current[index] = strokes
        self.set_variants(char, current)
        return True

    def remove_variant(self, char: str, index: int) -> None:
        current = list(self.variants(char))
        if 0 <= index < len(current):
            del current[index]
            self.set_variants(char, current)

    def clear(self, char: str) -> None:
        self.set_variants(char, [])

    def replace_with(self, other: Hand) -> None:
        self.glyphs = {c: list(v) for c, v in other.glyphs.items()}
        self._dense.clear()

    def missing(self, chars: str | None = None) -> list[str]:
        """The characters (by default the letters and digits) that have not been written yet."""
        return [c for c in dict.fromkeys(required() if chars is None else chars)
                if not c.isspace() and c not in self.glyphs]

    def glyph_source(self, char: str) -> str:
        """"own", "derived" (made from another letter or drawn for you) or "missing"."""
        if char in self.glyphs:
            return "own"
        return "derived" if self._derived(char) else "missing"

    def _derived(self, char: str) -> list[Variant]:
        if char in _MARKED:
            base, kind = _MARKED[char]
            return [v + _mark(v, kind, char) for v in self.variants(base)]
        if char == "ı":
            return [body for v in self.variants("i") if (body := [s for s in v if not _is_dot(s)])]
        if char == "i":
            return [v + _mark(v, "dot", char) for v in self.variants("ı")]
        return [_SIGNS[char]] if char in _SIGNS else []

    def dense(self, char: str, step: float) -> list[Variant]:
        """The versions of a character (own or derived) as smooth curves; kept until the hand changes."""
        key = (char, round(step, 4))
        found = self._dense.get(key)
        if found is None:
            versions = self.variants(char) or self._derived(char)
            found = self._dense[key] = [[smooth_curve(s, step) for s in v] for v in versions]
        return found

    # -- files --------------------------------------------------------------

    def to_json(self) -> str:
        glyphs = {c: [[[round(n, 4) for p in s for n in p] for s in v] for v in variants]
                  for c, variants in self.glyphs.items()}
        return json.dumps({"format": _FORMAT, "version": 1, "glyphs": glyphs}, ensure_ascii=False,
                          separators=(",", ":"))

    @classmethod
    def from_json(cls, text: str | bytes) -> Hand:
        """Read a handwriting file from anywhere; bad entries are left out. ValueError if nothing is usable."""
        hand, _dropped = cls._parse(text)
        if hand.is_empty:
            raise ValueError("no usable handwriting in the data")
        return hand

    @classmethod
    def _parse(cls, text: str | bytes) -> tuple[Hand, bool]:
        """The hand and whether anything had to be left out."""
        if len(text) > MAX_BYTES:
            raise ValueError("the handwriting file is too large")
        try:
            data = json.loads(text)
            if data["format"] != _FORMAT:
                raise ValueError("not a handwriting file")
            entries = data["glyphs"].items()
        except (ValueError, KeyError, TypeError, AttributeError, RecursionError) as e:
            raise ValueError("not a handwriting file") from e
        hand, dropped, budget = cls(), False, MAX_TOTAL_POINTS
        for char, variants in entries:
            if (len(hand.glyphs) >= MAX_GLYPHS or len(char) != 1 or char.isspace() or not char.isprintable()
                    or not isinstance(variants, list)):
                dropped = True
                continue
            good = []
            dropped |= len(variants) > MAX_VARIANTS
            for variant in variants[:MAX_VARIANTS]:
                strokes = _read_variant(variant)
                size = sum(len(s) for s in strokes) if strokes else 0
                if not strokes or size > budget:
                    dropped = True
                    continue
                budget -= size
                good.append(normalize(strokes))
            if good:
                hand.glyphs[char] = good
        return hand, dropped

    @classmethod
    def load(cls, path: Path) -> Hand:
        """The saved handwriting, or an empty one. A damaged file is kept as .bak (see `damaged`)."""
        path = Path(path)
        try:
            with open(path, "rb") as f:
                text = f.read(MAX_BYTES + 1)
        except FileNotFoundError:
            return cls()
        except OSError:
            hand = cls()
            hand.locked, hand.damaged = True, path
            return hand
        try:
            hand, dropped = cls._parse(text)
        except ValueError:
            hand, dropped = cls(), True
        if dropped:
            backup = path.with_name(path.name + ".bak")
            number = 1
            while backup.exists():
                number += 1
                backup = path.with_name(f"{path.name}.{number}.bak")
            try:
                shutil.copy2(path, backup)
                if hand.is_empty:
                    path.unlink()
                hand.damaged = backup
            except OSError:
                hand.locked, hand.damaged = True, path
        return hand

    def save(self, path: Path) -> None:
        """Write the file in one step, so a crash never leaves half of it."""
        path = Path(path)
        if self.locked:
            raise PermissionError(f"not overwriting the unreadable file {path}")
        handle, temp = tempfile.mkstemp(dir=path.parent, prefix=path.name, suffix=".tmp")
        try:
            with os.fdopen(handle, "w", encoding="utf-8") as f:
                f.write(self.to_json())
                f.flush()
                os.fsync(f.fileno())
            os.replace(temp, path)
        finally:
            if os.path.exists(temp):
                os.unlink(temp)


def _read_variant(variant) -> Variant | None:
    """Strokes from the flat number lists of a file; None if nothing in them is usable."""
    if not isinstance(variant, list) or len(variant) > MAX_STROKES:
        return None
    strokes = []
    for flat in variant:
        if not isinstance(flat, list) or len(flat) < 2 or len(flat) % 2 or len(flat) > MAX_POINTS * 2:
            continue
        # the type and size checks come first: math.isfinite fails on huge integers
        if all(type(n) in (int, float) and -LIMIT <= n <= LIMIT for n in flat):
            strokes.append(list(zip(map(float, flat[::2]), map(float, flat[1::2]))))
    return strokes or None


# ---- writing ----------------------------------------------------------------

@dataclass
class Written:
    """Text as pen strokes, in points from the top-left corner of the text box, y down."""
    strokes: list[Stroke] = field(default_factory=list)
    width: float = 0.0
    height: float = 0.0
    missing: list[str] = field(default_factory=list)    # characters left out, in order of appearance
    first_baseline: float = 0.0
    broken: bool = False                                # a word was too long for a line and was cut


_ASCENT, _DROP = 0.92, 0.32     # room above the first baseline and below the last one, em
_BAND = 0.07                    # height of the slices that compare neighbouring shapes, em


class _Glyph:
    """One letter as written this time, placed at `x` within its word."""

    def __init__(self, char: str, strokes: Variant):
        self.char, self.strokes = char, strokes
        self.x = 0.0
        self.left: dict[int, float] = {}
        self.right: dict[int, float] = {}
        for stroke in strokes:
            for x, y in stroke:
                band = math.floor(y / _BAND)
                if x < self.left.get(band, math.inf):
                    self.left[band] = x
                if x > self.right.get(band, -math.inf):
                    self.right[band] = x
        self.xmin, self.ymin, self.xmax, self.ymax = _bounds(strokes)
        # dots and crossbars come after the body; the others can be joined to a neighbour
        self.marks = [i for i, s in enumerate(strokes) if _is_mark(s)]


def _is_mark(stroke: Stroke) -> bool:
    if _length(stroke) < 0.14:
        return True
    x0, y0, x1, y1 = _bounds([stroke])
    return y1 - y0 < 0.1 and x1 - x0 < 0.4 and y0 < -0.25


def _place(prev: _Glyph, cur: _Glyph, gap: float) -> float:
    """Where `cur` starts so that the facing sides of the two shapes are `gap` apart."""
    need = -math.inf
    for band, left in cur.left.items():
        for other, slack in ((band, 0.0), (band - 1, 0.035), (band + 1, 0.035)):
            right = prev.right.get(other)
            if right is not None and right - left - slack > need:
                need = right - left - slack
    boxes = prev.xmax - cur.xmin
    need = boxes if need == -math.inf else max(need, boxes - 0.13)      # do not tuck in too far
    spread = [min(need + cur.left[b] - prev.right[b], 0.4) for b in cur.left if b in prev.right and -7 <= b < 0]
    if spread and cur.char.isalpha():  # two round or open sides look farther apart than their closest points are
        need -= max(0.0, sum(spread) / len(spread) - 0.08) * 0.3
    return prev.x + need + gap


class _Composer:
    def __init__(self, hand: Hand, size: float, seed: int, slant: float, liveliness: float, spacing: float,
                 join: bool):
        self.hand, self.size, self.join = hand, size, join
        self.slant, self.spacing = slant, spacing
        self.lively = 0.3 + 1.4 * max(0.0, min(1.0, liveliness))
        self.rng = random.Random(seed)
        self.step = min(0.025, 0.7 / size)
        self.last: dict[str, int] = {}
        self.missing: dict[str, None] = {}

    def jitter(self, amount: float) -> float:
        return self.rng.uniform(-amount, amount) * self.lively

    def glyph(self, char: str) -> _Glyph | None:
        versions = self.hand.dense(char, self.step)
        if not versions:
            self.missing[char] = None
            return None
        choices = [i for i in range(len(versions)) if i != self.last.get(char)] or [0]
        index = self.last[char] = self.rng.choice(choices)
        return _Glyph(char, self.deform(versions[index]))

    def deform(self, strokes: Variant) -> Variant:
        """A new drawing of the same letter: resized, turned, leaning and gently bent."""
        rng = self.rng
        x0, _, x1, _ = _bounds(strokes)
        cx = (x0 + x1) / 2
        sx, sy = 1 + self.jitter(0.05), 1 + self.jitter(0.055)
        angle, shear = self.jitter(0.04), self.slant + self.jitter(0.045)
        cos, sin = math.cos(angle), math.sin(angle)
        ax, ay = (rng.uniform(0.012, 0.024) * self.lively for _ in range(2))
        fx, gx, fy, gy = (rng.choice((-1, 1)) * rng.uniform(3.5, 8.5) for _ in range(4))
        px, py = rng.uniform(0, math.tau), rng.uniform(0, math.tau)
        out = []
        for stroke in strokes:
            points = []
            for x, y in stroke:
                wx = (x - cx + ax * math.sin(fx * x + gx * y + px)) * sx
                wy = (y + ay * math.sin(fy * x + gy * y + py)) * sy
                wx -= shear * wy
                ry = wy + 0.22
                points.append((cx + wx * cos - ry * sin, wx * sin + ry * cos - 0.22))
            out.append(points)
        return out

    def word(self, text: str, limit: float) -> tuple[list[tuple[list[_Glyph], float]], bool]:
        """The letters of a word placed side by side, cut into pieces no wider than `limit` em."""
        pieces, glyphs, x = [], [], 0.0
        for char in text:
            glyph = self.glyph(char)
            if glyph is None:
                x += 0.42
                glyphs.append(None)
                continue
            previous = glyphs[-1] if glyphs else None
            if previous:
                gap = 0.105 + self.jitter(0.025) + (0.03 if previous.char.isupper() and char.isupper() else 0.0)
                gap += 0.05 if char in ".,;:!?" else 0.0
                glyph.x = _place(previous, glyph, max(0.03, gap) * self.spacing)
            else:
                glyph.x = x - glyph.xmin + (0.09 * self.spacing if glyphs else 0.0)
            if glyphs and glyph.x + glyph.xmax > limit:
                pieces.append((glyphs, x))
                glyphs = []
                glyph.x = -glyph.xmin
            x = max(x if glyphs else 0.0, glyph.x + glyph.xmax)
            glyphs.append(glyph)
        pieces.append((glyphs, x))
        return pieces, len(pieces) > 1

    def strokes(self, glyphs: list[_Glyph | None]) -> Variant:
        """The strokes of one word in writing order, neighbouring letters joined where a hand would."""
        out: Variant = []
        later: Variant = []     # dots and crossbars of a joined run wait until the run ends
        previous, tail = None, None
        run, run_limit = 1, self.rng.randint(3, 6)
        for glyph in glyphs:
            if glyph is None:
                previous = None
                continue
            placed = [[(x + glyph.x, y) for x, y in s] for s in glyph.strokes]
            body = [s for i, s in enumerate(placed) if i not in glyph.marks]
            marks = [s for i, s in enumerate(placed) if i in glyph.marks]
            bridge = None
            if self.join and previous and tail is not None and body and run < run_limit:
                bridge = _bridge(out[tail], body[0], previous, glyph, self.step)
            if bridge is not None:
                out[tail] = out[tail] + bridge + body[0]
                body = body[1:]
                run += 1
                if body:
                    tail = len(out) + len(body) - 1
            else:
                out += later
                later = []
                run, run_limit = 1, self.rng.randint(3, 6)
                tail = len(out) + len(body) - 1 if body else None
            out += body
            later += marks
            previous = glyph
        return out + later


def _direction(points: Stroke, reach: float = 0.07) -> Point:
    """The unit direction in which the pen is moving at the last point."""
    end = points[-1]
    for p in reversed(points):
        d = math.dist(p, end)
        if d >= reach:
            break
    d = math.dist(p, end) or 1.0
    return (end[0] - p[0]) / d, (end[1] - p[1]) / d


def _bridge(before: Stroke, after: Stroke, left: _Glyph, right: _Glyph, step: float) -> Stroke | None:
    """The curve from the end of one letter into the start of the next, or None if a hand would lift."""
    # a dotless i run into the next letter would read as a u
    if not (left.char.islower() and right.char.islower()) or left.char == "ı":
        return None
    end, start = before[-1], after[0]
    heading = _direction(before)
    gap = math.dist(end, start)
    if not (-0.34 <= end[1] <= 0.08 and end[0] >= left.x + left.xmax - 0.09 and heading[0] > 0.25
            and heading[1] < 0.55):
        return None
    if not (-0.52 <= start[1] <= 0.06 and start[0] <= right.x + right.xmin + 0.15 and -0.02 < start[0] - end[0]
            and 0.03 < gap < 0.42):
        return None
    cx, cy = (start[0] - end[0]) / gap, (start[1] - end[1]) / gap
    c1 = (end[0] + heading[0] * gap * 0.4, end[1] + heading[1] * gap * 0.4)
    c2 = (start[0] - cx * gap * 0.3 - gap * 0.08, start[1] - cy * gap * 0.3 + gap * 0.04)
    count = max(3, math.ceil(gap * 1.2 / step))
    curve = []
    for k in range(1, count):
        t = k / count
        a, b, c, d = (1 - t) ** 3, 3 * t * (1 - t) ** 2, 3 * t * t * (1 - t), t ** 3
        curve.append((a * end[0] + b * c1[0] + c * c2[0] + d * start[0],
                      a * end[1] + b * c1[1] + c * c2[1] + d * start[1]))
    # away from both ends the join must not cross or touch the letters themselves
    inner = [p for p in curve if math.dist(p, end) > 0.08 and math.dist(p, start) > 0.08]
    if inner:
        for glyph in (left, right):
            for stroke in glyph.strokes:
                for x, y in stroke[::2]:
                    if any((x + glyph.x - u) ** 2 + (y - v) ** 2 < 0.0014 for u, v in inner):
                        return None
    return curve


def compose(hand: Hand, text: str, size: float, width: float, *, seed: int = 0, slant: float = 0.0,
            liveliness: float = 0.5, spacing: float = 1.0, line_height: float = 1.45, join: bool = True,
            align: str = "left") -> Written:
    """Write `text` with the letters of `hand`, `size` points per em, wrapped at `width` points.

    The same seed gives the same writing. `slant` is a shear (positive leans right), `liveliness` 0..1 how
    much the writing varies, `align` "left", "center" or "right".
    """
    size = max(1.0, float(size))
    w = _Composer(hand, size, seed, slant, liveliness, spacing, join)
    text = unicodedata.normalize("NFC", text[:MAX_TEXT]).replace("\r\n", "\n").replace("\r", "\n")
    text = text.translate(_TYPED)
    room = max(0.6, width / size)
    lines: list[tuple[list, float, float]] = []     # words with their x, the used width, the margin
    broken = False
    for paragraph in text.split("\n"):
        margin = w.rng.uniform(0, 0.11) * w.lively if align == "left" else 0.0
        words, x = [], 0.0
        for i, word in enumerate(paragraph.split(" ")):
            space = max(0.24, 0.36 + w.jitter(0.07)) * spacing if i else 0.0
            if not word:
                x += space
                continue
            pieces, cut = w.word(word, room - margin)
            broken |= cut
            for n, (glyphs, piece) in enumerate(pieces):
                if n or (words and x + space + piece > room - margin):
                    lines.append((words, words[-1][1] + words[-1][2] if words else 0.0, margin))
                    margin = w.rng.uniform(0, 0.11) * w.lively if align == "left" else 0.0
                    words, x, space = [], 0.0, 0.0
                elif not words and x + space + piece > room - margin:
                    x, space = 0.0, 0.0     # leading spaces give way to the word
                x += space
                words.append((glyphs, x, piece))
                x += piece
                space = 0.0
        lines.append((words, words[-1][1] + words[-1][2] if words else 0.0, margin))

    result = Written(first_baseline=_ASCENT * size, missing=list(w.missing), broken=broken)
    point_step = 0.65
    for number, (words, used, margin) in enumerate(lines):
        slope = w.jitter(0.0045)
        if used * abs(slope) > 0.09:    # a long line may not drift into its neighbour
            slope = math.copysign(0.09 / used, slope)
        swell, period, phase = 0.016 * w.lively, w.rng.uniform(3.0, 6.0), w.rng.uniform(0, math.tau)
        baseline = result.first_baseline + number * line_height * size
        shift = margin
        if align in ("center", "right"):
            shift = max(0.0, room - used) * (0.5 if align == "center" else 1.0)
        for glyphs, word_x, _ in words:
            lift = w.jitter(0.012)
            for glyph in glyphs:
                if glyph is not None:
                    dy = w.jitter(0.01)
                    glyph.strokes = [[(x, y + dy) for x, y in s] for s in glyph.strokes]
            for stroke in w.strokes(glyphs):
                points = []
                for x, y in stroke:
                    along = shift + word_x + x
                    y += lift + slope * (along - used / 2) + swell * math.sin(along * math.tau / period + phase)
                    points.append((max(0.0, along * size), baseline + y * size))
                points = _resample(points, point_step)
                if len(points) == 1 or _length(points) < 0.3:
                    x, y = points[0]
                    points = [(x, y), (x + 0.3, y + 0.2)]
                result.strokes.append(points)
    result.width = max((x for s in result.strokes for x, _ in s), default=0.0)
    result.height = result.first_baseline + ((len(lines) - 1) * line_height + _DROP) * size
    return result


def fit_size(hand: Hand, text: str, width: float, height: float, max_size: float, **options) -> float:
    """The largest size up to `max_size` at which `text` fits the box, without cutting words if it can.

    `options` are those of `compose`; pass the same ones when writing.
    """
    smallest = min(4.0, max_size)

    def fits(size: float, whole_words: bool) -> bool:
        written = compose(hand, text, size, width, **options)
        return written.height <= height and written.width <= width + 0.5 and not (whole_words and written.broken)

    for whole_words in (True, False):
        if fits(max_size, whole_words):
            return max_size
        if not fits(smallest, whole_words):
            continue
        low, high = smallest, max_size
        for _ in range(10):
            middle = (low + high) / 2
            low, high = (middle, high) if fits(middle, whole_words) else (low, middle)
        return low
    return smallest
