"""Pure-Pillow image helpers: downscale, JPEG encode and change gating."""

from __future__ import annotations

import io
from typing import Callable

from PIL import Image, ImageChops, ImageDraw, ImageStat

THUMB = (96, 60)
DETAIL = (480, 270)
DETAIL_STEP = 24  # brightness, 0..255
DETAIL_PIXELS = 10  # more than a text cursor, less than a checkbox
Area = tuple[float, float, float, float]  # parts of the width and height


def fit_size(width: int, height: int, max_edge: int) -> tuple[int, int]:
    """Size with the long edge capped at max_edge, aspect kept, never upscaled."""
    long_edge = max(width, height)
    if long_edge <= max_edge:
        return width, height
    s = max_edge / long_edge
    return max(1, round(width * s)), max(1, round(height * s))


def downscale(img: Image.Image, max_edge: int) -> Image.Image:
    size = fit_size(img.width, img.height, max_edge)
    if size == img.size:
        return img
    return img.resize(size, Image.Resampling.BILINEAR)


def encode_jpeg(img: Image.Image, quality: int = 70) -> bytes:
    if img.mode != "RGB":
        img = img.convert("RGB")
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=quality, optimize=False)
    return buf.getvalue()


def thumbnail(img: Image.Image) -> Image.Image:
    return img.convert("L").resize(THUMB, Image.Resampling.BILINEAR)


def diff_score(a: Image.Image | None, b: Image.Image) -> float:
    """Mean absolute difference of two gray thumbnails, 0..255."""
    if a is None:
        return 255.0
    return float(ImageStat.Stat(ImageChops.difference(a, b)).mean[0])


class ChangeGate:

    def __init__(
        self, threshold: float = 1.5, heartbeat_s: float = 2.0, ignore: Callable[[], Area | None] | None = None
    ):
        self.threshold = threshold
        self.heartbeat_s = heartbeat_s
        self.last_thumb: Image.Image | None = None
        self.last_kept_t: float | None = None
        self.ignore = ignore  # our own window on the screen
        self.last_detail: Image.Image | None = None
        self.touched = False  # something small changed, such as one button

    def _touched(self, detail: Image.Image) -> bool:
        if self.last_detail is None:
            return False
        difference = ImageChops.difference(self.last_detail, detail)
        if area := self.ignore and self.ignore():
            left, top, right, bottom = area
            box = (left * DETAIL[0] - 1, top * DETAIL[1] - 1, right * DETAIL[0] + 1, bottom * DETAIL[1] + 1)
            ImageDraw.Draw(difference).rectangle(box, fill=0)
        return sum(difference.histogram()[DETAIL_STEP:]) >= DETAIL_PIXELS

    def check(self, img: Image.Image, t: float) -> tuple[bool, bool, float]:
        """Return (keep, changed, score)."""
        th = thumbnail(img)
        score = diff_score(self.last_thumb, th)
        changed = score >= self.threshold
        heartbeat = self.last_kept_t is None or (t - self.last_kept_t) >= self.heartbeat_s
        detail = img.convert("L").resize(DETAIL, Image.Resampling.BILINEAR)
        self.touched = self._touched(detail)
        keep = changed or heartbeat or self.touched
        if keep:
            self.last_thumb = th
            self.last_detail = detail
            self.last_kept_t = t
        return keep, changed, score
