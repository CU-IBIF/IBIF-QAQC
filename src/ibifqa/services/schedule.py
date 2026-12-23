"""Tasks: what is due, what a task still needs, and changing its state (SCH-02 to SCH-06)."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Collection
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any

from ibifqa.adapters.layout import BY_KIND, BY_NAME, TASK_STATES
from ibifqa.adapters.workbook import EXTRA
from ibifqa.store.records import Reader, Record, Writer

CAP, DEFAULT_CAP = "weekly_minutes", 240
"""The setting with the minutes a week may have, and its value until someone sets it."""

RECORD_SHEETS = ("PSF index", "Intensity", "BPAE pairs", "Measurements", "Inspections")
"""Sheets whose rows name the task they belong to."""

OUTCOMES = ("Done", "Problem", "Deferred", "Not applicable")
"""How a task can be closed or put off on the Today page."""

CLOSED = frozenset({"Done", "Not applicable", "Cancelled"})
CHANGES = ("In progress", "Deferred", "Blocked", "Not applicable", "Cancelled", "Planned")


class RuleError(ValueError):
    """The change breaks a rule of the programme; the message says which."""


def due(task: Record) -> date:
    """Return a task's current due date."""
    return date.fromisoformat(str(task.data["due"])[:10])


def is_open(task: Record) -> bool:
    """Whether a task still has to be done."""
    return task.data["status"] not in CLOSED


def records_of(reader: Reader, task_id: str) -> dict[str, list[Record]]:
    """Return a task's records by sheet."""
    return {
        sheet: [r for r in reader.all(BY_NAME[sheet].kind) if r.data.get("task") == task_id]
        for sheet in RECORD_SHEETS
    }


def loose_ends(reader: Reader) -> list[tuple[Record, str]]:
    """Return open tasks that look finished, each with the reason."""
    filed: dict[str, int] = defaultdict(int)
    for file in reader.all("image_file"):
        filed[file.data["task"]] += 1
    found = []
    for task in reader.all("task"):
        if not is_open(task):
            continue
        if task.data.get("completed"):
            found.append((task, f"has the completed date {task.data['completed']}"))
        elif filed[task.id]:
            found.append((task, f"has {filed[task.id]} image file(s)"))
    return found


def finished(reader: Reader, start: date) -> list[Record]:
    """Return the tasks completed in the week from ``start``."""
    end = start + timedelta(days=7)
    done = [t for t in reader.all("task") if t.data["status"] == "Done"]
    return [t for t in done if start.isoformat() <= str(t.data.get("completed")) < end.isoformat()]


@dataclass(frozen=True)
class DueList:
    """Open tasks by urgency."""

    overdue: list[Record]
    today: list[Record]
    this_week: list[Record]
    later: list[Record]
    deferred: list[Record]
    """Put off on purpose; listed apart so that they do not count as overdue."""


def due_list(reader: Reader, today: date) -> DueList:
    """Sort open tasks by when they are due."""
    groups = DueList([], [], [], [], [])
    sunday = today + timedelta(days=6 - today.weekday())
    for task in sorted(
        (t for t in reader.all("task") if is_open(t)), key=lambda t: (due(t), t.id)
    ):
        day = due(task)
        if task.data["status"] == "Deferred":
            groups.deferred.append(task)
        elif day < today:
            groups.overdue.append(task)
        elif day == today:
            groups.today.append(task)
        elif day <= sunday:
            groups.this_week.append(task)
        else:
            groups.later.append(task)
    return groups


@dataclass(frozen=True)
class Week:
    """Minutes of one week."""

    start: date
    cap: float
    planned: float
    actual: float

    @property
    def reserve(self) -> float:
        """Minutes left under the cap."""
        return self.cap - self.planned


def cap(reader: Reader) -> float:
    """Return the minutes a week may have, unless the week has its own."""
    record = reader.get("setting", CAP)
    return float(record.data["value"]) if record else DEFAULT_CAP


def _monday(day: date) -> date:
    return day - timedelta(days=day.weekday())


def weeks(reader: Reader) -> dict[date, Week]:
    """Return planned and actual minutes by week, from current due dates (SCH-06)."""
    usual = cap(reader)
    caps: dict[date, float] = {}
    for record in reader.all("week"):
        if record.data.get("start"):
            start = _monday(date.fromisoformat(str(record.data["start"])[:10]))
            caps[start] = float(record.data.get("cap") or usual)
    planned: dict[date, float] = defaultdict(float)
    actual: dict[date, float] = defaultdict(float)
    for task in reader.all("task"):
        start = _monday(due(task))
        actual[start] += float(task.data.get("actual_min") or 0)
        if task.data["status"] not in {"Cancelled", "Not applicable"}:
            planned[start] += float(task.data.get("plan_min") or 0)
    every = sorted(set(caps) | set(planned) | set(actual))
    return {s: Week(s, caps.get(s, usual), planned.get(s, 0.0), actual.get(s, 0.0)) for s in every}


def over_cap(reader: Reader, task: Record, new_due: date) -> str | None:
    """Return a warning if moving a task takes its new week over the cap."""
    start = _monday(new_due)
    if start == _monday(due(task)):
        return None
    week = weeks(reader).get(start, Week(start, cap(reader), 0, 0))
    total = week.planned + float(task.data.get("plan_min") or 0)
    if total <= week.cap:
        return None
    return (
        f"The week of {start} would have {total:.0f} planned minutes; the cap is {week.cap:.0f}."
    )


def _week_number(reader: Reader, day: date) -> Any:
    """Return the programme's number of a week, which the exported budget sums by."""
    for record in reader.all("week"):
        start = record.data.get("start")
        if start and _monday(date.fromisoformat(str(start)[:10])) == _monday(day):
            return record.data.get("week")
    return None


def reschedule(writer: Writer, task: Record, new_due: date, reason: str) -> Record:
    """Move a task; its ID and original due date stay (SCH-05)."""
    if not is_open(task):
        raise RuleError(f"{task.id} is {task.data['status']} and cannot be moved.")
    data = {**task.data, "due": new_due.isoformat(), "week": _week_number(writer, new_due)}
    data.setdefault("original_due", task.data["due"])
    return writer.put("task", task.id, data, base=task.revision, reason=_reason(reason))


def set_status(writer: Writer, task: Record, status: str, reason: str) -> Record:
    """Change a task's state for a reason. For Done use :func:`finish`."""
    if status == "Done":
        raise RuleError("Mark a task as done on the Today page.")
    if status not in TASK_STATES:
        raise RuleError(f"{status!r} is not a task status.")
    data = {**task.data, "status": status}
    if not is_open(task):
        data["completed"] = None
    return writer.put("task", task.id, data, base=task.revision, reason=_reason(reason))


def finish(
    writer: Writer,
    task: Record,
    completed: date,
    minutes: float | None = None,
    *,
    note: str = "",
    problem: bool = False,
    evidence: bool = True,
) -> Record:
    """Mark a task as done (SCH-04).

    ``evidence`` says whether the task has what it needs; without it, or with a
    problem, a note must say what happened. A problem opens a deviation, so that
    nobody has to type it twice (DEV-01).
    """
    if task.data["status"] == "Done":
        raise RuleError(f"{task.id} is already done.")
    note = note.strip()
    if problem and not note:
        raise RuleError(f"{task.id}: say in the note what the problem is.")
    if not (evidence or note or task.data.get("evidence")):
        raise RuleError(
            f"{task.id} has no image file, photo, or reading yet. File them first, "
            "or say in the note why there are none."
        )
    data: dict[str, Any] = {
        **task.data,
        "status": "Done",
        "completed": completed.isoformat(),
        "actual_min": minutes if minutes is not None else task.data.get("actual_min"),
        "problem": problem,
    }
    if problem:
        deviation = report(writer, task.id, str(task.data["asset"]), completed, note)
        note = f"{deviation.id}: {note}"
    if note:
        data["evidence"] = note
    return writer.put("task", task.id, data, base=task.revision, reason="done")


def report(writer: Writer, task_id: str, asset: str, day: date, text: str) -> Record:
    """Open a deviation (DEV-01)."""
    start = f"DEV-{day.year}-"
    numbers = [
        int(r.id.removeprefix(start))
        for r in writer.all("deviation")
        if r.id.startswith(start) and r.id.removeprefix(start).isdigit()
    ]
    key = f"{start}{max(numbers, default=0) + 1:02d}"
    data: dict[str, Any] = {c.key: None for c in BY_KIND["deviation"].columns}
    data |= {
        "id": key,
        "detected": day.isoformat(),
        "task": task_id,
        "asset": asset,
        "trigger": text,
        "disposition": "Open",
    }
    return writer.put("deviation", key, data, base=0)


def next_id(reader: Reader, week: Any, taken: Collection[str] = ()) -> str:
    """Return the next free task ID of a week, e.g. ``Q05-15``."""
    known = {t.id for t in reader.all("task")} | set(taken)
    start = f"Q{int(week or 0):02d}-"
    used = [
        int(i[len(start) :]) for i in known if i.startswith(start) and i[len(start) :].isdigit()
    ]
    return f"{start}{max(used, default=0) + 1:02d}"


def add(
    writer: Writer,
    asset: str,
    code: str,
    day: date,
    activity: str,
    minutes: float,
    **more: Any,
) -> Record:
    """Add a task that the schedule does not have (SCH-10)."""
    if not asset or not code or not activity.strip():
        raise RuleError("Give the instrument, the test, and what is to be done.")
    if minutes < 0:
        raise RuleError("Minutes cannot be negative.")
    week = _week_number(writer, day)
    key = next_id(writer, week)
    data: dict[str, Any] = {c.key: None for c in BY_KIND["task"].columns if not c.formula}
    data |= {
        "id": key,
        "week": week,
        "due": day.isoformat(),
        "original_due": day.isoformat(),
        "asset": asset,
        "code": code,
        "activity": activity.strip(),
        "plan_min": minutes,
        "status": "Planned",
        **more,
    }
    return writer.put("task", key, data, base=0, reason="added by hand")


def repeat(writer: Writer, task: Record, new_due: date, reason: str) -> Record:
    """Plan a finished task again under its own ID; the original stays as it is (COL-07)."""
    if is_open(task):
        raise RuleError(f"{task.id} is still open; finish it first.")
    reason = _reason(reason)
    first = str(task.data.get("repeat_of") or task.id)
    taken = {t.id for t in writer.all("task")}
    key = next(i for n in range(1, 1000) if (i := f"{first}R{n}") not in taken)
    data = {
        **{k: v for k, v in task.data.items() if k not in {"problem", EXTRA}},
        "id": key,
        "due": new_due.isoformat(),
        "original_due": new_due.isoformat(),
        "week": _week_number(writer, new_due),
        "status": "Planned",
        "actual_min": None,
        "completed": None,
        "evidence": None,
        "repeat_of": first,
        "repeat_reason": reason,
        EXTRA: {"Repeat of": first, "Reason for repeat": reason},
    }
    return writer.put("task", key, data, base=0)


def put_off(writer: Writer, task: Record, status: str, note: str = "") -> Record:
    """Defer a task or mark it as not applicable; only the latter needs a reason."""
    note = note.strip()
    if status == "Not applicable" and not note:
        raise RuleError(f"{task.id}: say in the note why it does not apply.")
    done = set_status(writer, task, status, note or "no reason given")
    if not note:
        return done
    data = {**done.data, "evidence": note}
    return writer.put("task", task.id, data, base=done.revision, reason=note)


def _reason(text: str) -> str:
    if not text.strip():
        raise RuleError("Please give a reason.")
    return text.strip()
