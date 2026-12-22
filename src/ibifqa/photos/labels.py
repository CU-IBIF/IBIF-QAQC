"""Printed labels with a QR code for each inspection point (COL-15)."""

from __future__ import annotations

import io
from collections.abc import Sequence
from pathlib import Path

import segno
from PIL import Image, ImageDraw, ImageFont

from ibifqa.photos.catalogue import Catalogue

PREFIX = "IBIFQA1:"
"""Start of every label's code: tells our labels from other QR codes, and their version."""

DPI = 300
PAGE = (int(8.5 * DPI), 11 * DPI)
COLUMNS, ROWS = 2, 5
MARGIN = DPI // 2


def payload(point_id: str) -> str:
    """Return the text a label's QR code holds."""
    return PREFIX + point_id


def parse_payload(text: str) -> str | None:
    """Return the point ID of one of our labels, or None for any other code."""
    return text[len(PREFIX) :].strip() if text.startswith(PREFIX) else None


def qr_image(point_id: str, scale: int = 12) -> Image.Image:
    """Return the QR code with its quiet zone.

    Error correction Q still reads with about a quarter of the code dirty or hidden.
    """
    buffer = io.BytesIO()
    segno.make(payload(point_id), error="q", micro=False).save(
        buffer, kind="png", scale=scale, border=4
    )
    buffer.seek(0)
    return Image.open(buffer).convert("L")


def label_image(catalogue: Catalogue, point_id: str, size: tuple[int, int]) -> Image.Image:
    """Return one label: the code, and the names in plain text for people."""
    point = catalogue.points[point_id]
    width, height = size
    image = Image.new("L", size, 255)
    side = min(height, width // 2) - 20
    image.paste(qr_image(point_id).resize((side, side), Image.Resampling.NEAREST), (10, 10))
    draw = ImageDraw.Draw(image)
    left, room = side + 24, width - side - 34
    y = 30
    asset = catalogue.assets[point.asset].name
    for text, points in ((point_id, 54), (asset, 34), (point.name, 34)):
        size_px = points
        while size_px > 12 and draw.textlength(text, ImageFont.load_default(size_px)) > room:
            size_px -= 2
        draw.text((left, y), text, fill=0, font=ImageFont.load_default(size_px))
        y += int(points * 1.7)
    draw.rectangle((0, 0, width - 1, height - 1), outline=190)
    return image


def label_pages(catalogue: Catalogue, point_ids: Sequence[str]) -> list[Image.Image]:
    """Lay labels out on US Letter pages, ten to a page."""
    cell = ((PAGE[0] - 2 * MARGIN) // COLUMNS, (PAGE[1] - 2 * MARGIN) // ROWS)
    pages = []
    for start in range(0, len(point_ids), COLUMNS * ROWS):
        page = Image.new("L", PAGE, 255)
        for i, point_id in enumerate(point_ids[start : start + COLUMNS * ROWS]):
            row, column = divmod(i, COLUMNS)
            page.paste(
                label_image(catalogue, point_id, cell),
                (MARGIN + column * cell[0], MARGIN + row * cell[1]),
            )
        pages.append(page)
    return pages


def write_label_sheet(catalogue: Catalogue, point_ids: Sequence[str], path: Path) -> int:
    """Write the labels to a PDF at true size; return the number of pages."""
    if not point_ids:
        raise ValueError("no inspection points to print")
    pages = label_pages(catalogue, point_ids)
    pages[0].save(path, "PDF", resolution=DPI, save_all=True, append_images=pages[1:])
    return len(pages)
