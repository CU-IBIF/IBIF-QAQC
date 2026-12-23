"""A programme described in the hub, by a facility that has nothing in common with the first."""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable
from datetime import date, timedelta
from itertools import pairwise
from pathlib import Path
from typing import Any

import pytest

from ibifqa.config import EXAMPLE
from ibifqa.photos.identify import points_from_name
from ibifqa.services import (
    collect,
    people,
    planning,
    programme,
    registers,
    schedule,
    signing,
    status,
)
from ibifqa.services.schedule import RuleError
from ibifqa.shared.folder import DataFolder
from ibifqa.shared.identity import Actor
from ibifqa.shared.locks import Session
from ibifqa.store.records import Reader, Writer

ZOE = Actor("Zoe", "zoe", "PC9")
WORD = "correct horse"
START = date(2031, 3, 3)  # a Monday
INSTRUMENTS = (("LS1", "Light sheet", "A"), ("STED", "STED", "B"), ("CONF3", "Confocal 3", "C"))
IBIF_ONLY = {"980", "AXR", "SD", "SP8", "710", "IXM", "THC", "NWF", "TIRF", "AXIO", "MAITAI"}


class Site:
    """A new, empty data folder with one approver."""

    def __init__(self, folder: DataFolder) -> None:
        self.folder = folder
        self(lambda w: people.add_person(w, "zoe", "Zoe"))
        self(lambda w: signing.set_role(w, _person(w), "Approver"))
        self(lambda w: signing.set_passphrase(w, WORD))

    def __call__(self, apply: Callable[[Writer], Any]) -> Any:
        session = Session(self.folder.home)
        try:
            return self.folder.change(session, ZOE, "test", apply)
        finally:
            session.stop()

    def read(self, ask: Callable[[Reader], Any]) -> Any:
        with self.folder.read() as reader:
            return ask(reader)

    def instruments(self) -> None:
        rows = [{"id": i, "name": n, "tier": t} for i, n, t in INSTRUMENTS]
        self(lambda w: registers.save_table(w, "asset", rows, ""))

    def edit(self, change: Callable[[dict[str, dict[str, Any]]], Any], why: str = "set up") -> Any:
        """Change the table of tests as a person would."""
        now = self.read(programme.every)
        rows = {code: programme.row(t) for code, t in now.items()}
        change(rows)
        return self(lambda w: programme.save_tests(w, now, list(rows.values()), why))


def _person(reader: Reader) -> Any:
    return reader.get("person", "zoe")


@pytest.fixture
def site(tmp_path: Path) -> Site:
    (tmp_path / "home").mkdir()
    return Site(DataFolder.create(tmp_path / "home", tmp_path / "local"))


def refuses(text: str) -> Any:
    return pytest.raises(RuleError, match=text)


LASER = {
    "code": "laser",
    "activity": "Laser power at the sample",
    "A": 1,
    "C": 6.0,
    "days": "Thursday",
    "minutes": 15,
    "readings": "Room temperature (°C)",
    "lines": "Power at the sample (mW)",
    "checks": "Shutter; Interlock",
    "evidence": True,
    "status": True,
}


@pytest.mark.req("SCH-11", "SCH-07")
def test_a_facility_from_nothing(site: Site) -> None:
    assert site.read(programme.starting_point) == programme.GENERAL
    # Nothing of the first facility is planned, shown, or recognised.
    assert {c.asset for c in site.read(planning.cadences)} == {"FAC"}
    assert set(site.read(programme.catalogue).assets) == {"FAC"}
    assert site.read(programme.forms).references == {}
    site.instruments()
    site.edit(lambda rows: rows.update(LASER=LASER))
    site(lambda w: programme.set_cap(w, 120, START))

    wanted = site.read(planning.cadences)
    mine = {(c.asset, c.weeks, c.minutes, c.days) for c in wanted if c.code == "LASER"}
    assert mine == {("LS1", 1, 15.0, (3,)), ("CONF3", 6, 15.0, (3,))}

    plan = site.read(lambda r: planning.draft(r, wanted, START, 12))
    assert {t["asset"] for t in plan.tasks} == {"FAC", "LS1", "STED", "CONF3"}
    days = [date.fromisoformat(t["due"]) for t in plan.tasks]
    assert min(days) >= START
    assert max(days) < START + timedelta(weeks=12)
    assert {w["cap"] for w in plan.weeks} == {120}
    # New instruments do not all fall on the same day.
    first = {
        t["asset"]: date.fromisoformat(t["due"]).weekday()
        for t in plan.tasks[::-1]
        if t["code"] == "PSF"
    }
    assert len(set(first.values())) == len(INSTRUMENTS)

    site(lambda w: planning.adopt(w, plan, WORD))
    # A schedule made here does not turn the programme into the example.
    assert site.read(programme.starting_point) == programme.GENERAL
    assert set(site.read(schedule.weeks)) == {START + timedelta(weeks=n) for n in range(12)}

    # The new test has its form, and counts for the status of the instrument.
    task = next(t for t in site.read(lambda r: r.all("task")) if t.data["code"] == "LASER")
    asked = site.read(programme.forms)
    rows = site.read(lambda r: collect.start_rows(r, asked, task))
    assert [(r["metric"], r["unit"]) for r in rows] == [
        ("Power at the sample", "mW"),
        ("Room temperature", "°C"),
    ]
    assert collect.form(asked, task)["checks"] == ["Shutter", "Interlock"]
    site(lambda w: schedule.finish(w, task, START, note="fine"))
    lines = {n.asset: n for n in site.read(lambda r: status.board(r, [], START))}
    assert lines["LS1"].state == status.FIT
    assert lines["STED"].state == status.CHECK

    shown = repr(site.read(lambda r: [t.data for t in r.all("task")]))
    assert not [name for name in IBIF_ONLY if f"'{name}'" in shown]


@pytest.mark.req("SCH-11")
def test_tests_are_changed_and_stopped(site: Site) -> None:
    site.instruments()
    assert site.edit(lambda rows: None) == 0
    assert site.edit(lambda rows: rows["PSF"].update(minutes=40, tool="MicrotubuleWidget")) == 1
    assert site.read(lambda r: programme.tool_codes(r, programme.FIBRES)) == {"PAIR", "PSF"}
    assert site.read(lambda r: programme.tool_codes(r, programme.BEADS)) == {"FAST"}
    assert site.read(lambda r: programme.tool_codes(r, programme.LASERS)) == {"MONTH"}
    assert site.edit(lambda rows: rows.pop("FAST"), "not needed") == 1
    assert "FAST" not in {c.code for c in site.read(planning.cadences)}
    # Its old tasks still say something about an instrument.
    assert "FAST" in site.read(programme.status_codes)
    assert site.edit(lambda rows: rows["OBJ"].update(status=False)) == 1
    assert "OBJ" not in site.read(programme.status_codes)
    history = site.read(lambda r: r.history("test", "FAST"))
    assert [(h.person, h.reason) for h in history] == [("Zoe", "not needed")]


@pytest.mark.req("SCH-11")
@pytest.mark.parametrize(
    ("change", "why"),
    [
        ({"code": "a-b"}, "short code"),
        ({"code": "PSF"}, "appears twice"),
        ({"code": "POST"}, "used by the hub"),
        ({"activity": " "}, "what is to be done"),
        ({"minutes": None}, "minutes"),
        ({"A": 1.5}, "whole weeks"),
        ({"days": "Someday"}, "not a weekday"),
        ({"readings": "Power"}, "with its unit"),
        ({"readings": "Power (mW); Power (W)"}, "appears twice"),
        ({"lines": "Room temperature (°C)"}, "appears twice"),
        ({"tool": "Excel"}, "widgets"),
    ],
)
def test_a_wrong_test_is_refused(site: Site, change: dict[str, Any], why: str) -> None:
    with refuses(why):
        site.edit(lambda rows: rows.update(NEW={**LASER, **change}))
    assert not site.read(lambda r: r.all("test"))
    with refuses("reason"):
        site.edit(lambda rows: rows.pop("PSF"), " ")


@pytest.mark.req("SCH-11", "SCH-06")
def test_weekly_minutes(site: Site) -> None:
    assert site.read(schedule.cap) == schedule.DEFAULT_CAP
    weeks = {"1": (START - timedelta(days=7), 240), "2": (START, 240), "3": (START, 100)}

    def fill(w: Writer) -> None:
        for key, (day, cap) in weeks.items():
            row = {"week": int(key), "start": day.isoformat(), "cap": cap}
            w.put("week", key, row, base=0)

    site(fill)
    site(lambda w: programme.set_cap(w, 300, START + timedelta(days=2)))
    caps = {r.id: r.data["cap"] for r in site.read(lambda r: r.all("week"))}
    assert caps == {"1": 240, "2": 300, "3": 100}  # past, usual, and special
    with refuses("minutes"):
        site(lambda w: programme.set_cap(w, 0, START))


@pytest.mark.req("SCH-11", "COL-11")
def test_photo_points_and_words(site: Site) -> None:
    site.instruments()
    site(
        lambda w: registers.save_table(
            w, "asset", [{"id": "LS1", "words": "Lattice, sheet"}], "names people use"
        )
    )
    found, asked = site.read(programme.catalogue), site.read(programme.forms)
    assert "LS1-OBJ" in found.points
    rows = programme.point_rows(found, asked)
    assert {r["id"] for r in rows} == {"FAC-GAS", "FAC-SUPPLIES"}
    chamber = {
        "id": "ls1-chamber",
        "asset": "LS1",
        "name": "Sample chamber",
        "words": "chamber, water",
        "tests": "MONTH",
    }
    rows = [*rows[:1], chamber]

    def save(change: dict[str, Any], why: str = "x") -> Any:
        now = [rows[0], {**chamber, **change}]
        return site(lambda w: programme.save_points(w, found, asked, now, why))

    for change, why in (
        ({"id": "chamber"}, "hyphen"),
        ({"id": "LS1-OBJ"}, "objective"),
        ({"asset": "980"}, "instrument"),
        ({"tests": "XYZ"}, "no test XYZ"),
    ):
        with refuses(why):
            save(change)
    with refuses("reason"):
        save({}, "")
    assert save({}) == 2  # one new, one removed
    now = site.read(programme.catalogue)
    assert "FAC-SUPPLIES" not in now.points
    assert points_from_name(now, "lattice chamber.png") == ("LS1-CHAMBER",)
    site(lambda w: schedule.add(w, "LS1", "MONTH", START, "monthly", 30, by_hand=True))
    task = site.read(lambda r: r.all("task"))[0]
    forms = site.read(programme.forms)
    assert set(collect.points_for(forms, now, task)) == {"LS1-OBJ", "LS1-CHAMBER"}
    # Saved again without a change, nothing is written.
    again = programme.point_rows(now, forms)
    assert site(lambda w: programme.save_points(w, now, forms, again, "x")) == 0


@pytest.mark.req("SCH-11", "AST-04")
def test_references_come_from_the_register(site: Site) -> None:
    rows = [
        {"id": "CELL2", "status": "Active", "used_for": "CO2 independent reference; Laser power"},
        {"id": "CELL1", "status": "Retired", "used_for": "Laser power"},
    ]
    site(lambda w: registers.save_table(w, "material", rows, ""))
    used = site.read(programme.forms).references
    assert used == {
        "CO2 independent reference": "CELL2",
        "CO2 as-found error": "CELL2",
        "Laser power": "CELL2",
    }


@pytest.mark.req("SCH-11")
def test_the_example_stays_as_it_was(site: Site) -> None:
    """A schedule from the workbook keeps the programme it came from."""
    row: dict[str, Any] = {"id": "Q01-01", "due": "2026-12-07", "asset": "980", "code": "FAST"}
    row |= {"status": "Planned", "plan_min": 12, "activity": "As in the workbook"}
    site(lambda w: w.put("task", "Q01-01", row, base=0))
    site(lambda w: registers.add_unlisted(w, {}))
    assert site.read(programme.starting_point) == programme.IBIF
    weeks = {(c.asset, c.code): c.weeks for c in site.read(planning.cadences)}
    assert weeks["AXR", "PAIR"] == 4
    assert site.read(programme.forms) == collect.load_forms(EXAMPLE / "forms.yaml")
    points = site.read(programme.catalogue).points
    assert {"980-COOLING", "FAC-DESICCANT", "SP8-OBJ"} <= set(points)

    # Wording and minutes of the tasks go on until someone changes them here.
    site(lambda w: registers.save_table(w, "asset", [{"id": "980", "tier": "A"}], "tier"))

    def fast() -> tuple[int, float, str]:
        found = site.read(planning.cadences)
        c = next(c for c in found if (c.asset, c.code) == ("980", "FAST"))
        return c.weeks, c.minutes, c.activity

    assert fast() == (1, 12.0, "As in the workbook")
    site.edit(lambda rows: rows["FAST"].update(A=3))
    assert fast() == (3, 12.0, "As in the workbook")
    site.edit(lambda rows: rows["FAST"].update(minutes=9, activity="New words"))
    assert fast() == (3, 9.0, "New words")

    site(lambda w: programme.set_starting_point(w, programme.GENERAL))
    assert "SUP" not in site.read(programme.every)
    assert fast() == (3, 9.0, "New words")
    with refuses("starting points"):
        site(lambda w: programme.set_starting_point(w, "other"))


@pytest.mark.req("SCH-11", "SVC-01")
def test_service_register_without_a_workbook(site: Site) -> None:
    site.instruments()
    last = START - timedelta(days=300)
    site(lambda w: registers.add_service(w, "LS1", "", 12, last, START))
    entry = registers.service(site.read(lambda r: r.get("service", "LS1")))
    assert (entry.last, entry.due) == (last, registers.add_months(last, 12))

    def add(asset: str, months: int = 12, day: date | None = None) -> Any:
        return site(lambda w: registers.add_service(w, asset, "", months, day, START))

    with refuses("already"):
        add("LS1")
    with refuses("registered"):
        add("980")
    with refuses("interval"):
        add("STED", 0)
    with refuses("future"):
        add("STED", 12, START + timedelta(days=1))


@pytest.mark.req("SCH-11")
def test_what_is_left_to_do(site: Site) -> None:
    def left() -> Counter[bool]:
        return Counter(done for done, _ in site.read(programme.steps))

    assert left() == {True: 1, False: 4}  # there is an approver
    site.instruments()
    site.edit(lambda rows: rows["PSF"].update(minutes=20))
    assert left() == {True: 3, False: 2}


@pytest.mark.req("SCH-11")
def test_new_ids_fit_file_names(site: Site) -> None:
    with refuses("file names"):
        site(lambda w: registers.save_table(w, "asset", [{"id": "LS-1", "name": "x"}], ""))


@pytest.mark.req("SCH-07", "SCH-06")
def test_weeks_are_evened_out_when_everything_is_due(site: Site) -> None:
    rows = [{"id": f"M{n}", "name": f"M{n}", "tier": "C"} for n in range(8)]
    site(lambda w: registers.save_table(w, "asset", rows, ""))
    long_ago = START - timedelta(weeks=8)

    def overdue(w: Writer) -> None:
        for n in range(8):
            schedule.add(w, f"M{n}", "MONTH", long_ago, "monthly", 30, by_hand=True)

    site(overdue)
    site(lambda w: programme.set_cap(w, 130, START))
    wanted = [c for c in site.read(planning.cadences) if c.code == "MONTH"]
    strict = site.read(lambda r: planning.draft(r, wanted, START, 12))
    assert len(strict.over) == 3
    even = site.read(lambda r: planning.draft(r, wanted, START, 12, spread=True))
    assert not even.over
    assert len(even.tasks) == len(strict.tasks)
    for row in rows:
        due = [date.fromisoformat(t["due"]) for t in even.tasks if t["asset"] == row["id"]]
        assert (due[0] - START).days < 28
        assert {(b - a).days for a, b in pairwise(due)} == {28}


@pytest.mark.req("SCH-11", "SCH-07")
def test_minutes_and_instruments_are_chosen_with_the_schedule(site: Site) -> None:
    site.instruments()
    every = site.read(planning.cadences)

    def make(weeks: int, start: date, left_out: list[str], most: float) -> planning.Draft:
        def ask(r: Reader) -> planning.Draft:
            wanted = planning.cadences(r, everything=True)
            return planning.draft(
                r, wanted, start, weeks, rebuild=True, most=most, left_out=left_out
            )

        found = site.read(ask)
        assert isinstance(found, planning.Draft)
        return found

    assert make(8, START, [], 20).over
    assert site.read(schedule.cap) == schedule.DEFAULT_CAP  # nothing changes before approval
    plan = make(8, START, ["STED", "CONF3"], 150)
    assert not plan.over
    assert {t["asset"] for t in plan.tasks} == {"FAC", "LS1"}
    site(lambda w: planning.adopt(w, plan, WORD))
    assert {w.cap for w in site.read(schedule.weeks).values()} == {150}
    assert {c.asset for c in site.read(planning.cadences)} == {"FAC", "LS1"}

    # Another choice later brings the instruments back, and frees the weeks from others.
    later = make(7, later_start(), ["LS1"], 90)
    site(lambda w: planning.adopt(w, later, WORD))
    assert site.read(planning.cadences) == [c for c in every if c.asset != "LS1"]
    weeks = site.read(schedule.weeks)
    assert weeks[START].cap == 150
    assert {w.cap for day, w in weeks.items() if day > START} == {90}
    left = [t for t in site.read(lambda r: r.all("task")) if schedule.is_open(t)]
    assert "LS1" not in {t.data["asset"] for t in left if schedule.due(t) >= later_start()}
    with refuses("most minutes"):
        make(4, START, [], 0)


def later_start() -> date:
    return START + timedelta(days=7)
