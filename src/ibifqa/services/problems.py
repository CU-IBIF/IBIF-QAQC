"""Problems, kept in the workbook's deviation register (DEV-01, COL-07)."""

from __future__ import annotations

from collections.abc import Collection
from datetime import date

from ibifqa.adapters.workbook import EXTRA
from ibifqa.services import signing
from ibifqa.services.schedule import RuleError, repeat
from ibifqa.store.records import Reader, Record, Writer

STATES = ("Open", "Monitoring", "Hold", "Restricted", "Closed")
"""States a person can choose. ``Released`` needs an approver's signature (DEV-04)."""

ENDED = frozenset({"Closed", "Released"})
HELD = frozenset({"Hold", "Restricted"})
FIELDS = ("trigger", "corrective", "impact", "action", "cause", "criterion", "mode")
"""What can be written about a problem; the first two are always shown."""

NEXT = {
    "Open": ("Open", "Monitoring", "Hold", "Restricted", "Closed"),
    "Monitoring": ("Monitoring", "Open", "Hold", "Restricted", "Closed"),
    "Hold": ("Hold",),
    "Restricted": ("Restricted", "Hold"),
    "Closed": ("Closed", "Open", "Hold"),
    "Released": (),
}
"""Which state may follow which without a signature (DEV-03)."""


def unsolved(reader: Reader) -> list[Record]:
    """Return the problems that are not closed, newest first."""
    found = [r for r in reader.all("deviation") if r.data.get("disposition") not in ENDED]
    return found[::-1]


def update(
    writer: Writer, record: Record, state: str, texts: dict[str, str], today: date
) -> Record:
    """Change a problem's state or what is written about it."""
    old = str(record.data.get("disposition") or "Open")
    if state not in STATES:
        raise RuleError(f"{state!r} cannot be chosen.")
    if old == "Released":
        raise RuleError(f"{record.id} is released. Report a new problem instead.")
    if state not in NEXT[old]:
        raise RuleError(f"{record.id} is on {old.lower()}. Only an approver can ease that.")
    if unknown := texts.keys() - set(FIELDS):
        raise RuleError(f"Unknown field: {', '.join(sorted(unknown))}.")
    data = {**record.data, "disposition": state}
    data |= {k: v.strip() or None for k, v in texts.items()}
    if old in HELD and data.get("mode") and data["mode"] != record.data.get("mode"):
        raise RuleError("Only an approver can limit this to one mode.")
    if data.get("mode"):
        data[EXTRA] = {**data.get(EXTRA, {}), "Only mode": data["mode"]}
    elif EXTRA in data:
        data[EXTRA] = {k: v for k, v in data[EXTRA].items() if k != "Only mode"}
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


def ease(
    writer: Writer, record: Record, mode: str, reason: str, passphrase: str, *, own: bool = False
) -> Record:
    """Turn a hold into a restriction, or limit it to one mode, by signature."""
    if record.data.get("disposition") not in HELD:
        raise RuleError(f"{record.id} is not on hold or restricted.")
    if not reason.strip():
        raise RuleError("Say why less than before is held.")
    extra = {k: v for k, v in record.data.get(EXTRA, {}).items() if k != "Only mode"}
    if mode.strip():
        extra["Only mode"] = mode.strip()
    changes = {"disposition": "Restricted", "mode": mode.strip() or None, EXTRA: extra}
    meaning = f"eased: {reason.strip()}"
    return signing.sign(writer, record, changes, meaning, passphrase, own=own)


def not_ready(reader: Reader, record: Record, failed: Collection[str] = ()) -> list[str]:
    """Return what a release still needs (DEV-04).

    ``failed`` names tasks with a result outside a limit that nobody decided on.
    """
    lacking = []
    if not record.data.get("corrective"):
        lacking.append("what was done")
    if not record.data.get("criterion"):
        lacking.append("the requalification criterion")
    named = [i.strip() for i in str(record.data.get("repeat") or "").split(";")]
    repeats = [t for i in named if i and (t := reader.get("task", i)) is not None]
    good = [
        t
        for t in repeats
        if t.data["status"] == "Done" and not t.data.get("problem") and t.id not in failed
    ]
    if not good:
        lacking.append("a finished repeat without a problem")
    return lacking


def release(
    writer: Writer,
    record: Record,
    passphrase: str,
    today: date,
    *,
    failed: Collection[str] = (),
    own: bool = False,
) -> Record:
    """End a hold or restriction by an approver's signature; nothing else can."""
    if record.data.get("disposition") not in HELD:
        raise RuleError(f"{record.id} is not on hold or restricted.")
    if lacking := not_ready(writer, record, failed):
        raise RuleError(f"Still missing: {', '.join(lacking)}.")
    changes = {
        "disposition": "Released",
        "released": f"{writer.actor.person}, {today.isoformat()}",
        "closed": today.isoformat(),
    }
    return signing.sign(writer, record, changes, "released for use", passphrase, own=own)
