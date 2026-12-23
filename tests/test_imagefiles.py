"""Naming and filing image files (COL-05, COL-16, COL-17)."""

from __future__ import annotations

import os
from collections.abc import Callable, Iterator
from datetime import date, datetime
from pathlib import Path
from typing import Any

import pytest

from ibifqa.config import EXAMPLE
from ibifqa.photos.catalogue import load_catalogue
from ibifqa.services import imagefiles, schedule
from ibifqa.services.imagefiles import Found, Proposal
from ibifqa.services.schedule import RuleError
from ibifqa.shared.files import sha256
from ibifqa.shared.folder import DataFolder
from ibifqa.shared.identity import Actor
from ibifqa.shared.locks import Session
from ibifqa.store.records import Record, Writer

ANN = Actor("Ann", "ann", "PC1")
SHIPPED = load_catalogue(EXAMPLE / "inspection_points.yaml")
SCHEDULE = {
    "Q01-03": ("980", "FAST"),
    "Q01-04": ("SD", "FAST"),
    "Q01-06": ("980", "PSF"),
    "Q01-07": ("980", "MONTH"),
    "Q01-08": ("980", "PAIR"),
    "Q01-14": ("SD", "PAIR"),
    "Q02-06": ("SD", "PSF"),
    "Q03-05": ("AXR", "FAST"),
    "Q03-09": ("AXR", "PAIR"),
}
CODES = {code for _, code in SCHEDULE.values()}


@pytest.fixture
def root(tmp_path: Path) -> Path:
    folder = tmp_path / "images"
    folder.mkdir()
    return folder


@pytest.fixture
def folder(tmp_path: Path) -> Iterator[tuple[DataFolder, Callable[..., Any]]]:
    (tmp_path / "home").mkdir()
    shared = DataFolder.create(tmp_path / "home", tmp_path / "local")
    session = Session(shared.home)

    def change(apply: Callable[[Writer], Any]) -> Any:
        return shared.change(session, ANN, "test", apply)

    def fill(writer: Writer) -> None:
        for key, (asset, code) in SCHEDULE.items():
            data = {"id": key, "asset": asset, "code": code, "status": "Planned"}
            writer.put("task", key, {**data, "due": "2026-12-09"}, base=0)

    change(fill)
    yield shared, change
    session.stop()


@pytest.fixture
def tasks(folder: tuple[DataFolder, Callable[..., Any]]) -> dict[str, Record]:
    with folder[0].read() as reader:
        return {t.id: t for t in reader.all("task")}


def make(root: Path, name: str, when: str) -> Path:
    path = root / name
    path.parent.mkdir(exist_ok=True)
    path.write_text(name)
    stamp = datetime.fromisoformat(when).timestamp()
    os.utime(path, (stamp, stamp))
    return path


def plan(root: Path, tasks: dict[str, Record]) -> dict[str, Proposal]:
    found = imagefiles.scan(root, SHIPPED, CODES)
    return {p.found.path.name: p for p in imagefiles.propose(found, tasks, root)}


@pytest.mark.req("COL-16")
def test_names_as_used_at_the_instruments(root: Path, tasks: dict[str, Record]) -> None:
    """The names of the first weeks, with their inconsistencies."""
    for name, when in (
        ("Q01-07-MONTH-980-20261207-Powertests/line 488.txt", "2026-12-07T16:22"),
        ("Q01-03-FAST-980-20261207-01.czi", "2026-12-07T15:03"),
        ("Q01-08-PAIR-980-20261207-01.czi", "2026-12-07T14:57"),
        ("Q01-08-PAIR-980-20261207-01-Airyscan Processing.czi", "2026-12-07T14:57"),
        ("Q03-05-FAST-AXR-20261211.nd2", "2026-12-11T16:17"),
        ("Q03-05-FAST-AXR-WF1-20261211.nd2", "2026-12-11T16:24"),
        ("Q03-05-FAST-AXR-WF-20261211.nd2", "2026-12-11T16:23"),
        ("Q03-09-PAIR-AXR-20261211_NSPARC.nd2", "2026-12-11T15:58"),
        ("Q01-14-PAIR-SPD-CSU-20262112.nd2", "2026-12-21T16:04"),
        ("Q01-14-PAIR-SPD-CSU_SR-20262112.nd2", "2026-12-21T16:18"),
        ("Q01-14-PAIR-SPD-CSU_SR_processed-20262112.nd2", "2026-12-21T16:30"),
        ("Q02-06-PSF-SPD-CSU-20262112.nd2", "2026-12-21T16:51"),
        ("Q01-04-FAST-SPD-CSU-20262113.nd2", "2026-12-21T16:59"),
        ("reports/Q01-06.html", "2026-12-21T15:03"),
    ):
        make(root, name, when)
    named = {n: str(p.target) for n, p in plan(root, tasks).items()}
    pair = "SD/Q01-14-PAIR-SD-20261221/Q01-14-PAIR-SD-20261221"
    fast = "AXR/Q03-05-FAST-AXR-20261211/Q03-05-FAST-AXR-20261211"
    zeiss = "980/Q01-08-PAIR-980-20261207/Q01-08-PAIR-980-20261207"
    nikon = "AXR/Q03-09-PAIR-AXR-20261211/Q03-09-PAIR-AXR-20261211"
    assert named == {
        "Q01-07-MONTH-980-20261207-Powertests": "980/Q01-07-MONTH-980-20261207/Powertests",
        "Q01-03-FAST-980-20261207-01.czi": (
            "980/Q01-03-FAST-980-20261207/Q01-03-FAST-980-20261207-01.czi"
        ),
        "Q01-08-PAIR-980-20261207-01.czi": f"{zeiss}-01.czi",
        "Q01-08-PAIR-980-20261207-01-Airyscan Processing.czi": (
            f"{zeiss}-01-Airyscan-Processing.czi"
        ),
        "Q03-05-FAST-AXR-20261211.nd2": f"{fast}-01.nd2",
        "Q03-05-FAST-AXR-WF-20261211.nd2": f"{fast}-02-WF.nd2",
        "Q03-05-FAST-AXR-WF1-20261211.nd2": f"{fast}-03-WF1.nd2",
        "Q03-09-PAIR-AXR-20261211_NSPARC.nd2": f"{nikon}-01-NSPARC.nd2",
        "Q01-14-PAIR-SPD-CSU-20262112.nd2": f"{pair}-01.nd2",
        "Q01-14-PAIR-SPD-CSU_SR-20262112.nd2": f"{pair}-02-SR.nd2",
        "Q01-14-PAIR-SPD-CSU_SR_processed-20262112.nd2": f"{pair}-03-SR-processed.nd2",
        "Q02-06-PSF-SPD-CSU-20262112.nd2": (
            "SD/Q02-06-PSF-SD-20261221/Q02-06-PSF-SD-20261221-01.nd2"
        ),
        "Q01-04-FAST-SPD-CSU-20262113.nd2": (
            "SD/Q01-04-FAST-SD-20261221/Q01-04-FAST-SD-20261221-01.nd2"
        ),
    }


def read(name: str, modified: str = "2026-12-11T10:00") -> Found:
    when = datetime.fromisoformat(modified)
    words = {w for a in SHIPPED.assets.values() for w in a.words}
    return imagefiles.parse(Path(name), when, 1, words, CODES)


@pytest.mark.req("COL-16")
@pytest.mark.parametrize(
    ("name", "day", "remark"),
    [
        ("Q01-08.czi", date(2026, 12, 11), "no date in the name"),
        ("q01-08 20261211.czi", date(2026, 12, 11), ""),
        ("Q01-08-20262112.czi", date(2026, 12, 21), "day and month swapped"),
        ("Q01-08-20262113.czi", date(2026, 12, 11), "is not a date"),
        ("Q01-08-20261112.czi", date(2026, 12, 11), "day and month swapped"),
        ("Q01-08-20261015.czi", date(2026, 10, 15), "the file itself is from 2026-12-11"),
    ],
)
def test_dates(name: str, day: date, remark: str) -> None:
    found = read(name)
    assert (found.task, found.day) == ("Q01-08", day)
    assert remark in "; ".join(found.remarks)
    assert bool(found.remarks) == bool(remark)


@pytest.mark.req("COL-16", "COL-17")
def test_what_cannot_be_filed_yet(root: Path, tasks: dict[str, Record]) -> None:
    make(root, "Experiment-12.czi", "2026-12-07T10:00")
    make(root, "holiday.czi", "2026-12-07T10:00")
    make(root, "Q99-01.czi", "2026-12-07T10:00")
    make(root, "Q01-03.czi", datetime.now().isoformat())
    make(root, "Q01-06-20261207-01.czi", "2026-12-07T10:00")
    make(root, "Q01-06-PSF-20261207-01.czi", "2026-12-07T10:01")
    make(root, "Thumbs.db", "2026-12-07T10:00")
    problems = {n: p.problem for n, p in plan(root, tasks).items() if p.target is None}
    assert problems == {
        "Experiment-12.czi": "the schedule has no task EXPERIMENT-12",
        "holiday.czi": "choose the task",
        "Q99-01.czi": "the schedule has no task Q99-01",
        "Q01-03.czi": "changed a moment ago; it may still be being written",
        "Q01-06-PSF-20261207-01.czi": "Q01-06-PSF-980-20261207-01.czi is taken; change the note",
    }
    (found,) = [f for f in imagefiles.scan(root, SHIPPED, CODES) if f.task is None]
    chosen = imagefiles.with_choice(found, "Q01-08", 'bad: "SR" /x')
    (proposal,) = imagefiles.propose([chosen], tasks, root)
    assert proposal.target is not None
    assert proposal.target.name == "Q01-08-PAIR-980-20261207-01-bad-SR-x.czi"


@pytest.mark.req("COL-05", "COL-17", "SCH-04")
def test_filing_keeps_content_and_old_name(
    root: Path, tasks: dict[str, Record], folder: tuple[DataFolder, Callable[..., Any]]
) -> None:
    shared, change = folder
    image = make(root, "Q01-08 SR.czi", "2026-12-07T10:00")
    (root / "Q01-07 power").mkdir()
    make(root, "Q01-07 power/488.txt", "2026-12-07T10:00")
    digest = sha256(image)
    seen: list[int] = []
    proposals = list(plan(root, tasks).values())
    prints = imagefiles.fingerprint(proposals, seen.append)
    assert seen[-1] == sum(p.found.size for p in proposals)
    imagefiles.move(proposals, root)

    # Interrupted here: the files are found again and can be recorded.
    with shared.read() as reader:
        lost = imagefiles.strays(root, SHIPPED, reader, tasks)
    assert {str(p.target) for p in lost} == {
        "980/Q01-07-MONTH-980-20261207/power/488.txt",
        "980/Q01-08-PAIR-980-20261207/Q01-08-PAIR-980-20261207-01-SR.czi",
    }
    change(lambda w: imagefiles.register(w, proposals, prints))
    with shared.read() as reader:
        assert imagefiles.strays(root, SHIPPED, reader, tasks) == []
        (record,) = imagefiles.of_task(reader, "Q01-08")
        assert [t.id for t, _ in schedule.loose_ends(reader)] == ["Q01-07", "Q01-08"]
        (power,) = imagefiles.of_task(reader, "Q01-07")
    assert (record.data["received_name"], record.data["sha256"]) == ("Q01-08 SR.czi", digest)
    assert sha256(root / record.data["path"]) == digest
    assert power.data["received_name"] == "Q01-07 power/488.txt"
    assert imagefiles.scan(root, SHIPPED, CODES) == []

    make(root, "Q01-08 20261207.czi", "2026-12-07T11:00")
    (following,) = plan(root, tasks).values()
    assert str(following.target).endswith("-02.czi")


@pytest.mark.req("COL-17")
def test_all_or_none_are_moved(
    root: Path, tasks: dict[str, Record], monkeypatch: pytest.MonkeyPatch
) -> None:
    make(root, "Q01-03.czi", "2026-12-07T10:00")
    make(root, "Q01-06.czi", "2026-12-07T10:00")
    proposals = list(plan(root, tasks).values())
    second = proposals[1].target
    assert second is not None
    (root / second).parent.mkdir(parents=True)
    (root / second).write_text("someone else's")
    with pytest.raises(RuleError, match="that name is taken"):
        imagefiles.move(proposals, root)
    assert (root / "Q01-03.czi").exists()
    assert (root / "Q01-06.czi").exists()
    assert (root / second).read_text() == "someone else's"
    with pytest.raises(RuleError, match="choose the task"):
        imagefiles.move([Proposal(proposals[0].found, None, None, "choose the task")], root)

    def growing(path: Path) -> str:
        with path.open("a") as handle:
            handle.write("more")
        return "x"

    monkeypatch.setattr(imagefiles, "sha256", growing)
    with pytest.raises(RuleError, match="still being written"):
        imagefiles.fingerprint(proposals)
    with pytest.raises(RuleError, match="cannot be read"):
        imagefiles.scan(root / "gone", SHIPPED, CODES)
