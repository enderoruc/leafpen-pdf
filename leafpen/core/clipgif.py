"""Turns recorded pictures of the page view into a small, shareable animated GIF (Pillow only)."""
from __future__ import annotations

import io
import struct
from collections.abc import Callable, Iterable, Sequence
from typing import NamedTuple

from PIL import GifImagePlugin, Image, ImageChops, ImageDraw, ImageFilter

MAX_WIDTH = 720
TARGET_BYTES = 9_500_000  # chat apps usually stop at 10 MB
HOLD_MS = 800  # how long the last picture stays before the loop starts again
_CLEAR = 255  # palette index meaning "keep what is already there"
_DITHER = 7  # peak to peak, in color levels
_SAMPLES = 12
_SAMPLE_PIXELS = 220_000  # quantizing holds the GIL, so the palette is built from a small picture
# (every nth frame, width): tried in this order until the file fits
_STEPS = ((1, 720), (2, 720), (2, 600), (2, 480), (3, 480), (3, 360), (4, 320), (6, 240), (10, 200))


class Frame(NamedTuple):
    """An RGB picture and the (x0, y0, x1, y1) boxes, in its pixels, that show readable document text."""
    image: Image.Image
    rects: Sequence = ()


class Cancelled(Exception):
    """The caller asked to stop."""


def timing(durations_ms: Iterable[float]) -> list[int]:
    """GIF delays for the frames: multiples of 10 ms, no drift, at least 20, and a pause at the end.

    A frame too short to be shown gets 0; its time goes to its neighbour.
    """
    delays, clock, shown = [], 0.0, 0
    for duration in durations_ms:
        clock += duration
        delay = round((clock - shown) / 10) * 10
        if delay < 20:
            delays.append(0)
            continue
        delays.append(delay)
        shown += delay
    if delays:
        delays[-1] = max(delays[-1], HOLD_MS)
    return delays


def output_size(size: tuple[int, int], max_width: int = MAX_WIDTH) -> tuple[int, int]:
    w, h = size
    if w <= max_width:
        return w, h
    return max_width, max(2, round(h * max_width / w / 2) * 2)


def blur_text(image: Image.Image, rects: Sequence) -> Image.Image:
    """The picture with everything inside `rects` made unreadable (a new image if anything changed)."""
    groups: dict[int, list] = {}
    for x0, y0, x1, y1 in rects:
        width, height = x1 - x0, y1 - y0
        if height > max(60, 4 * width):  # a line running down the page: its width is the letter size
            height = width
        if x1 <= x0 or height <= 0:
            continue
        # rects of similar height share one blurred picture: thousands of letters stay cheap
        level = 0
        while level < 12 and 8 * 1.4 ** level < height:
            level += 1
        groups.setdefault(level, []).append((x0, y0, x1, y1))
    result = image
    for level, boxes in sorted(groups.items()):
        height = 8 * 1.4 ** level
        # about two samples over the height of a line: letter shapes cannot survive that
        factor = max(3, round(height / 2.2))
        small = result.reduce(factor).filter(ImageFilter.GaussianBlur(0.9))
        soft = small.resize(image.size, Image.Resampling.BILINEAR,
                            box=(0, 0, image.width / factor, image.height / factor))
        mask = Image.new("L", image.size, 0)
        draw = ImageDraw.Draw(mask)
        pad = max(2.0, height * 0.18)
        for x0, y0, x1, y1 in boxes:
            draw.rectangle((int(x0 - pad), int(y0 - pad), int(x1 + pad + 0.999), int(y1 + pad + 0.999)), fill=255)
        result = Image.composite(soft, result, mask)
    return result


def render_frame(frame: Frame, *, logo: Image.Image | None = None, blur: bool = False,
                 max_width: int = MAX_WIDTH) -> Image.Image:
    """One picture exactly as it goes into the GIF (before the colors are reduced)."""
    image = frame.image if frame.image.mode == "RGB" else frame.image.convert("RGB")
    rects = frame.rects
    size = output_size(image.size, max_width)
    if size != image.size:
        sx, sy = size[0] / image.width, size[1] / image.height
        image = image.resize(size, Image.Resampling.LANCZOS, reducing_gap=2.0)
        if blur:
            rects = [(x0 * sx, y0 * sy, x1 * sx, y1 * sy) for x0, y0, x1, y1 in rects]
    if blur and len(rects):
        image = blur_text(image, rects)
    if logo is not None:
        image = image.copy()
        scale = min(1.0, max(0.75, image.width / MAX_WIDTH))
        if scale < 1:
            logo = logo.resize((round(logo.width * scale), round(logo.height * scale)), Image.Resampling.LANCZOS)
        margin = max(6, round(10 * scale))
        image.paste(logo, (image.width - logo.width - margin, image.height - logo.height - margin), logo)
    return image


def _bayer(size: tuple[int, int]) -> Image.Image:
    matrix = [[0]]
    for _ in range(3):  # 8 x 8
        matrix = ([[4 * v for v in row] + [4 * v + 2 for v in row] for row in matrix]
                  + [[4 * v + 3 for v in row] + [4 * v + 1 for v in row] for row in matrix])
    tile = Image.new("L", (8, 8))
    tile.putdata([128 + round((v / 63 - 0.5) * _DITHER) for row in matrix for v in row])
    plane = Image.new("L", size)
    for x in range(0, size[0], 8):
        for y in range(0, size[1], 8):
            plane.paste(tile, (x, y))
    return Image.merge("RGB", (plane, plane, plane))


def _dither(image: Image.Image, pattern: Image.Image) -> Image.Image:
    """Add a pattern that never moves: gradients stop banding and still areas stay identical."""
    noisy = ImageChops.add(image, pattern, 1.0, -128)
    r, g, b = image.split()
    paper = ImageChops.darker(ImageChops.darker(r, g), b).point([255 if v >= 246 else 0 for v in range(256)])
    return Image.composite(image, noisy, paper)  # white paper stays clean


def _colors(image: Image.Image, count: int) -> list[tuple]:
    quantized = image.quantize(count, method=Image.Quantize.MEDIANCUT, kmeans=1)
    palette = quantized.getpalette()
    return [tuple(palette[i * 3:i * 3 + 3]) for _n, i in quantized.getcolors(256)]


def _palette(samples: list[Image.Image]) -> Image.Image:
    """One palette for all frames, with room set aside for small but vivid effect colors."""
    w, h = samples[0].size
    step = max(1.0, (w * h * len(samples) / _SAMPLE_PIXELS) ** 0.5)
    tw, th = max(1, int(w / step)), max(1, int(h / step))
    sheet = Image.new("RGB", (tw, th * len(samples)))
    for i, sample in enumerate(samples):
        sheet.paste(sample.resize((tw, th), Image.Resampling.NEAREST), (0, i * th))
    _hue, saturation, value = sheet.convert("HSV").split()
    vivid = ImageChops.multiply(saturation.point([255 if v > 110 else 0 for v in range(256)]),
                                value.point([255 if v > 130 else 0 for v in range(256)]))
    colors = [(0, 0, 0), (255, 255, 255)]
    if vivid.getbbox():
        only = Image.new("RGB", sheet.size)
        only.paste(sheet, mask=vivid)
        colors += _colors(only, 49)  # one of them is the black background
    colors = list(dict.fromkeys(colors))
    colors += _colors(sheet, _CLEAR - len(colors))
    # an almost-white entry would be picked for plain paper and gray it, so white stands alone
    colors = list(dict.fromkeys(c for c in colors if min(c) < 248 or c == (255, 255, 255)))[:_CLEAR]
    colors += [colors[0]] * (256 - len(colors))
    palette = Image.new("P", (1, 1))
    palette.putpalette(bytes(c for color in colors for c in color))
    return palette


class _TooBig(Exception):
    def __init__(self, estimate: float):
        self.estimate = estimate


def _plan(durations: Sequence[float], stride: int) -> list[tuple[int, float]]:
    """(frame index, duration) with only every `stride`th frame kept; the last one always is."""
    kept = list(range(0, len(durations), stride))
    if kept[-1] != len(durations) - 1:
        kept.append(len(durations) - 1)
    return [(i, sum(durations[i:j])) for i, j in zip(kept, kept[1:] + [len(durations)])]


def _encode(frames, durations, *, logo, blur, width, stride, limit, check, progress) -> bytes:
    plan = _plan(durations, stride)
    delays = timing(d for _i, d in plan)
    shown = [(i, delay) for (i, _d), delay in zip(plan, delays) if delay] or [(len(durations) - 1, HOLD_MS)]

    def render(i):
        return render_frame(frames[i], logo=logo, blur=blur, max_width=width)

    picks = sorted({shown[round(k * (len(shown) - 1) / (_SAMPLES - 1))][0] for k in range(_SAMPLES)})
    samples = []
    for i in picks:
        check()
        samples.append(render(i))
    palette = _palette(samples)
    size = samples[0].size
    pattern = _bayer(size)

    out = io.BytesIO()
    out.write(b"GIF89a" + struct.pack("<HHBBB", *size, 0xF7, 0, 0) + bytes(palette.getpalette()))
    out.write(b"!\xff\x0bNETSCAPE2.0\x03\x01\x00\x00\x00")  # loop forever

    def write(image, offset, delay):
        for chunk in GifImagePlugin.getdata(image, offset, duration=delay, disposal=1, transparency=_CLEAR):
            out.write(chunk)

    pending = None  # (picture, offset, delay): written once we know how long it stays
    previous = None
    for n, (i, delay) in enumerate(shown):
        check()
        image = render(i)
        if image.size != size:
            image = image.resize(size)
        indexed = _dither(image, pattern).quantize(palette=palette, dither=Image.Dither.NONE)
        codes = Image.frombytes("L", size, indexed.tobytes())
        if previous is None:
            pending = [indexed, (0, 0), delay]
        else:
            changed = ImageChops.difference(codes, previous)
            box = changed.getbbox()
            if box is None and pending[2] + delay <= 65_000:
                pending[2] += delay
            else:
                box = box or (0, 0, 1, 1)
                write(*pending)
                part = indexed.crop(box)
                part.paste(_CLEAR, mask=changed.crop(box).point([255] + [0] * 255))
                pending = [part, box[:2], delay]
        previous = codes
        if out.tell() > limit:
            raise _TooBig(out.tell() * len(shown) / max(1, n))
        progress((n + 1) / len(shown))
    write(*pending)
    out.write(b";")
    return out.getvalue()


def encode_gif(frames: Sequence[Frame] | Iterable[Frame], durations_ms: Sequence[float], *,
               logo: Image.Image | None = None, blur: bool = False, max_width: int = MAX_WIDTH,
               target_bytes: int = TARGET_BYTES, progress: Callable[[float], None] | None = None,
               cancelled: Callable[[], bool] | None = None) -> bytes:
    """A looping GIF of `frames`. Frames are asked for one at a time, so a lazy sequence saves memory.

    Too large a file is retried with fewer frames, then smaller. Raises `Cancelled` when `cancelled()` says so.
    """
    if not hasattr(frames, "__getitem__"):
        frames = list(frames)
    durations = list(durations_ms)
    if not durations or len(frames) != len(durations):
        raise ValueError("frames and durations_ms must have the same, non-zero length")

    def check():
        if cancelled is not None and cancelled():
            raise Cancelled

    steps = list(dict.fromkeys((stride, min(width, max_width)) for stride, width in _STEPS))
    done, k = 0.0, 0
    while True:
        stride, width = steps[k]
        last = k == len(steps) - 1

        def report(fraction, start=done):
            if progress is not None:
                progress(start + (1 - start) * fraction)

        try:
            return _encode(frames, durations, logo=logo, blur=blur, width=width, stride=stride,
                           limit=float("inf") if last else target_bytes, check=check, progress=report)
        except _TooBig as e:
            done += (1 - done) * 0.3
            k += 1
            # skip the steps that clearly will not be enough
            while k < len(steps) - 1:
                s2, w2 = steps[k]
                if e.estimate * (w2 / width) ** 1.5 * (stride / s2) ** 0.7 <= target_bytes * 1.1:
                    break
                k += 1
