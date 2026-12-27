"""Small physics for loose letters: falling, tumbling, piling up, being stirred.

Position-based dynamics on circles. A letter is one circle; a wide piece (a word) is a stick of up to
three. Everything is plain lists and local variables: 2,000 circles have to fit in a few milliseconds
of pure Python. Large piles are calculated 30 times a second instead of 60, half a step per screen
frame, and the frames in between are interpolated (`halfway`). Lengths are pixels, speeds are pixels
per 1/60 s.
"""
from __future__ import annotations

import math
import random

FULL_RATE = 900  # up to this many circles are calculated 60 times a second
_AIR = 0.996  # speed kept per step
_WALL_GRIP = 0.86  # speed along a wall or the floor kept per touch
_REST = 0.32  # speed given back by the floor
_CONTACT_GRIP = 0.9  # speed kept by a letter that touches others
_CALM_STEPS = 16  # this long almost without movement and a letter goes to sleep


class Pile:
    """The loose letters of one page, inside a box."""

    def __init__(self, sizes: list[tuple[float, float, float, float]], unit: float = 1.0, seed: int | None = None):
        """`sizes`: center x, center y, width, height of every piece; `unit` = pixels per screen pixel."""
        self.unit = unit
        self.gravity = 0.42 * unit  # speed gained per 1/60 s
        self._rng = random.Random(seed)
        self.left = self.top = 0.0
        self.right = self.floor = 1e9
        self.x: list[float] = []
        self.y: list[float] = []
        self._px: list[float] = []  # the position one step ago: the difference is the speed
        self._py: list[float] = []
        self._r: list[float] = []
        self._owner: list[int] = []
        self._calm: list[int] = []
        self.parts: list[tuple[int, int]] = []  # first circle and number of circles of every piece
        self._gap: list[float] = []  # distance between the first and the last circle of a stick
        self.angle: list[float] = []  # degrees
        self._spin: list[float] = []
        self.free: list[bool] = []  # whether the piece was let go
        self._sticks: list[int] = []
        for piece, (cx, cy, w, h) in enumerate(sizes):
            r = max(1.2 * unit, min(w, h) * 0.5 if max(w, h) > 2.2 * min(w, h) else (w + h) * 0.235)
            count = 1 if w < 2.2 * h else min(3, max(2, round(w / (2.4 * r))))
            gap = max(0.0, w - 2 * r) if count > 1 else 0.0
            self.parts.append((len(self.x), count))
            self._gap.append(gap)
            if count > 1:
                self._sticks.append(piece)
            for i in range(count):
                x = cx + (i / (count - 1) - 0.5) * gap if count > 1 else cx
                self.x.append(x)
                self.y.append(cy)
                self._r.append(r)
                self._owner.append(piece)
                self._calm.append(0)
            self.angle.append(0.0)
            self._spin.append(0.0)
            self.free.append(False)
        self._px, self._py = list(self.x), list(self.y)
        small = sorted(self._r)
        self._reach = max(2.0, small[int(len(small) * 0.92)] * 2 if small else 2.0)  # grid cell
        self._is_big = [2 * r > self._reach + 1e-9 for r in self._r]
        self._big = [i for i, big in enumerate(self._is_big) if big]
        self._touch = [0] * len(self.x)  # 1: touches others, 2: lies on one
        self._ball = 0.0  # somewhat more than the radius of a ball of all letters that `gather` holds
        self.awake = 0
        self.pace = 1 if len(self.x) <= FULL_RATE else 2  # screen frames per step
        self._work = None  # a step that is half done
        self.now = self._poses()  # center x, center y, angle (degrees, clockwise) of every piece
        self.before = self.now  # the same one step earlier

    def set_box(self, left: float, top: float, right: float, floor: float) -> None:
        """Walls, ceiling and floor; everything wakes up when they move."""
        if (left, top, right, floor) != (self.left, self.top, self.right, self.floor):
            self.left, self.top, self.right, self.floor = left, top, right, floor
            self._wake_all()

    def _wake_all(self) -> None:
        self._calm = [0] * len(self._calm)

    def release(self, piece: int, vx: float = 0.0, vy: float = 0.0, spin: float = 0.0) -> None:
        """Let a piece go (speeds in pixels and degrees per step)."""
        if self.free[piece]:
            return
        self.free[piece] = True
        first, count = self.parts[piece]
        for i in range(first, first + count):
            tilt = (i - first - (count - 1) / 2) * spin * 0.02 * self._r[i]
            self._px[i] = self.x[i] - vx * self.pace
            self._py[i] = self.y[i] - (vy + tilt) * self.pace
            self._calm[i] = 0
        self._spin[piece] = spin

    # ---- pushing the letters around --------------------------------------------

    def jolt(self, dx: float, dy: float) -> None:
        """The whole box was moved: the letters stay behind, each a little differently."""
        dx, dy = dx * self.pace, dy * self.pace
        px, py, calm, owner, free = self._px, self._py, self._calm, self._owner, self.free
        noise = self._rng.random
        for i in range(len(px)):
            if free[owner[i]]:
                k = 0.7 + 0.6 * noise()
                px[i] -= dx * k
                py[i] -= dy * k
                calm[i] = 0

    def stir(self, x: float, y: float, dx: float, dy: float, radius: float) -> None:
        """The mouse moved to (x, y) by (dx, dy): letters nearby are pushed aside and carried along."""
        X, Y, px, py, calm, owner, free = self.x, self.y, self._px, self._py, self._calm, self._owner, self.free
        dx, dy = dx * self.pace, dy * self.pace
        speed = math.hypot(dx, dy)
        limit = 26 * self.unit
        carry = min(1.0, limit / speed) if speed else 0.0
        lo, hi = x - radius, x + radius
        for i, xi in enumerate(X):
            if lo < xi < hi:
                ex, ey = xi - x, Y[i] - y
                d2 = ex * ex + ey * ey
                if d2 < radius * radius and free[owner[i]]:
                    near = 1 - math.sqrt(d2) / radius
                    d = math.sqrt(d2) or 1.0
                    push = near * (0.6 * self.unit + 0.12 * min(speed, limit))
                    k = near * 0.5
                    vx, vy = xi - px[i], Y[i] - py[i]
                    vx += (dx * carry - vx) * k + ex / d * push
                    vy += (dy * carry - vy) * k + ey / d * push
                    px[i], py[i] = xi - vx, Y[i] - vy
                    calm[i] = 0
                    self._spin[owner[i]] += (dx * ey - dy * ex) / d * near * 0.12

    def gather(self, x: float, y: float, radius: float) -> None:
        """The mouse button is held (call it every frame): letters in reach swirl around the pointer."""
        if self._work is not None:  # the speeds count at the start of a step; that frame gets the whole push
            return
        X, Y, px, py, calm, owner, free = self.x, self.y, self._px, self._py, self._calm, self._owner, self.free
        times = self.pace
        lo, hi, pull = x - radius, x + radius, 1.5 * self.unit * times ** 3
        kept, lift = 0.93 ** times, self.gravity * times ** 3
        core = max(18 * self.unit, self._ball)  # inside it there is no pull: squeezed letters cost a lot of time
        held = 0.0
        for i, xi in enumerate(X):
            if lo < xi < hi:
                ex, ey = x - xi, y - Y[i]
                d = math.hypot(ex, ey) or 1.0
                if d < radius and free[owner[i]]:
                    held += self._r[i] ** 2
                    k = pull * (1 - 0.55 * d / radius) * min(1.0, d / core)
                    ax, ay = ex / d, ey / d
                    # inwards, a little sideways, against gravity, and braked so that a ball forms
                    px[i] = xi - (xi - px[i]) * kept - (ax * k - ay * k * 0.55)
                    py[i] = Y[i] - (Y[i] - py[i]) * kept - (ay * k + ax * k * 0.55) + lift
                    calm[i] = 0
                    self._spin[owner[i]] += (self._rng.random() - 0.5) * 2
        self._ball = 1.5 * math.sqrt(held)

    def burst(self, x: float, y: float, radius: float, power: float) -> None:
        """Throw the letters around (x, y) outwards and up."""
        X, Y, px, py, calm, owner, free = self.x, self.y, self._px, self._py, self._calm, self._owner, self.free
        for i, xi in enumerate(X):
            ex, ey = xi - x, Y[i] - y
            d = math.hypot(ex, ey)
            if d < radius and free[owner[i]]:
                k = power * self.unit * self.pace * (1 - d / radius) * (0.6 + 0.8 * self._rng.random())
                turn = self._rng.uniform(-0.5, 0.5)
                a = math.atan2(ey, ex) + turn
                px[i] -= math.cos(a) * k
                py[i] -= math.sin(a) * k * 0.8 - 0.45 * k
                calm[i] = 0
                self._spin[owner[i]] += self._rng.uniform(-14, 14)

    # ---- time ------------------------------------------------------------------

    def frame(self) -> bool:
        """Advance by one screen frame (1/60 s). True when the poses changed."""
        if self.pace == 1:
            self._work = self._phases()
            next(self._work)
        elif self._work is None:
            self._work = self._phases()
            next(self._work)
            return self.now is not self.before
        next(self._work, None)
        self._work = None
        moving = self.awake > 0
        self.before, self.now = self.now, self._poses() if moving else self.now
        return moving or self.now is not self.before

    def _phases(self):
        self._move()
        jobs = self._contacts() if self.awake else []
        half = len(jobs) // 3  # the move has already taken its share of the first frame
        self._push_apart(jobs[:half])
        yield
        self._push_apart(jobs[half:])
        self._straighten()
        self._turn()

    def _poses(self) -> list[tuple[float, float, float]]:
        x, y, angle = self.x, self.y, self.angle
        out = []
        for piece, (first, count) in enumerate(self.parts):
            if count == 1:
                out.append((x[first], y[first], angle[piece]))
            else:
                last = first + count - 1
                out.append(((x[first] + x[last]) / 2, (y[first] + y[last]) / 2, angle[piece]))
        return out

    @property
    def halfway(self) -> bool:
        """The current screen frame lies in the middle between `before` and `now` (otherwise it is `now`)."""
        return self.pace == 2 and self._work is None and self.before is not self.now

    def _move(self) -> None:
        X, Y, PX, PY, R, calm, owner, free, touch = (self.x, self.y, self._px, self._py, self._r, self._calm,
                                                     self._owner, self.free, self._touch)
        pace = self.pace
        left, right, top, floor, g = self.left, self.right, self.top, self.floor, self.gravity * pace ** 2
        fastest = (30 if pace == 1 else 44) * self.unit  # a faster letter could jump through others
        still, bounce = 0.22 * self.unit * pace, 3 * g
        air, contact_grip, wall_grip = _AIR ** pace, _CONTACT_GRIP ** pace, _WALL_GRIP ** pace
        awake = 0
        for i, xi in enumerate(X):
            c = calm[i]
            if c >= _CALM_STEPS or not free[owner[i]]:
                continue
            awake += 1
            yi, r = Y[i], R[i]
            vx, vy = xi - PX[i], yi - PY[i]
            calm[i] = c + 1 if -still < vx < still and -still < vy < still else 0
            if touch[i]:  # rubbing against others
                if calm[i]:  # almost at rest: no trembling
                    vx *= 0.6
                    vy *= 0.6
                vx *= contact_grip
                if touch[i] == 2:
                    vy = vy * contact_grip - g * 0.75  # mostly carried by them; the full weight would squash the pile
                else:
                    vy *= air
                touch[i] = 0
            else:
                vx *= air
                vy *= air
            vy += g
            if not (-fastest < vx < fastest and -fastest < vy < fastest):
                k = fastest / max(abs(vx), abs(vy))
                vx *= k
                vy *= k
            PX[i], PY[i] = xi, yi
            xi += vx
            yi += vy
            if yi > floor - r:
                yi = floor - r
                PY[i] = yi + vy * _REST if vy > bounce else yi
                PX[i] = xi - vx * wall_grip
            elif yi < top + r and vy < 0:
                yi = top + r
                PY[i] = yi + vy * _REST
            if xi < left + r:
                xi = left + r
                PX[i] = xi + vx * _REST
            elif xi > right - r:
                xi = right - r
                PX[i] = xi + vx * _REST
            X[i], Y[i] = xi, yi
        self.awake = awake

    def _contacts(self) -> list[tuple[list[int], list[int]]]:
        """Which circles to test against which: (circles of a grid cell, these and those in the cells around)."""
        X, Y, owner, free = self.x, self.y, self._owner, self.free
        inv = 1 / self._reach
        x0 = self.left - self._reach
        y0 = min(Y) - 1
        cols = int((self.right - x0) * inv) + 3
        rows = int((max(Y) - y0) * inv) + 2
        grid: list = [None] * (cols * (rows + 1) + 1)
        for i, xi in enumerate(X):
            if free[owner[i]] and not self._is_big[i]:
                k = int((Y[i] - y0) * inv) * cols + int((xi - x0) * inv)
                got = grid[k]
                if got is None:
                    grid[k] = [i]
                else:
                    got.append(i)
        jobs = []
        calm = self._calm
        for k in range(cols * rows - 1, -1, -1):  # from the floor up, so support travels upwards
            mine = grid[k]
            if mine is not None:
                near = mine[:]
                for other in (grid[k + 1], grid[k + cols - 1], grid[k + cols], grid[k + cols + 1]):
                    if other is not None:
                        near += other
                if len(near) > 1:
                    for i in near:
                        if calm[i] < _CALM_STEPS:  # sleepers do not push each other
                            jobs.append((mine, near))
                            break
        if self._big:
            jobs += self._big_jobs(grid, inv, x0, y0, cols, rows)
        return jobs

    def _push_apart(self, jobs: list[tuple[list[int], list[int]]]) -> None:
        X, Y, PX, PY, R = self.x, self.y, self._px, self._py, self._r
        calm, owner, touch = self._calm, self._owner, self._touch
        sqrt, sleeping = math.sqrt, _CALM_STEPS
        hard = 2.2 * self.unit * self.pace
        for mine, near in jobs:
            n = 0
            for i in mine:
                n += 1
                xi, yi, ri = X[i], Y[i], R[i]
                for j in near[n:]:
                    dx = xi - X[j]
                    dy = yi - Y[j]
                    need = ri + R[j]
                    d2 = dx * dx + dy * dy
                    if d2 >= need * need or owner[i] == owner[j]:
                        continue
                    if d2 < 1e-4:
                        dx, dy = 0.1, 0.1 if i > j else -0.1
                        d2 = 0.02
                    push = need / sqrt(d2) - 1
                    if calm[i] >= sleeping or calm[j] >= sleeping:
                        if calm[i] >= sleeping and calm[j] >= sleeping:
                            continue
                        k = j if calm[i] >= sleeping else i  # a sleeper holds its place unless it is hit hard
                        if abs(X[k] - PX[k]) + abs(Y[k] - PY[k]) > hard or push > 0.45:
                            calm[i] = calm[j] = 0
                        elif k == j:
                            X[j] -= dx * push
                            Y[j] -= dy * push
                            touch[j] = 2
                            continue
                        else:
                            xi += dx * push
                            yi += dy * push
                            touch[i] = 2
                            continue
                    if push > 0.5:
                        push = 0.5
                    a = push * (0.32 if dy > 0 else 0.64)  # the lower one yields less: it carries the pile
                    b = push * 0.96 - a
                    xi += dx * a
                    yi += dy * a
                    X[j] -= dx * b
                    Y[j] -= dy * b
                    if dy < 0:
                        touch[i] = 2
                        touch[j] = touch[j] or 1
                    else:
                        touch[j] = 2
                        touch[i] = touch[i] or 1
                X[i], Y[i] = xi, yi

    def _big_jobs(self, grid: list, inv: float, x0: float, y0: float, cols: int, rows: int) -> list:
        """Circles larger than a grid cell (headings) with everything around them."""
        jobs = []
        loose = [i for i in self._big if self.free[self._owner[i]]]
        for n, i in enumerate(loose):
            x, y, reach = self.x[i], self.y[i], self._r[i] + self._reach / 2
            near = [i]
            first, last = max(0, int((x - reach - x0) * inv)), min(cols - 1, int((x + reach - x0) * inv))
            for row in range(max(0, int((y - reach - y0) * inv)), min(rows - 1, int((y + reach - y0) * inv)) + 1):
                for col in range(first, last + 1):
                    near += grid[row * cols + col] or ()
            jobs.append(([i], near + loose[n + 1:]))
        return jobs

    def _straighten(self) -> None:
        """Keep the circles of a stick in line."""
        X, Y, parts, gaps, calm = self.x, self.y, self.parts, self._gap, self._calm
        for piece in self._sticks:
            if not self.free[piece]:
                continue
            first, count = parts[piece]
            last = first + count - 1
            if calm[first] >= _CALM_STEPS and calm[last] >= _CALM_STEPS:
                continue
            dx, dy = X[last] - X[first], Y[last] - Y[first]
            d = math.hypot(dx, dy) or 1.0
            off = (d - gaps[piece]) / d / 2
            X[first] += dx * off
            Y[first] += dy * off
            X[last] -= dx * off
            Y[last] -= dy * off
            if count == 3:
                mid = first + 1
                mx, my = (X[first] + X[last]) / 2 - X[mid], (Y[first] + Y[last]) / 2 - Y[mid]
                X[mid] += mx * 0.67
                Y[mid] += my * 0.67
                for i in (first, last):
                    X[i] -= mx * 0.33
                    Y[i] -= my * 0.33

    def _turn(self) -> None:
        X, PX, R, calm, angle, spin = self.x, self._px, self._r, self._calm, self.angle, self._spin
        for piece, (first, count) in enumerate(self.parts):
            if calm[first] >= _CALM_STEPS or not self.free[piece]:
                continue
            if count == 1:
                roll = (X[first] - PX[first]) / R[first] * 57.3  # rolling along whatever it touches
                s = spin[piece]
                if calm[first]:
                    s *= 0.7
                elif self.floor - self.y[first] < 2 * R[first]:
                    s += (roll - s) * 0.3
                else:
                    s *= 0.985
                s = 24.0 if s > 24 else -24.0 if s < -24 else s
                spin[piece] = s
                angle[piece] += s
            else:
                last = first + count - 1
                angle[piece] = math.degrees(math.atan2(self.y[last] - self.y[first], X[last] - X[first]))
