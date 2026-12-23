"""Manufacturer visits: what belongs to each, and its release (SVC-03 to SVC-05, SCH-09)."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date, timedelta
from typing import Any

from ibifqa.services import programme, signing
from ibifqa.services.control import Judged, Overview, title
from ibifqa.services.registers import same_instrument, visited
from ibifqa.services.schedule import RuleError, add, due, finish, is_open, reschedule
from ibifqa.store.records import Reader, Record, Writer

VISIT = "visit"
NEAR = timedelta(days=45)
"""Checks this close to a visit belong to it."""

EFFECTS = ("No effect on results", "Bridged to the old baseline", "New baseline needed")
FIELDS = ("report", "changes", "effect", "criterion")


def record_visit(writer: Writer, service: Record, day: date, report: str, today: date) -> Record:
    """Record that a visit took place; its evidence is collected from the tasks around it."""
    visited(writer, service, day, report, today)
    same = same_instrument(writer, service.id)
    for task in writer.all("task"):
        if task.data.get("reminder") == "visit" and task.data["asset"] in same and is_open(task):
            finish(writer, task, today, note=f"visit of {day} recorded")
    key = f"{service.id}-{day.isoformat()}"
    data: dict[str, Any] = {
        "asset": service.id,
        "day": day.isoformat(),
        "report": report.strip() or None,
        "changes": None,
        "effect": None,
        "criterion": None,
        "released": None,
    }
    return writer.put(VISIT, key, data, base=0)


def unrecorded(reader: Reader) -> list[Record]:
    """Return finished service tasks whose visit nobody has recorded."""
    known = [(v.data["asset"], _day(v)) for v in reader.all(VISIT)]
    entries = {r.id for r in reader.all("service")}
    reminded = {t.data.get("reminder_of") for t in reader.all("task")}
    found = []
    for task in reader.all("task"):
        done = str(task.data.get("completed") or "")[:10]
        if task.data.get("reminder") or task.data["code"] != "MFG":
            continue
        if task.data["status"] != "Done" or not done:
            continue
        same = same_instrument(reader, task.data["asset"])
        near = any(a in same and abs(d - date.fromisoformat(done)) <= NEAR for a, d in known)
        if same & entries and not near and task.id not in reminded:
            found.append(task)
    return found


def remind(writer: Writer, tasks: Sequence[Record], day: date) -> None:
    """Add a task for each visit that still has to be recorded; recording it ends the task."""
    for task in tasks:
        done = str(task.data["completed"])[:10]
        text = f"Record the service visit of {done} ({task.id}) on the Service page"
        add(
            writer,
            task.data["asset"],
            "MFG",
            day,
            text,
            5,
            reminder="visit",
            reminder_of=task.id,
        )


def update(writer: Writer, visit: Record, texts: dict[str, str | None]) -> Record:
    """Add what became known about a visit."""
    if visit.data["released"]:
        raise RuleError(f"{visit.id} is released and cannot be changed.")
    if unknown := texts.keys() - set(FIELDS):
        raise RuleError(f"Unknown field: {', '.join(sorted(unknown))}.")
    if texts.get("effect") not in {None, *EFFECTS}:
        raise RuleError("Choose what the visit means for the baselines.")
    data = {**visit.data, **{k: (v or "").strip() or None for k, v in texts.items()}}
    return writer.put(VISIT, visit.id, data, base=visit.revision, reason="details added")


def evidence(reader: Reader, visit: Record) -> tuple[list[str], list[str]]:
    """Return the finished checks before and after a visit."""
    day, assets = _day(visit), same_instrument(reader, visit.data["asset"])
    codes = programme.status_codes(reader) | {"PRE", "POST"}
    before, after = [], []
    for task in reader.all("task"):
        done = str(task.data.get("completed") or "")[:10]
        if task.data["asset"] not in assets or task.data["status"] != "Done" or not done:
            continue
        gap = date.fromisoformat(done) - day
        code = task.data["code"]
        if code not in codes or task.data.get("problem") or abs(gap) > NEAR:
            continue
        # On the day itself only the name of the check says which side it is on.
        if gap < timedelta(0) or (not gap and code == "PRE"):
            before.append(task.id)
        elif gap or code == "POST":
            after.append(task.id)
    return before, after


def missing(reader: Reader, visit: Record) -> list[str]:
    """Return what a visit still lacks before it can be released (SVC-03)."""
    before, after = evidence(reader, visit)
    data = visit.data
    parts = {
        "a check before": before,
        "the engineer's report": data["report"],
        "what was changed": data["changes"],
        "a check after": after,
        "what it means for the baselines": data["effect"],
        "the criterion for release": data["criterion"],
    }
    return [name for name, there in parts.items() if not there]


def release(writer: Writer, visit: Record, passphrase: str, *, own: bool = False) -> Record:
    """Give the instrument back after a visit, by an approver's signature."""
    if visit.data["released"]:
        raise RuleError(f"{visit.id} is already released.")
    if lacking := missing(writer, visit):
        raise RuleError(f"Still missing: {', '.join(lacking)}.")
    before, after = evidence(writer, visit)
    changes = {"released": date.today().isoformat(), "before": before, "after": after}
    signed = signing.sign(writer, visit, changes, "released after service", passphrase, own=own)
    entry = writer.get("service", visit.data["asset"])
    if entry is not None:
        data = {
            **entry.data,
            "pre": "; ".join(before),
            "post": "; ".join(after),
            "release": f"{writer.actor.person}, {changes['released']}",
        }
        writer.put("service", entry.id, data, base=entry.revision, reason=f"{visit.id} released")
    return signed


def open_visits(reader: Reader) -> list[Record]:
    """Return visits that are not released, or whose release was changed since."""
    return [
        v for v in reader.all(VISIT) if not v.data["released"] or not signing.signature(reader, v)
    ]


def _day(visit: Record) -> date:
    return date.fromisoformat(visit.data["day"])


def compare(view: Overview, assets: frozenset[str], day: date) -> list[dict[str, Any]]:
    """Return each series' last result before and first after a day (SVC-04)."""
    rows = []
    for series, results in view.series:
        if series.asset not in assets:
            continue
        usable = [r for r in results if r.assessment != "Invalid"]
        old = [r for r in usable if r.point.day < day]
        new = [r for r in usable if r.point.day > day]
        if not old and not new:
            continue
        last, first = (old[-1] if old else None), (new[0] if new else None)
        reference = next((r.baseline for r in reversed(old) if r.baseline), None)
        rows.append(
            {
                "Value": f"{series.name} ({series.unit})" if series.unit else series.name,
                "Of": title(series),
                "Before": last and last.point.value,
                "After": first and first.point.value,
                "Change (%)": _change(last, first),
                "Baseline before": reference and reference.data["mean"],
                "Baseline SD": reference and reference.data["sd"],
            }
        )
    return rows


def _change(old: Judged | None, new: Judged | None) -> float | None:
    if old is None or new is None or not old.point.value:
        return None
    return 100 * (new.point.value / old.point.value - 1)


# ------------------------------------------------------------------ moved visits


def linked(reader: Reader, asset: str, old: date | None, new: date) -> list[tuple[Record, date]]:
    """Return the open checks around a visit with the dates that would keep their distance.

    ``old`` is the date planned so far; without one, the next visit task's own.
    """
    assets = same_instrument(reader, asset)
    tasks = [
        t
        for t in reader.all("task")
        if is_open(t) and t.data["asset"] in assets and t.data["code"] in {"PRE", "MFG", "POST"}
    ]
    after = [t for t in tasks if t.data["code"] == "POST"]
    if old is None:
        first = min((due(t) for t in after), default=None)
        planned = [
            due(t)
            for t in tasks
            if t.data["code"] == "MFG" and first is not None and due(t) <= first
        ]
        if not planned:
            return []
        old = max(planned)
    shift = new - old
    if not shift:
        return []
    return [(t, due(t) + shift) for t in tasks if abs(due(t) - old) <= timedelta(days=14)]


def move(writer: Writer, moves: Sequence[tuple[Record, date]], visit: date) -> None:
    """Move the checks around a visit with it (SCH-09)."""
    for task, day in moves:
        reschedule(writer, task, day, f"visit is on {visit}")
