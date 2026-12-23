"""Task rules, forms, and filing photos."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from dataclasses import replace
from datetime import date, datetime
from functools import partial
from pathlib import Path
from typing import Any

import pytest

from ibifqa.cli import main
from ibifqa.config import EXAMPLE
from ibifqa.photos.catalogue import Catalogue, load_catalogue
from ibifqa.photos.identify import suggest
from ibifqa.photos.inbox import Photo, read_photo
from ibifqa.photos.synthetic import render, save
from ibifqa.services import collect, objectives, people, schedule
from ibifqa.services.schedule import RuleError
from ibifqa.shared.folder import DataFolder
from ibifqa.shared.identity import Actor
from ibifqa.shared.locks import Session
from ibifqa.store.records import Reader, Record, Writer

ANN = Actor("Ann", "ann", "PC1")
FORMS = collect.load_forms(EXAMPLE / "forms.yaml")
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
    with pytest.raises(RuleError, match="Today page"):
        change(lambda w: schedule.set_status(w, moved, "Done", "x"))
    with pytest.raises(RuleError, match="not a task status"):
        change(lambda w: schedule.set_status(w, moved, "Lost", "x"))


@pytest.mark.req("SCH-03", "SCH-04", "COL-06")
def test_done_needs_evidence_or_a_note(folder: DataFolder, change: Change) -> None:
    with folder.read() as reader:
        check, gauges = get(reader, "Q05-03"), get(reader, "Q05-01")
        assert not collect.ready(reader, FORMS, check)
        assert collect.ready(reader, FORMS, gauges)  # no evidence is asked for
    with pytest.raises(RuleError, match="or say in the note why"):
        change(lambda w: schedule.finish(w, check, DAY, evidence=False))
    with pytest.raises(RuleError, match="what the problem is"):
        change(lambda w: schedule.finish(w, check, DAY, problem=True))
    rows = [{"metric": "CO2 readback", "value": 5.2, "unit": "%"}]
    change(lambda w: collect.save_rows(w, check, "measurement", rows, FORMS))
    with folder.read() as reader:
        assert collect.evidence(reader, check.id) == {"image files": 0, "photos": 0, "readings": 1}
        assert collect.ready(reader, FORMS, check)
    change(lambda w: schedule.finish(w, check, DAY, 12))
    change(lambda w: schedule.finish(w, gauges, DAY, note="N2 low", problem=True))
    with folder.read() as reader:
        done = get(reader, "Q05-03")
        bad = get(reader, "Q05-01")
        assert {t.id for t in schedule.finished(reader, date(2027, 1, 4))} == {"Q05-01", "Q05-03"}
        assert schedule.finished(reader, date(2026, 12, 28)) == []
    assert (done.data["status"], done.data["completed"]) == ("Done", "2027-01-05")
    assert (done.data["actual_min"], done.data["problem"]) == (12, False)
    assert (bad.data["evidence"], bad.data["actual_min"]) == ("DEV-2027-01: N2 low", None)
    with pytest.raises(RuleError, match="already done"):
        change(lambda w: schedule.finish(w, done, DAY, 1))


@pytest.mark.req("SCH-04", "SCH-05")
def test_putting_tasks_off(folder: DataFolder, change: Change) -> None:
    with folder.read() as reader:
        first, second = get(reader, "Q05-01"), get(reader, "Q05-02")
    change(lambda w: schedule.put_off(w, first, "Deferred"))
    with pytest.raises(RuleError, match="why it does not apply"):
        change(lambda w: schedule.put_off(w, second, "Not applicable"))
    change(lambda w: schedule.put_off(w, second, "Not applicable", "no bottle in use"))
    with folder.read() as reader:
        assert get(reader, "Q05-01").data["status"] == "Deferred"
        groups = schedule.due_list(reader, date(2027, 1, 20))
        assert [t.id for t in groups.deferred] == ["Q05-01"]
        assert "Q05-01" not in {t.id for t in groups.overdue}
        assert get(reader, "Q05-02").data["evidence"] == "no bottle in use"


@pytest.mark.req("SCH-02")
def test_open_tasks_that_look_done(folder: DataFolder, change: Change) -> None:
    key, data = task("Q02-05", "2026-12-16", completed="2026-12-21")
    change(lambda w: w.put("task", key, data, base=0))
    with folder.read() as reader:
        ((found, why),) = schedule.loose_ends(reader)
    assert (found.id, why) == ("Q02-05", "has the completed date 2026-12-21")


@pytest.mark.req("COL-01", "COL-02")
def test_forms_fit_the_task(folder: DataFolder, change: Change, catalogue: Catalogue) -> None:
    def make(code: str, asset: str) -> Record:
        key, data = task(f"{code}-{asset}", "2027-01-05", code=code, asset=asset)
        found: Record = change(lambda w: w.put("task", key, data, base=0))
        return found

    month, laser = make("MONTH", "SP8"), make("PRE", "MAITAI")
    simple = [make(*pair) for pair in (("PSF", "SP8"), ("PRE", "SP8"), ("NEW", "980"))]
    assert collect.has_form(FORMS, month)
    assert collect.has_form(FORMS, laser)
    assert not any(collect.has_form(FORMS, t) for t in simple)
    assert collect.points_for(FORMS, catalogue, simple[0]) == [
        "SP8-10X-AIR-0.40",
        "SP8-63X-OIL-1.40",
        "SP8-63X-WATER-1.20",
    ]
    assert collect.points_for(FORMS, catalogue, make("SUP", "980")) == ["980-CO2", "980-COOLING"]
    assert collect.points_for(FORMS, catalogue, make("SUP", "SP8")) == []
    with folder.read() as reader:
        assert collect.start_rows(reader, FORMS, month)[0] == {
            "metric": "Laser power",
            "channel": None,
            "unit": "mW",
        }
    lines = [
        {"metric": "Laser power", "channel": c, "value": 1.5, "unit": "mW"} for c in ("488", "561")
    ]
    change(lambda w: collect.save_rows(w, month, "measurement", lines, FORMS))
    with folder.read() as reader:
        start = collect.start_rows(reader, FORMS, month)
    assert [r.get("channel") for r in start[:3]] == ["488", "561", None]
    assert not any("value" in r for r in start)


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
    path = tmp_path / "n2 today.png"
    picture = render(catalogue, "FAC-N2", size=(2016, 1512))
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
        records = reader.all("inspection")
        (filed,) = reader.all("photo")
        latest = collect.previous_photo(reader, "FAC-N2")
        assert latest == filed
        assert collect.previous_photo(reader, "FAC-CO2") is None
    assert {r.data["photo"] for r in records} == {filed.data["stored"]}
    assert "120" in {r.data["reading"] for r in records}
    assert (folder.home / filed.data["stored"]).read_bytes() == path.read_bytes()
    assert (filed.data["received_name"], filed.data["suggested_point"]) == (
        "n2 today.png",
        "FAC-N2",
    )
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


@pytest.mark.req("COL-12", "REP-02")
def test_photo_alone_makes_the_inspection(
    folder: DataFolder, change: Change, catalogue: Catalogue, tmp_path: Path
) -> None:
    path = tmp_path / "n2.png"
    save(render(catalogue, "FAC-N2", size=(800, 600)), path, taken=datetime(2027, 1, 5, 9))
    photo = read_photo(path)
    found = suggest(photo, catalogue)
    change(lambda w: collect.file_photo(w, folder, photo, "FAC-N2", "Q05-01", found, catalogue))
    with folder.read() as reader:
        (row,) = reader.all("inspection")
        (filed,) = reader.all("photo")
        assert collect.evidence(reader, "Q05-01") == {"image files": 0, "photos": 1, "readings": 0}
    assert (row.data["item"], row.data["date"]) == ("FAC-N2", "2027-01-05")
    assert (row.data["photo"], row.data["inspector"]) == (filed.data["stored"], "Ann")


@pytest.mark.req("AST-03", "COL-15")
def test_objectives_are_listed_from_photos(
    folder: DataFolder,
    change: Change,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    shipped = load_catalogue(EXAMPLE / "inspection_points.yaml")

    def shot(name: str, seed: int, *texts: str) -> Photo:
        path = tmp_path / name
        save(render(shipped, "SP8-OBJ", size=(800, 600), seed=seed), path)
        return replace(read_photo(path), texts=texts)

    def add(barrel: Photo, top: Photo | None = None, **changes: Any) -> Record:
        values: dict[str, Any] = {
            "asset": "SP8",
            "zoom": 63.0,
            "na": 1.4,
            "medium": "oil",
            "name": "",
        }
        values |= changes
        made: Record = change(
            lambda w: objectives.add(w, folder, shipped, **values, barrel=barrel, top=top)
        )
        return made

    writing = ("63x/1.40 Oil", "11506350")
    first = add(shot("b.png", 1, *writing), shot("t.png", 2))
    second = add(shot("b2.png", 3, "63x/1.40 Oil", "11506351"))
    assert (first.id, second.id) == ("SP8-63X-OIL-1.40", "SP8-63X-OIL-1.40-2")
    with folder.read() as reader:
        known = objectives.with_objectives(shipped, reader)
        top = collect.previous_photo(reader, first.id, "top")
        barrel = collect.previous_photo(reader, first.id, "barrel")
    assert top is not None
    assert barrel is not None
    assert top.data["received_name"] == "t.png"
    assert "SP8-OBJ" not in known.points
    assert "SP8" not in objectives.missing(known)
    assert "980" in objectives.missing(known)
    later = shot("later.png", 4, *writing)
    assert suggest(later, known, asset="SP8").point == first.id

    # The command line knows the listed objectives too.
    inbox = tmp_path / "new"
    inbox.mkdir()
    drawn = render(shipped, "SP8-OBJ", engraving=writing, size=(1200, 900))
    save(drawn, inbox / "image7.png")
    (tmp_path / "answers.csv").write_text(f"file,point\nimage7.png,{first.id}\n")
    monkeypatch.setenv("IBIFQA_LOCAL", str(tmp_path / "local"))
    photos = ["photos", "--data", str(folder.home)]
    assert main([*photos, "check", str(inbox), str(tmp_path / "answers.csv")]) == 0
    line = next(x for x in capsys.readouterr().out.splitlines() if x.startswith("barrel"))
    assert line.split() == ["barrel", "1", "1", "0", "0"]

    with pytest.raises(RuleError, match="reason"):
        change(lambda w: objectives.remove(w, first, ""))
    change(lambda w: objectives.remove(w, first, "sold"))
    with folder.read() as reader:
        assert [r.id for r in objectives.listed(reader, "SP8")] == [second.id]
    third = add(shot("b3.png", 5, *writing))
    assert third.id == "SP8-63X-OIL-1.40-3"  # an ID is never used again
    mistakes: tuple[tuple[dict[str, Any], str], ...] = (
        ({"asset": "FAC"}, "microscope"),
        ({"medium": "None"}, "immersion"),
        ({"na": 0.0}, "magnification and the NA"),
    )
    for wrong, message in mistakes:
        with pytest.raises(RuleError, match=message):
            add(shot("x.png", 6), **wrong)
