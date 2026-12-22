"""Cadences: what each instrument is due for, and the next schedule (SCH-07, SCH-08)."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from importlib.resources import files
from pathlib import Path
from statistics import median
from typing import Any

import yaml

from ibifqa.adapters.layout import BY_KIND
from ibifqa.services import signing
from ibifqa.services.schedule import DEFAULT_CAP, RuleError, due, is_open
from ibifqa.store.records import Reader, Record, Writer

Row = dict[str, Any]


@dataclass(frozen=True)
class Cadence:
    """How often a test is done on an instrument."""

    asset: str
    code: str
    weeks: int
    days: tuple[int, ...]
    """Weekdays, Monday is 0; empty for the day it was done on so far."""
    minutes: float
    activity: str
    destination: str


def cadences(reader: Reader, path: Path | None = None) -> list[Cadence]:
    """Return the cadence of every active instrument, by tier or by name.

    Minutes, wording, and weekday are those of the present schedule.
    """
    source = files("ibifqa") / "config" / "cadence.yaml" if path is None else path
    try:
        rules = yaml.safe_load(source.read_text("utf-8"))["cadence"]
        earlier: dict[tuple[str, str], list[Record]] = defaultdict(list)
        for task in reader.all("task"):
            if not task.data.get("repeat_of"):
                earlier[task.data["asset"], task.data["code"]].append(task)
        out = {r.id for r in reader.all("asset") if r.data.get("merged_into") or _dormant(r)}
        found = []
        for code, rule in rules.items():
            places = {a.id: rule.get(str(a.data.get("tier"))) for a in reader.all("asset")}
            places |= rule.get("assets", {})
            for asset, weeks in places.items():
                if not weeks or asset in out:
                    continue
                past = earlier.get((asset, code), [])
                minutes = [float(t.data["plan_min"]) for t in past if t.data.get("plan_min")]
                last = past[-1].data if past else {}
                found.append(
                    Cadence(
                        str(asset),
                        str(code),
                        int(weeks),
                        tuple(int(d) for d in rule.get("days", [])),
                        median(minutes) if minutes else float(rule["minutes"]),
                        str(last.get("activity") or rule["activity"]),
                        str(last.get("destination") or rule["destination"]),
                    )
                )
        return found
    except (yaml.YAMLError, KeyError, TypeError, ValueError, AttributeError) as exc:
        raise RuleError(f"The cadence file cannot be used: {exc}") from None


def _dormant(asset: Record) -> bool:
    return asset.data.get("state") == "Dormant"


# --------------------------------------------------------------------- coverage


@dataclass(frozen=True)
class Coverage:
    """How a test on an instrument keeps to its cadence."""

    cadence: Cadence
    last: date | None
    next: date | None
    problem: str


def coverage(reader: Reader, wanted: Iterable[Cadence], today: date) -> list[Coverage]:
    """Return last done, next due, and gaps longer than the cadence allows (SCH-08)."""
    tasks: dict[tuple[str, str], list[Record]] = defaultdict(list)
    for task in reader.all("task"):
        tasks[task.data["asset"], task.data["code"]].append(task)
    found = []
    for cadence in wanted:
        mine = tasks.get((cadence.asset, cadence.code), [])
        done = [
            date.fromisoformat(str(t.data["completed"])[:10])
            for t in mine
            if t.data["status"] == "Done" and t.data.get("completed")
        ]
        planned = [due(t) for t in mine if is_open(t)]
        last, following = max(done, default=None), min(planned, default=None)
        # A task may move within its week without breaking the cadence.
        allowed = timedelta(days=7 * cadence.weeks + 6)
        if following is None:
            problem = "nothing planned"
        elif last is not None and max(following, today) - last > allowed:
            problem = f"{(max(following, today) - last).days} days between checks"
        elif following < today:
            problem = "overdue"
        else:
            problem = ""
        found.append(Coverage(cadence, last, following, problem))
    return found


# -------------------------------------------------------------------- generator


@dataclass(frozen=True)
class Draft:
    """A schedule that nobody has approved yet."""

    tasks: tuple[Row, ...]
    weeks: tuple[Row, ...]
    over: tuple[str, ...]
    """Weeks above the cap."""


def draft(reader: Reader, wanted: Sequence[Cadence], start: date, weeks: int) -> Draft:
    """Work out the tasks of a new period, keeping rhythm and weekly minutes (SCH-07)."""
    if start.weekday() != 0:
        raise RuleError("A period starts on a Monday.")
    if not 1 <= weeks <= 60:
        raise RuleError("Choose 1 to 60 weeks.")
    if any(due(t) >= start for t in reader.all("task") if t.data["code"] != "MFG"):
        raise RuleError("There are already tasks in this period. Start after the last one.")
    past: dict[tuple[str, str], list[date]] = defaultdict(list)
    for task in reader.all("task"):
        if not task.data.get("repeat_of") and task.data["status"] != "Cancelled":
            past[task.data["asset"], task.data["code"]].append(due(task))
    load = [0.0] * weeks
    placed: list[tuple[int, Cadence]] = []
    # Frequent tests first: they have no choice of week.
    for cadence in sorted(wanted, key=lambda c: (c.weeks, -c.minutes, c.asset, c.code)):
        cost = cadence.minutes * max(1, len(cadence.days))
        last = max(past.get((cadence.asset, cadence.code), []), default=None)
        latest = cadence.weeks - 1  # never done: any week of the first interval
        if last is not None:
            latest = (last - timedelta(days=last.weekday()) - start).days // 7 + cadence.weeks
        latest = min(max(latest, 0), cadence.weeks - 1)
        # Any first week up to the latest keeps the interval; take the one that loads least.
        first = min(
            range(latest, -1, -1),
            key=lambda w: max((load[i] for i in range(w, weeks, cadence.weeks)), default=0.0),
        )
        for week in range(first, weeks, cadence.weeks):
            load[week] += cost
            placed.append((week, cadence))
    counted = [r.data.get("week") for kind in ("week", "task") for r in reader.all(kind)]
    number = 1 + max((int(n) for n in counted if n), default=0)
    tasks: list[Row] = []
    for week in range(weeks):
        days = sorted(
            (day, c.asset, c.code, c)
            for w, c in placed
            if w == week
            for day in c.days or (_weekday(past.get((c.asset, c.code), [])),)
        )
        for count, (day, _, _, c) in enumerate(days, start=1):
            row: Row = {k.key: None for k in BY_KIND["task"].columns if not k.formula}
            row |= {
                "id": f"Q{number + week:02d}-{count:02d}",
                "week": number + week,
                "due": (start + timedelta(days=7 * week + day)).isoformat(),
                "asset": c.asset,
                "code": c.code,
                "activity": c.activity,
                "plan_min": c.minutes,
                "destination": c.destination,
                "status": "Planned",
            }
            tasks.append(row)
    budget = [
        {
            "week": number + w,
            "start": (start + timedelta(days=7 * w)).isoformat(),
            "cycle": (number + w - 1) // 4 + 1,
            "cap": DEFAULT_CAP,
        }
        for w in range(weeks)
    ]
    over = [
        f"week of {start + timedelta(days=7 * w)}: {m:.0f} min"
        for w, m in enumerate(load)
        if m > DEFAULT_CAP
    ]
    return Draft(tuple(tasks), tuple(budget), tuple(over))


def _weekday(days: list[date]) -> int:
    if not days:
        return 2
    counts = [min(d.weekday(), 4) for d in days]
    return max(set(counts), key=counts.count)


def adopt(writer: Writer, plan: Draft, passphrase: str) -> Record:
    """Add an approved schedule; the signature names what was approved."""
    if not plan.tasks:
        raise RuleError("The schedule is empty.")
    for row in plan.weeks:
        writer.put("week", str(row["week"]), dict(row), base=0)
    for row in plan.tasks:
        writer.put("task", row["id"], dict(row), base=0)
    first, last = plan.weeks[0], plan.weeks[-1]
    data = {
        "start": first["start"],
        "weeks": len(plan.weeks),
        "tasks": len(plan.tasks),
        "over": list(plan.over),
        "approved": False,
    }
    record = writer.put("plan", f"Q{first['week']}-Q{last['week']}", data, base=0)
    changes = {"approved": True}
    return signing.sign(
        writer, record, changes, "schedule approved", passphrase, decision_only=True
    )
