"""Comparing workbooks with each other and with the hub, and drawing a sample (REP-03, HV-03)."""

from __future__ import annotations

import csv
import io
import random
import tempfile
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

from ibifqa.adapters import workbook
from ibifqa.adapters.layout import SHEETS
from ibifqa.adapters.workbook import EXTRA
from ibifqa.services.collect import from_widget
from ibifqa.store.records import Reader

Row = dict[str, Any]
Sheets = dict[str, dict[tuple[str, ...], Row]]


@dataclass(frozen=True)
class Difference:
    """One thing that is not the same in both."""

    sheet: str
    row: str
    """The task ID, or what tells the row apart."""
    column: str
    """Empty if the whole row is only in one of them."""
    first: str
    second: str


@dataclass(frozen=True)
class Comparison:
    """All differences, with what was compared."""

    differences: tuple[Difference, ...]
    rows: Mapping[str, tuple[int, int]]
    """Rows per sheet in the first and the second."""
    unread: tuple[str, ...]
    """Rows that could not be read, and sheets that are missing."""


def _read(path: Path, name: str) -> tuple[Sheets, list[str]]:
    content, unread = workbook.read_rows(path)
    sheets: Sheets = {}
    for sheet in SHEETS:
        seen: Counter[tuple[str, ...]] = Counter()
        found = sheets.setdefault(sheet.name, {})
        for row in content.get(sheet.name, []):
            key = tuple(_text(row.get(k)) for k in sheet.keys)
            seen[key] += 1
            found[(*key, f"#{seen[key]}") if seen[key] > 1 else key] = row
    return sheets, [f"{name}: {text}" for text in unread]


def _text(value: Any) -> str:
    return "" if value is None else str(value)


def _same(a: Any, b: Any) -> bool:
    if isinstance(a, int | float) and isinstance(b, int | float):
        return abs(a - b) <= 1e-9 * max(abs(a), abs(b), 1)
    return _text(a) == _text(b)


def compare(first: Path, second: Path, names: tuple[str, str] = ("", "")) -> Comparison:
    """Compare two workbooks row by row; calculated columns are left out."""
    a, unread = _read(first, names[0] or first.name)
    b, more = _read(second, names[1] or second.name)
    found = []
    for sheet in SHEETS:
        left, right = a[sheet.name], b[sheet.name]
        headers = {c.key: c.header for c in sheet.columns if not c.formula}
        for key in [*left, *(k for k in right if k not in left)]:
            row = " / ".join(filter(None, key))
            if key not in right:
                found.append(Difference(sheet.name, row, "", "in", "missing"))
            elif key not in left:
                found.append(Difference(sheet.name, row, "", "missing", "in"))
            else:
                one, two = left[key], right[key]
                pairs = [(headers[k], one.get(k), two.get(k)) for k in headers]
                extra = [{**r.get(EXTRA, {})} for r in (one, two)]
                pairs += [
                    (h, extra[0].get(h), extra[1].get(h))
                    for h in dict.fromkeys([*extra[0], *extra[1]])
                ]
                found += [
                    Difference(sheet.name, row, header, _text(x), _text(y))
                    for header, x, y in pairs
                    if not _same(x, y)
                ]
    rows = {s.name: (len(a[s.name]), len(b[s.name])) for s in SHEETS}
    return Comparison(tuple(found), rows, tuple([*unread, *more]))


def with_hub(
    path: Path, reader: Reader, filled: Mapping[tuple[str, str], Row] | None = None
) -> Comparison:
    """Compare a workbook with what the hub would export."""
    with tempfile.TemporaryDirectory() as place:
        own = Path(place) / "hub.xlsx"
        workbook.export(reader, own, filled)
        return compare(path, own, (path.name, "hub"))


def as_csv(columns: Sequence[str], rows: Iterable[Sequence[Any]]) -> bytes:
    """Return a table as CSV that Excel opens as text and numbers, never as formulas."""
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\r\n")
    writer.writerow(columns)
    for row in rows:
        writer.writerow(
            [f"'{v}" if isinstance(v, str) and v[:1] in {"=", "@"} else v for v in row]
        )
    return out.getvalue().encode("utf-8-sig")


def differences_csv(found: Comparison, names: tuple[str, str]) -> bytes:
    """Return the differences as a sheet with a column to explain each."""
    columns = ("Sheet", "Row", "Column", *names, "Explanation", "By", "Day")
    rows = [(d.sheet, d.row, d.column, d.first, d.second, "", "", "") for d in found.differences]
    return as_csv(columns, rows)


SAMPLED = ("measurement", "photo", "widget_session", "bpae", "task")


def sample(
    reader: Reader, start: date, end: date, wanted: int, seed: int
) -> list[tuple[str, str, str, str, str]]:
    """Draw records of a period at random, for a check against their source (HV-03).

    The same seed on the same records draws the same sample.
    """
    pool = []
    for kind in SAMPLED:
        for record in reader.all(kind):
            data = record.data
            if kind == "measurement" and from_widget(record):
                continue  # drawn as a widget result
            if kind == "task" and data["status"] != "Done":
                continue
            when = (
                data.get("completed")
                if kind == "task"
                else data.get("date") or data.get("acquired")
            )
            if start.isoformat() <= str(when or record.at)[:10] <= end.isoformat():
                pool.append((kind, record))
    pool.sort(key=lambda p: (p[0], p[1].id))
    chosen = random.Random(seed).sample(pool, min(wanted, len(pool)))
    rows = []
    for kind, record in chosen:
        data = record.data
        if kind == "photo":
            what, value = "Photo", f"shows {data['point']}, received as {data['received_name']}"
            source = data["stored"]
        elif kind == "measurement":
            what = "Reading"
            parts = [data.get(k) for k in ("metric", "channel", "value", "unit")]
            value = " ".join(str(p) for p in parts if p is not None)
            source = "meter reading or photo of the task"
        elif kind == "widget_session":
            what, value = "Widget result", f"{data['tool']}, {data['file_name']}"
            source = "the widget's report of this image: compare every value"
        elif kind == "bpae":
            what, value = (
                "BPAE pair",
                ", ".join(f"{k} {v}" for k, v in data.items() if isinstance(v, int | float)),
            )
            source = "MicrotubuleWidget's report"
        else:
            what = "Task"
            value = f"done {str(data.get('completed'))[:10]}, {data.get('actual_min') or '?'} min"
            source = "photo, image file, or reading of the task"
        task = record.id if kind == "task" else str(data.get("task") or "")
        rows.append((what, task, record.id, " ".join(value.split()), str(source)))
    return rows


def sample_csv(rows: Sequence[tuple[str, str, str, str, str]]) -> bytes:
    """Return a sample as a sheet for the reviewer."""
    columns = ("No.", "What", "Task", "Record", "In the hub", "Compare with", "Agrees", "Remark")
    return as_csv(columns, [(n, *r, "", "") for n, r in enumerate(rows, start=1)])
