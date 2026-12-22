"""Workbook import and export (REP-01, REP-02), on made-up data."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from datetime import date
from pathlib import Path
from typing import Any

import openpyxl
import pytest

from ibifqa.adapters import workbook
from ibifqa.adapters.layout import SHEETS
from ibifqa.adapters.workbook import Plan, WorkbookError, apply_import, export, plan_import
from ibifqa.shared.folder import DataFolder
from ibifqa.shared.identity import Actor
from ibifqa.shared.locks import Session
from ibifqa.store.records import ChangedError, Writer

ANN = Actor("Ann", "ann", "PC1")
Rows = dict[str, list[dict[str, Any]]]

TASK = {
    "Week": 5,
    "Due date": "2027-01-05",
    "Asset": "FAC",
    "Code": "ENV",
    "Activity": "Gauges",
    "Plan min": 10,
    "Record destination": "Inspections",
    "Status": "Planned",
}


def base() -> Rows:
    return {
        "Schedule": [{**TASK, "Task ID": "Q05-01"}, {**TASK, "Task ID": "Q05-02"}],
        "Weekly budget": [{"Week": 5, "Week starting": "2027-01-04", "Cycle": 2, "Cap min": 240}],
        "Measurements": [
            {"Task ID": "Q05-01", "Date": date(2027, 1, 5), "Metric": "Power", "Value": 1.5},
            {"Task ID": "Q05-01", "Date": date(2027, 1, 5), "Metric": "Power", "Value": 1.5},
        ],
        "Materials": [{"Reference / asset ID": "B-1", "Date prepared / received": "Feb 2026"}],
    }


def write(path: Path, rows: Rows, drop: str = "") -> Path:
    book = openpyxl.Workbook()
    assert book.active is not None
    book.remove(book.active)
    for sheet in SHEETS:
        page = book.create_sheet(sheet.name)
        headers = [c.header for c in sheet.columns if c.header != drop]
        for row in rows.get(sheet.name, []):
            headers += [h for h in row if h not in headers and h != drop]
        page.append(headers)
        for row in rows.get(sheet.name, []):
            page.append([row.get(h) for h in headers])
    book.save(path)
    return path


@pytest.fixture
def folder(tmp_path: Path) -> DataFolder:
    (tmp_path / "home").mkdir()
    return DataFolder.create(tmp_path / "home", tmp_path / "local")


@pytest.fixture
def session(folder: DataFolder) -> Iterator[Session]:
    session = Session(folder.home)
    yield session
    session.stop()


@pytest.fixture
def load(folder: DataFolder, session: Session, tmp_path: Path) -> Callable[[Rows], Plan]:
    """Write a workbook, import it, and return the plan."""

    def run(rows: Rows) -> Plan:
        path = write(tmp_path / "qa.xlsx", rows)
        with folder.read() as reader:
            plan = plan_import(path, reader)
        folder.change(session, ANN, "import", lambda w: apply_import(w, plan))
        return plan

    return run


def counts(plan: Plan, sheet: str) -> dict[str, int]:
    report = next(r for r in plan.reports if r.sheet == sheet)
    assert report.adds_up
    return dict(report.counts)


@pytest.mark.req("REP-01", "SCH-01")
def test_import_twice_adds_nothing(folder: DataFolder, load: Callable[[Rows], Plan]) -> None:
    first = load(base())
    assert counts(first, "Schedule") == {"new": 2}
    assert counts(first, "Measurements") == {"new": 2}  # two equal rows are two records
    notes = next(r for r in first.reports if r.sheet == "Schedule").notes
    assert notes == ["Due date: dates stored as text (2)"]
    second = load(base())
    assert second.puts == []
    assert counts(second, "Schedule") == {"same": 2}
    with folder.read() as reader:
        task = reader.get("task", "Q05-01")
        assert task is not None
        assert (task.data["due"], task.data["original_due"]) == ("2027-01-05", "2027-01-05")
        assert task.reason.startswith("imported from qa.xlsx (")
        material = reader.get("material", "B-1")
        assert material is not None
        assert material.data["received"] == "Feb 2026"


@pytest.mark.req("REP-01")
def test_changed_kept_conflict_and_missing(
    folder: DataFolder, session: Session, load: Callable[[Rows], Plan]
) -> None:
    rows = base()
    rows["Schedule"].append({**TASK, "Task ID": "Q05-03"})
    load(rows)

    def edit(writer: Writer) -> None:
        for key in ("Q05-01", "Q05-02"):
            task = writer.get("task", key)
            assert task is not None
            data = {**task.data, "status": "Deferred"}
            writer.put("task", key, data, base=1, reason="closed that day")

    folder.change(session, ANN, "edit", edit)
    rows = base()
    rows["Schedule"][1]["Plan min"] = 99  # also changed in the workbook
    rows["Materials"][0]["Lot / serial"] = "L7"
    plan = load(rows)
    report = next(r for r in plan.reports if r.sheet == "Schedule")
    assert dict(report.counts) == {"kept": 1, "conflict": 1}
    assert report.missing == 1
    assert "Q05-02" in report.problems[0]
    assert "plan_min" in report.problems[0]
    assert counts(plan, "Materials") == {"changed": 1}
    with folder.read() as reader:
        task = reader.get("task", "Q05-02")
        assert task is not None
        assert (task.data["status"], task.data["plan_min"]) == ("Deferred", 10)
        assert reader.get("task", "Q05-03") is not None


@pytest.mark.req("REP-01")
def test_bad_rows_are_refused_and_counted(load: Callable[[Rows], Plan]) -> None:
    rows = base()
    good = {**TASK, "Task ID": "Q1"}
    rows["Schedule"] = [
        good,
        {**good},
        {**good, "Task ID": "Q2", "Due date": "5 Jan"},
        {**good, "Task ID": "Q3", "Status": "Finished"},
        {**good, "Task ID": "Q4", "Plan min": "ten"},
        {**good, "Task ID": None},
        {**good, "Task ID": "Q5", "Due date": None},
    ]
    plan = load(rows)
    report = next(r for r in plan.reports if r.sheet == "Schedule")
    assert dict(report.counts) == {"new": 1, "refused": 6}
    text = " ".join(report.problems)
    for part in ("row 3", "twice", "'5 Jan'", "'Finished'", "'ten'", "is empty", "needs a due"):
        assert part in text


@pytest.mark.req("REP-01")
def test_wrong_files(folder: DataFolder, tmp_path: Path) -> None:
    (tmp_path / "a.xlsx").write_text("no")
    book = openpyxl.Workbook()
    book.save(tmp_path / "b.xlsx")
    write(tmp_path / "c.xlsx", base(), drop="Due date")
    with folder.read() as reader:
        for name, message in (
            ("a.xlsx", "cannot be read"),
            ("b.xlsx", "none of the QA"),
            ("c.xlsx", "missing column.*Due date"),
        ):
            with pytest.raises(WorkbookError, match=message):
                plan_import(tmp_path / name, reader)


@pytest.mark.req("REP-01")
def test_plan_is_refused_after_another_change(
    folder: DataFolder, session: Session, tmp_path: Path
) -> None:
    path = write(tmp_path / "qa.xlsx", base())
    with folder.read() as reader:
        plan = plan_import(path, reader)
    folder.change(session, ANN, "import", lambda w: apply_import(w, plan))
    with pytest.raises(ChangedError):
        folder.change(session, ANN, "import", lambda w: apply_import(w, plan))
    plan.reports[0].rows += 1
    with pytest.raises(WorkbookError, match="add up"):
        folder.change(session, ANN, "import", lambda w: apply_import(w, plan))


@pytest.mark.req("REP-02")
def test_export_reads_back_the_same(
    folder: DataFolder, load: Callable[[Rows], Plan], tmp_path: Path
) -> None:
    rows = base()
    rows["Schedule"][0]["Room"] = "B12"  # a column the hub does not know
    rows["Schedule"][0]["Activity"] = "=1+1 as text"
    rows["Baselines"] = [{"Baseline ID": "BL-1", "Mean": 10, "SD": 1.5}]
    first = load(rows)
    out = tmp_path / "out.xlsx"
    with folder.read() as reader:
        assert export(reader, out)["Schedule"] == 2
        assert plan_import(out, reader).puts == []
    (tmp_path / "new").mkdir()
    empty = DataFolder.create(tmp_path / "new", tmp_path / "local")
    with empty.read() as reader:
        again = plan_import(out, reader)
    assert [(p.kind, p.id, p.data) for p in again.puts] == [
        (p.kind, p.id, p.data) for p in first.puts
    ]
    book = openpyxl.load_workbook(out)
    assert book["Schedule"]["C2"].is_date
    assert book["Baselines"]["L2"].value == '=IF(OR(J2="",K2="",K2<=0),"",J2-2*K2)'
    assert "$B$3,A2" in str(book["Weekly budget"]["D2"].value)


def test_layout_formulas_do_not_hide_input() -> None:
    for sheet in SHEETS:
        assert all(not sheet.column(key).formula for key in sheet.keys)
        assert len({c.header for c in sheet.columns}) == len(sheet.columns)
    assert workbook.convert(SHEETS[3].columns[6], "12.0") == 12


@pytest.mark.req("REP-01")
def test_not_applicable_dates_are_empty(folder: DataFolder, load: Callable[[Rows], Plan]) -> None:
    rows = base()
    rows["Schedule"][0] |= {"Status": "Deferred", "Completed date": "NA"}
    plan = load(rows)
    assert counts(plan, "Schedule") == {"new": 2}
    with folder.read() as reader:
        task = reader.get("task", "Q05-01")
    assert task is not None
    assert task.data["completed"] is None
