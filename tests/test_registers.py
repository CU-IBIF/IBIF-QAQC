"""Registers, service, problems, repeats, upgrades, and the Settings password."""

from __future__ import annotations

import sqlite3
from collections.abc import Callable
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from ibifqa.adapters.workbook import export, plan_import
from ibifqa.cli import main
from ibifqa.config import EXAMPLE
from ibifqa.services import collect, people, problems, registers, schedule
from ibifqa.services.schedule import RuleError
from ibifqa.shared import snapshots
from ibifqa.shared.folder import DataFolder, UpgradeNeededError
from ibifqa.shared.identity import Actor
from ibifqa.shared.locks import Session, SharedError
from ibifqa.store import records
from ibifqa.store.records import Record, Writer

ANN = Actor("Ann", "ann", "PC1")
FORMS = collect.load_forms(EXAMPLE / "forms.yaml")
DAY = date(2027, 1, 5)
Change = Callable[[Callable[[Writer], Any]], Any]


def task(key: str, **values: Any) -> dict[str, Any]:
    data = {"id": key, "due": "2027-01-05", "asset": "980", "code": "CO2", "plan_min": 10}
    data |= {"status": "Planned", "actual_min": None, "evidence": None, "week": 5}
    return {**data, **values}


@pytest.fixture
def folder(tmp_path: Path) -> DataFolder:
    (tmp_path / "home").mkdir()
    return DataFolder.create(tmp_path / "home", tmp_path / "local")


@pytest.fixture
def change(folder: DataFolder) -> Change:
    def run(apply: Callable[[Writer], Any]) -> Any:
        session = Session(folder.home)
        try:
            return folder.change(session, ANN, "test", apply)
        finally:
            session.stop()

    def fill(w: Writer) -> None:
        w.put("task", "Q05-03", task("Q05-03"), base=0)
        w.put("task", "Q06-01", task("Q06-01", asset="FAC", code="ENV"), base=0)
        for number, start in ((5, "2027-01-04"), (6, "2027-01-11")):
            w.put("week", str(number), {"week": number, "start": start, "cap": 240}, base=0)

    run(fill)
    return run


def put(change: Change, kind: str, key: str, **data: Any) -> Record:
    found: Record = change(lambda w: w.put(kind, key, data, base=0))
    return found


# ------------------------------------------------------------------- registers


@pytest.mark.req("AST-01", "AST-03", "REC-01")
def test_register_table(folder: DataFolder, change: Change) -> None:
    put(change, "asset", "980", id="980", name="LSM 980", tier="A", focus="Airyscan", jan=77)
    with folder.read() as reader:
        assert registers.unlisted(reader) == ["FAC"]
    change(lambda w: registers.add_unlisted(w, {"FAC": "Facility"}))
    row = {"id": "980", "name": "LSM 980", "tier": "A", "focus": "Airyscan"}
    row |= {"primary_objective": "980-63X-OIL-1.40", "primary_channel": "488"}
    new = {"id": "MAITAI", "name": "Mai Tai laser", "tier": None, "state": "Active"}

    def save(rows: list[dict[str, Any]], reason: str = "") -> int:
        count: int = change(lambda w: registers.save_table(w, "asset", rows, reason))
        return count

    with pytest.raises(RuleError, match="reason"):
        save([row, new])
    assert save([row, new], "set up") == 2
    assert save([row, new]) == 0  # nothing changed, so no reason is needed
    with folder.read() as reader:
        asset = reader.get("asset", "980")
        assert asset is not None
        assert (asset.data["jan"], asset.data["primary_channel"]) == (77, "488")
        assert {r.id for r in reader.all("asset")} == {"980", "FAC", "MAITAI"}
        assert registers.unlisted(reader) == []
    for rows, text in (
        ([{"id": " "}], "needs its ID"),
        ([new, new], "appears twice"),
        ([{**row, "tier": "Z"}], "Tier must be one of"),
    ):
        with pytest.raises(RuleError, match=text):
            save(rows, "x")


@pytest.mark.req("AST-06")
def test_merged_assets_keep_their_records(folder: DataFolder, change: Change) -> None:
    axio, thc = (put(change, "asset", i, id=i, name=i, provisional=True) for i in ("AXIO", "THC"))
    with pytest.raises(RuleError, match="another asset"):
        change(lambda w: registers.merge(w, axio, "AXIO", "same"))
    with pytest.raises(RuleError, match="reason"):
        change(lambda w: registers.merge(w, axio, "THC", " "))
    merged = change(lambda w: registers.merge(w, axio, "THC", "same serial number"))
    with pytest.raises(RuleError, match="itself merged"):
        change(lambda w: registers.merge(w, thc, "AXIO", "x"))
    line = {"task": "Q1", "asset": "AXIO", "metric": "Laser power", "channel": "488"}
    put(change, "measurement", "M1", **line)
    month = put(change, "task", "Q07-01", **task("Q07-01", asset="THC", code="MONTH"))
    with folder.read() as reader:
        assert registers.same_instrument(reader, "THC") == {"AXIO", "THC"}
        assert registers.same_instrument(reader, "AXIO") == {"AXIO", "THC"}
        assert registers.same_instrument(reader, "980") == {"980"}
        # The lines measured under the other name are offered, and its record is untouched.
        assert collect.start_rows(reader, FORMS, month)[0]["channel"] == "488"
        assert reader.all("measurement")[0].data["asset"] == "AXIO"
        assert len(reader.history("asset", "AXIO")) == 2
    change(lambda w: registers.separate(w, merged, "it was not"))
    with folder.read() as reader:
        assert registers.same_instrument(reader, "THC") == {"THC"}


@pytest.mark.req("AST-04", "AST-05", "COL-02", "COL-08")
def test_readings_name_their_reference(folder: DataFolder, change: Change) -> None:
    def problem(day: date) -> str | None:
        with folder.read() as reader:
            return registers.material_problem(reader, "CO2-REF", day)

    assert problem(DAY) == "CO2-REF is not in the register"
    data = {"id": "CO2-REF", "status": "Pending", "due": "2027-01-05", "lot": "A7"}
    put(change, "material", "CO2-REF", **data)
    assert problem(DAY) == "CO2-REF is pending"
    rows = [{**data, "status": "Active"}]
    change(lambda w: registers.save_table(w, "material", rows, "certificate received"))
    assert problem(DAY) is None  # the due day itself is still valid
    assert problem(date(2027, 1, 6)) == "CO2-REF expired on 2027-01-05"

    with folder.read() as reader:
        co2 = reader.get("task", "Q05-03")
    assert co2 is not None

    def save(day: str) -> list[Record]:
        given = [
            {"metric": "CO2 independent reference", "value": 4.9, "unit": "%", "date": day},
            {"metric": "CO2 readback", "value": 5.2, "unit": "%", "date": day},
        ]
        found: list[Record] = change(
            lambda w: collect.save_rows(w, co2, "measurement", given, FORMS)
        )
        return found

    reference, readback, error = save("2027-01-05")
    assert reference.data["meter"] == error.data["meter"] == "CO2-REF"
    assert (reference.data["calibration_due"], reference.data["meter_revision"]) == (
        "2027-01-05",
        2,
    )
    assert "reference_problem" not in reference.data
    assert readback.data["meter"] is None
    late = save("2027-01-06")[0]
    assert late.data["reference_problem"] == "CO2-REF expired on 2027-01-05"


# --------------------------------------------------------------------- service


@pytest.mark.req("SVC-01", "SVC-02")
def test_service_due_dates(folder: DataFolder, change: Change) -> None:
    def entry(key: str, last: str | None, due: str | None) -> registers.Service:
        return registers.service(put(change, "service", key, asset=key, last=last, next_due=due))

    today = date(2026, 12, 22)
    zeiss = entry("980", "Feb 2026", "Feb 2027")
    assert (zeiss.interval, zeiss.due, zeiss.inferred) == (12, date(2027, 2, 28), True)
    assert zeiss.state(today) == "OK"
    assert entry("MAITAI", "Jun 2026", "Dec 2026; Jun 2027*").due == date(2026, 12, 31)
    late = entry("SP8", "Aug 2025", "Aug 2026")
    unknown = entry("SD", None, None)
    assert (late.state(today), unknown.state(today)) == ("Overdue", "Unknown")

    booked = registers.service(change(lambda w: registers.book(w, late.record, date(2027, 1, 12))))
    assert booked.state(today) == "Booked"
    assert booked.state(date(2027, 1, 13)) == "Overdue"
    visit = date(2027, 1, 12)
    with pytest.raises(RuleError, match="not taken place"):
        change(lambda w: registers.visited(w, booked.record, visit, "", today))
    done = registers.service(
        change(lambda w: registers.visited(w, booked.record, visit, "report.pdf", visit))
    )
    assert (done.last, done.due, done.inferred) == (visit, date(2028, 1, 12), False)
    assert done.record.data["report"] == "report.pdf"
    with pytest.raises(RuleError, match="later visit"):
        change(lambda w: registers.visited(w, done.record, today, "", visit))
    half = registers.service(change(lambda w: registers.set_interval(w, done.record, 6)))
    assert half.due == date(2027, 7, 12)
    put(change, "material", "PWR-01", id="PWR-01", status="Active", due="2027-01-10")
    with folder.read() as reader:
        assert registers.attention(reader, today) == [
            "Service of MAITAI: due soon (2026-12-31, from a reported month)",
            "PWR-01 expires on 2027-01-10",
        ]


@pytest.mark.req("SVC-02")
@pytest.mark.parametrize(
    ("day", "months", "result"),
    [
        (date(2026, 8, 31), 6, date(2027, 2, 28)),
        (date(2027, 8, 31), 6, date(2028, 2, 29)),
        (date(2026, 12, 1), 12, date(2027, 12, 1)),
        (date(2026, 12, 1), 1, date(2027, 1, 1)),
    ],
)
def test_months_are_added(day: date, months: int, result: date) -> None:
    assert registers.add_months(day, months) == result


# -------------------------------------------------------------------- problems


@pytest.mark.req("DEV-01", "COL-07", "SCH-04")
def test_problem_repeat_and_closing(folder: DataFolder, change: Change, tmp_path: Path) -> None:
    with folder.read() as reader:
        co2, gauges = reader.get("task", "Q05-03"), reader.get("task", "Q06-01")
    assert co2 is not None
    assert gauges is not None
    done = change(lambda w: schedule.finish(w, co2, DAY, note="0.8 too high", problem=True))
    change(lambda w: schedule.finish(w, gauges, DAY, note="N2 low", problem=True))
    assert done.data["evidence"] == "DEV-2027-01: 0.8 too high"
    with folder.read() as reader:
        newest, problem = problems.unsolved(reader)
    assert (newest.id, problem.id) == ("DEV-2027-02", "DEV-2027-01")
    assert (problem.data["task"], problem.data["asset"]) == ("Q05-03", "980")

    again = change(lambda w: problems.repeat_for(w, problem, date(2027, 1, 12)))
    assert (again.id, again.data["repeat_of"], again.data["week"]) == ("Q05-03R1", "Q05-03", 6)
    assert (again.data["status"], again.data["original_due"]) == ("Planned", "2027-01-12")
    with pytest.raises(RuleError, match="still open"):
        change(lambda w: schedule.repeat(w, again, DAY, "x"))
    second = change(lambda w: schedule.finish(w, again, date(2027, 1, 12), note="fine"))
    third = change(lambda w: schedule.repeat(w, second, date(2027, 1, 13), "check once more"))
    assert third.id == "Q05-03R2"

    today = date(2027, 1, 12)

    def update(record: Record, state: str, **texts: str) -> Record:
        found: Record = change(lambda w: problems.update(w, record, state, texts, today))
        return found

    with folder.read() as reader:
        original, known = reader.get("task", "Q05-03"), reader.get("deviation", problem.id)
    assert original is not None
    assert original.data == done.data
    assert known is not None
    assert known.data["repeat"] == "Q05-03R1"
    with pytest.raises(RuleError, match="what was done"):
        update(known, "Closed")
    with pytest.raises(RuleError, match="cannot be chosen"):
        update(known, "Released")
    held = update(known, "Hold", impact="live cell")
    with pytest.raises(RuleError, match="approver"):
        update(held, "Closed", corrective="sensor replaced")
    closed = update(newest, "Closed", corrective="bottle changed")
    assert closed.data["closed"] == "2027-01-12"
    assert update(closed, "Open").data["closed"] is None

    path = tmp_path / "out.xlsx"
    with folder.read() as reader:
        export(reader, path)
        plan = plan_import(path, reader)
    assert plan.puts == []


@pytest.mark.req("SCH-05", "REP-02")
def test_moved_task_counts_in_its_new_week(folder: DataFolder, change: Change) -> None:
    with folder.read() as reader:
        co2 = reader.get("task", "Q05-03")
    assert co2 is not None
    moved = change(lambda w: schedule.reschedule(w, co2, date(2027, 1, 13), "busy"))
    assert moved.data["week"] == 6


# ---------------------------------------------------------- password and upgrade


@pytest.mark.req("SHR-10")
def test_settings_password(
    folder: DataFolder,
    change: Change,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    with pytest.raises(RuleError, match="8 characters"):
        change(lambda w: people.set_password(w, "short"))
    change(lambda w: people.set_password(w, "correct horse"))
    with folder.read() as reader:
        assert people.has_password(reader)
        assert people.check_password(reader, "correct horse")
        assert not people.check_password(reader, "wrong horse")
        assert "correct horse" not in str([r.data for r in reader.history()])
    monkeypatch.setenv("IBIFQA_LOCAL", str(tmp_path / "local"))
    assert main(["reset-password", str(folder.home)]) == 0
    assert "removed" in capsys.readouterr().out
    assert main(["reset-password", str(folder.home)]) == 0
    assert "no password" in capsys.readouterr().out
    with folder.read() as reader:
        assert people.check_password(reader, "anything")


@pytest.mark.req("REC-10", "SHR-08")
def test_older_records_are_upgraded(
    folder: DataFolder, change: Change, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "snapshots").mkdir()
    (tmp_path / "restored").mkdir()
    old_snapshot = snapshots.create(folder, tmp_path / "snapshots")
    before = folder.version()
    session, other = Session(folder.home), Session(folder.home)
    monkeypatch.setattr(records, "SCHEMA_VERSION", 2)

    monkeypatch.setattr(records, "UPGRADES", {1: "CREATE TABLE broken ("})
    with pytest.raises(UpgradeNeededError, match="older hub"), folder.read():
        pass
    with pytest.raises(UpgradeNeededError):
        folder.change(session, ANN, "x", lambda w: None)
    with pytest.raises(SharedError, match="not upgraded"):
        folder.upgrade(session, ANN)
    assert folder.version() == before

    monkeypatch.setattr(records, "UPGRADES", {1: "CREATE TABLE extra (name TEXT) STRICT;"})
    other.start()
    with pytest.raises(SharedError, match="Everyone else"):
        folder.upgrade(session, ANN)
    other.stop()
    folder.upgrade(session, ANN)
    assert folder.version() == before + 1
    with folder.read() as reader:
        assert reader.publications()[-1]["purpose"] == "upgrade from 1 to 2"
        assert len(reader.all("task")) == 2
    (kept,) = (folder.home / "before-upgrade").iterdir()
    with sqlite3.connect(kept) as connection:
        assert connection.execute("PRAGMA user_version").fetchone() == (1,)
    connection.close()
    folder.change(session, ANN, "x", lambda w: w.put("note", "1", {}, base=0))
    session.stop()

    # A snapshot of older records can still be restored, and is upgraded then.
    snapshots.restore(old_snapshot.path, tmp_path / "restored")
    again = DataFolder(tmp_path / "restored", tmp_path / "local2")
    last = Session(again.home)
    again.upgrade(last, ANN)
    last.stop()
    with again.read() as reader:
        assert len(reader.all("task")) == 2

    monkeypatch.setattr(records, "SCHEMA_VERSION", 1)
    with pytest.raises(SharedError, match="newer hub"):
        DataFolder(folder.home, tmp_path / "local3").local_copy()
