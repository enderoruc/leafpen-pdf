"""Hand-drawn strokes snap to clean shapes, and doubtful ones are left alone."""
import math
import random

import pytest

from leafpen.core.shapes import recognize

SIZES = [20, 45, 130, 600]
SEEDS = range(6)


def stroke(corners, size, seed, noise=0.012, hold=True):
    """A shaky, unevenly sampled polyline through `corners`, ending with the pen held still."""
    rng = random.Random(seed)
    jitter = max(size * noise, 0.2)
    out = []
    for (ax, ay), (bx, by) in zip(corners, corners[1:]):
        d = math.hypot(bx - ax, by - ay)
        t = 0.0
        while t < d:
            f = t / d
            out.append((ax + (bx - ax) * f + rng.uniform(-jitter, jitter),
                        ay + (by - ay) * f + rng.uniform(-jitter, jitter)))
            t += rng.uniform(0.5, 2.0) * max(size * 0.02, 0.6)
    out.append(corners[-1])
    if hold:
        x, y = corners[-1]
        out += [(x + rng.uniform(-0.3, 0.3), y + rng.uniform(-0.3, 0.3)) for _ in range(80)]
        out += [out[-1]] * 20
    return out


def ellipse(rx, ry, seed, sweep=1.02):
    """Corner list of an ellipse from a random start in a random direction."""
    rng = random.Random(seed)
    start, way = rng.uniform(0, math.tau), rng.choice((1, -1))
    n = 90
    return [(300 + rx * math.cos(start + way * sweep * math.tau * i / n),
             200 + ry * math.sin(start + way * sweep * math.tau * i / n)) for i in range(n + 1)]


def box(w, h, seed, overshoot=0.0, angle=0.0):
    rng = random.Random(seed)
    c = [(-w / 2, -h / 2), (w / 2, -h / 2), (w / 2, h / 2), (-w / 2, h / 2)]
    if rng.random() < 0.5:
        c.reverse()
    i, f = rng.randrange(4), rng.random()  # start anywhere along a side
    a, b = c[i], c[(i + 1) % 4]
    start = (a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f)
    path = [start] + [c[(i + k) % 4] for k in range(1, 5)] + [start]
    if overshoot > 0:
        path.append((start[0] + (b[0] - a[0]) * overshoot, start[1] + (b[1] - a[1]) * overshoot))
    elif overshoot < 0:
        path[-1] = (start[0] + (a[0] - start[0]) * min(1.0, -overshoot / max(f, 1e-6)),
                    start[1] + (a[1] - start[1]) * min(1.0, -overshoot / max(f, 1e-6)))
    cos, sin = math.cos(math.radians(angle)), math.sin(math.radians(angle))
    return [(300 + x * cos - y * sin, 200 + x * sin + y * cos) for x, y in path]


def arrow(size, degrees, seed, style):
    """Shaft, then a head without lifting the pen."""
    rng = random.Random(seed)
    a = math.radians(degrees)
    tip = (300 + size * math.cos(a), 200 + size * math.sin(a))
    length, spread = size * rng.uniform(0.18, 0.3), math.radians(rng.uniform(28, 40))
    left, right = ((tip[0] - length * math.cos(a + s * spread), tip[1] - length * math.sin(a + s * spread))
                   for s in (1, -1))
    head = {"retrace": [tip, left, tip, right], "triangle": [tip, left, right, tip],
            "once": [tip, right, tip, left]}[style]
    return [(300, 200)] + head


@pytest.mark.parametrize("size", SIZES)
@pytest.mark.parametrize("degrees", [0, 2, 33, 90, 141, 180, 268])
def test_line(size, degrees):
    a = math.radians(degrees)
    end = (100 + size * math.cos(a), 100 + size * math.sin(a))
    for seed in SEEDS:
        shape = recognize(stroke([(100, 100), end], size, seed, noise=0.01))
        assert shape and shape.kind == "line", (seed, shape)
        assert math.dist(shape.start, (100, 100)) < size * 0.08 + 1
        assert math.dist(shape.end, end) < size * 0.08 + 1
        if degrees in (0, 2, 180):
            assert shape.start[1] == shape.end[1]
        if degrees in (90, 268):
            assert shape.start[0] == shape.end[0]


@pytest.mark.parametrize("size", [45, 130, 600])
@pytest.mark.parametrize("style", ["retrace", "triangle", "once"])
def test_arrow(size, style):
    for seed in SEEDS:
        degrees = random.Random(seed + 50).uniform(0, 360)
        path = arrow(size, degrees, seed, style)
        shape = recognize(stroke(path, size, seed, noise=0.008))
        assert shape and shape.kind == "arrow", (seed, shape)
        assert math.dist(shape.end, path[1]) < size * 0.1
        assert math.dist(shape.start, path[0]) < size * 0.1


@pytest.mark.parametrize("size", SIZES)
@pytest.mark.parametrize("ratio", [1.0, 0.6, 0.3])
def test_rect(size, ratio):
    w, h = size, size * ratio
    if h < 12:
        pytest.skip("too flat to be told from a line")
    for seed in SEEDS:
        overshoot = [0.0, 0.1, -0.08][seed % 3]
        shape = recognize(stroke(box(w, h, seed, overshoot), size, seed, noise=0.008))
        assert shape and shape.kind == "rect", (seed, shape)
        x0, y0, x1, y1 = shape.rect
        assert abs((x1 - x0) - w) < size * 0.12 and abs((y1 - y0) - h) < size * 0.12


@pytest.mark.parametrize("size", SIZES)
@pytest.mark.parametrize("ratio", [1.0, 0.6, 0.35])
def test_ellipse(size, ratio):
    if size * ratio < 12:
        pytest.skip("too flat to be told from a line")
    for seed in SEEDS:
        sweep = [1.0, 1.08, 0.95][seed % 3]
        shape = recognize(stroke(ellipse(size / 2, size * ratio / 2, seed, sweep), size, seed, noise=0.01))
        assert shape and shape.kind == "ellipse", (seed, shape)
        x0, y0, x1, y1 = shape.rect
        assert abs((x1 - x0) - size) < size * 0.12 and abs((y1 - y0) - size * ratio) < size * 0.12


def test_nearly_even_shapes_become_square_and_circle():
    for path in (box(200, 186, 1), ellipse(100, 93, 1)):
        x0, y0, x1, y1 = recognize(stroke(path, 200, 1)).rect
        assert x1 - x0 == pytest.approx(y1 - y0)


def _negatives(size):
    s = size
    spiral = [(300 + s * i / 300 * math.cos(i / 12), 200 + s * i / 300 * math.sin(i / 12)) for i in range(150)]
    wave = [(100 + s * i / 100, 200 + s * 0.12 * math.sin(i / 100 * 3 * math.tau)) for i in range(101)]
    zigzag = [(100 + s * i / 8, 200 + s * 0.2 * (i % 2)) for i in range(9)]
    rng = random.Random(7)
    scribble = [(100 + s * i / 40 + rng.uniform(-s, s) * 0.08, 200 + rng.uniform(-s, s) * 0.2) for i in range(40)]
    loops = [(100 + s * t / 30 + s * 0.12 * math.cos(t), 200 + s * 0.15 * math.sin(t)) for t in
             (i / 6 for i in range(180))]
    eight = [(300 + s / 2 * math.sin(i / 50 * math.pi), 200 + s / 4 * math.sin(i / 25 * math.pi))
             for i in range(101)]
    return {
        "triangle": [(300, 200), (300 + s, 200), (300 + s / 2, 200 - s * 0.85), (300, 200)],
        "right triangle": [(300, 200), (300 + s, 200), (300, 200 - s * 0.7), (300, 200)],
        "diamond": box(s, s, 2, angle=45),
        "tilted square": box(s, s, 3, angle=20),
        "tilted rect": box(s, s * 0.5, 4, angle=35),
        "parallelogram": [(300, 200), (300 + s, 200), (300 + s * 1.3, 200 - s * 0.6),
                          (300 + s * 0.3, 200 - s * 0.6), (300, 200)],
        "open u": [(300, 200), (300, 200 + s), (300 + s, 200 + s), (300 + s, 200)],
        "half circle": ellipse(s / 2, s / 2, 3, sweep=0.5),
        "three quarter circle": ellipse(s / 2, s / 2, 3, sweep=0.72),
        "double circle": ellipse(s / 2, s / 2, 3, sweep=2.0),
        "corner": [(100, 100), (100, 100 + s), (100 + s, 100 + s)],
        "check mark": [(100, 100), (100 + s * 0.3, 100 + s * 0.3), (100 + s, 100 - s * 0.4)],
        "one barb": [(100, 100), (100 + s, 100), (100 + s * 0.75, 100 - s * 0.18)],
        "there and back": [(100, 100), (100 + s, 100), (100, 102)],
        "spiral": spiral, "wave": wave, "zigzag": zigzag, "scribble": scribble, "handwriting": loops,
        "figure eight": eight,
    }


@pytest.mark.parametrize("size", [60, 200, 600])
@pytest.mark.parametrize("name", sorted(_negatives(1)))
def test_negatives(name, size):
    for seed in SEEDS:
        assert recognize(stroke(_negatives(size)[name], size, seed, noise=0.006)) is None, seed


def test_dots_and_empty_input():
    rng = random.Random(1)
    assert recognize([]) is None
    assert recognize([(5, 5)]) is None
    assert recognize([(5, 5)] * 50) is None
    assert recognize([(5 + rng.uniform(-3, 3), 5 + rng.uniform(-3, 3)) for _ in range(60)]) is None
