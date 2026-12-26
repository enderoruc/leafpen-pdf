"""Recognize a hand-drawn stroke as a line, arrow, rectangle or ellipse.

Deliberately strict: a wrong snap is worse than none, so anything doubtful gives None.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

Point = tuple[float, float]

MIN_SIZE = 14.0       # bounding box diagonal below which a stroke is a dot, not a shape
SNAP_DEGREES = 4.0    # nearly horizontal or vertical lines are straightened
SQUARE_RATIO = 0.9    # short / long side above this gives a square or circle
SAMPLES = 128
FIT_LIMIT = 0.07      # mean distance from the ideal outline, relative to the half sides
STRAY_LIMIT = 0.12    # points farther than this are strays; a slanted side makes many
STRAY_SHARE = 0.08


@dataclass(frozen=True)
class Shape:
    kind: str                                   # "line", "arrow", "rect" or "ellipse"
    rect: tuple[float, float, float, float] | None = None      # x0, y0, x1, y1 for rect and ellipse
    start: Point | None = None    # for line and arrow (arrow tip = end)
    end: Point | None = None


def recognize(points: list[Point]) -> Shape | None:
    if len(points) < 2:
        return None
    xs, ys = [p[0] for p in points], [p[1] for p in points]
    size = math.hypot(max(xs) - min(xs), max(ys) - min(ys))
    if size < MIN_SIZE:
        return None
    pts = _resample(_thin(points, max(size * 0.015, 1.2)), SAMPLES)
    return _line(pts) or _arrow(pts) or _closed(pts)


def _thin(points: list[Point], step: float) -> list[Point]:
    """Drop points closer than `step`: the trembling of a pen held still would otherwise add length."""
    out = [points[0]]
    for p in points[1:]:
        if math.dist(p, out[-1]) >= step:
            out.append(p)
    return out


def _resample(points: list[Point], n: int) -> list[Point]:
    """`n` points evenly spaced along the stroke."""
    lengths = [0.0]
    for a, b in zip(points, points[1:]):
        lengths.append(lengths[-1] + math.dist(a, b))
    out, i = [], 0
    for k in range(n):
        s = lengths[-1] * k / (n - 1)
        while i < len(points) - 2 and lengths[i + 1] < s:
            i += 1
        a, b = points[i], points[min(i + 1, len(points) - 1)]
        seg = lengths[min(i + 1, len(points) - 1)] - lengths[i]
        f = min(max((s - lengths[i]) / seg, 0.0), 1.0) if seg else 0.0
        out.append((a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f))
    return out


def _length(points: list[Point]) -> float:
    return sum(math.dist(a, b) for a, b in zip(points, points[1:]))


def _segment_distance(p: Point, a: Point, b: Point) -> float:
    dx, dy = b[0] - a[0], b[1] - a[1]
    d2 = dx * dx + dy * dy
    f = min(max(((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / d2, 0.0), 1.0) if d2 else 0.0
    return math.hypot(p[0] - a[0] - f * dx, p[1] - a[1] - f * dy)


def _is_straight(points: list[Point]) -> bool:
    a, b = points[0], points[-1]
    chord = math.dist(a, b)
    if chord < MIN_SIZE * 0.75 or _length(points) > chord * 1.2:
        return False
    return max(_segment_distance(p, a, b) for p in points) <= max(chord * 0.04, 1.2)


def _snap_axis(start: Point, end: Point) -> tuple[Point, Point]:
    dx, dy = end[0] - start[0], end[1] - start[1]
    angle = math.degrees(math.atan2(abs(dy), abs(dx)))
    if angle <= SNAP_DEGREES:
        y = (start[1] + end[1]) / 2
        return (start[0], y), (end[0], y)
    if angle >= 90 - SNAP_DEGREES:
        x = (start[0] + end[0]) / 2
        return (x, start[1]), (x, end[1])
    return start, end


def _line(pts: list[Point]) -> Shape | None:
    if not _is_straight(pts):
        return None
    start, end = _snap_axis(pts[0], pts[-1])
    return Shape("line", start=start, end=end)


def _arrow(pts: list[Point]) -> Shape | None:
    """A straight shaft followed, in the same stroke, by a barb on each side of its end."""
    start = pts[0]
    far = max(math.dist(start, p) for p in pts)
    first = next(i for i, p in enumerate(pts) if math.dist(start, p) >= far * 0.95)
    # the corner itself is the farthest point of the first visit, not the first one near it
    stop = first
    while stop + 1 < len(pts) and math.dist(start, pts[stop + 1]) >= math.dist(start, pts[stop]):
        stop += 1
    tip = pts[stop]
    shaft, head = pts[:stop + 1], pts[stop:]
    length = math.dist(start, tip)
    if len(shaft) < 2 or len(head) < 4 or not _is_straight(shaft):
        return None
    if _length(head) < length * 0.2 or max(math.dist(tip, p) for p in head) > length * 0.6:
        return None
    ux, uy = (tip[0] - start[0]) / length, (tip[1] - start[1]) / length
    # head points as (distance back from the tip, offset sideways)
    local = [((tip[0] - x) * ux + (tip[1] - y) * uy, (tip[0] - x) * uy - (tip[1] - y) * ux) for x, y in head]
    if min(back for back, _ in local) < -length * 0.08:
        return None
    barbs = []
    for sign in (1, -1):
        back, side = max(local, key=lambda q: q[1] * sign)
        angle = math.degrees(math.atan2(side * sign, back))
        if side * sign < length * 0.05 or not 12 <= angle <= 75 or math.hypot(back, side) < length * 0.08:
            return None
        barbs.append((back, side))
    # everything drawn after the tip has to belong to the head, or this is some other scribble
    a, b, o = barbs[0], barbs[1], (0.0, 0.0)
    slack = max(length * 0.05, 1.5)
    if any(min(_segment_distance(q, o, a), _segment_distance(q, o, b), _segment_distance(q, a, b)) > slack
           for q in local):
        return None
    start, tip = _snap_axis(start, tip)
    return Shape("arrow", start=start, end=tip)


def _closed(pts: list[Point]) -> Shape | None:
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    w, h = max(xs) - min(xs), max(ys) - min(ys)
    if min(w, h) < max(8.0, 0.12 * max(w, h)):
        return None
    # where the stroke comes back to its beginning; what follows is overshoot
    tail = range(len(pts) * 7 // 10, len(pts))
    cut = min(tail, key=lambda i: math.dist(pts[i], pts[0]))
    head = range(len(pts) * 3 // 10)
    gap = min(math.dist(pts[cut], pts[0]), min(math.dist(pts[i], pts[-1]) for i in head))
    if gap > 0.18 * math.hypot(w, h):
        return None
    if math.dist(pts[cut], pts[0]) <= gap * 1.5 + 0.03 * math.hypot(w, h):
        loop = pts[:cut + 1]
    else:
        loop = pts
    loop = _resample(loop + [loop[0]], SAMPLES)
    if not _goes_round_once(loop):
        return None

    xs, ys = sorted(p[0] for p in loop), sorted(p[1] for p in loop)
    round_box = (xs[1], ys[1], xs[-2], ys[-2])
    square_box = (_side(xs, False), _side(ys, False), _side(xs, True), _side(ys, True))
    ellipse_error = _fit(loop, round_box, math.hypot)
    rect_error = _fit(loop, square_box, lambda u, v: max(abs(u), abs(v)))
    if min(ellipse_error, rect_error) > FIT_LIMIT:
        return None
    if ellipse_error <= rect_error:
        return Shape("ellipse", rect=_even(round_box))
    return Shape("rect", rect=_even(square_box))


def _goes_round_once(loop: list[Point]) -> bool:
    cx = (min(p[0] for p in loop) + max(p[0] for p in loop)) / 2
    cy = (min(p[1] for p in loop) + max(p[1] for p in loop)) / 2
    angles = [math.atan2(y - cy, x - cx) for x, y in loop]
    steps = [(b - a + math.pi) % math.tau - math.pi for a, b in zip(angles, angles[1:])]
    total, travelled = abs(sum(steps)), sum(map(abs, steps))
    return abs(total - math.tau) < 0.5 and travelled < math.tau * 1.3


def _side(values: list[float], high: bool) -> float:
    """Where one side of a rectangle lies: the median of the points near that extreme."""
    edge = values[-1] if high else values[0]
    reach = (values[-1] - values[0]) * 0.1
    near = [v for v in values if abs(v - edge) <= reach]
    return near[len(near) // 2]


def _fit(loop: list[Point], box, radius) -> float:
    """Mean distance from the outline that `radius` describes, in units of the box's half sides;
    infinite when too much of the stroke strays from it."""
    x0, y0, x1, y1 = box
    cx, cy, a, b = (x0 + x1) / 2, (y0 + y1) / 2, (x1 - x0) / 2, (y1 - y0) / 2
    if a <= 0 or b <= 0:
        return math.inf
    errors = [abs(radius((x - cx) / a, (y - cy) / b) - 1) for x, y in loop]
    if sum(e > STRAY_LIMIT for e in errors) > len(errors) * STRAY_SHARE:
        return math.inf
    return sum(errors) / len(errors)


def _even(box) -> tuple[float, float, float, float]:
    x0, y0, x1, y1 = box
    w, h = x1 - x0, y1 - y0
    if min(w, h) / max(w, h) >= SQUARE_RATIO:
        cx, cy, half = (x0 + x1) / 2, (y0 + y1) / 2, (w + h) / 4
        return (cx - half, cy - half, cx + half, cy + half)
    return box
