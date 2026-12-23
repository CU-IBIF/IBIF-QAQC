"""Reports, comparison of workbooks, checks of files, and the self-test."""

from __future__ import annotations

import csv
import io
import os
import subprocess
import sys
from collections.abc import Callable
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import pytest
from pypdf import PdfReader

from ibifqa import cli
from ibifqa.adapters import workbook
from ibifqa.reports import content, issue
from ibifqa.reports.content import Report, Section
from ibifqa.reports.render import to_html, to_pdf
from ibifqa.services import (
    compare,
    control,
    integrity,
    planning,
    results,
    selftest,
    signing,
    visits,
)
from ibifqa.services.schedule import RuleError
from ibifqa.shared.files import sha256
from ibifqa.shared.folder import DataFolder
from ibifqa.shared.identity import Actor
from ibifqa.shared.locks import Session
from ibifqa.store.records import Reader, Writer

MAX = Actor("Max", "max", "PC1")
WORD = "correct horse"
DAY = date(2027, 1, 20)
METRICS = results.load_metrics()


class Hub:
    def __init__(self, folder: DataFolder) -> None:
        self.folder = folder

    def __call__(self, apply: Callable[[Writer], Any]) -> Any:
        session = Session(self.folder.home)
        try:
            return self.folder.change(session, MAX, "test", apply)
        finally:
            session.stop()

    def put(self, kind: str, key: str, **data: Any) -> None:
        self(lambda w: w.put(kind, key, data, base=0))

    def read(self, ask: Callable[[Reader], Any]) -> Any:
        with self.folder.read() as reader:
            return ask(reader)


@pytest.fixture
def hub(tmp_path: Path) -> Hub:
    """A month of a small programme, with one of everything a report shows."""
    (tmp_path / "home").mkdir()
    hub = Hub(DataFolder.create(tmp_path / "home", tmp_path / "local"))
    hub.put("person", "max", name="Max", account="max", active=True)
    hub.put("asset", "SP8", id="SP8", name="Leica SP8", tier="A", state="Active")
    hub.put("service", "SP8", asset="SP8", equipment="Leica SP8")

    def fill(w: Writer) -> None:
        signing.set_role(w, w.get("person", "max"), "Approver")  # type: ignore[arg-type]
        signing.set_passphrase(w, WORD)
        for n in range(1, 29):
            day = date(2027, 1, n)
            done = n < 20
            task = {
                "id": f"Q05-{n:02d}",
                "due": day.isoformat(),
                "asset": "SP8",
                "code": "FAST",
                "status": "Done" if done else "Planned",
                "plan_min": 10,
                "completed": day.isoformat() if done else None,
                "actual_min": 15 if n < 10 else None,
                "activity": "Fast check",
            }
            w.put("task", task["id"], task, base=0)  # type: ignore[arg-type]
            if done:
                reading = {
                    "task": task["id"],
                    "date": day.isoformat(),
                    "asset": "SP8",
                    "metric": "Laser power",
                    "channel": "488 nm",
                    "unit": "mW",
                    "value": 7.5 if n == 19 else 5 + n % 3 / 10,
                }
                w.put("measurement", f"M{n}", reading, base=0)
        problem = {
            "id": "DEV-2027-01",
            "detected": "2027-01-19",
            "asset": "SP8",
            "task": "Q05-19",
            "trigger": "power <too> high",
            "disposition": "Open",
        }
        w.put("deviation", "DEV-2027-01", problem, base=0)
        control.set_limit(
            w,
            "Laser power",
            "mW",
            asset="SP8",
            low=4,
            high=6,
            source="maker",
            effective=date(2027, 1, 1),
            passphrase=WORD,
        )
        service = w.get("service", "SP8")
        assert service is not None
        visits.record_visit(w, service, date(2027, 1, 12), "R-77", DAY)

    hub(fill)
    return hub


def text_of(pdf: bytes) -> str:
    return "\n".join(p.extract_text() for p in PdfReader(io.BytesIO(pdf)).pages)


def make(hub: Hub, kind: str) -> Report:
    def ask(r: Reader) -> Report:
        view = control.overview(r, METRICS)
        if kind == "WEEK":
            return content.weekly(r, view, DAY, "Max", DAY)
        if kind == "MONTH":
            return content.monthly(r, view, DAY, planning.cadences(r), "Max", DAY)
        if kind == "INSTRUMENT":
            return content.instrument(r, view, "SP8", date(2027, 1, 1), DAY, "Max", DAY)
        return content.visit(r, view, r.all("visit")[0], "Max")

    found: Report = hub.read(ask)
    return found


@pytest.mark.req("REP-04", "REP-05")
@pytest.mark.parametrize(
    ("kind", "wanted"),
    [
        ("WEEK", ["2027-01-18 to 2027-01-24", "Next week", "outside 4 to 6 mW", "DEV-2027-01"]),
        ("MONTH", ["January 2027", "Work by test", "19 of 28 tasks", "Approvals", "Own work"]),
        ("INSTRUMENT", ["Leica SP8", "488 nm", "Limit: 4 to 6 mW (LIM-001)", "R-77"]),
        ("VISIT", ["R-77", "Not released. Still missing", "Q05-11", "Q05-13"]),
    ],
)
def test_reports_say_what_is_on_record(hub: Hub, kind: str, wanted: list[str]) -> None:
    report = make(hub, kind)
    pdf, page = text_of(to_pdf(report, "Draft")), to_html(report, "Draft").decode()
    if kind == "INSTRUMENT":
        wanted = wanted[:-1]
    for text in [*wanted, "not validated yet", "Made by", "last hash"]:
        assert text in " ".join(page.split()), text
        assert text.replace(" ", "") in "".join(pdf.split()), text
    assert "<too>" not in page
    assert "http" not in page  # nothing is loaded from elsewhere
    drawn = kind in {"INSTRUMENT", "VISIT"}
    assert ("data:image/png" in page) == drawn


@pytest.mark.req("REP-07", "REC-12")
def test_the_month_compares_minutes_and_names_own_work(hub: Hub) -> None:
    report = {s.title: s for s in make(hub, "MONTH").sections}
    table = report["Work by test"].table
    assert table is not None
    # 28 due, 19 done, 280 planned; 9 were timed: 90 planned, 135 taken.
    assert table.rows[0] == ("FAST", 28, 19, "280", 9, "90", "135", "150 %")
    # Signatures count on the real day they were made.
    made = date.today()
    now = hub.read(
        lambda r: content.monthly(r, control.overview(r, METRICS), made, [], "Max", made)
    )
    signed = next(s for s in now.sections if s.title == "Approvals").table
    assert signed is not None
    assert [r[1:] for r in signed.rows] == [("limit LIM-001", "limit approved", "Max", "yes")]


@pytest.mark.req("REP-06")
def test_an_issued_report_is_never_overwritten(hub: Hub) -> None:
    report = make(hub, "WEEK")
    first = hub.read(lambda r: issue.draw(r, report, ""))
    old = hub(lambda w: issue.issue(w, hub.folder, first, ""))
    kept = (hub.folder.home / old.data["pdf"]).read_bytes()
    with pytest.raises(RuleError, match="again"):
        hub.read(lambda r: issue.draw(r, report, " "))
    second = hub.read(lambda r: issue.draw(r, report, "a note was missing"))
    new = hub(lambda w: issue.issue(w, hub.folder, second, "a note was missing"))
    assert (new.revision, new.data["pdf"] != old.data["pdf"]) == (2, True)
    assert (hub.folder.home / old.data["pdf"]).read_bytes() == kept
    said = "".join(text_of((hub.folder.home / new.data["pdf"]).read_bytes()).split())
    assert "revision2.Replacesrevision1" in said
    assert old.data["pdf_sha256"][:12] in said
    # Two people issuing at once: the second has to look again.
    with pytest.raises(Exception, match="changed by someone else"):
        hub(lambda w: issue.issue(w, hub.folder, second, "x"))
    assert [r.revision for r in hub.read(issue.issued)] == [2, 1]


def test_long_text_fits_on_the_page() -> None:
    row = ("x" * 400, "word " * 900, "CO₂ ≈ µm ✔ ▲ ◐ ✖")
    table = content.Table(("A", "B", "C"), (row,) * 3)
    report = Report("T", "WEEK", "T", "", (Section("S", (), table),), ())
    assert "CO₂≈µm✔▲◐✖" in "".join(text_of(to_pdf(report, "m")).split())


# ------------------------------------------------------------------- comparison


@pytest.mark.req("REP-03")
def test_every_difference_is_found(hub: Hub, tmp_path: Path) -> None:
    one, two = tmp_path / "one.xlsx", tmp_path / "two.xlsx"
    hub.read(lambda r: workbook.export(r, one))
    assert not hub.read(lambda r: compare.with_hub(one, r)).differences

    def change(w: Writer) -> None:
        for key, more in (("Q05-03", {"status": "Deferred"}), ("Q05-04", {"actual_min": 16})):
            task = w.get("task", key)
            assert task is not None
            w.put("task", key, {**task.data, **more}, base=task.revision, reason="x")
        task = w.get("task", "Q05-05")
        assert task is not None
        w.put("task", "Q99-01", {**task.data, "id": "Q99-01"}, base=0)

    hub(change)
    hub.read(lambda r: workbook.export(r, two))
    wanted = {
        ("Schedule", "Q05-03", "Status", "Done", "Deferred"),
        ("Schedule", "Q05-04", "Actual min", "15", "16"),
        ("Schedule", "Q99-01", "", "missing", "in"),
    }
    for found in (compare.compare(one, two), hub.read(lambda r: compare.with_hub(one, r))):
        assert {(d.sheet, d.row, d.column, d.first, d.second) for d in found.differences} == wanted
        assert not found.unread
    out = tmp_path / "d.csv"
    assert cli.main(["compare", str(one), str(two), "--csv", str(out)]) == 1
    rows = list(csv.DictReader(io.StringIO(out.read_text("utf-8-sig"))))
    assert len(rows) == 3
    assert "Explanation" in rows[0]
    assert cli.main(["compare", str(one), str(one)]) == 0
    (tmp_path / "bad.xlsx").write_text("no")
    assert cli.main(["compare", str(one), str(tmp_path / "bad.xlsx")]) == 2


@pytest.mark.req("REP-03", "REP-05")
def test_a_sample_is_drawn_the_same_way_again(hub: Hub) -> None:
    start, end = date(2027, 1, 5), date(2027, 1, 12)

    def draw(seed: int) -> Any:
        return hub.read(lambda r: compare.sample(r, start, end, 10, seed))

    assert draw(5) == draw(5) != draw(6)
    assert len(draw(5)) == 10
    assert {int(row[1][-2:]) for row in draw(5)} <= set(range(5, 13))
    assert len(hub.read(lambda r: compare.sample(r, start, end, 99, 1))) == 16
    assert b"'=1+1" in compare.as_csv(["a"], [["=1+1"], [-2]])


# --------------------------------------------------------------- stored files


@pytest.mark.req("REC-09")
def test_missing_and_changed_files_are_reported(hub: Hub, tmp_path: Path) -> None:
    root = tmp_path / "images"
    root.mkdir()
    hub.put("setting", "image_folder", value=str(root))
    for name in ("good", "gone", "bad"):
        (root / name).write_text(name)

        hub.put("image_file", name, task="Q05-01", path=name, sha256=sha256(root / name))
    drawn = hub.read(lambda r: issue.draw(r, make(hub, "VISIT"), ""))
    report = hub(lambda w: issue.issue(w, hub.folder, drawn, ""))

    def check() -> tuple[int, list[str]]:
        found: tuple[int, list[str]] = hub.read(lambda r: integrity.check(hub.folder, r))
        return found

    assert check() == (5, [])
    (root / "gone").unlink()
    (root / "bad").write_text("bat")
    stored = hub.folder.home / report.data["pdf"]
    stored.chmod(0o644)
    stored.write_bytes(b"other")
    count, wrong = check()
    assert count == 5
    assert [w.split(" (")[0].split(":")[0] for w in wrong] == [
        "report VISIT-SP8-2027-01-12 revision 1",
        "image gone",
        "image bad",
    ]
    assert "missing" in wrong[1]
    assert "changed" in wrong[2]
    hub(lambda w: integrity.save(w, count, wrong, DAY))
    assert "3 stored files" in hub.read(lambda r: integrity.reminder(r, DAY))
    later = DAY + timedelta(days=1)
    hub(lambda w: integrity.save(w, 5, [], later))
    assert hub.read(lambda r: integrity.reminder(r, later + timedelta(days=30))) is None
    assert "last checked" in hub.read(lambda r: integrity.reminder(r, later + timedelta(days=31)))


# ------------------------------------------------------------------- self-test


@pytest.mark.req("NFR-10", "NFR-04", "NFR-07", "COL-14")
def test_the_self_test_passes_and_leaves_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    for name in ("drive", "snapshots", "out", "own"):
        (tmp_path / name).mkdir()
    monkeypatch.setenv("IBIFQA_LOCAL", str(tmp_path / "own"))
    places = [str(tmp_path / "drive"), "--snapshots", str(tmp_path / "snapshots")]
    assert cli.main(["selftest", *places, "--out", str(tmp_path / "out")]) == 0, (
        capsys.readouterr().out
    )
    assert "24 saves from 3 programs, all there once" in capsys.readouterr().out
    assert not any((tmp_path / "drive").iterdir())
    assert not any((tmp_path / "snapshots").iterdir())
    pdf = next((tmp_path / "out").glob("*.pdf")).read_bytes()
    assert "All checks passed" in text_of(pdf)


@pytest.mark.req("NFR-10")
def test_a_bad_drive_fails_the_self_test(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("IBIFQA_LOCAL", str(tmp_path / "own"))

    def replacing(tmp: Path, path: Path) -> None:
        tmp.replace(path)

    monkeypatch.setattr(selftest, "create_only", replacing)
    checks = {c.name: c for c in selftest.run(tmp_path)}
    bad = checks["The drive refuses a name that exists"]
    assert not bad.passed
    assert "cannot be used" in bad.detail


@pytest.mark.req("NFR-10", "REC-03")
def test_only_a_passed_check_is_accepted(hub: Hub) -> None:
    good = selftest.Check("IQ", "a", True, "")
    bad = selftest.Check("OQ", "b", False, "")
    record = hub(lambda w: selftest.save(w, [good, bad], Path("x")))
    with pytest.raises(Exception, match="failed"):
        hub(lambda w: selftest.accept(w, record, WORD, own=True))
    record = hub(lambda w: selftest.save(w, [good], Path("x")))
    assert not hub.read(selftest.accepted)
    hub(lambda w: selftest.accept(w, record, WORD, own=True))
    assert hub.read(selftest.accepted)
    hub(lambda w: selftest.save(w, [good], Path("y")))  # a new run needs a new signature
    assert not hub.read(selftest.accepted)


@pytest.mark.req("SHR-04", "NFR-04")
def test_the_race_of_computers(tmp_path: Path) -> None:
    home = tmp_path / "race"
    home.mkdir()
    DataFolder.create(home, tmp_path / "l")
    command = [sys.executable, "-m", "ibifqa.cli", "race", str(home), "--saves", "5"]
    env = {**os.environ, "IBIFQA_LOCAL": str(tmp_path / "own")}
    both = [subprocess.Popen(command, stdout=subprocess.PIPE, text=True, env=env) for _ in "ab"]
    said = [p.communicate(timeout=100)[0] for p in both]
    assert [p.returncode for p in both] == [0, 0], said
    assert all("10 saves from 2 programs, all there once" in s for s in said)
    assert subprocess.run(command, capture_output=True, env=env, check=False).returncode == 2
