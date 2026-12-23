"""Shared use: locks, saving, conflicts, interruptions, snapshots, moving."""

from __future__ import annotations

import json
import multiprocessing
import os
import random
import shutil
import sqlite3
import time
import traceback
from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from conftest import network
from ibifqa.shared import files, folder, home, locks, snapshots
from ibifqa.shared.folder import ConflictError, DataFolder, version_name
from ibifqa.shared.identity import Actor
from ibifqa.shared.locks import (
    EDIT,
    MAINTENANCE,
    LockHeldError,
    NotEditingError,
    Session,
    SharedError,
    read_events,
    read_lock,
    sessions,
)
from ibifqa.store import records
from ibifqa.store.records import ChangedError, StoreError, Writer

ANN = Actor("Ann", "LAB\\ann", "PC1")
BOB = Actor("Bob", "LAB\\bob", "PC2")


def put(
    key: str, value: object = 1, base: int = 0, reason: str = ""
) -> Callable[[Writer], object]:
    return lambda w: w.put("note", key, {"value": value}, base=base, reason=reason)


def age(path: Path, minutes: float) -> None:
    then = time.time() - minutes * 60
    os.utime(path, (then, then))


@pytest.fixture
def shared(tmp_path: Path) -> DataFolder:
    (tmp_path / "home").mkdir()
    return DataFolder.create(tmp_path / "home", tmp_path / "pc1")


@pytest.fixture
def other(shared: DataFolder, tmp_path: Path) -> DataFolder:
    """The same data folder, seen from a second computer."""
    return DataFolder(shared.home, tmp_path / "pc2")


@pytest.fixture
def ann(shared: DataFolder) -> Iterator[Session]:
    session = Session(shared.home)
    yield session
    session.stop()


@pytest.fixture
def bob(shared: DataFolder) -> Iterator[Session]:
    session = Session(shared.home)
    yield session
    session.stop()


# -------------------------------------------------------------------- records


@pytest.mark.req("REC-01", "REC-02")
def test_corrections_add_revisions(shared: DataFolder, ann: Session) -> None:
    shared.change(ann, ANN, "first", put("a", 1))
    with pytest.raises(StoreError, match="needs a reason"):
        shared.change(ann, ANN, "second", put("a", 2, base=1))
    shared.change(ann, BOB, "second", put("a", 2, base=1, reason="typing error"))
    with shared.read() as reader:
        first, second = reader.history("note", "a")
        assert reader.get("note", "a") == second == reader.all("note")[0]
    assert (first.data, second.data) == ({"value": 1}, {"value": 2})
    assert (second.person, second.account, second.computer) == ("Bob", "LAB\\bob", "PC2")
    assert second.reason == "typing error"
    assert second.at.endswith("Z")


@pytest.mark.req("REC-01")
@pytest.mark.parametrize(
    "sql",
    [
        "UPDATE revision SET data = '{}'",
        "DELETE FROM revision",
        "INSERT OR REPLACE INTO revision SELECT * FROM revision",
        "UPDATE publication SET purpose = 'x'",
        "DELETE FROM publication",
        "INSERT OR REPLACE INTO publication SELECT * FROM publication",
    ],
)
def test_database_refuses_changes(shared: DataFolder, ann: Session, sql: str) -> None:
    shared.change(ann, ANN, "first", put("a"))
    with sqlite3.connect(shared.local_copy()[1]) as db, pytest.raises(sqlite3.IntegrityError):
        db.execute(sql)
    db.close()


@pytest.mark.req("REC-01")
@pytest.mark.parametrize(
    "sql",
    [
        "UPDATE revision SET data = '{\"value\":9}' WHERE seq = 1",
        "DELETE FROM revision WHERE seq = 1",
        "DELETE FROM revision WHERE seq = 2",
        "UPDATE revision SET person = 'Eve' WHERE seq = 2",
    ],
)
def test_changes_with_another_program_are_found(
    shared: DataFolder, other: DataFolder, ann: Session, sql: str
) -> None:
    shared.change(ann, ANN, "first", put("a"))
    shared.change(ann, ANN, "second", put("b"))
    db = sqlite3.connect(shared.home / "db" / version_name(2))
    for (name,) in db.execute("SELECT name FROM sqlite_master WHERE type = 'trigger'").fetchall():
        db.execute(f"DROP TRIGGER {name}")
    db.execute(sql)
    db.commit()
    db.close()
    with pytest.raises(SharedError, match=r"outside the hub|missing at the end"):
        other.local_copy()


@pytest.mark.req("REC-10", "SHR-08")
def test_newer_data_is_refused(shared: DataFolder, other: DataFolder, tmp_path: Path) -> None:
    db = sqlite3.connect(shared.home / "db" / version_name(0))
    db.execute(f"PRAGMA user_version = {records.SCHEMA_VERSION + 1}")
    db.close()
    with pytest.raises(SharedError, match="newer hub"):
        other.local_copy()
    marker = shared.home / folder.MARKER
    marker.write_text(json.dumps({"id": "x", "format": folder.FORMAT + 1}))
    with pytest.raises(SharedError, match="newer hub"):
        DataFolder(shared.home, tmp_path / "pc3")


# --------------------------------------------------------------------- saving


@pytest.mark.req("SHR-02", "SHR-06")
def test_everyone_reads_while_one_edits(
    shared: DataFolder, other: DataFolder, ann: Session, bob: Session
) -> None:
    ann.take()
    shared.change(ann, ANN, "a", put("a"))
    with other.read() as reader:
        assert reader.get("note", "a") is not None
    with pytest.raises(LockHeldError, match=r"editing since"):
        other.change(bob, BOB, "b", put("b"))
    ann.release()
    other.change(bob, BOB, "b", put("b"))
    assert read_lock(shared.home) is None  # taken for the save only
    with shared.read() as reader:
        assert [r.id for r in reader.all("note")] == ["a", "b"]
        assert [p["account"] for p in reader.publications()] == ["LAB\\ann", "LAB\\bob"]


@pytest.mark.req("SHR-04")
def test_form_based_on_an_old_revision_is_refused(
    shared: DataFolder, other: DataFolder, ann: Session, bob: Session
) -> None:
    shared.change(ann, ANN, "a", put("a"))
    other.change(bob, BOB, "a", put("a", 2, base=1, reason="Bob"))
    with pytest.raises(ChangedError, match="someone else"):
        shared.change(ann, ANN, "a", put("a", 3, base=1, reason="Ann"))
    with pytest.raises(ChangedError, match="already exists"):
        shared.change(ann, ANN, "a", put("a", 3))
    assert shared.version() == 2


@pytest.mark.req("SHR-04", "NFR-04")
def test_wrong_lock_cannot_lose_a_save(
    shared: DataFolder,
    other: DataFolder,
    ann: Session,
    bob: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Even if both believe they hold the lock, only one save of a version succeeds."""
    monkeypatch.setattr(Session, "require_edit", lambda self: None)

    def meanwhile(writer: Writer) -> None:
        (shared.home / "state" / EDIT).unlink()
        other.change(bob, BOB, "b", put("b"))
        put("a")(writer)

    with pytest.raises(ConflictError):
        shared.change(ann, ANN, "a", meanwhile)
    with shared.read() as reader:
        assert [r.id for r in reader.all("note")] == ["b"]
    assert not list((shared.home / "db").glob("*.tmp"))


@pytest.mark.req("SHR-03", "SHR-04")
def test_returning_after_a_takeover_saves_nothing(
    shared: DataFolder, other: DataFolder, ann: Session, bob: Session
) -> None:
    ann.take()

    def asleep(writer: Writer) -> None:
        put("a")(writer)
        age(shared.home / "state" / EDIT, 11)
        bob.take(take_over=True)

    with pytest.raises(NotEditingError):
        shared.change(ann, ANN, "a", asleep)
    assert shared.version() == 0
    assert ann.held == {}
    assert ann.notice


@pytest.mark.req("SHR-04")
def test_computer_that_slept_through_many_saves(
    shared: DataFolder, ann: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    shared.change(ann, ANN, "a", put("a"))
    monkeypatch.setattr(Session, "require_edit", lambda self: None)

    def asleep(writer: Writer) -> None:
        put("b")(writer)
        db = shared.home / "db"
        (db / version_name(1)).rename(db / version_name(40))

    with pytest.raises(ConflictError, match="too long"):
        shared.change(ann, ANN, "b", asleep)
    assert shared.version() == 40


@pytest.mark.req("SHR-04", "NFR-04")
def test_someone_saves_right_after(
    shared: DataFolder,
    other: DataFolder,
    ann: Session,
    bob: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A save that went through is never reported as failed."""
    real = files.create_only

    def then_bob(tmp: Path, path: Path) -> None:
        real(tmp, path)
        monkeypatch.setattr(folder, "create_only", real)
        (shared.home / "state" / EDIT).unlink()
        other.change(bob, BOB, "b", put("b"))

    monkeypatch.setattr(folder, "create_only", then_bob)
    shared.change(ann, ANN, "a", put("a"))
    with shared.read() as reader:
        assert [r.id for r in reader.all("note")] == ["a", "b"]


@pytest.mark.req("SHR-05", "NFR-04")
@pytest.mark.parametrize("step", ["copy", "fsync", "check", "create", "lock"])
def test_interruption_leaves_the_old_version(
    shared: DataFolder,
    other: DataFolder,
    ann: Session,
    monkeypatch: pytest.MonkeyPatch,
    step: str,
) -> None:
    shared.change(ann, ANN, "a", put("a"))

    def fail(*_: object, **__: object) -> None:
        raise OSError("the network name is no longer available")

    with monkeypatch.context() as patch:
        if step == "copy":
            patch.setattr(folder, "copy_to_temp", fail)
        elif step == "fsync":
            patch.setattr(os, "fsync", fail)
        elif step == "check":
            patch.setattr(folder, "sha256", fail)
        elif step == "create":
            patch.setattr(folder, "create_only", fail)
        else:
            patch.setattr(Session, "require_edit", fail)
        with pytest.raises(SharedError, match="no longer available"):
            shared.change(ann, ANN, "b", put("b"))
    for view in (shared, other):
        with view.read() as reader:
            assert [r.id for r in reader.all("note")] == ["a"]
    shared.change(ann, ANN, "b", put("b"))
    assert other.version() == 2


@pytest.mark.req("SHR-05")
def test_half_written_file_is_never_read(shared: DataFolder, ann: Session) -> None:
    data = (shared.home / "db" / version_name(0)).read_bytes()
    unfinished = shared.home / "db" / f"{version_name(1)}.ab12.tmp"
    unfinished.write_bytes(data[:5000])
    assert shared.version() == 0
    shared.change(ann, ANN, "a", put("a"))
    assert shared.version() == 1


def test_nothing_changed_means_no_new_version(shared: DataFolder, ann: Session) -> None:
    shared.change(ann, ANN, "a", put("a"))
    shared.change(ann, ANN, "a", put("a", base=1))
    assert shared.version() == 1


def test_failed_change_keeps_nothing(shared: DataFolder, ann: Session) -> None:
    def apply(writer: Writer) -> None:
        put("a")(writer)
        raise ValueError("stop")

    with pytest.raises(ValueError, match="stop"):
        shared.change(ann, ANN, "a", apply)
    assert shared.version() == 0
    assert not list(shared.local.glob("*.tmp"))


def test_old_versions_are_removed(
    shared: DataFolder, ann: Session, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(folder, "KEEP_VERSIONS", 3)
    for i in range(6):
        shared.change(ann, ANN, "n", put(str(i)))
    assert len(list((shared.home / "db").iterdir())) == 3
    # A file that could not be removed at the time must not pass for the newest.
    shutil.copy(shared.home / "db" / version_name(4), shared.home / "db" / version_name(1))
    late = DataFolder(shared.home, tmp_path / "late")
    assert late.version() == 6


def _work(home_path: str, local: str, name: str, saves: int, result: str) -> None:
    """One simulated computer: saves until all its records are in."""
    view = DataFolder(Path(home_path), Path(local))
    session = Session(view.home)
    done = conflicts = 0
    end = time.monotonic() + 50
    while done < saves and time.monotonic() < end:
        try:
            view.change(session, Actor(name, name, name), "race", put(f"{name}-{done}"))
            done += 1
        except SharedError:
            conflicts += 1
            time.sleep(random.uniform(0.001, 0.03))
    session.stop()
    Path(result).write_text(json.dumps([done, conflicts]))


def _guarded(*args: object) -> None:
    """Run a worker, keeping its error where the test can show it."""
    try:
        _work(*args)  # type: ignore[arg-type]
    except BaseException:
        Path(str(args[-1])).write_text(json.dumps(traceback.format_exc()))


@pytest.mark.req("NFR-04", "SHR-02", "SHR-04", "SHR-05")
def test_race_between_computers(shared: DataFolder, tmp_path: Path) -> None:
    """Every save reported as saved is there, once, whoever else was saving."""
    context = multiprocessing.get_context("spawn")
    workers = [
        context.Process(
            target=_guarded,
            args=(str(shared.home), str(tmp_path / f"w{i}"), f"w{i}", 10, str(tmp_path / f"r{i}")),
        )
        for i in range(4)
    ]
    for worker in workers:
        worker.start()
    for worker in workers:
        worker.join(60)
        assert worker.exitcode == 0
    results = [json.loads((tmp_path / f"r{i}").read_text()) for i in range(4)]
    assert not [r for r in results if isinstance(r, str)], "\n".join(map(str, results))
    # A slow computer may not reach 10 each in time; what was confirmed must be there.
    confirmed = [done for done, _ in results]
    assert all(confirmed), confirmed
    with shared.read() as reader:
        found = sorted(r.id for r in reader.all("note"))
        assert reader.version() == sum(confirmed)
    assert found == sorted(f"w{i}-{k}" for i in range(4) for k in range(confirmed[i]))


# ---------------------------------------------------------------------- locks


@pytest.mark.req("SHR-03")
def test_silent_lock_can_be_taken_over(shared: DataFolder, ann: Session, bob: Session) -> None:
    ann.take()
    with pytest.raises(LockHeldError):
        bob.take(take_over=True)  # still active
    age(shared.home / "state" / EDIT, 11)
    with pytest.raises(LockHeldError, match="can be taken over"):
        bob.take()
    bob.take(take_over=True)
    ann.tick()
    assert ann.held == {}
    assert ann.notice is not None
    assert "took over" in ann.notice
    holder = read_lock(shared.home)
    assert holder is not None
    assert holder.session == bob.id
    ann.release()  # must not remove Bob's lock
    assert read_lock(shared.home) is not None
    events = [e["event"] for e in read_events(shared.home)]
    assert sorted(events) == ["lost", "taken", "taken over"]


@pytest.mark.req("SHR-03")
def test_idle_editing_stops(
    shared: DataFolder, ann: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    ann.take()
    monkeypatch.setattr(locks, "IDLE_MINUTES", 0)
    with ann.busy():
        ann.tick()
        assert ann.held
    ann.tick()
    assert read_lock(shared.home) is None
    assert ann.notice


@pytest.mark.req("SHR-07")
def test_sessions_are_visible(shared: DataFolder, bob: Session) -> None:
    session = Session(shared.home, interval=0.05).start()
    path = session.path
    age(path, 20)
    deadline = time.monotonic() + 10
    while time.time() - path.stat().st_mtime > 60 and time.monotonic() < deadline:
        time.sleep(0.02)
    (seen,) = sessions(shared.home)
    assert (seen.session, seen.mode, seen.stale) == (session.id, "viewing", False)
    session.stop()
    assert sessions(shared.home) == []
    old = shared.home / "state" / "sessions" / "dead.json"
    old.write_text("{}")
    age(old, 60 * 25)
    bob.start()
    assert not old.exists()


@pytest.mark.req("SHR-08")
def test_maintenance_needs_everyone_out(
    shared: DataFolder, other: DataFolder, ann: Session, bob: Session
) -> None:
    bob.beat()
    with pytest.raises(SharedError, match="close the hub first"), ann.maintenance():
        pass
    assert read_lock(shared.home, MAINTENANCE) is None
    bob.path.unlink()
    with ann.maintenance():
        with pytest.raises(SharedError):
            other.change(bob, BOB, "b", put("b"))
        (shared.home / "state" / EDIT).unlink()
        with pytest.raises(SharedError, match="Maintenance is running"):
            other.change(bob, BOB, "b", put("b"))
    other.change(bob, BOB, "b", put("b"))


# ------------------------------------------------------------ evidence, drafts


@pytest.mark.req("REC-07")
def test_evidence_is_stored_once(shared: DataFolder, tmp_path: Path) -> None:
    photo = tmp_path / "IMG 1.PNG"
    photo.write_bytes(b"picture")
    digest, stored = shared.add_evidence(photo)
    assert stored == f"evidence/{digest[:2]}/{digest}.png"
    assert shared.add_evidence(photo) == (digest, stored)
    assert photo.read_bytes() == b"picture"
    (shared.home / stored).write_bytes(b"damaged")
    with pytest.raises(SharedError, match="damaged"):
        shared.add_evidence(photo)


@pytest.mark.req("COL-09")
def test_drafts_stay_on_this_computer(shared: DataFolder, other: DataFolder) -> None:
    shared.save_draft("Q01-03", {"value": "ä"})
    assert DataFolder(shared.home, shared.local.parent).drafts() == {"Q01-03": {"value": "ä"}}
    assert other.drafts() == {}
    shutil.move(shared.home, shared.home.with_name("gone"))
    assert shared.drafts()  # without the network drive
    shared.drop_draft("Q01-03")
    assert shared.drafts() == {}
    with pytest.raises(ValueError, match="draft name"):
        shared.save_draft("../x", {})


# ----------------------------------------------------------- snapshots, moving


@pytest.mark.req("REC-08", "NFR-07")
def test_snapshot_and_restore(shared: DataFolder, ann: Session, tmp_path: Path) -> None:
    target, new, photo = tmp_path / "backup", tmp_path / "new", tmp_path / "p.png"
    photo.write_bytes(b"picture")
    (shared.home / "config" / "x.yaml").write_text("a: 1")
    _, stored = shared.add_evidence(photo)
    shared.change(ann, ANN, "a", put("a"))
    with pytest.raises(SharedError, match="cannot be reached"):
        snapshots.create(shared, target)
    target.mkdir()
    assert snapshots.is_due(shared, target)
    taken = snapshots.create(shared, target)
    assert not snapshots.is_due(shared, target)
    assert (taken.version, taken.revisions) == (1, 1)
    new.mkdir()
    assert snapshots.restore(taken.path, new) == 1
    restored = DataFolder(new, tmp_path / "pc3")
    with restored.read() as reader:
        assert [r.id for r in reader.all("note")] == ["a"]
    assert (new / stored).read_bytes() == b"picture"
    assert (new / "config" / "x.yaml").read_text() == "a: 1"
    restored.change(Session(new), ANN, "b", put("b"))
    assert restored.version() == 2
    with pytest.raises(SharedError, match="empty"):
        snapshots.restore(taken.path, new)


@pytest.mark.req("REC-08", "SHR-10")
def test_snapshot_between_network_drives(
    shared: DataFolder, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for name in ("backup", "new"):
        (tmp_path / name).mkdir()
    target, new = network(tmp_path / "backup"), network(tmp_path / "new")
    opened: list[Path] = []
    verify = records.verify

    def note(path: Path, *, old: bool = False) -> int:
        opened.append(path)
        return verify(path, old=old)

    monkeypatch.setattr(records, "verify", note)
    there = DataFolder(network(shared.home), tmp_path / "pc4")
    session = Session(there.home)
    there.change(session, ANN, "a", put("a"))
    session.stop()
    taken = snapshots.create(there, target)
    assert snapshots.restore(taken.path, new) == 1
    assert len(opened) >= 2
    # SQLite does not open a database by its network address.
    assert not any(p.is_relative_to(f) for p in opened for f in (target, new, there.home))


@pytest.mark.req("REC-08")
def test_damaged_snapshot_is_refused(shared: DataFolder, tmp_path: Path) -> None:
    target, new = tmp_path / "backup", tmp_path / "new"
    target.mkdir()
    new.mkdir()
    taken = snapshots.create(shared, target)
    with (taken.path / snapshots.DATABASE).open("r+b") as handle:
        handle.seek(4000)
        handle.write(b"x")
    with pytest.raises(SharedError, match="damaged"):
        snapshots.restore(taken.path, new)
    assert not (new / folder.MARKER).exists()
    with pytest.raises(SharedError, match="outside the data folder"):
        snapshots.create(shared, shared.home / "config")


@pytest.mark.req("REC-08")
def test_old_snapshots_are_thinned(
    shared: DataFolder, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(snapshots, "KEEP_DAILY", 2)
    start = datetime(2027, 1, 29, tzinfo=UTC)
    for day in range(6):  # 29 January to 3 February
        snapshots.create(shared, tmp_path, start + timedelta(days=day))
    kept = [f"{s.at:%m-%d}" for s in snapshots.snapshots(shared, tmp_path)]
    assert kept == ["01-31", "02-02", "02-03"]


@pytest.mark.req("SHR-10", "SHR-01")
def test_moving_the_data_folder(
    shared: DataFolder, ann: Session, bob: Session, tmp_path: Path
) -> None:
    pc1, pc2, new = tmp_path / "pc1", tmp_path / "pc2", tmp_path / "new"
    shared.change(ann, ANN, "a", put("a"))
    assert home.open_home(pc1) is None
    for pc in (pc1, pc2):
        home.remember(pc, shared.home)
    with pytest.raises(SharedError, match="cannot be reached"):
        home.move_home(shared, new, ann)
    new.mkdir()
    bob.beat()
    with pytest.raises(SharedError, match="close the hub"):
        home.move_home(shared, new, ann)
    bob.stop()
    assert not any(new.iterdir())
    moved = home.move_home(shared, new, ann)
    with moved.read() as reader:
        assert reader.get("note", "a") is not None
    follower = home.open_home(pc2)
    assert follower is not None
    assert follower.home == new
    assert home.remembered(pc2) == new
    with pytest.raises(SharedError, match="not empty"):
        home.move_home(moved, shared.home, Session(new))
    with pytest.raises(SharedError, match="outside"):
        home.move_home(moved, new / "config", Session(new))


@pytest.mark.req("NFR-03", "SHR-06")
def test_what_was_read_is_not_kept_after_a_change(shared: DataFolder) -> None:
    session = Session(shared.home)

    def apply(w: Writer) -> None:
        w.put("photo", "a", {"task": "Q1"}, base=0)
        assert [r.id for r in w.all("photo")] == ["a"]
        assert [r.id for r in w.of("photo", "task", "Q1")] == ["a"]
        w.all("photo").clear()  # the list is the caller's own
        w.put("photo", "b", {"task": "Q1"}, base=0)
        w.put("photo", "a", {"task": "Q2"}, base=1, reason="x")
        assert [r.id for r in w.all("photo")] == ["a", "b"]
        assert [r.id for r in w.of("photo", "task", "Q1")] == ["b"]
        assert w.of("photo", "task", "Q9") == []

    shared.change(session, ANN, "x", apply)
    session.stop()
