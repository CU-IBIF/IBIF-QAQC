"""The objectives of each microscope, listed from photos of them (AST-03, COL-15)."""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from ibifqa.photos.catalogue import FACILITY, Catalogue, Point, objective
from ibifqa.photos.engraving import part_numbers
from ibifqa.photos.identify import Suggestion
from ibifqa.photos.inbox import Photo
from ibifqa.services.collect import file_photo
from ibifqa.services.schedule import RuleError
from ibifqa.shared.folder import DataFolder
from ibifqa.store.records import Reader, Record, Writer

KIND = "objective"
MEDIA = ("air", "oil", "water", "glycerol", "silicone", "multi")


def listed(reader: Reader, asset: str | None = None) -> list[Record]:
    """Return the objectives in use, of one microscope or all."""
    return [
        r
        for r in reader.all(KIND)
        if not r.data.get("removed") and asset in {None, r.data["asset"]}
    ]


def _point(record: Record) -> Point:
    data = record.data
    point = objective(record.id, data["asset"], data["name"], data.get("parts") or ())
    if point is None:
        raise RuleError(f"{record.id} is not a usable objective ID.")
    return point


def with_objectives(catalogue: Catalogue, reader: Reader) -> Catalogue:
    """Return the inspection points with the listed objectives."""
    return catalogue.with_objectives(_point(r) for r in listed(reader))


def _new_id(reader: Reader, asset: str, zoom: float, medium: str, na: float) -> str:
    start = f"{asset}-{zoom:g}x-{medium}-{na:.2f}".upper()
    taken = {r.id for r in reader.all(KIND)}
    return next(i for i in [start, *(f"{start}-{n}" for n in range(2, 100))] if i not in taken)


def add(
    writer: Writer,
    folder: DataFolder,
    catalogue: Catalogue,
    asset: str,
    zoom: float,
    na: float,
    medium: str,
    name: str,
    barrel: Photo,
    top: Photo | None,
) -> Record:
    """List an objective, with its photos as the reference for later ones."""
    if asset not in catalogue.assets or asset == FACILITY:
        raise RuleError("Choose the microscope.")
    if medium not in MEDIA:
        raise RuleError("Choose the immersion.")
    if not (0.5 <= zoom <= 250 and 0 < na <= 1.7):
        raise RuleError("Check the magnification and the NA.")
    point_id = _new_id(writer, asset, zoom, medium, na)
    name = name.strip() or f"{zoom:g}x/{na:.2f} {medium}"
    record = writer.put(
        KIND,
        point_id,
        {
            "asset": asset,
            "name": name,
            "magnification": zoom,
            "na": na,
            "immersion": medium,
            "parts": sorted(part_numbers(barrel.texts)),
            "text": list(barrel.texts),
        },
        base=0,
    )
    known = with_objectives(catalogue, writer)
    because = Suggestion(None, None, (), ("reference photo of a new objective",))
    for photo, view in ((barrel, "barrel"), (top, "top")):
        if photo is not None:
            file_photo(writer, folder, photo, point_id, None, because, known, view)
    return record


def remove(writer: Writer, record: Record, reason: str) -> Record:
    """Take an objective off the list; its photos and history stay."""
    if not reason.strip():
        raise RuleError("Please give a reason.")
    data: dict[str, Any] = {**record.data, "removed": True}
    return writer.put(KIND, record.id, data, base=record.revision, reason=reason.strip())


def missing(catalogue: Catalogue) -> Iterable[str]:
    """Return the microscopes that have no objectives listed."""
    return [p.asset for p in catalogue.points.values() if p.stand_in]
