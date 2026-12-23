"""Cadences: what each instrument is due for, and the next schedule (SCH-07, SCH-08)."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path
from statistics import median
from typing import Any

import yaml

from ibifqa.adapters.layout import BY_KIND
from ibifqa.services import people, programme, signing
from ibifqa.services.schedule import RuleError, cap, due, is_open, next_id, set_status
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


OWN = "cadence"
"""The setting that holds cadences changed in the hub."""


LEFT_OUT = "left_out"
"""The setting with the instruments that are not tested for now."""


def cadences(
    reader: Reader, path: Path | None = None, *, everything: bool = False
) -> list[Cadence]:
    """Return the cadence of every active instrument, by tier or by name.

    Minutes, wording, and weekday are those of the present schedule. What was changed
    on the Schedule page comes last and wins. Instruments left out of the schedule are
    returned only with ``everything``.
    """
    try:
        rules = programme.rules(reader, path)
        earlier: dict[tuple[str, str], list[Record]] = defaultdict(list)
        for task in reader.all("task"):
            if not task.data.get("repeat_of"):
                earlier[task.data["asset"], task.data["code"]].append(task)
        out = {r.id for r in reader.all("asset") if r.data.get("merged_into") or _dormant(r)}
        if not everything:
            out |= set(people.setting(reader, LEFT_OUT, []))
        wanted: dict[tuple[str, str], dict[str, Any]] = {}
        for code, rule in rules.items():
            places = {a.id: rule.get(str(a.data.get("tier"))) for a in reader.all("asset")}
            places |= rule.get("assets", {})
            wanted |= {(str(a), str(code)): {"weeks": weeks} for a, weeks in places.items()}
        for row in people.setting(reader, OWN, []):
            wanted[row["asset"], row["code"]] = row
        found = []
        for (asset, code), row in wanted.items():
            if not row["weeks"] or asset in out:
                continue
            rule = rules.get(code, {})
            past = earlier.get((asset, code), [])
            minutes = [float(t.data["plan_min"]) for t in past if t.data.get("plan_min")]
            last = past[-1].data if past else {}
            if "minutes" in (own := rule.get("own", [])):  # changed on the Setup page
                minutes = []
            usual = median(minutes) if minutes else float(rule.get("minutes", 10))
            found.append(
                Cadence(
                    asset,
                    code,
                    int(row["weeks"]),
                    tuple(int(d) for d in rule.get("days", [])),
                    float(row.get("minutes") or usual),
                    str(_first("activity", last, rule, own) or code),
                    str(_first("destination", last, rule, own) or ""),
                )
            )
        return found
    except (yaml.YAMLError, KeyError, TypeError, ValueError, AttributeError) as exc:
        raise RuleError(f"The cadence file cannot be used: {exc}") from None


def set_cadences(
    writer: Writer, now: Sequence[Cadence], rows: Sequence[Row], reason: str
) -> Record:
    """Change how often tests are done (SCH-07); the history keeps what was before."""
    if not reason.strip():
        raise RuleError("Please give a reason.")
    known = {(c.asset, c.code): c for c in now}
    own = {(r["asset"], r["code"]): r for r in people.setting(writer, OWN, [])}
    seen = set()
    for row in rows:
        place = (str(row["asset"] or ""), str(row["code"] or ""))
        if not all(place) or place in seen:
            raise RuleError("Give each instrument and test once.")
        seen.add(place)
        weeks, minutes = row["weeks"], row["minutes"]
        if weeks is None or minutes is None or not 1 <= weeks <= 60 or minutes <= 0:
            raise RuleError(f"{' '.join(place)}: give 1 to 60 weeks, and the minutes.")
        old = known.get(place)
        if old is None or (old.weeks, old.minutes) != (int(weeks), float(minutes)):
            own[place] = {
                "asset": place[0],
                "code": place[1],
                "weeks": int(weeks),
                "minutes": float(minutes),
            }
    for asset, code in known.keys() - seen:
        own[asset, code] = {"asset": asset, "code": code, "weeks": 0, "minutes": None}
    return people.set_setting(writer, OWN, list(own.values()), reason.strip())


def _first(key: str, last: Row, rule: Row, own: Sequence[str]) -> Any:
    """Return the wording of the last task, or the rule's if someone changed it."""
    return (None if key in own else last.get(key)) or rule.get(key)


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
    """Weeks the programme does not have yet."""
    over: tuple[str, ...]
    """Weeks above the cap."""
    replaced: tuple[Record, ...] = ()
    """Open tasks that this schedule cancels."""
    cap: float | None = None
    """The most minutes of a week, if chosen for this schedule."""
    left_out: tuple[str, ...] | None = None
    """Instruments without tests from now on, if chosen for this schedule."""


def draft(
    reader: Reader,
    wanted: Sequence[Cadence],
    start: date,
    weeks: int,
    *,
    rebuild: bool = False,
    spread: bool = False,
    most: float | None = None,
    left_out: Sequence[str] | None = None,
) -> Draft:
    """Work out the tasks of a period, keeping rhythm and weekly minutes (SCH-07).

    With ``rebuild`` the period may already have tasks. Open ones from the schedule are
    then replaced. What is done, repeats, tasks added by hand, service, and validation stay,
    and their minutes count.

    With ``spread`` the first test of an instrument may come late, by less than one interval,
    where that evens out the weeks. From then on every interval is kept.
    ``most`` is the most minutes of a week, and ``left_out`` names instruments that get
    no tests; both become settings when the schedule is approved.
    """
    if start.weekday() != 0:
        raise RuleError("A period starts on a Monday.")
    if not 1 <= weeks <= 60:
        raise RuleError("Choose 1 to 60 weeks.")
    if most is not None and most < 1:
        raise RuleError("Give the most minutes of a week.")
    wanted = [c for c in wanted if c.asset not in (left_out or ())]
    limit = cap(reader) if most is None else most
    end = start + timedelta(weeks=weeks)
    every = reader.all("task")
    inside = [t for t in every if start <= due(t) < end]
    if not rebuild and any(t.data["code"] != "MFG" for t in inside):
        raise RuleError("There are already tasks in this period. Start after the last one.")
    # Tests of the present cadence and the default ones: also what is no longer wanted goes.
    ours = {t.id for t in inside if _generated(t)}
    replaced = tuple(t for t in inside if t.id in ours)
    past: dict[tuple[str, str], list[date]] = defaultdict(list)
    load = [0.0] * weeks
    for task in every:
        if task.id in ours or task.data["status"] in {"Cancelled", "Not applicable"}:
            continue
        if start <= due(task) < end:
            load[(due(task) - start).days // 7] += float(task.data.get("plan_min") or 0)
        if not task.data.get("repeat_of") and due(task) < start:
            past[task.data["asset"], task.data["code"]].append(due(task))
    placed: list[tuple[int, Cadence]] = []
    # Frequent tests first: they have no choice of week.
    for cadence in sorted(wanted, key=lambda c: (c.weeks, -c.minutes, c.asset, c.code)):
        cost = cadence.minutes * max(1, len(cadence.days))
        last = max(past.get((cadence.asset, cadence.code), []), default=None)
        latest = cadence.weeks - 1  # never done: any week of the first interval
        if last is not None:
            latest = (last - timedelta(days=last.weekday()) - start).days // 7 + cadence.weeks
        latest = cadence.weeks - 1 if spread else min(max(latest, 0), cadence.weeks - 1)
        # Any first week up to the latest keeps the interval; take the one that loads least.
        first = min(
            range(latest, -1, -1),
            key=lambda w: max((load[i] for i in range(w, weeks, cadence.weeks)), default=0.0),
        )
        for week in range(first, weeks, cadence.weeks):
            load[week] += cost
            placed.append((week, cadence))
    mondays = [start + timedelta(weeks=w) for w in range(weeks)]
    # An instrument that is new has no usual day: spread these over the week.
    known = {asset for asset, _ in past}
    fresh = sorted({c.asset for c in wanted} - known)
    usual_day = {asset: n % 5 for n, asset in enumerate(fresh)}
    numbers, new = _numbers(reader, mondays, limit)
    tasks: list[Row] = []
    taken: set[str] = set()
    for week, monday in enumerate(mondays):
        days = sorted(
            (day, c.asset, c.code, c)
            for w, c in placed
            if w == week
            for day in c.days
            or (_weekday(past.get((c.asset, c.code), []), usual_day.get(c.asset, 2)),)
        )
        for day, _, _, c in days:
            key = next_id(reader, numbers[monday], taken)
            taken.add(key)
            row: Row = {k.key: None for k in BY_KIND["task"].columns if not k.formula}
            row |= {
                "id": key,
                "week": numbers[monday],
                "due": (monday + timedelta(days=day)).isoformat(),
                "asset": c.asset,
                "code": c.code,
                "activity": c.activity,
                "plan_min": c.minutes,
                "destination": c.destination,
                "status": "Planned",
                "generated": True,
            }
            tasks.append(row)
    over = [f"week of {d}: {m:.0f} min" for d, m in zip(mondays, load, strict=True)]
    return Draft(
        tuple(tasks),
        tuple(new),
        tuple(text for text, m in zip(over, load, strict=True) if m > limit),
        replaced,
        most,
        None if left_out is None else tuple(sorted(left_out)),
    )


ROUTINE = frozenset({"FAST", "PSF", "PAIR", "MONTH", "OBJ", "ENV", "SUP", "CO2", "REVIEW"})
"""Tests that come round again and again."""


def _generated(task: Record) -> bool:
    data = task.data
    return (
        is_open(task)
        and (data["code"] in ROUTINE or bool(data.get("generated")))
        and not data.get("repeat_of")
        and not data.get("by_hand")
    )


def _numbers(
    reader: Reader, mondays: Sequence[date], most: float
) -> tuple[dict[date, int], list[Row]]:
    """Return the number of each week, and the weeks that are new."""
    known: dict[date, int] = {}
    for record in reader.all("week"):
        if record.data.get("start") and record.data.get("week"):
            day = date.fromisoformat(str(record.data["start"])[:10])
            known[day - timedelta(days=day.weekday())] = int(record.data["week"])
    for task in reader.all("task"):
        if task.data.get("week") and due(task) >= mondays[0]:
            monday = due(task) - timedelta(days=due(task).weekday())
            known.setdefault(monday, int(task.data["week"]))
    counted = [r.data.get("week") for kind in ("week", "task") for r in reader.all(kind)]
    number = 1 + max((int(n) for n in counted if n), default=0)
    new: list[Row] = []
    listed = {int(r.data.get("week") or 0) for r in reader.all("week")}
    for monday in mondays:
        if monday not in known:
            known[monday] = number
            number += 1
        if known[monday] not in listed:
            week = known[monday]
            new.append(
                {
                    "week": week,
                    "start": monday.isoformat(),
                    "cycle": (week - 1) // 4 + 1,
                    "cap": most,
                }
            )
    return known, new


def _weekday(days: list[date], new: int) -> int:
    if not days:
        return new
    counts = [min(d.weekday(), 4) for d in days]
    return max(set(counts), key=counts.count)


def adopt(writer: Writer, plan: Draft, passphrase: str) -> Record:
    """Add an approved schedule; the signature names what was approved."""
    if not plan.tasks:
        raise RuleError("The schedule is empty.")
    days = sorted(t["due"] for t in plan.tasks)
    if plan.cap is not None and plan.cap != cap(writer):
        programme.set_cap(writer, plan.cap, date.fromisoformat(days[0]))
    if plan.left_out is not None and list(plan.left_out) != people.setting(writer, LEFT_OUT, []):
        people.set_setting(writer, LEFT_OUT, list(plan.left_out), "chosen with the schedule")
    for task in plan.replaced:
        set_status(writer, task, "Cancelled", "the schedule was rebuilt")
    for row in plan.weeks:
        writer.put("week", str(row["week"]), dict(row), base=0)
    for row in plan.tasks:
        writer.put("task", row["id"], dict(row), base=0)
    data = {
        "start": days[0],
        "end": days[-1],
        "tasks": len(plan.tasks),
        "replaced": len(plan.replaced),
        "over": list(plan.over),
        "cap": plan.cap,
        "left_out": list(plan.left_out or ()),
        "approved": False,
    }
    name = f"{days[0]} to {days[-1]}"
    old = writer.get("plan", name)
    record = writer.put("plan", name, data, base=old.revision if old else 0, reason="rebuilt")
    changes = {"approved": True}
    return signing.sign(
        writer, record, changes, "schedule approved", passphrase, decision_only=True
    )
