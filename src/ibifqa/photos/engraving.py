"""Reading the text on an objective's barrel, offline (COL-11, COL-13).

The reader is a ready-made model that comes inside its package. Nothing is
trained and nothing is sent anywhere.
"""

from __future__ import annotations

import re
import threading
from collections.abc import Iterable
from dataclasses import dataclass
from functools import cache
from typing import Any

import numpy as np
from PIL import Image, ImageFilter

MIN_SCORE = 0.6
"""Text the reader is less sure of than this is dropped."""

LONG_SIDE = 2000
"""Pictures are reduced to this many pixels, the most the reader uses."""

SOFTEN = 1.5
"""Blur radius in pixels for the second look."""

_LOCK = threading.Lock()

# 63x/1.40, 63/1.40, 10x / 0.30. Not the tube length and cover glass (160/0.17, ∞/0.17).
_OPTICS = re.compile(r"(?<![\d.,])(\d{1,3}(?:\.\d{1,2})?)\s*[x×X]?\s*/\s*([01][.,]\d{1,3})(?!\d)")
_ZOOM_ONLY = re.compile(r"(?<![\d.,])(\d{1,3}(?:\.\d{1,2})?)\s*[x×X](?![A-Za-z0-9])")
_NA_ONLY = re.compile(r"\bNA\s*[:=]?\s*([01][.,]\d{1,3})(?!\d)", re.IGNORECASE)
_COVER_GLASS = 0.17
_IMMERSIONS = {
    "oil": r"\b(?:oil|oel|öl|imm\s*oil)\b",
    "water": r"\b(?:water|w|wi|wasser|w\s*corr)\b",
    "glycerol": r"\b(?:glyc|glycerol|glycerin|gly)\b",
    "silicone": r"\b(?:sil|silicone)\b",
    "multi": r"\b(?:imm|mimm|multi)\b",
}
_PART = re.compile(r"(?=(?:.*\d){5})[A-Z0-9][A-Z0-9-]{4,}")


@dataclass(frozen=True)
class Barrel:
    """What the text on a barrel says."""

    magnification: str
    """For example ``63x``."""
    na: float
    immersion: str | None
    """None if no immersion medium could be read; not the same as air."""

    def __str__(self) -> str:
        """Return e.g. ``63x/1.40 oil``."""
        return f"{self.magnification}/{self.na:.2f} {self.immersion or ''}".strip()


@cache
def _reader() -> Any:
    import onnxruntime
    from rapidocr import RapidOCR

    # Its Windows build otherwise reports usage through Windows.
    onnxruntime.disable_telemetry_events()
    return RapidOCR(params={"Global.log_level": "error"})


def read_text(image: Image.Image) -> tuple[str, ...]:
    """Return the lines of text in a picture, whichever way up they are.

    If they give no magnification and NA, the picture is read once more slightly
    softened: the reader overlooks some lines with very sharp edges.
    """
    picture = image.convert("RGB")
    picture.thumbnail((LONG_SIDE, LONG_SIDE))
    first = _lines(picture)
    if read_barrel(first) is not None:
        return first
    second = _lines(picture.filter(ImageFilter.GaussianBlur(SOFTEN)))
    return second if read_barrel(second) is not None else first


def _lines(picture: Image.Image) -> tuple[str, ...]:
    with _LOCK:
        result = _reader()(np.asarray(picture)[:, :, ::-1])
    texts, scores = result.txts or (), result.scores or ()
    return tuple(
        t.strip() for t, s in zip(texts, scores, strict=True) if s >= MIN_SCORE and t.strip()
    )


def read_barrel(texts: Iterable[str]) -> Barrel | None:
    """Return magnification, NA, and immersion, or None if they are not all plain.

    Two different magnifications or NAs in one picture give None.
    """
    lines = list(texts)
    joined = "\n".join(lines)
    pairs = {
        (f"{float(zoom):g}x", float(na.replace(",", ".")))
        for zoom, na in _OPTICS.findall(joined)
        if float(na.replace(",", ".")) != _COVER_GLASS and float(zoom) > 0
    }
    if not pairs:
        zooms = {f"{float(z):g}x" for z in _ZOOM_ONLY.findall(joined)}
        apertures = {float(n.replace(",", ".")) for n in _NA_ONLY.findall(joined)}
        if len(zooms) == len(apertures) == 1:
            pairs = {(zooms.pop(), apertures.pop())}
    if len(pairs) != 1:
        return None
    zoom, na = pairs.pop()
    if na > 1.7:
        return None
    # "W" and "Oil" count only on the line with the numbers or on their own words.
    media = [
        name for name, pattern in _IMMERSIONS.items() if re.search(pattern, joined, re.IGNORECASE)
    ]
    if "multi" in media and len(media) == 2:
        media.remove("multi")  # "Imm Oil"
    return Barrel(zoom, na, media[0] if len(media) == 1 else None)


def part_numbers(texts: Iterable[str]) -> frozenset[str]:
    """Return long numbers on a barrel, which tell two equal objectives apart."""
    return frozenset(
        word for text in texts for word in text.upper().split() if _PART.fullmatch(word)
    )
