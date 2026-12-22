"""The status board, the weekly review, and the chain of a task (DEV-05 to DEV-07, REC-05)."""

from __future__ import annotations

import html
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any

from ibifqa.services import problems, schedule, signing
from ibifqa.services.collect import Forms, evidence, form
from ibifqa.services.control import Alert
from ibifqa.services.registers import attention, same_instrument
from ibifqa.services.results import PAIR, SESSION
from ibifqa.services.schedule import due, is_open
from ibifqa.store.records import Reader, Record, Writer

CHECKS = frozenset({"FAST", "PSF", "PAIR", "MONTH", "OBJ", "SUP", "CO2", "POST"})
"""Tests that say something about whether an instrument can be used."""

IDLE_DAYS = 30
"""An instrument without a finished check for longer needs one before use (AST-07)."""

HOLD, RESTRICTED, CHECK, FIT = "On hold", "Restricted", "Check due", "Fit for use"
SYMBOLS = {HOLD: "✖", RESTRICTED: "◐", CHECK: "▲", FIT: "✔"}


@dataclass(frozen=True)
class Line:
    """The state of an instrument, or of one of its modes."""

    asset: str
    name: str
    mode: str
    state: str
    since: str
    reason: str


def board(reader: Reader, alerts: Sequence[Alert], today: date) -> list[Line]:
    """Return the state of every instrument (DEV-07). It is worked out, never typed."""
    assets = [r for r in reader.all("asset") if not r.data.get("merged_into")]
    checks: dict[str, list[Record]] = defaultdict(list)
    for task in reader.all("task"):
        if task.data["code"] in CHECKS:
            checks[str(task.data["asset"])].append(task)
    held = [d for d in reader.all("deviation") if d.data.get("disposition") in problems.HELD]
    visits = [
        v
        for v in reader.all("visit")
        if not v.data["released"] or not signing.signature(reader, v)
    ]
    lines = []
    for asset in assets:
        same = same_instrument(reader, asset.id)
        tasks = [t for i in same for t in checks.get(i, [])]
        mine = [d for d in held if d.data.get("asset") in same]
        if not tasks and not mine and not asset.data.get("tier"):
            continue  # the building, a laser that belongs to a microscope
        name = str(asset.data.get("name") or asset.id)
        whole = [d for d in mine if not d.data.get("mode")]
        state = (
            _held(whole)
            or _after_service([v for v in visits if v.data["asset"] in same])
            or _check_due(reader, asset, tasks, [a for a in alerts if a.asset in same], today)
        )
        lines.append(Line(asset.id, name, "", *state))
        for mode in sorted({str(d.data["mode"]) for d in mine if d.data.get("mode")}):
            state = _held([d for d in mine if d.data.get("mode") == mode]) or state
            lines.append(Line(asset.id, name, mode, *state))
    return lines


def _held(found: list[Record]) -> tuple[str, str, str] | None:
    for wanted, state in (("Hold", HOLD), ("Restricted", RESTRICTED)):
        some = [d for d in found if d.data["disposition"] == wanted]
        if some:
            text = "; ".join(f"{d.data.get('trigger')} ({d.id})" for d in some)
            return state, min(str(d.data.get("detected")) for d in some), text
    return None


def _after_service(visits: list[Record]) -> tuple[str, str, str] | None:
    if not visits:
        return None
    day = min(v.data["day"] for v in visits)
    return CHECK, day, "Serviced; not released yet"


def _check_due(
    reader: Reader, asset: Record, tasks: list[Record], alerts: list[Alert], today: date
) -> tuple[str, str, str]:
    done = sorted(
        str(t.data["completed"])[:10]
        for t in tasks
        if t.data["status"] == "Done" and t.data.get("completed") and not t.data.get("problem")
    )
    last = done[-1] if done else ""
    if asset.data.get("state") == "Dormant":
        return CHECK, last, "Out of use; needs a check before it is used again"
    revived = _revived(reader, asset)
    if revived and last < revived:
        return CHECK, revived, "Back in use; no check since"
    failed = [a for a in alerts if a.failed]
    if failed:
        return CHECK, failed[0].day.isoformat(), "A result is outside an approved limit"
    if not last:
        return CHECK, "", "No finished check on record"
    late = [t for t in tasks if is_open(t) and t.data["status"] != "Deferred" and due(t) < today]
    if late:
        first = min(late, key=due)
        return CHECK, due(first).isoformat(), f"{first.data['code']} was due"
    if date.fromisoformat(last) < today - timedelta(days=IDLE_DAYS):
        return CHECK, last, f"Last check more than {IDLE_DAYS} days ago"
    deferred = {t.data["code"] for t in tasks if t.data["status"] == "Deferred" and due(t) < today}
    note = f"; {', '.join(sorted(deferred))} deferred" if deferred else ""
    return FIT, last, f"Last check on {last}{note}"


def _revived(reader: Reader, asset: Record) -> str:
    """Return the day an instrument came back from being dormant, or nothing."""
    before, day = "", ""
    for record in reader.history("asset", asset.id):
        state = str(record.data.get("state") or "Active")
        if before == "Dormant" and state != "Dormant":
            day = record.at[:10]
        before = state
    return day


_PAGE = """<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><title>Microscope status {day}</title>
<style>
body {{ font: 16px/1.4 system-ui, sans-serif; color: #191919; margin: 2rem; }}
table {{ border-collapse: collapse; }}
th, td {{ text-align: left; padding: .5rem 1.2rem .5rem 0; border-bottom: 1px solid #e7e7e7; }}
td.state {{ font-weight: 600; white-space: nowrap; }}
p {{ color: #666; max-width: 45rem; }}
</style></head><body>
<h1>Microscope status, {day}</h1>
<table><tr><th>Microscope</th><th>Status</th><th>Since</th><th>Reason</th></tr>
{rows}
</table>
<p>State on {day}; it does not update by itself. It rests on finished checks and open
problems. Please report problems to the facility staff.</p>
</body></html>
"""


def page(lines: Sequence[Line], today: date) -> str:
    """Return the board as one file for people without the hub."""
    rows = []
    for line in lines:
        name = f"{line.name}, only {line.mode}" if line.mode else line.name
        state = f"{SYMBOLS[line.state]} {line.state}"
        since = "" if line.state == FIT else line.since
        cells = [("", name), (' class="state"', state), ("", since), ("", line.reason)]
        rows.append("<tr>" + "".join(f"<td{c}>{html.escape(t)}</td>" for c, t in cells) + "</tr>")
    return _PAGE.format(day=today.isoformat(), rows="\n".join(rows))


# ---------------------------------------------------------------- weekly review


@dataclass(frozen=True)
class Summary:
    """What the weekly review looks at (DEV-06)."""

    since: str
    """Day of the last review."""
    new: int
    """Results and readings since then."""
    overdue: tuple[str, ...]
    problems: tuple[str, ...]
    links: tuple[str, ...]
    """Finished tasks with a gap in their chain."""
    other: tuple[str, ...]


def summary(reader: Reader, forms: Forms, today: date) -> Summary:
    """Collect what the review page shows."""
    reviews = reader.all("review")
    since = max((r.data["day"] for r in reviews), default="")
    kinds = (SESSION, PAIR, "measurement", "photo", "image_file")
    new = sum(r.at[:10] >= since for k in kinds for r in reader.all(k))
    late = schedule.due_list(reader, today).overdue
    recent = [
        t
        for t in reader.all("task")
        if t.data["status"] == "Done" and str(t.data.get("completed") or "") >= since
    ]
    links = [f"{t.id}: {gap}" for t in recent for gap in chain(reader, forms, t)[1]]
    other = list(attention(reader, today))
    own = signing.own_work(reader, since)
    other += [f"{s.data['kind']} {s.data['id']}: signed by its author {s.person}" for s in own]
    return Summary(
        since,
        new,
        tuple(f"{t.id} ({t.data['asset']} {t.data['code']}, {due(t)})" for t in late),
        tuple(
            f"{d.id} {str(d.data.get('disposition')).lower()}: {d.data.get('trigger')}"
            for d in problems.unsolved(reader)
        ),
        tuple(links),
        tuple(other),
    )


def finish_review(
    writer: Writer, found: Summary, undecided: int, note: str, today: date
) -> Record:
    """Record that the review was done, and finish this week's review task with it."""
    key = f"REVIEW-{today.isoformat()}"
    data: dict[str, Any] = {
        "day": today.isoformat(),
        "new": found.new,
        "undecided": undecided,
        "overdue": list(found.overdue),
        "problems": list(found.problems),
        "links": list(found.links),
        "note": note.strip() or None,
    }
    old = writer.get("review", key)
    base = old.revision if old else 0
    record = writer.put("review", key, data, base=base, reason="reviewed again" if old else "")
    sunday = today + timedelta(days=6 - today.weekday())
    waiting = [
        t
        for t in writer.all("task")
        if t.data["code"] == "REVIEW" and is_open(t) and due(t) <= sunday
    ]
    if waiting:
        task = max(waiting, key=due)
        schedule.finish(writer, task, today, note=note.strip() or key)
    return record


def chain(reader: Reader, forms: Forms, task: Record) -> tuple[list[str], list[str]]:
    """Return what hangs on a task, step by step, and the gaps in it (REC-05)."""
    steps, gaps = [f"Task {task.id}: {task.data['status']} {task.data.get('completed') or ''}"], []
    files = [r for r in reader.all("image_file") if r.data.get("task") == task.id]
    steps += [f"Image file {r.id}" for r in files]
    steps += [
        f"Photo of {r.data['point']}" for r in reader.all("photo") if r.data["task"] == task.id
    ]
    hashes = {r.data.get("sha256") for r in files}
    for session in reader.all(SESSION):
        if session.data["task"] != task.id:
            continue
        steps.append(f"{session.data['tool']} result of {session.data['file_name']}")
        if session.data["file_sha256"] not in hashes:
            gaps.append(f"the image {session.data['file_name']} of a result is not filed")
    readings = [r for r in reader.all("measurement") if r.data.get("task") == task.id]
    steps += [f"{r.data['metric']} {r.data['value']} {r.data['unit']}" for r in readings]
    needs = form(forms, task).get("evidence") and task.data["status"] == "Done"
    if needs and not task.data.get("evidence") and not any(evidence(reader, task.id).values()):
        gaps.append("done without a file, photo, reading, or note")
    for decision in reader.all("decision"):
        if decision.data["task"] == task.id:
            steps.append(
                f"Reviewed by {decision.person} on {decision.at[:10]}: "
                f"{decision.data['action'].lower()}. {decision.data['reason']}"
            )
    for deviation in reader.all("deviation"):
        if deviation.data.get("task") != task.id:
            continue
        steps.append(f"Problem {deviation.id}: {deviation.data.get('disposition')}")
        for again in str(deviation.data.get("repeat") or "").split("; "):
            if again and reader.get("task", again) is None:
                gaps.append(f"{deviation.id} names {again}, which does not exist")
            elif again:
                steps.append(f"Repeat {again}")
        if deviation.data.get("disposition") == "Released":
            text = signing.describe(reader, deviation)
            steps.append(text)
            if signing.signature(reader, deviation) is None:
                gaps.append(f"{deviation.id} is released, but: {text.lower()}")
    return steps, gaps
