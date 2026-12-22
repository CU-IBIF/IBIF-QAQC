"""The inspection points a photo can show, read from a versioned YAML file (NFR-08)."""

from __future__ import annotations

import re
from dataclasses import dataclass
from importlib.resources import files
from pathlib import Path
from typing import Any

import yaml

FACILITY = "FAC"
"""Asset of points that belong to no instrument (gas, desiccant, supplies)."""

_POINT_ID = re.compile(r"^[A-Z0-9]+(-[A-Z0-9]+)+$")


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
    """One thing to photograph; its ID is what a label carries."""

    id: str
    asset: str
    name: str
    words: frozenset[str]


@dataclass(frozen=True)
class Catalogue:
    """All assets and inspection points."""

    assets: dict[str, Asset]
    points: dict[str, Point]

    def title(self, point_id: str) -> str:
        """Return a readable name, e.g. ``Leica SP8: Objective front lens``."""
        point = self.points[point_id]
        return f"{self.assets[point.asset].name}: {point.name}"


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


def parse_catalogue(text: str) -> Catalogue:
    """Read a catalogue from YAML text.

    Raises
    ------
    CatalogueError
        If the file is malformed or a point names an unknown asset.
    """
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise CatalogueError(f"not valid YAML: {exc}") from None
    assets = {
        key: Asset(key, entry["name"], _words(entry, f"assets.{key}"))
        for key, entry in _entries(data, "assets").items()
    }
    points = {}
    for key, entry in _entries(data, "points").items():
        if not _POINT_ID.match(key):
            raise CatalogueError(f"points.{key}: use capitals, digits and hyphens, e.g. SP8-OBJ")
        if entry.get("asset") not in assets:
            raise CatalogueError(f"points.{key}: unknown asset {entry.get('asset')!r}")
        points[key] = Point(key, entry["asset"], entry["name"], _words(entry, f"points.{key}"))
    return Catalogue(assets, points)


def load_catalogue(path: Path | None = None) -> Catalogue:
    """Read a catalogue file, or the draft that comes with the program."""
    source = files("ibifqa") / "config" / "inspection_points.yaml" if path is None else path
    return parse_catalogue(source.read_text("utf-8"))
