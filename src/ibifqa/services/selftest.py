"""Checking an installation: this computer, this drive, this program (NFR-10).

Everything happens in new folders that are removed afterwards. Real records are
only read.
"""

from __future__ import annotations

import importlib.metadata
import platform
import shutil
import subprocess
import sys
import tempfile
import time
import uuid
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

from ibifqa import __version__
from ibifqa.adapters import widgets, workbook
from ibifqa.reports.content import KINDS, Report, Section, Table
from ibifqa.reports.render import to_html, to_pdf
from ibifqa.services import signing, westgard
from ibifqa.shared import jobs, snapshots
from ibifqa.shared.files import copy_to_temp, create_only
from ibifqa.shared.folder import DataFolder
from ibifqa.shared.home import local_root
from ibifqa.shared.identity import Actor, account_name, computer_name
from ibifqa.shared.locks import LockHeldError, Session, SharedError, server_now
from ibifqa.store.records import ChangedError, Reader, Record, Writer

KIND = "selftest"
PACKAGES = (
    "streamlit",
    "pandas",
    "numpy",
    "openpyxl",
    "pillow",
    "rapidocr",
    "onnxruntime",
    "altair",
    "vl-convert-python",
    "reportlab",
    "PyYAML",
)
CLOCK_SECONDS = 120
SAVES = 8
"""Saves of each racer in the self-test."""


@dataclass(frozen=True)
class Check:
    """One check and its outcome."""

    part: str
    """``IQ`` for what is installed, ``OQ`` for what it does."""
    name: str
    passed: bool
    detail: str


Test = Callable[[], str]


def _run(part: str, name: str, test: Test) -> Check:
    try:
        return Check(part, name, True, test())
    except Exception as exc:  # any failure is a finding, not a crash
        return Check(part, name, False, f"{type(exc).__name__}: {exc}")


def _need(good: bool, text: str) -> None:
    if not good:
        raise AssertionError(text)


@contextmanager
def _scratch(parent: Path) -> Iterator[Path]:
    place = parent / f"ibifqa-selftest-{uuid.uuid4().hex[:8]}"
    place.mkdir()
    try:
        yield place
    finally:
        shutil.rmtree(place, ignore_errors=True)


def run(
    drive: Path,
    snapshot_drive: Path | None = None,
    progress: Callable[[str], Any] = lambda _: None,
) -> list[Check]:
    """Run every check in new folders on the given drives."""
    found: list[Check] = []

    def step(part: str, name: str, test: Test) -> None:
        progress(name)
        found.append(_run(part, name, test))

    step("IQ", "Program and packages", _packages)
    step("IQ", "Local folder can be written", _local)
    with _scratch(drive) as share, tempfile.TemporaryDirectory() as temporary:
        local, home = Path(temporary) / "local", share / "home"
        home.mkdir()
        step("IQ", "Clock agrees with the drive", lambda: _clock(share))
        step("OQ", "The drive refuses a name that exists", lambda: _exclusive(share))
        step("OQ", "Records: save, history, conflict", lambda: _records(home, local))
        step("OQ", "Edit lock: one at a time", lambda: _lock(home))
        step("OQ", "Three programs saving at once", lambda: _race(home))
        if snapshot_drive is None:
            step("OQ", "Snapshot and restore", lambda: _restore(home, local, share))
        else:
            with _scratch(snapshot_drive) as second:
                step("OQ", "Snapshot and restore", lambda: _restore(home, local, second))
        step("OQ", "Workbook written and read again", lambda: _workbook(home, local, share))
    step("OQ", "Widget results read unchanged", _widgets)
    step("OQ", "Control rules", _rules)
    step("OQ", "Text on an objective read offline", _photo)
    step("OQ", "Report as HTML and PDF, with a chart", _report)
    for job in jobs.load(local_root()):
        step("IQ", f"Widget {job.name}", lambda job=job: _widget_program(job))  # type: ignore[misc]
    return found


# ------------------------------------------------------------------ the checks


def _packages() -> str:
    versions = [f"{p} {importlib.metadata.version(p)}" for p in PACKAGES]
    kind = "packaged program" if getattr(sys, "frozen", False) else "Python"
    system = f"{platform.system()} {platform.release()}"
    return f"hub {__version__}, {kind} {platform.python_version()}, {system}; " + ", ".join(
        versions
    )


def _local() -> str:
    root = local_root()
    root.mkdir(parents=True, exist_ok=True)
    with _scratch(root) as place:
        (place / "test").write_text("test", "utf-8")
    return str(root)


def _clock(share: Path) -> str:
    difference = time.time() - server_now(share)
    _need(
        abs(difference) <= CLOCK_SECONDS,
        f"this computer and the drive differ by {difference:.0f} s; set the clock",
    )
    return f"{difference:+.0f} s"


def _exclusive(share: Path) -> str:
    source, target = share / "source", share / "target"
    source.write_text("one", "utf-8")
    create_only(copy_to_temp(source, target), target)
    source.write_text("two", "utf-8")
    second = copy_to_temp(source, target)
    try:
        create_only(second, target)
    except FileExistsError:
        _need(target.read_text("utf-8") == "one", "the first file was changed")
        return "the second file was refused, the first is unchanged"
    raise AssertionError("two files were given the same name; this drive cannot be used")


ONE, TWO = Actor("Self-test 1", "selftest1", "here"), Actor("Self-test 2", "selftest2", "here")


def _records(home: Path, local: Path) -> str:
    folder = DataFolder.create(home, local)
    session = Session(home)

    def put(value: int, base: int) -> Callable[[Writer], Any]:
        return lambda w: w.put("note", "n", {"value": value}, base=base, reason="self-test")

    folder.change(session, ONE, "self-test", put(1, 0))
    folder.change(session, TWO, "self-test", put(2, 1))
    try:
        folder.change(session, ONE, "self-test", put(3, 1))
    except ChangedError:
        pass
    else:
        raise AssertionError("a save over someone else's change was accepted")
    session.stop()
    with folder.read() as reader:
        history = [(r.person, r.data["value"]) for r in reader.history("note", "n")]
    _need(history == [(ONE.person, 1), (TWO.person, 2)], f"history is {history}")
    return "both changes kept with their person; a conflicting one refused"


def _lock(home: Path) -> str:
    first, second = Session(home), Session(home)
    first.take()
    try:
        second.take()
    except LockHeldError:
        first.release()
        second.take()
        second.stop()
        first.stop()
        return "refused while held, given after release"
    raise AssertionError("two sessions hold the edit lock")


def _race(home: Path) -> str:
    command = [sys.executable, "-m", "ibifqa.services.selftest", str(home), "3", str(SAVES)]
    programs = [
        subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        for _ in range(3)
    ]
    try:
        answers = [p.communicate(timeout=180)[0].strip().splitlines() for p in programs]
    finally:
        for program in programs:
            program.kill()
    _need(
        all(p.returncode == 0 for p in programs),
        "; ".join(a[-1] if a else "no answer" for a in answers),
    )
    return answers[0][-1]


def _restore(home: Path, local: Path, target: Path) -> str:
    folder = DataFolder(home, local)
    with tempfile.TemporaryDirectory() as place:
        photo = Path(place) / "photo.png"
        photo.write_bytes(b"not really a photo")
        digest, stored = folder.add_evidence(photo)
        (target / "snapshots").mkdir()
        taken = snapshots.create(folder, target / "snapshots")
        restored = Path(place) / "restored"
        restored.mkdir()
        snapshots.restore(taken.path, restored)
        with folder.read() as a, DataFolder(restored, Path(place) / "l").read() as b:
            same = [r.hash for r in a.history()] == [r.hash for r in b.history()]
            count = a.last_seq()
        _need(same, "the restored records differ")
        _need((restored / stored).read_bytes() == photo.read_bytes(), f"{digest[:8]} differs")
    return f"{count} entries and 1 file restored with the same hashes"


def _workbook(home: Path, local: Path, share: Path) -> str:
    path = share / "test.xlsx"
    task = {
        "id": "Q01-01",
        "due": "2027-01-04",
        "asset": "980",
        "code": "FAST",
        "status": "Planned",
        "activity": "=text that looks like a formula",
        "plan_min": 12.5,
    }
    folder, session = DataFolder(home, local), Session(home)
    folder.change(session, ONE, "self-test", lambda w: w.put("task", "Q01-01", task, base=0))
    session.stop()
    with folder.read() as reader:
        workbook.export(reader, path)
    rows, problems = workbook.read_rows(path)
    found = {k: rows["Schedule"][0].get(k) for k in task}
    _need(found == task and not problems, f"read back as {found}, {problems}")
    return "a task came back unchanged"


SAMPLES = Path(widgets.__file__).parents[1] / "samples"


def _widgets() -> str:
    texts = []
    for path in sorted(SAMPLES.glob("*.sqlite")):
        found = widgets.read_apart(path)
        _need(bool(found.sessions), f"{path.name} has no results")
        numbers = [v for s in found.sessions for c in s["channels"] for v in c["metrics"].values()]
        _need(len(numbers) >= 10, f"{path.name} has too few values")
        texts.append(f"{found.tool}: {len(found.sessions)} sessions, {len(numbers)} values")
    _need(len(texts) == 3, "the samples of all three widgets are not installed")
    return "; ".join(texts)


def _rules() -> str:
    found = westgard.evaluate([0.1, 2.5, 3.2, 0.0])
    _need(not found[0] and not found[3] and bool(found[2]), f"found {found}")
    _need("1_3s" in {str(r) for r in found[2]}, f"found {found[2]}")
    return "3.2 SD is found, 0.1 SD is not"


def _photo() -> str:
    from ibifqa.photos import synthetic
    from ibifqa.photos.catalogue import parse_catalogue
    from ibifqa.photos.engraving import read_barrel, read_text

    catalogue = parse_catalogue(
        "{assets: {DEMO: {name: Demo}}, points: {DEMO-PART: {asset: DEMO, name: Part}}}"
    )
    lens = next(p for p in catalogue.points.values() if p.stand_in or p.magnification)
    writing = ["Demo Plan Apo", "63x/1.40 Oil", "inf/0.17"]
    texts = read_text(synthetic.render(catalogue, lens.id, engraving=writing, size=(1600, 1200)))
    barrel = read_barrel(texts)
    _need(barrel is not None, f"read only {texts}")
    return f"read: {', '.join(texts)}"


def _report() -> str:
    from ibifqa.reports.charts import picture
    from ibifqa.services import control
    from ibifqa.services.results import Point, Series

    points = tuple(Point(date(2027, 1, 4 + i), 100.0 + i, f"s{i}", "", None) for i in range(5))
    series = Series(
        metric="test",
        asset="980",
        objective=None,
        mode=None,
        channel="488",
        lot=None,
        version=1,
        settings="",
        analysis="none",
        name="Test value, CO₂",
        unit="%",
        tool="Readings",
        points=points,
    )
    judged = control.judge(series, control.Rules({}, (), {}))
    png = picture(series, judged, [])
    _need(png.startswith(b"\x89PNG") and len(png) > 5000, "the chart is empty")
    report = Report("TEST", KIND, "Test", "", (Section("One", ("CO₂ ✔",)),), ())
    pdf, page = to_pdf(report, "Test"), to_html(report, "Test")
    _need(pdf.startswith(b"%PDF") and b"CO\xe2\x82\x82" in page, "a report is damaged")
    return f"chart {len(png) // 1024} kB, PDF {len(pdf) // 1024} kB"


def _widget_program(job: jobs.Job) -> str:
    done = subprocess.run(
        [job.program, "--version"], capture_output=True, text=True, timeout=120, check=False
    )
    _need(done.returncode == 0, f"{job.program} answers with code {done.returncode}")
    return done.stdout.strip() or "it starts"


# ----------------------------------------------------------- race of computers


def race(home: Path, computers: int, saves: int, seconds: float = 170) -> str:
    """Save at the same time as others, then check that every save is there once (HV-11).

    Start it on each computer with the same folder; they wait for each other.
    """
    me = f"{computer_name()}-{uuid.uuid4().hex[:6]}"
    with tempfile.TemporaryDirectory() as place:
        folder, session = DataFolder(home, Path(place)), Session(home)
        end = time.monotonic() + seconds

        def wait(kind: str) -> list[Record]:
            while time.monotonic() < end:
                with folder.read() as reader:
                    here = reader.all(kind)
                if len(here) >= computers:
                    return here
                time.sleep(0.2)
            raise SharedError(f"Only some of the {computers} computers answered in time.")

        def save(kind: str, key: str, data: dict[str, Any]) -> int:
            lost = 0
            while time.monotonic() < end:
                try:
                    folder.change(session, ONE, "race", lambda w: w.put(kind, key, data, base=0))
                    return lost
                except SharedError:  # someone was faster: nothing was saved, so try again
                    lost += 1
                    time.sleep(0.01 + (uuid.uuid4().int % 50) / 1000)
            raise SharedError("The saves did not finish in time.")

        save("race_ready", me, {})
        wait("race_ready")
        retries = sum(save("race_save", f"{me}/{n}", {}) for n in range(saves))
        save("race_done", me, {"saves": saves, "retries": retries})
        done = wait("race_done")
        session.stop()
        with folder.read() as reader:
            kept = {r.id for r in reader.all("race_save")}
            entries = len(reader.history("race_save"))
        wanted = {f"{r.id}/{n}" for r in done for n in range(int(r.data["saves"]))}
    if kept != wanted or entries != len(wanted):
        raise AssertionError(f"{len(wanted)} saves were confirmed, {len(kept)} are there")
    tries = sum(int(r.data["retries"]) for r in done)
    return f"{len(wanted)} saves from {len(done)} programs, all there once; {tries} had to wait"


# ------------------------------------------------------------------ the record


def report(checks: Sequence[Check], drive: Path, actor: str) -> Report:
    """Return the IQ/OQ record of a run."""
    now = datetime.now(UTC)
    failed = [c for c in checks if not c.passed]
    verdict = f"{len(failed)} of {len(checks)} checks failed." if failed else "All checks passed."

    def table(part: str) -> Table:
        rows = [
            (c.name, "✔ Passed" if c.passed else "✖ Failed", c.detail)
            for c in checks
            if c.part == part
        ]
        return Table(("Check", "Outcome", "Detail"), tuple(rows))

    return Report(
        f"SELFTEST-{computer_name()}",
        "SELFTEST",
        f"{KINDS['SELFTEST']} of {computer_name()}, {now:%Y-%m-%d}",
        f"Drive {drive}",
        (
            Section("Outcome", (verdict,)),
            Section("Installation (IQ)", (), table("IQ")),
            Section("Operation (OQ)", (), table("OQ")),
        ),
        (
            ("Made by", actor),
            ("Account and computer", f"{account_name()} on {computer_name()}"),
            ("Time", f"{now:%Y-%m-%d %H:%M} UTC"),
            ("IBIF QA Hub", __version__),
        ),
    )


def save(writer: Writer, checks: Sequence[Check], drive: Path) -> Record:
    """Record a run, so that an approver can sign it."""
    key = computer_name()
    old = writer.get(KIND, key)
    data = {
        "computer": key,
        "day": date.today().isoformat(),
        "hub": __version__,
        "drive": str(drive),
        "passed": all(c.passed for c in checks),
        "checks": [[c.part, c.name, c.passed, c.detail] for c in checks],
        "accepted": False,
    }
    base = old.revision if old else 0
    return writer.put(KIND, key, data, base=base, reason="self-test")


def accept(writer: Writer, record: Record, passphrase: str, *, own: bool = False) -> Record:
    """Accept an installation, by an approver's signature."""
    if not record.data["passed"]:
        raise SharedError("A failed check cannot be accepted.")
    changes = {"accepted": True}
    return signing.sign(writer, record, changes, "installation accepted", passphrase, own=own)


def accepted(reader: Reader) -> bool:
    """Whether this version was accepted on this computer."""
    record = reader.get(KIND, computer_name())
    return bool(
        record
        and record.data["hub"] == __version__
        and record.data["accepted"]
        and signing.signature(reader, record)
    )


def _main(arguments: Sequence[str]) -> int:
    """Be one racer; see :func:`_race`."""
    home, computers, saves = arguments
    try:
        print(race(Path(home), int(computers), int(saves)))
    except (SharedError, AssertionError, OSError) as exc:
        print(exc)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(_main(sys.argv[1:]))
