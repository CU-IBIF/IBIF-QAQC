"""The inspection points a photo can show, read from a versioned YAML file (NFR-08)."""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass, replace
from importlib.resources import files
from pathlib import Path
from typing import Any

import yaml

FACILITY = "FAC"
"""Asset of points that belong to no instrument (gas, desiccant, supplies)."""

OBJECTIVE_WORDS = frozenset({"obj", "objective", "objectives", "lens"})

_POINT_ID = re.compile(r"^[A-Z0-9]+(-[A-Z0-9]+)+$")
_OBJECTIVE_ID = re.compile(
    r"^(?P<zoom>\d+(?:\.\d+)?x)-(?P<medium>[a-z]+)-(?P<na>[01]\.\d+)(?:-\d+)?$"
)


class CatalogueError(ValueError):
    """The inspection-point file is wrong; the message says where."""


@dataclass(frozen=True)
class Asset:
    """An instrument, or the facility itself."""

    id: str
    name: str
    words: frozenset[str]


@dataclass(frozen=True)
class Point:
    """One thing to photograph."""

    id: str
    asset: str
    name: str
    words: frozenset[str]
    magnification: str | None = None
    """Of a listed objective, e.g. ``63x``."""
    na: float | None = None
    immersion: str | None = None
    parts: frozenset[str] = frozenset()
    """Part or serial numbers read on the barrel."""
    stand_in: bool = False
    """Whether this stands for the objectives of an instrument that has no list yet."""


@dataclass(frozen=True)
class Catalogue:
    """All assets and inspection points."""

    assets: dict[str, Asset]
    points: dict[str, Point]

    def title(self, point_id: str) -> str:
        """Return a readable name, e.g. ``Leica SP8: Objective front lens``."""
        point = self.points[point_id]
        return f"{self.assets[point.asset].name}: {point.name}"

    def with_objectives(self, objectives: Iterable[Point]) -> Catalogue:
        """Return a copy with these objectives in place of their instruments' stand-ins."""
        added = {p.id: p for p in objectives}
        listed = {p.asset for p in added.values()}
        kept = {k: p for k, p in self.points.items() if not (p.stand_in and p.asset in listed)}
        return replace(self, points=kept | added)


def objective(point_id: str, asset: str, name: str, parts: Iterable[str] = ()) -> Point | None:
    """Return the point of an objective from an ID like ``SP8-63X-OIL-1.40``, or None."""
    match = _OBJECTIVE_ID.match(point_id.removeprefix(f"{asset}-").lower())
    if match is None:
        return None
    return Point(
        point_id,
        asset,
        name,
        OBJECTIVE_WORDS,
        match["zoom"],
        float(match["na"]),
        match["medium"],
        frozenset(parts),
    )


class _Loader(yaml.SafeLoader):
    """Refuses a key given twice, which would silently drop an objective."""


def _mapping(loader: _Loader, node: yaml.MappingNode) -> dict[Any, Any]:
    keys = [loader.construct_object(key) for key, _ in node.value]
    if twice := {str(key) for key in keys if keys.count(key) > 1}:
        raise CatalogueError(f"listed twice: {', '.join(sorted(twice))}")
    return loader.construct_mapping(node, deep=True)


_Loader.add_constructor(yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, _mapping)


def _words(entry: dict[str, Any], where: str) -> frozenset[str]:
    words = entry.get("words", [])
    if not isinstance(words, list) or not all(isinstance(w, str) and w.isalnum() for w in words):
        raise CatalogueError(f"{where}: words must be a list of single words in quotes or letters")
    return frozenset(w.lower() for w in words)


def _entries(data: Any, key: str) -> dict[str, dict[str, Any]]:
    section = data.get(key) if isinstance(data, dict) else None
    if not isinstance(section, dict) or not section:
        raise CatalogueError(f"the file needs a non-empty '{key}' section")
    for name, entry in section.items():
        if not isinstance(name, str):
            raise CatalogueError(f"{key}: put the ID {name!r} in quotes")
        if not isinstance(entry, dict) or not isinstance(entry.get("name"), str):
            raise CatalogueError(f"{key}.{name}: needs a name")
    return section


def _objectives(data: dict[str, Any], assets: dict[str, Asset]) -> list[Point]:
    """Return a point per listed objective, and a stand-in per instrument without a list."""
    section = data.get("objectives") or {}
    if not isinstance(section, dict):
        raise CatalogueError("objectives: list them under each instrument")
    if unknown := [key for key in section if key not in assets or key == FACILITY]:
        raise CatalogueError(f"objectives: unknown instrument {unknown[0]!r}")
    points = []
    for asset in assets:
        listed = section.get(asset) or {}
        if not isinstance(listed, dict):
            raise CatalogueError(f"objectives.{asset}: write each as ID: name")
        for key, name in listed.items():
            point = objective(f"{asset}-{str(key).upper()}", asset, str(name))
            if point is None:
                raise CatalogueError(f"objectives.{asset}.{key}: write the ID like 63x-oil-1.40")
            if not isinstance(name, str):
                raise CatalogueError(f"objectives.{asset}.{key}: needs a name")
            points.append(point)
        if not listed and asset != FACILITY:
            name = "Objective (not listed yet)"
            points.append(Point(f"{asset}-OBJ", asset, name, OBJECTIVE_WORDS, stand_in=True))
    return points


def parse_catalogue(text: str) -> Catalogue:
    """Read a catalogue from YAML text.

    Raises
    ------
    CatalogueError
        If the file is malformed or a point names an unknown asset.
    """
    try:
        data = yaml.load(text, _Loader)
    except yaml.YAMLError as exc:
        raise CatalogueError(f"not valid YAML: {exc}") from None
    assets = {
        key: Asset(key, entry["name"], _words(entry, f"assets.{key}"))
        for key, entry in _entries(data, "assets").items()
    }
    points = {}
    for key, entry in _entries(data, "points").items():
        if not _POINT_ID.match(key):
            raise CatalogueError(f"points.{key}: use capitals, digits and hyphens, e.g. FAC-N2")
        if entry.get("asset") not in assets:
            raise CatalogueError(f"points.{key}: unknown asset {entry.get('asset')!r}")
        points[key] = Point(key, entry["asset"], entry["name"], _words(entry, f"points.{key}"))
    for point in _objectives(data, assets):
        if point.id in points:
            raise CatalogueError(f"points.{point.id}: this ID is made from the objectives")
        points[point.id] = point
    return Catalogue(assets, points)


def load_catalogue(path: Path | None = None) -> Catalogue:
    """Read a catalogue file, or the draft that comes with the program."""
    source = files("ibifqa") / "config" / "inspection_points.yaml" if path is None else path
    return parse_catalogue(source.read_text("utf-8"))
