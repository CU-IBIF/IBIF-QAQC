"""Results of the widgets, read from backups the widgets themselves wrote.

``src/ibifqa/samples`` is made by ``tools/widget_samples.py`` from simulated images.
"""

from __future__ import annotations

import hashlib
import shutil
import sqlite3
import sys
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from ibifqa.adapters import widgets
from ibifqa.adapters.widgets import MT, PSF, BackupError, Results, read_backup, sources
from ibifqa.adapters.workbook import EXTRA
from ibifqa.config import EXAMPLE
from ibifqa.photos.catalogue import Catalogue
from ibifqa.services import collect, results
from ibifqa.services.schedule import RuleError
from ibifqa.services.selftest import SAMPLES
from ibifqa.shared.folder import DataFolder
from ibifqa.shared.identity import Actor
from ibifqa.shared.locks import Session
from ibifqa.store.records import Record, Writer

DATA = SAMPLES
BEADS = DATA / "beads_20270109T020000Z.sqlite"
PAIRS = DATA / "pairs_20270109T020000Z.sqlite"
ANN = Actor("Ann", "ann", "PC1")
FORMS = collect.load_forms(EXAMPLE / "forms.yaml")
METRICS = results.load_metrics()
Change = Callable[[Callable[[Writer], Any]], Any]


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
        for key, due, asset, code in (
            ("Q05-06", "2027-01-05", "980", "PSF"),
            ("Q05-08", "2027-01-07", "980", "PAIR"),
            ("Q05-09", "2027-01-08", "980", "FAST"),
            ("Q05-10", "2027-01-08", "SP8", "FAST"),
        ):
            data = {"id": key, "due": due, "asset": asset, "code": code, "status": "Planned"}
            w.put("task", key, data, base=0)
        for key in ("PSF-01", "BPAE-01"):
            data = {"id": key, "status": "Active", "lot": f"lot of {key}"}
            w.put("material", key, data, base=0)

    run(fill)
    return run


def copy_of(source: Path, folder: Path, *, name: str = "", sign: bool = True) -> Path:
    folder.mkdir(exist_ok=True)
    target = folder / (name or source.name)
    shutil.copyfile(source, target)
    if sign:
        digest = hashlib.sha256(target.read_bytes()).hexdigest()
        target.with_name(f"{target.name}.sha256").write_text(f"{digest}  {target.name}\n")
    return target


def sign(path: Path) -> None:
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    path.with_name(f"{path.name}.sha256").write_text(f"{digest}  {path.name}\n")


# --------------------------------------------------------------------- reading


@pytest.mark.req("ANA-01", "ANA-02", "ANA-03")
def test_values_are_those_the_widgets_stored() -> None:
    before = {p.name: (p.read_bytes(), p.stat().st_mtime_ns) for p in DATA.iterdir()}
    beads, pairs = read_backup(BEADS), read_backup(PAIRS)
    assert (beads.tool, len(beads.sessions), beads.pairs) == (PSF, 2, ())
    assert (pairs.tool, len(pairs.sessions), len(pairs.pairs)) == (MT, 2, 1)
    assert {p.name: (p.read_bytes(), p.stat().st_mtime_ns) for p in DATA.iterdir()} == before

    db = sqlite3.connect(f"{BEADS.as_uri()}?mode=ro", uri=True)
    stored = db.execute(
        "SELECT s.uuid, m.metric, m.n, m.mean, m.sd, m.median, m.q25, m.q75 FROM metrics m "
        "JOIN channel_results c ON c.id = m.channel_result_id "
        "JOIN sessions s ON s.id = c.session_id"
    ).fetchall()
    db.close()
    read = [
        (s["uuid"], name, m["n"], m["mean"], m["sd"], m["median"], m["q25"], m["q75"])
        for s in beads.sessions
        for c in s["channels"]
        for name, m in c["metrics"].items()
    ]
    assert len(read) > 60
    assert sorted(read, key=str) == sorted(stored, key=str)

    first, second = beads.sessions
    assert first["software"][PSF].startswith("0.0.1")
    assert (first["excluded"], second["excluded"]) == (None, "slide was dirty")
    assert first["channels"][0]["acquisition"] == {"exposure_ms": 50.0}
    assert pairs.sessions[1]["mode"] == "confocal / Airyscan / sr"
    assert pairs.pairs[0]["metrics"]["improvement_lateral"] == {
        "value": 1.43,
        "ci_low": 1.35,
        "ci_high": 1.51,
        "n": 18,
    }


@pytest.mark.req("ANA-01", "NFR-06", "NFR-09")
def test_unusable_backups_say_why(tmp_path: Path) -> None:
    def fails(path: Path, text: str) -> None:
        with pytest.raises(BackupError, match=text):
            read_backup(path)

    fails(copy_of(BEADS, tmp_path / "1", sign=False), "sha256 file is missing")
    changed = copy_of(BEADS, tmp_path / "2")
    changed.write_bytes(changed.read_bytes()[:-1] + b"x")
    fails(changed, "does not match")
    broken = copy_of(BEADS, tmp_path / "3")
    content = bytearray(broken.read_bytes())
    content[4096:40960] = bytes(36864)
    broken.write_bytes(content)
    sign(broken)
    fails(broken, "cannot be read")

    def altered(name: str, *statements: str) -> Path:
        path = copy_of(BEADS if "mt" not in name else PAIRS, tmp_path / name)
        db = sqlite3.connect(path)
        for statement in statements:
            db.execute(statement)
        db.commit()
        db.close()
        sign(path)
        return path

    fails(altered("4", "INSERT INTO schema_version VALUES (3)"), "reads version 2")
    fails(altered("5-mt", "UPDATE schema_version SET version = 9"), "reads version 1")
    fails(altered("6-mt", "UPDATE schema_version SET application = 'x'"), "does not know")
    fails(altered("7", "DROP TABLE schema_version"), "not a widget database")
    empty = tmp_path / "8" / BEADS.name
    empty.parent.mkdir()
    empty.write_bytes(b"not a database, but long enough to look at" * 50)
    sign(empty)
    fails(empty, "cannot be read")


@pytest.mark.req("ANA-01", "ANA-10")
def test_newest_backup_of_each_computer(tmp_path: Path) -> None:
    copy_of(BEADS, tmp_path / "a", name="qc_20270101T020000Z.sqlite")
    copy_of(BEADS, tmp_path / "a", name="qc_20270108T020000Z.sqlite")
    copy_of(BEADS, tmp_path / "b", name="qc_20270102T020000Z.sqlite")
    copy_of(BEADS, tmp_path / "b", name="live.sqlite")
    (tmp_path / "a" / "STATUS.json").write_text(
        '{"updated_utc": "2027-01-08T02:00:00+00:00", "overall": "PASS", "run_errors": 2}'
    )
    (tmp_path / "b" / "STATUS.json").write_text("{")
    found, problems = sources([tmp_path, tmp_path / "gone"])
    assert [(s.path.parent.name, s.made.day) for s in found] == [("a", 8), ("b", 2)]
    assert problems == [f"{tmp_path / 'gone'} cannot be reached."]
    now = datetime(2027, 1, 9, tzinfo=UTC)
    assert [s.path.parent.name for s in results.late(found, now)] == ["b"]
    assert results.late(found[:1], found[0].made + timedelta(hours=72)) == []
    good, bad = widgets.delivery([tmp_path])
    assert (good["errors"], good["overall"]) == (2, "PASS")
    assert bad["overall"].startswith("unreadable")


# -------------------------------------------------------------- tasks and filing


def everything() -> list[Results]:
    return [read_backup(BEADS), read_backup(PAIRS)]


@pytest.mark.req("AST-02", "ANA-04")
def test_task_of_a_result(folder: DataFolder, change: Change, catalogue: Catalogue) -> None:
    beads = read_backup(BEADS)

    def found() -> dict[str, results.New]:
        with folder.read() as reader:
            return {n.data["file_name"]: n for n in results.pending(reader, [beads, beads])}

    named, friday = "Q05-06-PSF-980-20270105-01.tif", "beads-friday.tif"
    assert {(n.asset, n.task) for n in found().values()} == {(None, None)}
    session = beads.sessions[0]
    with pytest.raises(RuleError, match="not been assigned"):
        change(lambda w: results.file_sessions(w, [(session, "Q05-06")], [], METRICS, FORMS))
    assert results.guess_asset("zeiss-lsm980", catalogue) == "980"
    assert results.guess_asset("scope", catalogue) is None
    with pytest.raises(RuleError, match="no asset"):
        change(lambda w: results.map_instrument(w, "zeiss-lsm980", "XYZ", ["980"]))
    change(lambda w: results.map_instrument(w, "zeiss-lsm980", "980", ["980", "SP8"]))

    assert (found()[named].task, found()[named].certain) == ("Q05-06", True)
    near = found()[friday]
    assert (near.task, near.certain) == ("Q05-09", False)  # only a near date

    # The image was filed for another task: its content decides, whatever its name.
    record = {"task": "Q05-06", "sha256": beads.sessions[1]["file_sha256"]}
    change(lambda w: w.put("image_file", "x", record, base=0))
    same = found()[friday]
    assert (same.task, same.certain, same.why) == (
        "Q05-06",
        True,
        "the filed image is the same file",
    )
    change(lambda w: results.map_instrument(w, "zeiss-lsm980", "SP8", ["980", "SP8"]))
    wrong = found()[named]
    assert (wrong.task, wrong.certain) == (None, False)
    assert "but that is for 980" in wrong.why
    with pytest.raises(RuleError, match="is from SP8, but Q05-06 is for 980"):
        change(lambda w: results.file_sessions(w, [(session, "Q05-06")], [], METRICS, FORMS))


def file_all(change: Change, backups: list[Results]) -> None:
    beads, pairs = backups
    chosen = [(beads.sessions[0], "Q05-06"), (beads.sessions[1], "Q05-09")]
    chosen += [(s, "Q05-08") for s in pairs.sessions]
    change(lambda w: results.map_instrument(w, "zeiss-lsm980", "980", ["980"]))
    change(lambda w: results.file_sessions(w, chosen, backups, METRICS, FORMS))


@pytest.mark.req("ANA-02", "ANA-03", "ANA-06", "ANA-07", "REP-02", "AST-05")
def test_filing_fills_the_workbook_sheets(folder: DataFolder, change: Change) -> None:
    backups = everything()
    file_all(change, backups)
    stored = backups[0].sessions[0]["channels"][0]["metrics"]["integrated_intensity"]
    with folder.read() as reader:
        psf, bad = reader.all("psf")
        bright, _ = reader.all("intensity")
        (pair,) = reader.all("bpae")
        assert results.pending(reader, backups) == []
        assert results.to_refresh(reader, backups) == 0
        assert collect.evidence(reader, "Q05-06")["readings"] == 2
        (ratio,) = results.ratios(reader)
        version = reader.last_seq()
    assert (psf.data["task"], psf.data["date"], psf.data["n"]) == ("Q05-06", "2027-01-05", "4/0")
    # Without approved limits nothing passes; what the widget excluded is invalid.
    assert (psf.data["assessment"], bad.data["assessment"]) == ("Pending", "Invalid")
    assert bright.data["median"] == stored["median"]
    assert bright.data["cv"] == pytest.approx(100 * stored["sd"] / stored["mean"])
    assert bright.data["lot"] == "lot of PSF-01"
    assert (pair.data["width_nonsr"], pair.data["width_sr"], pair.data["lot"]) == (
        260,
        182,
        "F36924-7",
    )
    assert ratio["Width SR / non-SR"] == pytest.approx(0.7)
    assert ratio["Improvement non-SR / SR"] == 1.43

    # Reading the same backup again changes nothing.
    change(lambda w: results.refresh(w, backups))
    with folder.read() as reader:
        assert reader.last_seq() == version


@pytest.mark.req("ANA-02", "REC-01")
def test_later_exclusion_is_taken_over(folder: DataFolder, change: Change) -> None:
    backups = everything()
    file_all(change, backups)
    first = {**backups[0].sessions[0], "excluded": "wrong slide"}
    pair = {**backups[1].pairs[0], "excluded": "drift"}
    later = [
        replace(backups[0], sessions=(first, backups[0].sessions[1])),
        replace(backups[1], pairs=(pair,)),
    ]
    with folder.read() as reader:
        assert results.to_refresh(reader, later) == 2
    assert change(lambda w: results.refresh(w, later)) == 2
    with folder.read() as reader:
        record = reader.get(results.SESSION, first["uuid"])
        assert record is not None
        assert (record.revision, record.data["excluded"]) == (2, "wrong slide")
        assert {r.data["assessment"] for r in reader.all("psf")} == {"Invalid"}
        assert reader.all("bpae")[0].data["assessment"] == "Invalid"
        points = [p for s in results.series(reader, METRICS["fwhm_z_um"]) for p in s.points]
        assert [p.excluded for p in points] == ["wrong slide", "slide was dirty"]


@pytest.mark.req("ANA-06", "ANA-08", "AST-06")
def test_unlike_results_are_never_one_series(folder: DataFolder, change: Change) -> None:
    file_all(change, everything())
    with folder.read() as reader:
        (session, _) = (r for r in reader.all(results.SESSION) if r.data["tool"] == PSF)

    def count(metric: str) -> int:
        with folder.read() as reader:
            return len(results.series(reader, METRICS[metric]))

    def add(key: str, **changes: Any) -> Record:
        made: Record = change(
            lambda w: w.put(results.SESSION, key, {**session.data, **changes}, base=0)
        )
        return made

    assert (count("fwhm_z_um"), count("integrated_intensity")) == (1, 1)
    channel = session.data["channels"][0]
    brighter = {**channel, "acquisition": {"exposure_ms": 100.0}}
    add("exposure", channels=[brighter])
    assert (count("fwhm_z_um"), count("integrated_intensity")) == (1, 2)
    add("lot", lot="another")
    add("objective", objective_id="40x")
    add("mode", mode="confocal")
    add("channel", channels=[{**channel, "key": "red"}])
    add("version", definitions={"fwhm_z_um": 2})
    assert count("fwhm_z_um") == 6
    add("settings", settings={"min_snr": 9})
    assert count("fwhm_z_um") == 7
    add("instrument", asset="AXIO")
    assert count("fwhm_z_um") == 8
    change(lambda w: w.put("asset", "AXIO", {"id": "AXIO", "merged_into": "980"}, base=0))
    assert count("fwhm_z_um") == 7


@pytest.mark.req("REC-06")
def test_search(folder: DataFolder, change: Change) -> None:
    file_all(change, everything())
    with folder.read() as reader:
        found = results.search(reader, "980 PAIR planned")
        assert [r.id for r, _ in found] == ["Q05-08"]
        assert {r.kind for r, _ in results.search(reader, "F36924-7")} == {
            "bpae",
            results.SESSION,
        }
        assert results.search(reader, "  ") == []
        assert results.search(reader, "no such thing") == []
        assert len(results.search(reader, "ann", limit=3)) == 3


@pytest.mark.req("ANA-08", "NFR-08")
def test_metric_definitions(tmp_path: Path) -> None:
    assert all(m.definition and m.version >= 1 for m in METRICS.values())
    path = tmp_path / "metrics.yaml"
    path.write_text("metrics: {a: {name: A}}")
    with pytest.raises(RuleError, match="cannot be used"):
        results.load_metrics(path)


def test_local_day() -> None:
    assert results.taken({"acquired": "2027-01-05T12:00:00"}) == date(2027, 1, 5)


@pytest.mark.req("NFR-05", "NFR-06")
def test_reading_in_a_process_of_its_own(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    assert widgets.read_apart(PAIRS) == read_backup(PAIRS)
    with pytest.raises(BackupError, match="sha256 file is missing"):
        widgets.read_apart(copy_of(BEADS, tmp_path / "x", sign=False))
    monkeypatch.setattr(widgets, "_READ_SECONDS", 0.001)
    with pytest.raises(BackupError, match="could not be read in"):
        widgets.read_apart(PAIRS)
    monkeypatch.setattr(widgets, "_READ_SECONDS", 60)
    monkeypatch.setattr(sys, "executable", str(tmp_path / "gone"))
    with pytest.raises(BackupError, match="reading it failed"):
        widgets.read_apart(PAIRS)


@pytest.mark.req("ANA-11")
def test_reports_and_their_signatures(tmp_path: Path) -> None:
    folder = tmp_path / "980" / "2027"
    folder.mkdir(parents=True)
    for name in (
        "2027-01-05_bead 1_s0.html",
        "2027-01-05_bead 1_s0.pdf",
        "2027-01-05_bead 10_s0.pdf",
    ):
        (folder / name).write_text(name)
    found = widgets.reports([tmp_path], "Bead 1.ome.tif")
    assert [p.name for p in found] == ["2027-01-05_bead 1_s0.html", "2027-01-05_bead 1_s0.pdf"]
    path = found[1]
    signed = {
        "utc": "2027-01-06T08:00:00+00:00",
        "user": "Lee",
        "report_name": path.name,
        "report_sha256": "aa",
        "decision": "approved",
    }
    assert widgets.signature(path, "aa", [signed]) == (
        True,
        "approved by Lee on 2027-01-06; unchanged since",
    )
    assert widgets.signature(path, "aa", [signed, {**signed, "decision": "rejected"}])[0] is False
    assert widgets.signature(path, "bb", [signed])[0] is False
    assert widgets.signature(found[0], "bb", [signed]) == (None, "not signed")


@pytest.mark.req("NFR-06")
def test_a_failed_result_never_looks_like_a_pass(folder: DataFolder, change: Change) -> None:
    beads = read_backup(BEADS)
    session = beads.sessions[0]
    bad = {**session, "channels": [{**session["channels"][0], "spec_status": "FAIL"}]}
    change(lambda w: results.map_instrument(w, "zeiss-lsm980", "980", ["980"]))
    change(lambda w: results.file_sessions(w, [(bad, "Q05-06")], [], METRICS, FORMS))
    with folder.read() as reader:
        (row,) = reader.all("psf")
    assert row.data["assessment"] == "Pending"
    assert row.data[EXTRA] == {"Widget limits": "FAIL"}
