"""Problems, kept in the workbook's deviation register (DEV-01, COL-07)."""

from __future__ import annotations

from datetime import date

from ibifqa.services.schedule import RuleError, repeat
from ibifqa.store.records import Reader, Record, Writer

STATES = ("Open", "Monitoring", "Hold", "Restricted", "Closed")
"""States a person can choose. ``Released`` needs an approver's signature (DEV-04)."""

ENDED = frozenset({"Closed", "Released"})
HELD = frozenset({"Hold", "Restricted"})
FIELDS = ("trigger", "corrective", "impact", "action", "cause", "criterion")
"""What can be written about a problem; the first two are always shown."""


def unsolved(reader: Reader) -> list[Record]:
    """Return the problems that are not closed, newest first."""
    found = [r for r in reader.all("deviation") if r.data.get("disposition") not in ENDED]
    return found[::-1]


def update(
    writer: Writer, record: Record, state: str, texts: dict[str, str], today: date
) -> Record:
    """Change a problem's state or what is written about it."""
    old = record.data.get("disposition")
    if state not in STATES:
        raise RuleError(f"{state!r} cannot be chosen.")
    if old in HELD and state not in HELD:
        raise RuleError(
            f"{record.id} is on {str(old).lower()}. Ending that needs an approver's release, "
            "which this version cannot record yet."
        )
    if unknown := texts.keys() - set(FIELDS):
        raise RuleError(f"Unknown field: {', '.join(sorted(unknown))}.")
    data = {**record.data, "disposition": state}
    data |= {k: v.strip() or None for k, v in texts.items()}
    if state == "Closed":
        if not data.get("corrective"):
            raise RuleError("Say what was done before closing the problem.")
        data["closed"] = data.get("closed") or today.isoformat()
    else:
        data["closed"] = None
    reason = f"{old} to {state}" if state != old else "text changed"
    return writer.put("deviation", record.id, data, base=record.revision, reason=reason)


def repeat_for(writer: Writer, record: Record, due: date) -> Record:
    """Plan a repeat of the task a problem was found in, linked both ways."""
    task = writer.get("task", str(record.data.get("task")))
    if task is None:
        raise RuleError(f"{record.id} does not name a task of the schedule.")
    again = repeat(writer, task, due, f"{record.id}: {record.data.get('trigger') or 'problem'}")
    named = "; ".join(filter(None, [record.data.get("repeat"), again.id]))
    data = {**record.data, "repeat": named}
    writer.put(
        "deviation", record.id, data, base=record.revision, reason=f"repeat {again.id} planned"
    )
    return again
