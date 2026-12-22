"""Task rules, forms, and filing photos."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from datetime import date, datetime
from functools import partial
from pathlib import Path
from typing import Any

import pytest

from ibifqa.photos.catalogue import Catalogue
from ibifqa.photos.identify import suggest
from ibifqa.photos.inbox import read_photo
from ibifqa.photos.synthetic import render, save
from ibifqa.services import collect, people, schedule
from ibifqa.services.schedule import RuleError
from ibifqa.shared.folder import DataFolder
from ibifqa.shared.identity import Actor
from ibifqa.shared.locks import Session
from ibifqa.store.records import Reader, Record, Writer

ANN = Actor("Ann", "ann", "PC1")
FORMS = collect.load_forms()
DAY = date(2027, 1, 5)  # a Tuesday
Change = Callable[[Callable[[Writer], Any]], Any]


def task(key: str, due: str, **values: Any) -> tuple[str, dict[str, Any]]:
    data = {
        "id": key,
        "due": due,
        "asset": "FAC",
        "code": "ENV",
        "plan_min": 10,
        "destination": "Inspections",
        "status": "Planned",
        "actual_min": None,
    }
    return key, {**data, **values}


TASKS = (
    task("Q05-01", "2027-01-05"),
    task("Q05-02", "2027-01-08"),
    task("Q04-01", "2026-12-29"),
    task(
        "Q05-03", "2027-01-06", asset="980", code="CO2", destination="Measurements / Inspections"
    ),
    task("Q06-01", "2027-01-12", plan_min=235),
    task("Q05-04", "2027-01-05", status="Done"),
    task("Q05-05", "2027-01-05", status="Cancelled"),
)


@pytest.fixture
def folder(tmp_path: Path) -> DataFolder:
    (tmp_path / "home").mkdir()
    return DataFolder.create(tmp_path / "home", tmp_path / "local")


@pytest.fixture
def change(folder: DataFolder) -> Iterator[Change]:
    session = Session(folder.home)

    def run(apply: Callable[[Writer], Any]) -> Any:
        return folder.change(session, ANN, "test", apply)

    def fill(writer: Writer) -> None:
        for key, data in TASKS:
            writer.put("task", key, data, base=0)
        writer.put("week", "5", {"week": 5, "start": "2027-01-04", "cap": 100}, base=0)

    run(fill)
    yield run
    session.stop()


def get(reader: Reader, key: str) -> Record:
    found = reader.get("task", key)
    assert found is not None
    return found


@pytest.mark.req("SCH-02")
def test_due_list(folder: DataFolder, change: Change) -> None:
    with folder.read() as reader:
        groups = schedule.due_list(reader, DAY)
    shown = [[t.id for t in g] for g in (groups.overdue, groups.today, groups.this_week)]
    assert shown == [["Q04-01"], ["Q05-01"], ["Q05-03", "Q05-02"]]
    assert [t.id for t in groups.later] == ["Q06-01"]


@pytest.mark.req("SCH-05", "SCH-06")
def test_moving_a_task(folder: DataFolder, change: Change) -> None:
    with folder.read() as reader:
        first = get(reader, "Q05-01")
        week = schedule.weeks(reader)[date(2027, 1, 4)]
        assert (week.cap, week.planned, week.reserve) == (100, 40, 60)  # not the cancelled one
        assert "245 planned" in str(schedule.over_cap(reader, first, date(2027, 1, 11)))
        assert schedule.over_cap(reader, first, date(2027, 1, 8)) is None
    with pytest.raises(RuleError, match="reason"):
        change(lambda w: schedule.reschedule(w, first, date(2027, 1, 11), " "))
    change(lambda w: schedule.reschedule(w, first, date(2027, 1, 11), "closed"))
    with folder.read() as reader:
        moved = get(reader, "Q05-01")
        done = get(reader, "Q05-04")
    assert (moved.data["due"], moved.data["original_due"]) == ("2027-01-11", "2027-01-05")
    with pytest.raises(RuleError, match="cannot be moved"):
        change(lambda w: schedule.reschedule(w, done, DAY, "x"))
    with pytest.raises(RuleError, match="Record page"):
        change(lambda w: schedule.set_status(w, moved, "Done", "x"))
    with pytest.raises(RuleError, match="not a task status"):
        change(lambda w: schedule.set_status(w, moved, "Lost", "x"))


@pytest.mark.req("SCH-03", "SCH-04", "COL-06")
def test_done_needs_every_record_or_a_reason(folder: DataFolder, change: Change) -> None:
    with folder.read() as reader:
        check = get(reader, "Q05-03")
        assert schedule.expected(check) == ("Measurements", "Inspections")
    rows = [{"metric": "CO2 readback", "value": 5.2, "unit": "%"}]
    change(lambda w: collect.save_rows(w, check, "measurement", rows, FORMS))
    with folder.read() as reader:
        assert schedule.still_needed(reader, check) == ("Inspections",)
    with pytest.raises(RuleError, match="Still missing: Inspections"):
        change(lambda w: schedule.finish(w, check, DAY, 12))
    change(lambda w: schedule.finish(w, check, DAY, 12, {"Inspections": "no access"}))
    with folder.read() as reader:
        done = get(reader, "Q05-03")
    assert (done.data["status"], done.data["completed"]) == ("Done", "2027-01-05")
    assert (done.data["actual_min"], done.data["absent"]) == (12, {"Inspections": "no access"})
    with pytest.raises(RuleError, match="already done"):
        change(lambda w: schedule.finish(w, done, DAY, 1))


def test_all_relevant_logs(change: Change) -> None:
    record = change(
        lambda w: w.put("task", *task("A", "2027-01-05", destination="All relevant logs"), base=0)
    )
    assert "BPAE pairs" not in schedule.expected(record)
    assert len(schedule.expected(record)) == 4


@pytest.mark.req("COL-01")
def test_forms_fit_the_instrument(catalogue: Catalogue) -> None:
    items = collect.items_for(FORMS, catalogue, "PSF", "SP8")
    assert items == ["SP8-10X-AIR-0.40", "SP8-63X-OIL-1.40", "SP8-63X-WATER-1.20"]
    assert collect.items_for(FORMS, catalogue, "SUP", "980")[:2] == ["980-CO2", "980-COOLING"]
    assert "980-CO2" not in collect.items_for(FORMS, catalogue, "SUP", "SP8")
    assert collect.items_for(FORMS, catalogue, "PAIR", "980") == []


@pytest.mark.req("COL-03")
@pytest.mark.parametrize(
    ("kind", "row", "message"),
    [
        ("measurement", {"metric": "Power", "value": 9999, "unit": "mW"}, "outside 0 to 5000"),
        ("measurement", {"metric": "Power", "value": 1}, "metric and a unit"),
        ("measurement", {"metric": "Power", "value": "1", "unit": "mW"}, "must be a number"),
        ("inspection", {"item": "FAC-N2", "status": "Fail"}, "comment or action"),
        ("inspection", {"item": "FAC-N2", "status": "Good"}, "cannot be 'Good'"),
        ("inspection", {"reading": "120"}, "what was inspected"),
    ],
)
def test_wrong_entries(
    folder: DataFolder, change: Change, kind: str, row: collect.Row, message: str
) -> None:
    with folder.read() as reader:
        first = get(reader, "Q05-01")
    with pytest.raises(RuleError, match=message):
        change(lambda w: collect.save_rows(w, first, kind, [row], FORMS))
    if "outside" in message:
        row = {**row, "comment": "new laser"}
        (saved,) = change(lambda w: collect.save_rows(w, first, kind, [row], FORMS))
        assert saved.data["extra"] == {"Comment": "new laser"}


@pytest.mark.req("COL-08")
def test_co2_error_is_computed(folder: DataFolder, change: Change) -> None:
    rows: list[collect.Row] = [
        {"metric": "CO2 readback", "value": 5.2, "unit": "%"},
        {
            "metric": "CO2 independent reference",
            "value": 4.9,
            "unit": "%",
            "meter": "CO2-REF",
            "calibration_due": "2027-06-01",
        },
        {"metric": "CO2 setpoint", "value": None, "unit": "%"},
    ]
    with folder.read() as reader:
        check = get(reader, "Q05-03")
    saved = change(lambda w: collect.save_rows(w, check, "measurement", rows, FORMS))
    assert len(saved) == 3
    error = saved[-1].data
    assert (error["metric"], error["value"], error["unit"]) == (collect.CO2_ERROR, 0.3, "pp")
    assert (error["meter"], error["calibration_due"]) == ("CO2-REF", "2027-06-01")


@pytest.mark.req("COL-12", "REC-07", "COL-04")
@pytest.mark.parametrize("photo_first", [True, False])
def test_photo_is_filed_and_linked(
    folder: DataFolder,
    change: Change,
    catalogue: Catalogue,
    tmp_path: Path,
    photo_first: bool,
) -> None:
    path = tmp_path / "image0.png"
    picture = render(catalogue, "FAC-N2", labels=["FAC-N2"], size=(2016, 1512))
    save(picture, path, taken=datetime(2027, 1, 5, 9))
    with folder.read() as reader:
        first = get(reader, "Q05-01")
        tasks = collect.due_tasks(reader, FORMS, catalogue)
    photo = read_photo(path)
    found = suggest(photo, catalogue, tasks)
    assert (found.point, found.task) == ("FAC-N2", "Q05-01")

    def file(writer: Writer) -> Record:
        return collect.file_photo(writer, folder, photo, "FAC-N2", "Q05-01", found, catalogue)

    def inspect(writer: Writer) -> list[Record]:
        rows = [{"item": "FAC-N2", "reading": "120", "unit": "psi", "status": "Pass"}]
        return collect.save_rows(writer, first, "inspection", rows, FORMS)

    for step in (file, inspect) if photo_first else (inspect, file):
        change(step)
    with folder.read() as reader:
        (record,) = reader.all("inspection")
        (filed,) = reader.all("photo")
        latest = collect.previous_photo(reader, "FAC-N2")
        assert latest == filed
        assert collect.previous_photo(reader, "FAC-CO2") is None
    assert record.data["photo"] == filed.data["stored"]
    assert (folder.home / filed.data["stored"]).read_bytes() == path.read_bytes()
    assert (filed.data["received_name"], filed.data["suggested_point"]) == ("image0.png", "FAC-N2")
    with pytest.raises(RuleError, match="already been filed"):
        change(file)


def correct(target: Record, key: str, value: str, reason: str, writer: Writer) -> Record:
    return collect.correct(writer, target, key, value, reason)


@pytest.mark.req("REC-01")
def test_correcting_a_field(folder: DataFolder, change: Change) -> None:
    with folder.read() as reader:
        first = get(reader, "Q05-01")
    rows = [{"item": "FAC-N2", "reading": "12", "status": "Pass"}]
    (record,) = change(lambda w: collect.save_rows(w, first, "inspection", rows, FORMS))
    for target, key, value, reason, message in (
        (record, "reading", "120", "", "reason"),
        (record, "status", "Fine", "typo", "must be one of"),
        (record, "task", "X", "typo", "cannot be corrected"),
        (first, "due", "2027-01-09", "typo", "Today page"),
        (first, "plan_min", "ten", "typo", "not a number"),
    ):
        with pytest.raises(RuleError, match=message):
            change(partial(correct, target, key, value, reason))
    fixed = change(lambda w: collect.correct(w, record, "reading", "120", "typing error"))
    assert (fixed.revision, fixed.data["reading"]) == (2, "120")


@pytest.mark.req("REC-02")
def test_people_and_settings(
    folder: DataFolder, change: Change, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(people, "account_name", lambda: "LAB\\Ann")
    with folder.read() as reader:
        assert people.me(reader) is None
    change(lambda w: people.add_me(w, "Ann B."))
    with folder.read() as reader:
        actor = people.me(reader)
        assert actor is not None
        assert (actor.person, actor.account) == ("Ann B.", "LAB\\Ann")
        assert people.setting(reader, "x", 5) == 5
    change(lambda w: people.add_person(w, "lab\\ann", "Ann C."))
    change(lambda w: people.set_setting(w, "x", 6, "test"))
    with folder.read() as reader:
        assert [p.data["name"] for p in reader.all("person")] == ["Ann C."]
        assert people.setting(reader, "x") == 6
    with pytest.raises(RuleError):
        change(lambda w: people.add_person(w, "a", " "))


def test_wrong_forms_file(tmp_path: Path) -> None:
    path = tmp_path / "forms.yaml"
    path.write_text("forms: {A: {}}\nplausible: {mW: [1]}")
    with pytest.raises(RuleError, match="forms file"):
        collect.load_forms(path)
