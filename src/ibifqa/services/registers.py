"""Assets, reference materials, and manufacturer service (AST, SVC)."""

from __future__ import annotations

import calendar
import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any

from ibifqa.adapters.layout import BY_KIND
from ibifqa.adapters.workbook import convert
from ibifqa.services import integrity
from ibifqa.services.schedule import RuleError, is_open
from ibifqa.store.records import Reader, Record, Writer

Row = dict[str, Any]

STATES = ("Active", "Dormant")
_ASSET = re.compile(r"[A-Z0-9]{1,12}")
SOON_DAYS = 30
"""Expiry and service this close are pointed out."""

_MONTH = re.compile(r"\b(" + "|".join(calendar.month_abbr[1:]) + r")[a-z]*\.? (\d{4})\b", re.I)


# ------------------------------------------------------------------ any register


def save_table(writer: Writer, kind: str, rows: Sequence[Row], reason: str) -> int:
    """Save the changed rows of a register table; return how many there were.

    Each row has the record's ID under the register's own key; a new ID adds a
    record. Fields the table does not show stay as they are.
    """
    sheet = BY_KIND[kind]
    key = sheet.keys[0]
    columns = {c.key: c for c in sheet.columns if not c.formula}
    given = [str(row.get(key) or "").strip() for row in rows]
    if "" in given:
        raise RuleError(f"Every row needs its {sheet.column(key).header}.")
    if twice := {i for i in given if given.count(i) > 1}:
        raise RuleError(f"{', '.join(sorted(twice))} appears twice.")
    changed = 0
    for record_id, row in zip(given, rows, strict=True):
        record = writer.get(kind, record_id)
        old = record.data if record else dict.fromkeys(columns)
        new = {**old, key: record_id}
        for name, value in row.items():
            both_empty = value in (None, "", False) and not old.get(name)
            if name == key or both_empty or value == old.get(name):
                continue
            column = columns.get(name)
            if column is not None:
                try:
                    value = convert(column, value)
                except ValueError as exc:
                    raise RuleError(f"{record_id}: {exc}") from None
                if value is not None and column.choices and value not in column.choices:
                    raise RuleError(
                        f"{record_id}: {column.header} must be one of: "
                        f"{', '.join(column.choices)}."
                    )
            new[name] = value
        if record is None and kind == "asset" and not _ASSET.fullmatch(record_id):
            raise RuleError(
                f"{record_id}: use 1 to 12 capitals and digits for a new instrument. "
                "The ID becomes part of file names."
            )
        if record is not None and new == old:
            continue
        if record is not None and not reason.strip():
            raise RuleError("Please give a reason.")
        base = record.revision if record else 0
        writer.put(kind, record_id, new, base=base, reason=reason)
        changed += 1
    return changed


# ----------------------------------------------------------------------- assets


def unlisted(reader: Reader) -> list[str]:
    """Return assets that tasks or service entries name but the register lacks (AST-01)."""
    named = [r.data.get("asset") for kind in ("task", "service") for r in reader.all(kind)]
    known = {r.id for r in reader.all("asset")}
    return sorted({str(a) for a in named if a} - known)


def add_unlisted(writer: Writer, names: dict[str, str]) -> None:
    """Add the assets that are missing, under the names known elsewhere."""
    equipment = {r.data["asset"]: r.data.get("equipment") for r in writer.all("service")}
    for asset in unlisted(writer):
        data: Row = {c.key: None for c in BY_KIND["asset"].columns if not c.formula}
        data |= {"id": asset, "name": names.get(asset) or equipment.get(asset) or asset}
        writer.put("asset", asset, data, base=0)


def merge(writer: Writer, asset: Record, into: str, reason: str) -> Record:
    """Say that two assets are one instrument; both keep their records (AST-06)."""
    target = writer.get("asset", into)
    if target is None or into == asset.id:
        raise RuleError("Choose another asset to merge with.")
    if target.data.get("merged_into"):
        raise RuleError(f"{into} is itself merged into {target.data['merged_into']}.")
    if any(r.data.get("merged_into") == asset.id for r in writer.all("asset")):
        raise RuleError(f"Other assets are merged into {asset.id}. Separate them first.")
    if not reason.strip():
        raise RuleError("Please give a reason.")
    data = {**asset.data, "merged_into": into, "provisional": False}
    return writer.put("asset", asset.id, data, base=asset.revision, reason=reason)


def separate(writer: Writer, asset: Record, reason: str) -> Record:
    """Undo a merge."""
    if not reason.strip():
        raise RuleError("Please give a reason.")
    data = {k: v for k, v in asset.data.items() if k != "merged_into"}
    return writer.put("asset", asset.id, data, base=asset.revision, reason=reason)


def same_instrument(reader: Reader, asset: str) -> frozenset[str]:
    """Return every ID under which an instrument has records."""
    into = {r.id: r.data.get("merged_into") or r.id for r in reader.all("asset")}
    final = into.get(asset, asset)
    return frozenset({asset, *(i for i, target in into.items() if target == final)})


# -------------------------------------------------------------------- materials


def _day(value: Any) -> date | None:
    """Return a date, or the last day of a month such as ``May 2027``."""
    text = str(value or "")
    try:
        return date.fromisoformat(text[:10])
    except ValueError:
        start = month_in(text)
        return None if start is None else _month_end(start)


def material_problem(reader: Reader, material: str, day: date) -> str | None:
    """Say why a reference or meter should not be relied on, or None (AST-05)."""
    record = reader.get("material", material)
    if record is None:
        return f"{material} is not in the register"
    status = record.data.get("status") or "Pending"
    if status != "Active":
        return f"{material} is {str(status).lower()}"
    due = _day(record.data.get("due"))
    if due is not None and due < day:
        return f"{material} expired on {due}"
    return None


# ---------------------------------------------------------------------- service


def month_in(text: str) -> date | None:
    """Return the first day of the first month named in a text."""
    match = _MONTH.search(text)
    if match is None:
        return None
    names = [m.lower() for m in calendar.month_abbr]
    return date(int(match[2]), names.index(match[1].lower()), 1)


def add_months(day: date, months: int) -> date:
    """Return the same day some months later, or that month's last day."""
    years, month = divmod(day.month - 1 + months, 12)
    year = day.year + years
    last = calendar.monthrange(year, month + 1)[1]
    return date(year, month + 1, min(day.day, last))


def _month_end(day: date) -> date:
    return day.replace(day=calendar.monthrange(day.year, day.month)[1])


@dataclass(frozen=True)
class Service:
    """When an asset was last serviced and when it is due again (SVC-01, SVC-02)."""

    record: Record
    last: date | None
    inferred: bool
    """The last service is known only as a reported month, not from a visit."""
    interval: int | None
    """Months between services."""
    due: date | None
    booked: date | None

    def state(self, today: date) -> str:
        """Return what has to be done next, in words."""
        if self.due is None:
            return "Unknown"
        if self.booked is not None and self.booked >= today:
            return "Booked"
        if self.due < today:
            return "Overdue"
        return "Due soon" if self.due <= today + timedelta(days=2 * SOON_DAYS) else "OK"


def service(record: Record) -> Service:
    """Work out an asset's next service from its last visit."""
    data = record.data
    reported, expected = (month_in(str(data.get(k) or "")) for k in ("last", "next_due"))
    interval = data.get("interval_months")
    if interval is None and reported and expected and expected > reported:
        interval = (expected.year - reported.year) * 12 + expected.month - reported.month
    visit = _iso(data.get("visit"))
    last = visit or reported
    due = None
    if last is not None and interval:
        due = add_months(last, int(interval))
        due = due if visit else _month_end(due)
    booked = _iso(data.get("booked"))
    return Service(record, last, visit is None, interval, due, booked)


def _iso(value: Any) -> date | None:
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        return None


def add_service(
    writer: Writer, asset: str, equipment: str, months: int, last: date | None, today: date
) -> Record:
    """Put an asset on the service register (SVC-01)."""
    if writer.get("asset", asset) is None:
        raise RuleError("Choose a registered asset.")
    if any(r.data["asset"] == asset for r in writer.all("service")):
        raise RuleError(f"{asset} is already on the service register.")
    if not 1 <= months <= 120:
        raise RuleError("The interval must be 1 to 120 months.")
    if last is not None and last > today:
        raise RuleError("The last service cannot be in the future.")
    data: Row = {c.key: None for c in BY_KIND["service"].columns if not c.formula}
    data |= {
        "asset": asset,
        "equipment": equipment.strip() or asset,
        "interval_months": months,
        "visit": last.isoformat() if last else None,
    }
    return writer.put("service", asset, data, base=0)


def book(writer: Writer, record: Record, day: date) -> Record:
    """Note the date agreed with the manufacturer."""
    data = {**record.data, "booked": day.isoformat(), "booking": f"Booked for {day}"}
    return writer.put("service", record.id, data, base=record.revision, reason=f"booked for {day}")


def visited(writer: Writer, record: Record, day: date, report: str, today: date) -> Record:
    """Record a visit that took place; the next one is counted from it."""
    if day > today:
        raise RuleError("The visit has not taken place yet. Book it instead.")
    earlier = service(record)
    if not earlier.inferred and earlier.last is not None and day < earlier.last:
        raise RuleError(f"A later visit is already recorded: {earlier.last}.")
    data = {
        **record.data,
        "visit": day.isoformat(),
        "interval_months": earlier.interval,
        "booked": None,
        "booking": "Done",
        "report": report.strip() or None,
    }
    return writer.put("service", record.id, data, base=record.revision, reason=f"visit of {day}")


def set_interval(writer: Writer, record: Record, months: int) -> Record:
    """Set how often an asset is serviced."""
    if not 1 <= months <= 120:
        raise RuleError("The interval must be 1 to 120 months.")
    data = {**record.data, "interval_months": months}
    return writer.put(
        "service", record.id, data, base=record.revision, reason=f"interval set to {months} months"
    )


# -------------------------------------------------------------------- attention


def attention(reader: Reader, today: date) -> list[str]:
    """Return what needs someone's attention besides tasks, one short line each."""
    lines = []
    for entry in map(service, reader.all("service")):
        state = entry.state(today)
        if state in {"Overdue", "Due soon"}:
            sure = ", from a reported month" if entry.inferred else ""
            lines.append(f"Service of {entry.record.id}: {state.lower()} ({entry.due}{sure})")
    for record in reader.all("material"):
        due = _day(record.data.get("due"))
        if record.data.get("status") == "Active" and due is not None:
            if due < today:
                lines.append(f"{record.id} expired on {due}")
            elif due <= today + timedelta(days=SOON_DAYS):
                lines.append(f"{record.id} expires on {due}")
    if text := integrity.reminder(reader, today):
        lines.append(text)
    return lines


def open_tasks(reader: Reader, asset: str) -> int:
    """Count the open tasks of an asset."""
    return sum(is_open(t) and t.data["asset"] == asset for t in reader.all("task"))
