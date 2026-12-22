"""Generated inspection photos with known answers, for tests and demonstrations.

They exercise labels, names, times, sizes, and formats. The drawn gauges and
lenses are simple stand-ins: results on them say nothing about recognising
real objects by their appearance (COL-13).
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

import numpy as np
from PIL import ExifTags, Image, ImageDraw, ImageFilter

from ibifqa.photos.catalogue import Catalogue
from ibifqa.photos.labels import label_image

FULL_SIZE = (4032, 3024)
"""Pixels of a common 12-megapixel phone photo."""

Box = tuple[float, float, float, float]


@dataclass(frozen=True)
class Shot:
    """How the camera sees the label."""

    label_fraction: float = 0.3
    """Label width as a fraction of the picture width."""
    tilt_deg: float = 0.0
    """Rotation in the picture plane."""
    perspective: float = 0.0
    """How much shorter the far edge is, 0 (straight on) to about 0.5."""
    blur: float = 0.0
    """Blur radius in pixels at full size."""
    brightness: float = 1.0
    noise: float = 4.0


def _background(rng: np.random.Generator, size: tuple[int, int]) -> Image.Image:
    width, height = size
    ramp = np.linspace(0, 1, width)[None, :] * rng.uniform(-40, 40)
    ramp = ramp + np.linspace(0, 1, height)[:, None] * rng.uniform(-40, 40)
    colour = rng.uniform(110, 190, 3)
    pixels = np.clip(ramp[..., None] + colour, 0, 255).astype(np.uint8)
    return Image.fromarray(pixels, "RGB")


def _gauge(draw: ImageDraw.ImageDraw, box: Box, rng: np.random.Generator) -> None:
    x0, y0, x1, y1 = box
    cx, cy, r = (x0 + x1) / 2, (y0 + y1) / 2, (x1 - x0) / 2
    draw.ellipse(box, fill=(245, 245, 240), outline=(40, 40, 40), width=int(r / 14))
    for angle in np.linspace(-225, 45, 11):
        c, s = math.cos(math.radians(angle)), math.sin(math.radians(angle))
        ends = (cx + 0.72 * r * c, cy + 0.72 * r * s, cx + 0.86 * r * c, cy + 0.86 * r * s)
        draw.line(ends, fill=(20, 20, 20), width=int(r / 30))
    needle = math.radians(rng.uniform(-225, 45))
    tip = (cx + 0.7 * r * math.cos(needle), cy + 0.7 * r * math.sin(needle))
    draw.line((cx, cy, *tip), fill=(190, 20, 20), width=int(r / 20))


def _desiccant(draw: ImageDraw.ImageDraw, box: Box, rng: np.random.Generator) -> None:
    x0, y0, x1, y1 = box
    edge = x0 + (x1 - x0) * 0.25, x1 - (x1 - x0) * 0.25
    draw.rectangle((edge[0], y0, edge[1], y1), fill=(210, 220, 225), outline=(60, 60, 60), width=6)
    colour = (225, 120, 40) if rng.random() < 0.5 else (40, 90, 70)
    bead = (x1 - x0) / 36
    for x, y in rng.uniform((edge[0] + bead, y0 + bead), (edge[1] - bead, y1 - bead), (600, 2)):
        draw.ellipse((x - bead, y - bead, x + bead, y + bead), fill=colour)


def _objective(draw: ImageDraw.ImageDraw, box: Box, rng: np.random.Generator) -> None:
    x0, y0, x1, _ = box
    r = (x1 - x0) / 2
    rings = ((1, (70, 70, 75)), (0.8, (150, 150, 155)), (0.4, (25, 30, 60)))
    for part, colour in rings:
        d = r * (1 - part)
        draw.ellipse((x0 + d, y0 + d, x1 - d, y0 + 2 * r - d), fill=colour)
    gx, gy = rng.uniform(-0.15, 0.15, 2) * r
    g = r * 0.08
    cx, cy = x0 + r + gx, y0 + r + gy
    draw.ellipse((cx - g, cy - g, cx + g, cy + g), fill=(200, 210, 255))


def _paste_label(picture: Image.Image, label: Image.Image, shot: Shot, centre: complex) -> None:
    """Draw the label as a tilted plane, by a projective transform."""
    width = shot.label_fraction * picture.width
    height = width * label.height / label.width
    near, far = 1.0, 1.0 - shot.perspective
    corners = [
        complex(-width / 2, -height / 2 * near),
        complex(width / 2, -height / 2 * far),
        complex(width / 2, height / 2 * far),
        complex(-width / 2, height / 2 * near),
    ]
    turn = complex(math.cos(math.radians(shot.tilt_deg)), math.sin(math.radians(shot.tilt_deg)))
    target = [c * turn + centre for c in corners]
    source = [(0, 0), (label.width, 0), (label.width, label.height), (0, label.height)]
    rows, values = [], []
    for point, (u, v) in zip(target, source, strict=True):
        x, y = point.real, point.imag
        rows += [[x, y, 1, 0, 0, 0, -u * x, -u * y], [0, 0, 0, x, y, 1, -v * x, -v * y]]
        values += [u, v]
    coefficients = tuple(np.linalg.solve(np.array(rows), np.array(values)))
    how: dict[str, Any] = {"method": Image.Transform.PERSPECTIVE, "data": coefficients}
    warped = label.transform(picture.size, resample=Image.Resampling.BICUBIC, **how)
    mask = Image.new("L", label.size, 255).transform(picture.size, **how)
    picture.paste(warped.convert("RGB"), (0, 0), mask)


def render(
    catalogue: Catalogue,
    shows: str,
    *,
    labels: Sequence[str] = (),
    shot: Shot | None = None,
    size: tuple[int, int] = FULL_SIZE,
    seed: int = 0,
) -> Image.Image:
    """Draw a photo of an inspection point, with any labels in view."""
    shot = shot or Shot()
    rng = np.random.default_rng(seed)
    picture = _background(rng, size)
    side = 0.62 * size[1]
    box = (0.05 * size[0], 0.19 * size[1], 0.05 * size[0] + side, 0.19 * size[1] + side)
    draw = ImageDraw.Draw(picture)
    point = catalogue.points[shows]
    if "desiccant" in point.name.lower():
        _desiccant(draw, box, rng)
    elif point.stand_in or point.magnification:
        _objective(draw, box, rng)
    else:
        _gauge(draw, box, rng)
    for i, label in enumerate(labels):
        y = size[1] * (i + 1) / (len(labels) + 1)
        width = max(int(shot.label_fraction * size[0]), 60)
        printed = label_image(catalogue, label, (1125, 600))
        if width < 1125:
            printed = printed.resize((width, round(width * 600 / 1125)), Image.Resampling.LANCZOS)
        _paste_label(picture, printed, shot, complex(0.76 * size[0], y))
    if shot.blur:
        radius = shot.blur * size[0] / FULL_SIZE[0]
        picture = picture.filter(ImageFilter.GaussianBlur(radius))
    pixels = np.asarray(picture, np.float32) * shot.brightness
    pixels += rng.normal(0, shot.noise, pixels.shape[:2]).astype(np.float32)[..., None]
    return Image.fromarray(np.clip(pixels, 0, 255).astype(np.uint8), "RGB")


def save(
    picture: Image.Image,
    path: Path,
    *,
    taken: datetime | None = None,
    location: bool = False,
    sideways: bool = False,
) -> None:
    """Save as a phone would: time, optionally a (made-up) location, or stored sideways."""
    exif = Image.Exif()
    if taken is not None:
        exif.get_ifd(ExifTags.IFD.Exif)[ExifTags.Base.DateTimeOriginal] = taken.strftime(
            "%Y:%m:%d %H:%M:%S"
        )
    if location:
        zero = (0.0, 0.0, 0.0)
        exif.get_ifd(ExifTags.IFD.GPSInfo).update({1: "N", 2: zero, 3: "E", 4: zero})
    if sideways:
        exif[ExifTags.Base.Orientation] = 6
        picture = picture.transpose(Image.Transpose.ROTATE_90)
    # TIFF stays uncompressed: Pillow cannot write the time into a compressed one.
    by_suffix: dict[str, dict[str, Any]] = {".jpg": {"quality": 88}, ".png": {"compress_level": 1}}
    options = by_suffix.get(path.suffix.lower(), {})
    # As bytes: Pillow drops the time from a TIFF, and from a PNG without other tags,
    # when given the object.
    picture.save(path, exif=exif.tobytes(), **options)
