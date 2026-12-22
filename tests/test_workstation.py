"""Analysis on a workstation of its own, away from the microscopes."""

from __future__ import annotations

import os
import stat
import sys
import time
from pathlib import Path

import pytest

from ibifqa.adapters.widgets import read_backup
from ibifqa.services import imagefiles, results
from ibifqa.services.selftest import SAMPLES
from ibifqa.shared import jobs
from ibifqa.shared.folder import DataFolder
from ibifqa.shared.identity import Actor
from ibifqa.shared.jobs import Job
from ibifqa.shared.locks import Session, SharedError
from ibifqa.store.records import Writer

BEADS = SAMPLES / "beads_20270109T020000Z.sqlite"


def widget(folder: Path, body: str) -> Job:
    """Make a program that behaves like a widget's command line."""
    script = folder / "widget.py"
    script.write_text(f"import sys, time\nprint('got', *sys.argv[1:], flush=True)\n{body}\n")
    if sys.platform == "win32":
        program = folder / "widget.bat"
        program.write_text(f'@"{sys.executable}" "{script}" %*\n')
    else:
        program = folder / "widget"
        program.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{script}" "$@"\n')
        program.chmod(program.stat().st_mode | stat.S_IXUSR)
    config = folder / "beads.toml"
    config.write_text("")
    return Job(str(program), str(config))


def wait(local: Path, job: Job) -> str:
    until = time.monotonic() + 30
    while jobs.state(local, job)[0] == "Running" and time.monotonic() < until:
        time.sleep(0.05)
    return jobs.state(local, job)[0]


@pytest.mark.req("ANA-05", "NFR-05")
@pytest.mark.parametrize(
    ("code", "expected"),
    [(0, "Finished"), (5, "Finished, with an alert"), (6, "Already running"), (2, "Failed")],
)
def test_a_run_reports_how_it_ended(tmp_path: Path, code: int, expected: str) -> None:
    job = widget(tmp_path, f"print('message'); sys.exit({code})")
    assert jobs.state(tmp_path, job)[0] == "Not run from here yet"
    jobs.start(tmp_path, job)
    assert wait(tmp_path, job).startswith(expected)
    log = jobs.log_file(tmp_path, job).read_text()
    assert "run --config" in log
    assert "--job ingest --job backup" in log
    assert "message" in log


@pytest.mark.req("ANA-05", "NFR-05")
def test_one_run_at_a_time(tmp_path: Path) -> None:
    job = widget(tmp_path, "time.sleep(2)")
    before = time.monotonic()
    jobs.start(tmp_path, job)
    assert time.monotonic() - before < 1.5  # the page does not wait for it
    with pytest.raises(SharedError, match="running already"):
        jobs.start(tmp_path, job)
    assert wait(tmp_path, job) == "Finished"


@pytest.mark.req("ANA-05")
def test_a_run_that_vanished_can_be_started_again(tmp_path: Path) -> None:
    job = widget(tmp_path, "")
    jobs._write(tmp_path, job, "2027-01-05T10:00:00Z", None)
    old = time.time() - 2 * jobs.STALE_SECONDS
    os.utime(jobs._state_file(tmp_path, job), (old, old))
    assert jobs.state(tmp_path, job)[0] == "Stopped before it finished"
    jobs.start(tmp_path, job)
    assert wait(tmp_path, job) == "Finished"


@pytest.mark.req("NFR-14")
def test_only_a_computer_that_was_set_up_runs_anything(tmp_path: Path) -> None:
    assert jobs.load(tmp_path) == []
    job = widget(tmp_path, "")
    with pytest.raises(SharedError, match="cannot be found"):
        jobs.save(tmp_path, [Job(job.program, "nowhere.toml")])
    with pytest.raises(SharedError, match="same file name"):
        jobs.save(tmp_path, [job, job])
    jobs.save(tmp_path, [job])
    assert jobs.load(tmp_path) == [job]
    assert jobs.load(tmp_path / "another computer") == []


@pytest.mark.req("ANA-13")
def test_filed_images_wait_until_they_have_a_result(tmp_path: Path) -> None:
    (tmp_path / "home").mkdir()
    folder = DataFolder.create(tmp_path / "home", tmp_path / "local")
    backup = read_backup(BEADS)
    analysed = backup.sessions[0]["file_sha256"]

    def fill(w: Writer) -> None:
        for key, code in (("Q05-06", "PSF"), ("Q05-08", "PAIR"), ("Q05-03", "CO2")):
            data = {"id": key, "asset": "980", "code": code, "due": "2027-01-05"}
            w.put("task", key, {**data, "status": "Done"}, base=0)
        for number, (key, digest, name) in enumerate(
            (
                ("Q05-06", analysed, "a.czi"),
                ("Q05-08", "1", "b.czi"),
                ("Q05-08", "2", "c.CZI"),
                ("Q05-08", "3", "notes.txt"),
                ("Q05-03", "4", "gauge.tif"),
            )
        ):
            path = f"980\\{key}-visit\\{name}"
            data = {"task": key, "path": path, "sha256": digest}
            w.put(imagefiles.KIND, str(number), data, base=0)

    session = Session(folder.home)
    folder.change(session, Actor("Ann", "ann", "PC1"), "x", fill)
    with folder.read() as reader:
        assert [w.task.id for w in results.waiting(reader, [])] == ["Q05-06", "Q05-08"]
        (left,) = results.waiting(reader, [backup])
    assert (left.task.id, left.files, left.folder) == ("Q05-08", 2, "980/Q05-08-visit")

    result = {"task": "Q05-08", "file_sha256": "1"}
    folder.change(session, Actor("Ann", "ann", "PC1"), "x", lambda w: _filed(w, result))
    session.stop()
    with folder.read() as reader:
        assert not results.waiting(reader, [backup])


def _filed(writer: Writer, data: dict[str, str]) -> None:
    writer.put("widget_session", "s", dict(data), base=0)
