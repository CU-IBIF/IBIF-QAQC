"""Shared fixtures, and the ``req`` marker that links tests to requirement IDs."""

from __future__ import annotations

import csv
from pathlib import Path

import pytest

from ibifqa.photos.catalogue import Catalogue, load_catalogue

MATRIX = Path(__file__).resolve().parents[1] / "docs" / "traceability.csv"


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
    return load_catalogue()
