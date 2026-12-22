"""Sessions, the edit lock, and the maintenance lock (SHR-02, SHR-03, SHR-07, SHR-08).

Each open hub keeps a small file in ``state/sessions`` up to date. One session
at a time holds ``state/edit.lock``. Ages come from file times set by the file
server, never from comparing the clocks of two computers.

The lock keeps people from working against each other. That no save is lost
does not depend on it: see :mod:`ibifqa.shared.folder`.
"""

from __future__ import annotations

import contextlib
import json
import os
import threading
import time
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ibifqa import __version__
from ibifqa.shared.files import atomic_write
from ibifqa.shared.identity import account_name, computer_name, utc_now

HEARTBEAT_SECONDS = 30.0
STALE_MINUTES = 10.0
IDLE_MINUTES = 30.0
IDLE_WARNING_MINUTES = 2.0
FORGET_SESSION_HOURS = 24.0

EDIT = "edit.lock"
MAINTENANCE = "maintenance.lock"


class SharedError(RuntimeError):
    """The data folder cannot be used as asked; the message says why and what to do."""


class NotEditingError(SharedError):
    """The session does not hold the edit lock, so it must not change anything."""


class LockHeldError(SharedError):
    """Someone else holds the lock."""

    def __init__(self, holder: Holder) -> None:
        self.holder = holder
        hint = " It has stopped responding and can be taken over." if holder.stale else ""
        super().__init__(f"{holder.describe()}.{hint}")


@dataclass(frozen=True)
class Holder:
    """A session, or the session behind a lock."""

    session: str
    account: str
    computer: str
    mode: str
    since: str
    age_seconds: float
    """Since its last refresh, by the file server's clock."""

    @property
    def stale(self) -> bool:
        """Whether it has been silent for so long that it can be taken over."""
        return self.age_seconds > STALE_MINUTES * 60

    def describe(self) -> str:
        """Return who, where, and what, for people."""
        silent = f", silent for {self.age_seconds / 60:.0f} min" if self.stale else ""
        since = self.since[11:16]
        return f"{self.account} on {self.computer} ({self.mode} since {since} UTC{silent})"


def server_now(folder: Path) -> float:
    """Return the file server's time: that of a file written now."""
    folder.mkdir(parents=True, exist_ok=True)
    probe = folder / f".clock-{uuid.uuid4().hex[:8]}.tmp"
    try:
        probe.write_bytes(b"0")
        return probe.stat().st_mtime
    finally:
        probe.unlink(missing_ok=True)


class Events:
    """What happened in the data folder besides record changes (REC-04).

    Each session appends to its own file, so that no two computers write to one.
    """

    def __init__(self, home: Path, session: str) -> None:
        self.folder = home / "state" / "events"
        self.session = session

    def add(self, event: str, **details: Any) -> None:
        """Record an event; a drive that is briefly gone does not stop the work."""
        entry = {
            "at": utc_now(),
            "event": event,
            "account": account_name(),
            "computer": computer_name(),
            "session": self.session,
            "software": __version__,
            **details,
        }
        path = self.folder / entry["at"][:7] / f"{self.session}.jsonl"
        with contextlib.suppress(OSError):
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(entry, ensure_ascii=False) + "\n")


def read_events(home: Path) -> list[dict[str, Any]]:
    """Return all events, oldest first; a half-written last line is skipped."""
    found = []
    for path in (home / "state" / "events").glob("*/*.jsonl"):
        for line in path.read_text("utf-8", errors="replace").splitlines():
            with contextlib.suppress(ValueError):
                found.append(json.loads(line))
    return sorted(found, key=lambda e: str(e.get("at")))


def _holder(path: Path, now: float) -> Holder | None:
    """Read a session or lock file by its full path; None if it does not exist."""
    for attempt in range(4):
        try:
            data = json.loads(path.read_text("utf-8"))
            age = now - path.stat().st_mtime
        except FileNotFoundError:
            return None
        except (OSError, ValueError):  # being written this instant
            time.sleep(0.05 * (attempt + 1))
            continue
        return Holder(
            session=str(data.get("session", "?")),
            account=str(data.get("account", "?")),
            computer=str(data.get("computer", "?")),
            mode=str(data.get("mode", "?")),
            since=str(data.get("since", "")),
            age_seconds=max(age, 0.0),
        )
    try:
        age = now - path.stat().st_mtime
    except OSError:
        return None
    return Holder("?", "someone", "an unknown computer", "unreadable", "", max(age, 0.0))


class Session:
    """A running hub, visible to others until :meth:`stop`."""

    def __init__(self, home: Path, interval: float = HEARTBEAT_SECONDS) -> None:
        self.home = home
        self.state = home / "state"
        self.id = uuid.uuid4().hex[:12]
        self.interval = interval
        self.account, self.computer = account_name(), computer_name()
        self.since = utc_now()
        self.path = self.state / "sessions" / f"{self.id}.json"
        self.events = Events(home, self.id)
        self.held: dict[str, str] = {}
        self.notice: str | None = None
        """Why a lock was lost or released, for the page to show once."""
        self._busy = 0
        self._active = time.monotonic()
        self._guard = threading.RLock()
        self._stop = threading.Event()

    # ------------------------------------------------------------ presence

    @property
    def mode(self) -> str:
        """``viewing``, ``editing``, or ``maintenance``."""
        return "maintenance" if MAINTENANCE in self.held else "editing" if self.held else "viewing"

    def _record(self, mode: str, since: str) -> bytes:
        return json.dumps(
            {
                "session": self.id,
                "account": self.account,
                "computer": self.computer,
                "mode": mode,
                "since": since,
                "software": __version__,
            }
        ).encode()

    def beat(self) -> None:
        """Show that this session is alive. Writing makes the server set the time."""
        atomic_write(self.path, self._record(self.mode, self.since))

    def start(self) -> Session:
        """Appear to others and keep the session and its locks fresh in the background."""
        self.beat()
        _forget_old(self.state)
        threading.Thread(target=self._run, name=f"session-{self.id}", daemon=True).start()
        return self

    def _run(self) -> None:
        while not self._stop.wait(self.interval):
            self.tick()

    def tick(self) -> None:
        """Refresh the session and its locks; let go of an idle edit lock."""
        with self._guard:
            if self._stop.is_set():
                return
            with contextlib.suppress(OSError):
                self.beat()
            for name in list(self.held):
                with contextlib.suppress(OSError):
                    if not self._refresh(name):
                        self._lost(name)
            if EDIT in self.held and self.idle_left() == 0:
                self.release(EDIT, "released when idle")
                self.notice = (
                    f"Editing stopped after {IDLE_MINUTES:.0f} minutes without activity, "
                    "so that others can edit."
                )

    def _lost(self, name: str) -> None:
        self.held.pop(name, None)
        self.events.add("lost", lock=name)
        self.notice = (
            "Someone else took over editing while this computer was not responding. "
            "Nothing more was saved from here."
        )

    def stop(self) -> None:
        """Release everything and disappear."""
        self._stop.set()
        with self._guard:
            for name in list(self.held):
                self.release(name, "released at exit")
            with contextlib.suppress(OSError):
                self.path.unlink(missing_ok=True)

    # ------------------------------------------------------------ activity

    def touch(self) -> None:
        """Note that the person did something, which keeps the edit lock."""
        self._active = time.monotonic()

    def idle_left(self) -> float | None:
        """Return seconds until editing stops for inactivity; None when that cannot happen."""
        if EDIT not in self.held or self._busy:
            return None
        return max(IDLE_MINUTES * 60 - (time.monotonic() - self._active), 0.0)

    @contextmanager
    def busy(self) -> Iterator[None]:
        """Keep the edit lock during a long operation."""
        with self._guard:
            self._busy += 1
        try:
            yield
        finally:
            with self._guard:
                self._busy -= 1
                self.touch()

    # --------------------------------------------------------------- locks

    def _refresh(self, name: str) -> bool:
        path = self.state / name
        try:
            data = json.loads(path.read_text("utf-8"))
        except FileNotFoundError:
            return False
        except ValueError:
            return True  # being written this instant; looked at again next time
        if data.get("session") != self.id:
            return False
        atomic_write(path, self._record(str(data.get("mode")), str(data.get("since"))))
        return True

    def take(self, name: str = EDIT, *, take_over: bool = False) -> None:
        """Take a lock; the file server lets only one session create the file.

        Raises
        ------
        LockHeldError
            If someone else has it, or has it and is still active when ``take_over`` is set.
        """
        with self._guard:
            path = self.state / name
            path.parent.mkdir(parents=True, exist_ok=True)
            holder = read_lock(self.home, name)
            taken_from = ""
            if holder is not None and holder.session != self.id:
                if not (take_over and holder.stale):
                    raise LockHeldError(holder)
                self._set_aside(path, holder)
                taken_from = holder.describe()
            if holder is None or holder.session != self.id:
                self._create(path, name)
            self.held[name] = "maintenance" if name == MAINTENANCE else "editing"
            self.notice = None
            self.touch()
            with contextlib.suppress(OSError):
                self.beat()
            if taken_from:
                self.events.add("taken over", lock=name, previous=taken_from)
            elif holder is None:
                self.events.add("taken", lock=name)

    def _create(self, path: Path, name: str) -> None:
        mode = "maintenance" if name == MAINTENANCE else "editing"
        try:
            handle = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except (FileExistsError, PermissionError):  # Windows refuses a name being deleted
            holder = read_lock(self.home, name)
            unknown = Holder("?", "someone", "another computer", mode, "", 0.0)
            raise LockHeldError(holder or unknown) from None
        with os.fdopen(handle, "wb") as file:
            file.write(self._record(mode, utc_now()))

    def _set_aside(self, path: Path, holder: Holder) -> None:
        """Move a silent lock away, which only one taker can do."""
        aside = path.with_name(f"{path.name}.stale-{self.id}")
        try:
            os.replace(path, aside)
        except FileNotFoundError:
            return
        moved = _holder(aside, server_now(self.state))
        if moved is not None and (moved.session != holder.session or not moved.stale):
            # Refreshed or retaken in between: give it back, unless there is a new one already.
            with contextlib.suppress(OSError):
                if not path.exists():
                    os.replace(aside, path)
            aside.unlink(missing_ok=True)
            raise LockHeldError(moved)
        aside.unlink(missing_ok=True)

    def release(self, name: str = EDIT, event: str = "released") -> None:
        """Let go of a lock, if this session still has it."""
        with self._guard:
            self.held.pop(name, None)
            with contextlib.suppress(OSError):
                holder = read_lock(self.home, name)
                if holder is not None and holder.session == self.id:
                    (self.state / name).unlink(missing_ok=True)
                    self.events.add(event, lock=name)
                self.beat()

    def require_edit(self) -> None:
        """Check with the file server that this session may change something right now (SHR-04)."""
        holder = read_lock(self.home, EDIT)
        if holder is None or holder.session != self.id:
            if EDIT in self.held:
                self._lost(EDIT)
            who = f" {holder.describe()} has it." if holder else ""
            raise NotEditingError(f"Nothing was saved: this session is not editing.{who}")

    @contextmanager
    def editing(self) -> Iterator[None]:
        """Hold the edit lock for one save, unless it is held already (SHR-06)."""
        already = EDIT in self.held
        if not already:
            self.take()
        try:
            with self.busy():
                yield
        finally:
            if not already:
                self.release()

    @contextmanager
    def maintenance(self) -> Iterator[None]:
        """Hold the maintenance lock: only while nobody else has the hub open (SHR-08)."""
        holder = read_lock(self.home, MAINTENANCE)
        self.take(MAINTENANCE, take_over=holder is not None and holder.stale)
        try:
            others = [s for s in sessions(self.home) if s.session != self.id and not s.stale]
            if others:
                names = "; ".join(s.describe() for s in others)
                raise SharedError(f"Everyone else must close the hub first. Open now: {names}.")
            with self.editing():
                yield
        finally:
            self.release(MAINTENANCE)


def read_lock(home: Path, name: str = EDIT) -> Holder | None:
    """Return who holds a lock, or None."""
    path = home / "state" / name
    if not path.exists():
        return None
    return _holder(path, server_now(home / "state"))


def sessions(home: Path) -> list[Holder]:
    """Return every session in the data folder, oldest first."""
    folder = home / "state" / "sessions"
    now = server_now(home / "state")
    found = [_holder(path, now) for path in folder.glob("*.json")]
    return sorted((s for s in found if s is not None), key=lambda s: s.since)


def _forget_old(state: Path) -> None:
    """Remove files left by hubs that stopped without cleaning up a day ago."""
    now = server_now(state)
    for path in (state / "sessions").glob("*.json"):
        with contextlib.suppress(OSError):
            if now - path.stat().st_mtime > FORGET_SESSION_HOURS * 3600:
                path.unlink()
