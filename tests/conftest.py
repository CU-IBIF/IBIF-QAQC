"""Shared fixtures, and the ``req`` marker that links tests to requirement IDs."""

from __future__ import annotations

import csv
import os
from pathlib import Path

import pytest

from ibifqa.photos.catalogue import Catalogue, parse_catalogue

MATRIX = Path(__file__).resolve().parents[1] / "docs" / "traceability.csv"

# Made-up objectives; the shipped list changes with the facility.
CATALOGUE = """
assets:
  FAC: {name: Facility, words: []}
  "980": {name: Zeiss LSM 980, words: ["980", lsm980]}
  SP8: {name: Leica SP8, words: [sp8]}
  AXR: {name: Nikon AX R, words: [axr]}
  "710": {name: Zeiss LSM 710, words: ["710"]}
points:
  FAC-N2: {asset: FAC, name: N2 gauge, words: [n2, nitrogen]}
  FAC-CO2: {asset: FAC, name: CO2 supply gauge, words: [co2]}
  FAC-DESICCANT: {asset: FAC, name: Desiccant, words: [desiccant]}
  980-CO2: {asset: "980", name: Incubation CO2 readback, words: [co2]}
  980-COOLING: {asset: "980", name: Cooling loop and chiller, words: [cooling, chiller]}
objectives:
  "980": {63x-oil-1.40: Plan-Apochromat 63x/1.40 oil, 63x-oil-1.40-2: Second 63x/1.40 oil}
  SP8: {10x-air-0.40: 10x/0.40, 63x-oil-1.40: 63x/1.40 oil, 63x-water-1.20: 63x/1.20 water}
  AXR: {60x-oil-1.42: 60x/1.42 oil}
"""


def pytest_configure(config: pytest.Config) -> None:
    config.addinivalue_line("markers", "req(*ids): requirement IDs this test verifies")


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    with MATRIX.open(newline="", encoding="utf-8") as handle:
        known = {row["id"] for row in csv.DictReader(handle)}
    for item in items:
        for mark in item.iter_markers("req"):
            if unknown := set(mark.args) - known:
                raise pytest.UsageError(f"{item.nodeid}: unknown requirement IDs {unknown}")


@pytest.fixture(scope="session")
def catalogue() -> Catalogue:
    return parse_catalogue(CATALOGUE)


def network(path: Path) -> Path:
    """Return a folder's address as on a network drive; on Windows, this computer's own share."""
    if os.name != "nt":
        return path
    shared = Path(f"//localhost/{path.drive[0]}$", *path.parts[1:])
    if not shared.exists():
        if "CI" in os.environ:
            raise RuntimeError(f"{shared} cannot be reached")
        pytest.skip("needs administrator rights, to use this computer's own network share")
    return shared
