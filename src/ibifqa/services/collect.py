"""Forms and photos (COL-01 to COL-04, COL-08, COL-12)."""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from importlib.resources import files
from pathlib import Path
from typing import Any

import yaml

from ibifqa.adapters.layout import BY_KIND
from ibifqa.adapters.workbook import EXTRA, convert
from ibifqa.photos.catalogue import Catalogue
from ibifqa.photos.identify import DueTask, Suggestion
from ibifqa.photos.inbox import Photo
from ibifqa.services.registers import material_problem, same_instrument
from ibifqa.services.schedule import RuleError, due, is_open
from ibifqa.shared.folder import DataFolder
from ibifqa.store.records import Reader, Record, Writer

Row = dict[str, Any]


@dataclass(frozen=True)
class Forms:
    """What each task code asks for, and which values are plausible."""

    forms: dict[str, dict[str, Any]]
    plausible: dict[str, tuple[float, float]]
    references: dict[str, str]
    """The reference or meter each reading is made with."""


def load_forms(path: Path | None = None) -> Forms:
    """Read the forms file of the data folder, or the draft that comes with the program."""
    source = files("ibifqa") / "config" / "forms.yaml" if path is None else path
    try:
        data = yaml.safe_load(source.read_text("utf-8"))
        limits = {str(u): (float(v[0]), float(v[1])) for u, v in data["plausible"].items()}
        used = {str(k): str(v) for k, v in (data.get("references") or {}).items()}
        return Forms({str(k): dict(v) for k, v in data["forms"].items()}, limits, used)
    except (yaml.YAMLError, KeyError, TypeError, ValueError, AttributeError, IndexError) as exc:
        raise RuleError(f"The forms file cannot be used: {exc}") from None


def form(forms: Forms, task: Record) -> dict[str, Any]:
    """Return what a task asks for; its instrument may have a form of its own."""
    code, asset = str(task.data["code"]), str(task.data["asset"])
    return forms.forms.get(f"{code} {asset}", forms.forms.get(code, {}))


def has_form(forms: Forms, task: Record) -> bool:
    """Whether a task has readings or checks to fill in."""
    return any(form(forms, task).get(k) for k in ("readings", "lines", "checks"))


def points_for(forms: Forms, catalogue: Catalogue, task: Record) -> list[str]:
    """Return the inspection points a task wants photos of."""
    asset = str(task.data["asset"])
    found: list[str] = []
    for entry in form(forms, task).get("photos", []):
        if entry == "objectives":
            found += [
                p.id
                for p in catalogue.points.values()
                if p.asset == asset and (p.stand_in or p.magnification)
            ]
        elif entry in catalogue.points and catalogue.points[entry].asset == asset:
            found.append(entry)
    return found


def start_rows(reader: Reader, forms: Forms, task: Record) -> list[Row]:
    """Return the empty readings of a task; laser lines are those used last time."""
    asked = form(forms, task)
    rows: list[Row] = []
    assets = same_instrument(reader, str(task.data["asset"]))
    every = [m for m in reader.all("measurement") if m.data.get("asset") in assets]
    earlier = [m for m in every if not from_widget(m)]
    filed = {m.data["metric"] for m in every if from_widget(m) and m.data["task"] == task.id}
    for metric, unit in asked.get("lines", {}).items():
        if metric in filed:
            continue  # a widget has measured it for this task
        same = [m for m in earlier if m.data.get("metric") == metric and m.data.get("channel")]
        last = max(same, key=lambda m: m.seq).data.get("task") if same else None
        lines = [m.data["channel"] for m in same if m.data.get("task") == last]
        rows += [
            {"metric": metric, "channel": c, "unit": unit} for c in dict.fromkeys(lines or [None])
        ]
    rows += [{"metric": m, "unit": u} for m, u in asked.get("readings", {}).items()]
    return rows


def evidence(reader: Reader, task_id: str) -> dict[str, int]:
    """Count what a task has: image files, photos, and readings (SCH-03)."""

    def count(kind: str) -> int:
        return len(reader.of(kind, "task", task_id))

    sheets = ("measurement", "psf", "intensity", "bpae")
    typed = [r for r in reader.of("inspection", "task", task_id) if not r.data.get("photo")]
    return {
        "image files": count("image_file"),
        "photos": count("photo"),
        "readings": sum(map(count, sheets)) + len(typed),
    }


def ready(reader: Reader, forms: Forms, task: Record) -> bool:
    """Whether a task can be marked as done without a note (SCH-04)."""
    return not form(forms, task).get("evidence") or any(evidence(reader, task.id).values())


def due_tasks(reader: Reader, forms: Forms, catalogue: Catalogue) -> list[DueTask]:
    """Return open tasks with the items they need photos of, for the photo inbox."""
    tasks = []
    for task in reader.all("task"):
        if is_open(task) and (points := points_for(forms, catalogue, task)):
            tasks.append(DueTask(task.id, due(task), frozenset(points)))
    return tasks


# -------------------------------------------------------------------- records


def _filled(row: Row, keys: Sequence[str]) -> bool:
    return any(row.get(k) not in (None, "") for k in keys)


def problems(kind: str, rows: Sequence[Row], forms: Forms) -> list[str]:
    """Return what must be put right before rows can be saved (COL-03)."""
    found = []
    for number, row in enumerate(rows, start=1):
        name = row.get("item") or row.get("metric") or row.get("session") or f"row {number}"
        for column in BY_KIND[kind].columns:
            value = row.get(column.key)
            if value is None or column.formula:
                continue
            if column.type == "number" and (isinstance(value, bool | str) or value != value):
                found.append(f"{name}: {column.header} must be a number.")
            if column.choices and value not in column.choices:
                found.append(f"{name}: {column.header} cannot be {value!r}.")
        if kind == "measurement" and row.get("value") is not None:
            found += _measurement_problems(row, forms, str(name))
        if kind == "inspection" and not row.get("item"):
            found.append(f"{name}: say what was inspected.")
        if row.get("status") in {"Warning", "Fail"} and not row.get("action"):
            found.append(f"{name}: a {row['status']} needs a comment or action.")
    return found


def _measurement_problems(row: Row, forms: Forms, name: str) -> list[str]:
    if not row.get("metric") or not row.get("unit"):
        return [f"{name}: a value needs a metric and a unit."]
    limits = forms.plausible.get(str(row["unit"]))
    value = row["value"]
    outside = (
        limits
        and isinstance(value, int | float)
        and not limits[0] <= value <= limits[1]
        and not row.get("comment")
    )
    if outside and limits:
        return [
            f"{name}: {value} {row['unit']} is outside {limits[0]:g} to {limits[1]:g}. "
            "Correct it, or add a comment."
        ]
    return []


def co2_error(rows: Sequence[Row]) -> float | None:
    """Return readback minus independent reference, in percentage points (COL-08)."""
    values = {r.get("metric"): r.get("value") for r in rows}
    readback, reference = values.get("CO2 readback"), values.get("CO2 independent reference")
    if readback is None or reference is None:
        return None
    return round(float(readback) - float(reference), 6)


CO2_ERROR = "CO2 as-found error"
POWER = "Laser power"
"""What the forms and the Measurements sheet call it."""
SOURCE = "Source"
"""Column that says which widget a row of the Measurements sheet comes from."""


def from_widget(record: Record) -> bool:
    """Whether a measurement is a widget's result and not a person's reading (ANA-12)."""
    return bool((record.data.get(EXTRA) or {}).get(SOURCE))


def save_rows(
    writer: Writer, task: Record, kind: str, rows: Sequence[Row], forms: Forms
) -> list[Record]:
    """Save the filled rows of a form as records of a task; empty rows are left out."""
    sheet = BY_KIND[kind]
    asked = {"measurement": ("value",), "inspection": ("reading", "status", "action")}
    given = [
        {k: v for k, v in row.items() if v not in (None, "")}
        for row in rows
        if _filled(row, asked.get(kind, tuple(c.key for c in sheet.columns)))
    ]
    if found := problems(kind, given, forms):
        raise RuleError(" ".join(found))
    error = co2_error(given) if kind == "measurement" else None
    if error is not None:
        given.append({**_shared_fields(given), "metric": CO2_ERROR, "value": error, "unit": "pp"})
    saved = []
    for row in given:
        data: Row = {c.key: None for c in sheet.columns if not c.formula}
        data |= {k: v for k, v in row.items() if k != "comment"}
        if row.get("comment"):
            data[EXTRA] = {"Comment": row["comment"]}  # a column of its own on export
        data["task"] = task.id
        data["asset"] = data.get("asset") or task.data["asset"]
        if kind == "measurement":
            _name_reference(writer, data, forms)
        saved.append(writer.put(kind, f"{sheet.prefix}-{uuid.uuid4().hex[:10]}", data, base=0))
    if kind == "inspection":
        link_photos(writer, task.id)
    return saved


def references_for(forms: Forms, rows: Sequence[Row]) -> list[str]:
    """Return the references and meters that readings are made with."""
    used = [r.get("meter") or forms.references.get(str(r.get("metric"))) for r in rows]
    return [str(m) for m in dict.fromkeys(used) if m]


def _name_reference(writer: Writer, data: Row, forms: Forms) -> None:
    """Link a reading to its reference, and mark it if that was not valid (AST-04, AST-05)."""
    data["meter"] = data.get("meter") or forms.references.get(str(data["metric"]))
    if not data["meter"]:
        return
    record = writer.get("material", str(data["meter"]))
    if record is not None:
        data["meter_revision"] = record.revision
        data["calibration_due"] = data.get("calibration_due") or record.data.get("due")
    day = date.fromisoformat(str(data["date"])[:10]) if data.get("date") else date.today()
    problem = material_problem(writer, str(data["meter"]), day)
    if problem:
        data["reference_problem"] = problem
        data[EXTRA] = {**data.get(EXTRA, {}), "Reference not valid": problem}


def _shared_fields(rows: Sequence[Row]) -> Row:
    row = next(r for r in rows if r.get("metric") == "CO2 independent reference")
    return {k: row[k] for k in ("date", "session", "meter", "calibration_due") if k in row}


# --------------------------------------------------------------------- photos


def file_photo(
    writer: Writer,
    folder: DataFolder,
    photo: Photo,
    point: str,
    task_id: str | None,
    suggestion: Suggestion,
    catalogue: Catalogue,
    view: str = "",
) -> Record:
    """File a photo under the item and task a person confirmed (COL-12).

    ``view`` is ``top`` or ``barrel`` for a photo of an objective.
    """
    if point not in catalogue.points:
        raise RuleError(f"{point} is not in the list of inspection points.")
    task = writer.get("task", task_id) if task_id else None
    if task_id and task is None:
        raise RuleError(f"There is no task {task_id}.")
    if writer.get("photo", photo.sha256) is not None:
        raise RuleError(f"{photo.name} has already been filed.")
    digest, stored = folder.add_evidence(photo.path)
    if digest != photo.sha256:
        raise RuleError(f"{photo.name} changed since it was shown.")
    record = writer.put(
        "photo",
        digest,
        {
            "point": point,
            "view": view,
            "text": list(photo.texts),
            "asset": catalogue.points[point].asset,
            "task": task_id,
            "received_name": photo.name,
            "stored": stored,
            "taken": photo.taken.isoformat() if photo.taken else None,
            "format": photo.format,
            "width": photo.width,
            "height": photo.height,
            "has_location": photo.has_location,
            "warnings": list(photo.warnings),
            "suggested_point": suggestion.point,
            "suggested_task": suggestion.task,
            "suggested_because": list(suggestion.reasons),
        },
        base=0,
    )
    if task_id:
        _inspected(writer, record)
        link_photos(writer, task_id)
    return record


def _inspected(writer: Writer, photo: Record) -> None:
    """Add the inspection a photo stands for, unless one is there: nobody has to type it."""
    data = photo.data
    same = (data["task"], data["point"])
    if any((r.data.get("task"), r.data.get("item")) == same for r in writer.all("inspection")):
        return
    row: Row = {c.key: None for c in BY_KIND["inspection"].columns}
    row |= {
        "task": data["task"],
        "asset": data["asset"],
        "item": data["point"],
        "date": str(data["taken"] or photo.at)[:10],
        "type": "Photo",
        "photo": data["stored"],
        "inspector": photo.person,
    }
    writer.put("inspection", f"INSP-{uuid.uuid4().hex[:10]}", row, base=0)


def link_photos(writer: Writer, task_id: str) -> None:
    """Name each photo of a task in the inspection of the same item, whichever came first."""
    photos: dict[str, list[str]] = {}
    for photo in writer.all("photo"):
        if photo.data.get("task") == task_id:
            photos.setdefault(photo.data["point"], []).append(photo.data["stored"])
    for record in writer.all("inspection"):
        stored = photos.get(str(record.data.get("item")))
        if record.data.get("task") != task_id or not stored:
            continue
        named = [p.strip() for p in str(record.data.get("photo") or "").split(";") if p.strip()]
        text = "; ".join(dict.fromkeys([*named, *stored]))
        if text != record.data.get("photo"):
            data = {**record.data, "photo": text}
            writer.put("inspection", record.id, data, base=record.revision, reason="photo linked")


def previous_photo(reader: Reader, point: str, view: str = "") -> Record | None:
    """Return the latest filed photo of an item, to compare with a new one."""
    photos = [
        p
        for p in reader.all("photo")
        if (p.data["point"], p.data.get("view", "")) == (point, view)
    ]
    return max(photos, key=lambda p: (p.data.get("taken") or p.at, p.seq), default=None)


def correct(writer: Writer, record: Record, key: str, text: str, reason: str) -> Record:
    """Correct one field of a record; the earlier value stays in its history (REC-01)."""
    column = BY_KIND[record.kind].column(key)
    if column.formula or key in {"id", "task"}:
        raise RuleError(f"{column.header} cannot be corrected.")
    if not reason.strip():
        raise RuleError("Please give a reason.")
    try:
        value = convert(column, text)
    except ValueError as exc:
        raise RuleError(str(exc)) from None
    if value is not None and column.choices and value not in column.choices:
        raise RuleError(f"{column.header} must be one of: {', '.join(column.choices)}.")
    if record.kind == "task" and key in {"status", "due", "completed"}:
        raise RuleError("Change a task's date or status on the Today page.")
    data = {**record.data, key: value}
    return writer.put(record.kind, record.id, data, base=record.revision, reason=reason)
