"""What each report says, worked out from the records (REP-04, REP-07)."""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any

from ibifqa import __version__
from ibifqa.reports import charts
from ibifqa.services import control, planning, problems, registers, schedule, signing, visits
from ibifqa.services import status as board
from ibifqa.services.control import Judged, Overview
from ibifqa.services.integrity import last_check
from ibifqa.services.results import READINGS, Series
from ibifqa.store.records import Reader, Record

KINDS = {
    "WEEK": "Weekly summary",
    "MONTH": "Monthly programme report",
    "INSTRUMENT": "Instrument history",
    "VISIT": "Service visit report",
    "SELFTEST": "Installation check",
}
OUT = frozenset({"Cancelled", "Not applicable"})


@dataclass(frozen=True)
class Table:
    """A table of a report."""

    columns: tuple[str, ...]
    rows: tuple[tuple[Any, ...], ...]


@dataclass(frozen=True)
class Picture:
    """A chart, with the text that says what it shows."""

    title: str
    notes: tuple[str, ...]
    png: bytes


@dataclass(frozen=True)
class Section:
    """One part of a report; ``empty`` stands in its place if there is nothing."""

    title: str
    text: tuple[str, ...] = ()
    table: Table | None = None
    pictures: tuple[Picture, ...] = ()
    empty: str = "Nothing."


@dataclass(frozen=True)
class Report:
    """A report before it is drawn."""

    id: str
    kind: str
    title: str
    subject: str
    sections: tuple[Section, ...]
    made_from: tuple[tuple[str, str], ...]
    """Where it comes from, as name and value."""


def provenance(reader: Reader, actor: str) -> tuple[tuple[str, str], ...]:
    """Return what a report is made from."""
    newest = reader.last_seq()
    last = reader.history()[-1].hash[:16] if newest else "none"
    tools = sorted({m.software for m in control.methods(reader)})
    validated = int(__version__.split(".")[0]) >= 1
    return (
        ("Made by", actor),
        ("Records", f"version {reader.version()}, {newest} entries, last hash {last}"),
        ("IBIF QA Hub", __version__),
        ("Widgets", "; ".join(tools) or "no results yet"),
        *(
            ()
            if validated
            else (("Status of the hub", "not validated yet; the workbook is the official record"),)
        ),
    )


def _table(columns: Sequence[str], rows: Iterable[Sequence[Any]]) -> Table | None:
    found = tuple(tuple(r) for r in rows)
    return Table(tuple(columns), found) if found else None


def _in(value: Any, start: date, end: date) -> bool:
    return start.isoformat() <= str(value or "")[:10] <= end.isoformat()


def _minutes(tasks: Iterable[Record], key: str = "plan_min") -> float:
    return sum(float(t.data.get(key) or 0) for t in tasks)


# ------------------------------------------------------------------- the parts


def _status(reader: Reader, view: Overview, today: date) -> Section:
    lines = board.board(reader, view.alerts, today)
    rows = [
        (
            f"{x.name}, only {x.mode}" if x.mode else x.name,
            f"{board.SYMBOLS[x.state]} {x.state}",
            "" if x.state == board.FIT else x.since,
            x.reason,
        )
        for x in lines
    ]
    return Section(
        "Instruments",
        (f"State on {today}.",),
        _table(("Instrument", "State", "Since", "Reason"), rows),
        empty="No instruments are registered.",
    )


def _planned(reader: Reader, start: date, end: date) -> list[Record]:
    return [
        t
        for t in reader.all("task")
        if start <= schedule.due(t) <= end and t.data["status"] not in OUT
    ]


def _work(reader: Reader, start: date, end: date) -> Section:
    """Compare planned with actual minutes by test, where minutes were recorded (REP-07)."""
    groups: dict[str, list[Record]] = defaultdict(list)
    for task in _planned(reader, start, end):
        groups[task.data["code"]].append(task)
    rows = []
    groups = dict(sorted(groups.items()))
    for code, tasks in [*groups.items(), ("All", [t for g in groups.values() for t in g])]:
        if not tasks:
            continue
        done = [t for t in tasks if t.data["status"] == "Done"]
        timed = [t for t in done if t.data.get("actual_min") is not None]
        plan, actual = _minutes(timed), _minutes(timed, "actual_min")
        rows.append(
            (
                code,
                len(tasks),
                len(done),
                f"{_minutes(tasks):.0f}",
                len(timed),
                f"{plan:.0f}" if timed else "",
                f"{actual:.0f}" if timed else "",
                f"{100 * actual / plan:.0f} %" if plan else "",
            )
        )
    return Section(
        "Work by test",
        (
            "Tasks due in this period. Planned and actual minutes are compared only for "
            "finished tasks whose minutes were recorded.",
        ),
        _table(
            ("Test", "Tasks", "Done", "Planned", "Timed", "Their plan", "Actual", "Of plan"), rows
        ),
        empty="No tasks were due.",
    )


def _tasks(title: str, tasks: Sequence[Record], empty: str) -> Section:
    rows = [
        (
            t.id,
            schedule.due(t),
            t.data["asset"],
            t.data["code"],
            t.data["status"],
            t.data.get("evidence") or t.data.get("activity") or "",
        )
        for t in sorted(tasks, key=schedule.due)
    ]
    columns = ("Task", "Due", "Instrument", "Test", "State", "Note or activity")
    return Section(title, (), _table(columns, rows), empty=empty)


def _within(view: Overview, start: date, end: date) -> list[tuple[Series, Judged]]:
    return [(s, r) for s, results in view.series for r in results if start <= r.point.day <= end]


def _results(view: Overview, start: date, end: date) -> Section:
    counts: dict[str, Counter[str]] = defaultdict(Counter)
    for series, result in _within(view, start, end):
        counts[series.asset][result.assessment] += 1
    names = ("Pass", "Baseline", "Warning", "Fail", "Pending", "Invalid")
    return Section(
        "Results",
        ("Number of values by assessment. Baseline: nothing approved to judge them by yet.",),
        _table(
            ("Instrument", *names),
            [(a, *(c[n] for n in names)) for a, c in sorted(counts.items())],
        ),
        empty="No results.",
    )


def _alerts(reader: Reader, view: Overview, start: date, end: date) -> Section:
    decided = {r.id: r for r in reader.all("decision")}
    known = {m.id: control.qualified(reader, m)[0] for m in control.methods(reader)}
    rows = []
    for series, result in _within(view, start, end):
        if result.assessment not in {"Warning", "Fail"}:
            continue
        choice = decided.get(result.point.session)
        method = f"{series.tool} on {series.asset}"
        usable = series.tool == READINGS or known.get(method, False)
        rows.append(
            (
                result.point.day,
                series.asset,
                f"{series.name} {result.point.value:.4g} {series.unit}".strip(),
                f"{result.assessment}: {result.why}",
                f"{choice.data['action']} ({choice.person}): {choice.data['reason']}"
                if choice
                else "not decided yet",
                "" if usable else control.NOT_QUALIFIED,
            )
        )
    return Section(
        "Warnings and failures",
        (),
        _table(("Day", "Instrument", "Value", "Assessment", "Decision", "Method"), sorted(rows)),
        empty="None.",
    )


def _problems(found: Sequence[Record], reader: Reader) -> Section:
    rows = [
        (
            d.id,
            d.data.get("detected") or "",
            d.data.get("asset") or "",
            d.data.get("disposition") or "Open",
            d.data.get("trigger") or "",
            d.data.get("corrective") or "",
            signing.describe(reader, d) if d.data.get("disposition") == "Released" else "",
        )
        for d in found
    ]
    columns = ("ID", "Found", "Instrument", "State", "What happened", "What was done", "Release")
    return Section("Problems", (), _table(columns, rows), empty="None.")


def _problems_of(reader: Reader, start: date, end: date) -> list[Record]:
    """Return problems found or changed in a period, or still unsolved."""
    unsolved = {d.id for d in problems.unsolved(reader)}
    return [
        d
        for d in reader.all("deviation")
        if d.id in unsolved or _in(d.data.get("detected"), start, end) or _in(d.at, start, end)
    ]


def _signatures(reader: Reader, start: date, end: date) -> Section:
    rows = [
        (
            s.at[:10],
            f"{s.data['kind']} {s.data['id']}",
            s.data["meaning"],
            s.person,
            "yes" if s.data["own"] else "",
        )
        for s in reader.all("signature")
        if _in(s.at, start, end)
    ]
    return Section(
        "Approvals",
        ("“Own work” marks what was signed by the person who made it.",),
        _table(("Day", "What", "Meaning", "Signed by", "Own work"), rows),
        empty="Nothing was signed.",
    )


def _limits(reader: Reader, start: date, end: date) -> Section:
    rows = [
        (
            r["Entered"][:10],
            r["By"],
            r["Value"],
            r["Instrument"],
            r["Before"],
            r["New"],
            r["From"],
            r["Why"] or r["Source"],
            r["State"],
        )
        for r in control.limit_history(reader)
        if _in(r["Entered"], start, end)
    ]
    columns = ("Day", "By", "Value", "Instrument", "Before", "New", "From", "Why", "State")
    return Section("Limits set or changed", (), _table(columns, rows), empty="None.")


def _methods(reader: Reader) -> Section:
    rows = []
    for method in control.methods(reader):
        good, why = control.qualified(reader, method)
        rows.append(
            (method.id, method.software, "qualified" if good else control.NOT_QUALIFIED, why)
        )
    return Section(
        "Methods",
        (),
        _table(("Method", "Version", "Use", "Why"), rows),
        empty="No widget results yet.",
    )


def _records(reader: Reader) -> Section:
    check = last_check(reader)
    if check is None:
        return Section("Check of stored files", ("Never done.",))
    data = check.data
    text = (
        f"{data['day']}: {data['checked']} files checked, {len(data['problems'])} missing or "
        "changed."
    )
    return Section("Check of stored files", (text, *data["problems"][:20]))


# ----------------------------------------------------------------- the reports


def weekly(reader: Reader, view: Overview, day: date, actor: str, today: date) -> Report:
    """Return the summary of the week a day is in."""
    start = day - timedelta(days=day.weekday())
    end = start + timedelta(days=6)
    tasks = _planned(reader, start, end)
    every = [t for t in reader.all("task") if t.data["status"] not in OUT]
    finished = [
        t for t in every if t.data["status"] == "Done" and _in(t.data.get("completed"), start, end)
    ]
    late = [t for t in every if schedule.is_open(t) and schedule.due(t) <= min(end, today)]
    late = [t for t in late if t.data["status"] != "Deferred"]
    after = _planned(reader, end + timedelta(days=1), end + timedelta(days=7))
    text = (
        f"{len(finished)} tasks finished, {len(late)} late or still due; "
        f"{len(tasks)} were planned for this week.",
        f"Planned {_minutes(tasks):.0f} minutes, recorded {_minutes(finished, 'actual_min'):.0f}.",
        f"{len(view.alerts)} results wait for a decision.",
    )
    return Report(
        f"WEEK-{start}",
        "WEEK",
        f"{KINDS['WEEK']}, {start} to {end}",
        "All instruments",
        (
            Section("At a glance", text),
            _status(reader, view, today),
            _alerts(reader, view, start, end),
            _problems(_problems_of(reader, start, end), reader),
            _tasks("Late or still due", late, "None."),
            _tasks("Finished", finished, "None."),
            _tasks("Next week", after, "Nothing is planned."),
        ),
        provenance(reader, actor),
    )


def month_end(day: date) -> date:
    """Return the last day of a month."""
    return registers.add_months(day.replace(day=1), 1) - timedelta(days=1)


def monthly(
    reader: Reader,
    view: Overview,
    day: date,
    cadences: Sequence[planning.Cadence],
    actor: str,
    today: date,
) -> Report:
    """Return the programme report of the month a day is in."""
    start, end = day.replace(day=1), month_end(day)
    tasks = _planned(reader, start, end)
    done = [t for t in tasks if t.data["status"] == "Done"]
    held = [
        x
        for x in board.board(reader, view.alerts, today)
        if x.state in {board.HOLD, board.RESTRICTED}
    ]
    gaps = [
        (
            c.cadence.asset,
            c.cadence.code,
            f"{c.cadence.weeks} weeks",
            c.last or "never",
            c.next or "",
            c.problem,
        )
        for c in planning.coverage(reader, cadences, today)
        if c.problem
    ]
    services = [
        (
            s.record.id,
            s.record.data.get("equipment") or "",
            s.state(today),
            s.due or "",
            s.booked or "",
        )
        for s in map(registers.service, reader.all("service"))
        if s.state(today) != "OK"
    ]
    took_place = [v for v in reader.all("visit") if _in(v.data["day"], start, end)]
    text = [
        f"{len(done)} of {len(tasks)} tasks that were due are done.",
        f"{len(held)} instruments or modes are on hold or restricted.",
        f"{len(problems.unsolved(reader))} problems are unsolved.",
        f"{len(view.alerts)} results wait for a decision.",
        f"{len(gaps)} tests are not done as often as planned.",
    ]
    text += [f"{visits.kind(v)} of {v.data['asset']} on {v.data['day']}." for v in took_place]
    return Report(
        f"MONTH-{start:%Y-%m}",
        "MONTH",
        f"{KINDS['MONTH']}, {start:%B %Y}",
        "All instruments",
        (
            Section("At a glance", tuple(text)),
            _status(reader, view, today),
            _work(reader, start, end),
            _results(view, start, end),
            _alerts(reader, view, start, end),
            _problems(_problems_of(reader, start, end), reader),
            Section(
                "Tests not done as often as planned",
                (),
                _table(("Instrument", "Test", "Every", "Last", "Next", "Gap"), gaps),
                empty="None.",
            ),
            Section(
                "Manufacturer service",
                (),
                _table(("Asset", "Equipment", "State", "Due", "Booked"), services),
                empty="Nothing is due.",
            ),
            _limits(reader, start, end),
            _signatures(reader, start, end),
            _methods(reader),
            _records(reader),
        ),
        provenance(reader, actor),
    )


def _pictures(
    view: Overview, same: frozenset[str], start: date, end: date, days: list[date]
) -> tuple[Picture, ...]:
    found = []
    for series, results in view.series:
        inside = [r for r in results if start <= r.point.day <= end]
        if series.asset not in same or not inside:
            continue
        marks = [d for d in days if inside[0].point.day <= d <= end]
        notes = tuple(charts.described(series, inside))
        found.append(Picture(series.name, notes, charts.picture(series, inside, marks)))
    return tuple(found)


def instrument(
    reader: Reader, view: Overview, asset: str, start: date, end: date, actor: str, today: date
) -> Report:
    """Return the history of an instrument over a period."""
    same = registers.same_instrument(reader, asset)
    record = reader.get("asset", asset)
    name = str(record.data.get("name") or asset) if record else asset
    been = [v for v in reader.all("visit") if v.data["asset"] in same]
    days = [date.fromisoformat(v.data["day"]) for v in been]
    lines = [x for x in board.board(reader, view.alerts, today) if x.asset in same]
    state = tuple(f"{x.mode or 'State'} on {today}: {x.state}. {x.reason}".strip() for x in lines)
    values = [
        (
            r.point.day,
            f"{s.name} ({s.unit})" if s.unit else s.name,
            " · ".join(filter(None, [s.objective, s.mode, s.channel])),
            f"{r.point.value:.4g}",
            f"{r.relative:.0f} %" if r.relative is not None else "",
            r.assessment,
            r.point.task,
        )
        for s, r in _within(view, start, end)
        if s.asset in same
    ]
    checks = [
        t
        for t in reader.all("task")
        if t.data["asset"] in same
        and t.data["status"] == "Done"
        and _in(t.data.get("completed"), start, end)
    ]
    mine = [d for d in _problems_of(reader, start, end) if d.data.get("asset") in same]
    return Report(
        f"INSTRUMENT-{asset}-{start}-{end}",
        "INSTRUMENT",
        f"{KINDS['INSTRUMENT']}: {name}",
        f"{asset}, {start} to {end}",
        (
            Section("State", state, empty="It has no checks."),
            Section("Charts", (), None, _pictures(view, same, start, end, days), "No results."),
            _problems(mine, reader),
            Section(
                "Service visits",
                (),
                _table(
                    ("Day", "Kind", "Vendor", "What was changed", "Baselines", "Released"),
                    [
                        (
                            v.data["day"],
                            visits.kind(v),
                            v.data.get("vendor") or "",
                            v.data["changes"] or "",
                            v.data["effect"] or "",
                            signing.describe(reader, v) if v.data["released"] else "not released",
                        )
                        for v in been
                        if _in(v.data["day"], start, end)
                    ],
                ),
                empty="None recorded.",
            ),
            _tasks("Finished checks", checks, "None."),
            Section(
                "Values",
                (),
                _table(
                    ("Day", "Value", "Of", "Result", "Of baseline", "Assessment", "Task"),
                    sorted(values, key=lambda v: (v[1], v[2], v[0])),
                ),
                empty="No results.",
            ),
        ),
        provenance(reader, actor),
    )


def visit(reader: Reader, view: Overview, record: Record, actor: str) -> Report:
    """Return the report of a service visit, whether finished or not."""
    data = record.data
    day = date.fromisoformat(data["day"])
    same = registers.same_instrument(reader, data["asset"])
    before, after = visits.evidence(reader, record)
    lacking = visits.missing(reader, record)
    no_before = "none" if visits.kind(record) == visits.REPAIR else "missing"
    if data["released"]:
        state = signing.describe(reader, record)
    else:
        state = "Not released. Still missing: " + (", ".join(lacking) or "the signature") + "."
    facts = (
        ("Asset", data["asset"]),
        ("Day", data["day"]),
        ("Kind", visits.kind(record)),
        ("Vendor or engineer", data.get("vendor") or "not given"),
        ("What it was for", data.get("why") or "planned maintenance"),
        ("Problem", data.get("problem") or "none"),
        ("Engineer's report", data["report"] or "missing"),
        ("What was changed", data["changes"] or "missing"),
        ("Meaning for the baselines", data["effect"] or "missing"),
        ("Criterion for release", data["criterion"] or "missing"),
        ("Checks before", ", ".join(before) or no_before),
        ("Checks after", ", ".join(after) or "missing"),
    )

    def shown(value: Any) -> str:
        return "" if value is None else f"{value:.4g}"

    rows = [
        (
            r["Value"],
            r["Of"],
            shown(r["Before"]),
            shown(r["After"]),
            shown(r["Change (%)"]),
            shown(r["Baseline before"]),
            shown(r["Baseline SD"]),
        )
        for r in visits.compare(view, same, day)
    ]
    near = [
        d
        for d in reader.all("deviation")
        if d.data.get("asset") in same
        and (
            d in problems.unsolved(reader)
            or _in(d.data.get("detected"), day - visits.NEAR, day + visits.NEAR)
        )
    ]
    first, last = day - timedelta(days=180), day + visits.NEAR
    return Report(
        f"VISIT-{record.id}",
        "VISIT",
        f"{KINDS['VISIT']}: {data['asset']}, {data['day']}",
        str(data["asset"]),
        (
            Section("Release", (state,)),
            Section("The visit", (), Table(("What", "Recorded"), facts)),
            Section(
                "Last result before and first after",
                (),
                _table(("Value", "Of", "Before", "After", "Change %", "Baseline", "SD"), rows),
                empty="No results on either side.",
            ),
            Section("Charts", (), None, _pictures(view, same, first, last, [day]), "No results."),
            _problems(near, reader),
        ),
        provenance(reader, actor),
    )
