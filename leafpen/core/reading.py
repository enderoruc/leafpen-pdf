"""Reading modes: how pages look on screen. The document itself is never changed."""
from __future__ import annotations

from PIL import Image

NORMAL, NIGHT, SEPIA = "normal", "night", "sepia"
MODES = (NORMAL, NIGHT, SEPIA)

_LUMA = (0.2126, 0.7152, 0.0722)


def _night_matrix() -> tuple[float, ...]:
    """Swap light and dark but keep hues (red stays red): c' = c - 2 * luma + 255, then soften the range."""
    low, high = (27, 29, 33), 232  # paper and ink on screen: easier on the eyes than pure black and white
    rows: list[float] = []
    for i in range(3):
        scale = (high - low[i]) / 255
        rows += [scale * ((1 if i == j else 0) - 2 * _LUMA[j]) for j in range(3)] + [high]
    return tuple(rows)


_MATRICES = {
    NIGHT: _night_matrix(),
    SEPIA: (244 / 255, 0, 0, 0, 0, 234 / 255, 0, 0, 0, 0, 212 / 255, 0),
}


def recolor(mode: str, width: int, height: int, samples: bytes) -> bytes:
    """RGB pixels (3 bytes each, no row padding) as they look in `mode`."""
    matrix = _MATRICES.get(mode)
    if matrix is None:
        return samples
    return Image.frombytes("RGB", (width, height), samples).convert("RGB", matrix).tobytes()


def recolor_one(mode: str, rgb: tuple[int, int, int]) -> tuple[int, int, int]:
    """A single color as it looks in `mode`, for previews drawn on top of a page."""
    return tuple(recolor(mode, 1, 1, bytes(rgb)))
