"""The shared data folder: reading, saving, and evidence (SHR-01, SHR-04 to SHR-06, REC-07).

The database is never opened on the network drive. Every save makes a new
numbered file, ``db/db-000124.sqlite``, from a local copy of number 123. The
file server lets only one session create a given number, so two saves based on
the same version cannot both succeed, whatever happened to the edit lock. A
file gets its number only when it is complete; an interruption leaves the
previous version in force.
"""

from __future__ import annotations

import contextlib
import json
import re
import shutil
import sqlite3
import tempfile
import uuid
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import TypeVar

from ibifqa.shared.files import atomic_write, copy_to_temp, create_only, sha256, temp_name
from ibifqa.shared.identity import Actor, utc_now
from ibifqa.shared.locks import EDIT, MAINTENANCE, Session, SharedError, read_lock
from ibifqa.store import records

T = TypeVar("T")

FORMAT = 1
MARKER = "ibifqa.json"
KEEP_VERSIONS = 20
_NAME = re.compile(r"^db-(\d{6,})\.sqlite$")
_ANY_NAME = re.compile(r"^db-(\d{6,})\.sqlite")  # also unfinished copies


class ConflictError(SharedError):
    """Someone else saved first; nothing was published."""


def version_name(version: int) -> str:
    """Return the file name of a version."""
    return f"db-{version:06d}.sqlite"


def _discard(path: Path) -> None:
    """Remove a temporary file; failing to must not hide why it is being removed."""
    with contextlib.suppress(OSError):
        path.unlink(missing_ok=True)


class UpgradeNeededError(SharedError):
    """The records are older than this program."""


class DataFolder:
    """One data folder, with this computer's local copies.

    Parameters
    ----------
    home
        The shared folder.
    local
        A folder on this computer for copies of the database and for drafts.
    """

    def __init__(self, home: Path, local: Path) -> None:
        self.home = home
        try:
            marker = json.loads((home / MARKER).read_text("utf-8"))
        except FileNotFoundError:
            state = "is not a hub data folder" if home.is_dir() else "cannot be reached"
            raise SharedError(f"{home} {state}. Check the path and the network drive.") from None
        except (OSError, ValueError) as exc:
            raise SharedError(f"{home} cannot be read: {exc}") from None
        if marker.get("format", 0) > FORMAT:
            raise SharedError("This data folder needs a newer hub. Install that version.")
        self.id = str(marker["id"])
        self.local = local / self.id
        self.local.mkdir(parents=True, exist_ok=True)
        self._known = 0

    @classmethod
    def create(cls, home: Path, local: Path) -> DataFolder:
        """Make an empty data folder in an existing, empty folder."""
        if not home.is_dir():
            raise SharedError(f"{home} cannot be reached. Create the folder first.")
        if any(home.iterdir()):
            raise SharedError(f"{home} is not empty.")
        for name in ("db", "evidence", "inbox", "config", "state"):
            (home / name).mkdir()
        first = home / "db" / version_name(0)
        with tempfile.TemporaryDirectory() as folder:
            empty = Path(folder) / "empty.sqlite"
            records.create(empty)
            create_only(copy_to_temp(empty, first), first)
        marker = {"id": uuid.uuid4().hex, "format": FORMAT, "created": utc_now()}
        atomic_write(home / MARKER, json.dumps(marker).encode())
        return cls(home, local)

    # ------------------------------------------------------------- reading

    def version(self) -> int:
        """Return the newest published version."""
        folder = self.home / "db"
        try:
            names = [m for p in folder.iterdir() if (m := _NAME.match(p.name))]
        except OSError as exc:
            raise SharedError(f"The data folder cannot be reached: {exc}") from None
        if not names:
            raise SharedError(f"No database was found in {folder}.")
        version = max(self._known, *(int(m[1]) for m in names))
        while (folder / version_name(version + 1)).exists():  # asked by name: listings lag
            version += 1
        self._known = version
        return version

    def local_copy(self) -> tuple[int, Path]:
        """Return the newest version and a checked copy of it on this computer."""
        for _ in range(3):
            version = self.version()
            path = self.local / version_name(version)
            if path.exists():
                self._check_schema(path)
                return version, path
            source = self.home / "db" / version_name(version)
            try:
                tmp = copy_to_temp(source, path)
            except FileNotFoundError:  # removed as old while others saved
                continue
            except OSError as exc:
                raise SharedError(f"The records cannot be read: {exc}") from None
            try:
                self._check(tmp, version)
                tmp.replace(path)
            finally:
                _discard(tmp)
            self._prune(self.local, version, keep=1)
            return version, path
        raise SharedError("The records keep changing; try again.")

    def upgrade(self, session: Session, actor: Actor) -> None:
        """Upgrade the records of an older hub, after keeping a copy of them (REC-10).

        Nobody else may have the hub open (SHR-08).
        """
        with session.maintenance():
            version = self.version()
            source = self.home / "db" / version_name(version)
            target = self.home / "db" / version_name(version + 1)
            kept = self.home / "before-upgrade" / version_name(version)
            work = temp_name(self.local / version_name(version + 1))
            try:
                kept.parent.mkdir(exist_ok=True)
                shutil.copyfile(source, work)
                records.verify(work, old=True)
                if not kept.exists():
                    create_only(copy_to_temp(work, kept), kept)
                if sha256(kept) != sha256(work):
                    raise SharedError("Not upgraded: the copy of the old records is damaged.")
                records.upgrade(work, actor, version + 1, session.id)
                self._check(work, version + 1)
                session.require_edit()
                create_only(copy_to_temp(work, target), target)
                session.events.add("records upgraded", version=version + 1)
            except (OSError, records.StoreError) as exc:
                raise SharedError(f"The records were not upgraded: {exc}") from exc
            finally:
                _discard(work)

    @staticmethod
    def _check_schema(path: Path) -> None:
        """Refuse records of another hub version, also in a copy made earlier."""
        try:
            with records.read(path):
                pass
        except records.OutdatedError as exc:
            raise UpgradeNeededError(f"{str(exc).capitalize()}.") from None
        except records.StoreError as exc:
            raise SharedError(f"The records cannot be used: {exc}.") from None

    @classmethod
    def _check(cls, path: Path, version: int) -> None:
        cls._check_schema(path)
        try:
            records.verify(path)
            with records.read(path) as reader:
                found = reader.version()
        except records.StoreError as exc:
            raise SharedError(f"Version {version} of the records cannot be used: {exc}.") from None
        except sqlite3.Error as exc:
            raise SharedError(f"Version {version} of the records is damaged: {exc}.") from None
        if found != version:
            raise SharedError(f"Version {version} of the records holds version {found}.")

    @staticmethod
    def _prune(folder: Path, version: int, keep: int) -> None:
        for path in folder.glob("db-*"):
            match = _ANY_NAME.match(path.name)
            if match and int(match[1]) <= version - keep:
                with contextlib.suppress(OSError):  # still being read
                    path.unlink()

    @contextlib.contextmanager
    def read(self) -> Iterator[records.Reader]:
        """Read one version of the records; it does not change while open."""
        _, path = self.local_copy()
        with records.read(path) as reader:
            yield reader

    # -------------------------------------------------------------- saving

    def change(
        self,
        session: Session,
        actor: Actor,
        purpose: str,
        apply: Callable[[records.Writer], T],
    ) -> T:
        """Save a change: all of it, or nothing.

        ``apply`` gets a writer on the newest version. The edit lock is taken
        for this save if the session does not hold it.

        Raises
        ------
        SharedError
            If someone else is editing or saved first, or the drive is gone.
        ibifqa.store.records.StoreError
            If the records refuse the change.
        """
        try:
            with session.editing():
                blocker = read_lock(self.home, MAINTENANCE)
                if blocker and not blocker.stale and blocker.session != session.id:
                    raise SharedError(f"Maintenance is running: {blocker.describe()}.")
                return self._change(session, actor, purpose, apply)
        except SharedError:
            raise
        except OSError as exc:
            raise SharedError(f"Nothing was saved: {exc}") from exc

    def _change(
        self,
        session: Session,
        actor: Actor,
        purpose: str,
        apply: Callable[[records.Writer], T],
    ) -> T:
        base, path = self.local_copy()
        target = self.home / "db" / version_name(base + 1)
        work = temp_name(self.local / version_name(base + 1))
        shutil.copyfile(path, work)
        upload: Path | None = None
        try:
            with records.write(work, actor) as writer:
                before = writer.last_seq()
                result = apply(writer)
                changed = writer.last_seq() > before
                if changed:
                    writer.publish(base + 1, purpose, session.id)
            if not changed:
                return result
            self._check(work, base + 1)
            upload = copy_to_temp(work, target)
            if sha256(upload) != sha256(work):
                raise SharedError("Nothing was saved: the network drive changed the file.")
            session.require_edit()
            try:
                create_only(upload, target)
            except FileExistsError:
                raise ConflictError(
                    "Nothing was saved: someone else saved first. Look again and repeat."
                ) from None
            upload = None
            if not (target.parent / version_name(base)).exists() or not self._is_newest(target):
                # This computer slept through so many saves that the number it
                # just took had been used and removed as old.
                target.unlink(missing_ok=True)
                raise ConflictError("Nothing was saved: this computer was away for too long.")
            self._known = base + 1
            # From here on the change is saved; what follows is only tidying.
            with contextlib.suppress(OSError):
                work.replace(self.local / version_name(base + 1))
            self._prune(self.local, base + 1, keep=1)
            self._prune(self.home / "db", base + 1, keep=KEEP_VERSIONS)
            return result
        finally:
            _discard(work)
            if upload is not None:
                _discard(upload)

    def _is_newest(self, target: Path) -> bool:
        """Whether a file just published is the newest, or the next one was built on it.

        Someone may well save right after us. That is a conflict only if there
        is a gap between our file and theirs.
        """
        names = [m for p in target.parent.iterdir() if (m := _NAME.match(p.name))]
        numbers = {int(m[1]) for m in names}
        mine = _NAME.match(target.name)
        assert mine is not None
        later = range(int(mine[1]), max(numbers) + 1)
        return all(n in numbers for n in later)

    # ------------------------------------------------------------ evidence

    def evidence_path(self, digest: str, suffix: str) -> Path:
        """Return where a file with this SHA-256 is kept."""
        return self.home / "evidence" / digest[:2] / f"{digest}{suffix.lower()}"

    def add_evidence(self, source: Path) -> tuple[str, str]:
        """Store a file under its hash, once; return the hash and its path in the folder.

        The source is only read. A stored file is never replaced.
        """
        digest = sha256(source)
        target = self.evidence_path(digest, source.suffix)
        if not target.exists():
            tmp = copy_to_temp(source, target)
            try:
                if sha256(tmp) != digest:
                    raise SharedError(f"{source.name} changed while it was stored; try again.")
                with contextlib.suppress(FileExistsError):
                    create_only(tmp, target)
            finally:
                tmp.unlink(missing_ok=True)
        elif sha256(target) != digest:
            raise SharedError(f"The stored copy of {source.name} is damaged: {target.name}.")
        return digest, target.relative_to(self.home).as_posix()

    # -------------------------------------------------------------- drafts

    def save_draft(self, name: str, data: dict[str, object]) -> None:
        """Keep a started form on this computer (COL-09)."""
        atomic_write(self._draft(name), json.dumps(data, ensure_ascii=False).encode())

    def drafts(self) -> dict[str, dict[str, object]]:
        """Return this computer's drafts by name."""
        found = {}
        for path in sorted((self.local / "drafts").glob("*.json")):
            with contextlib.suppress(OSError, ValueError):
                found[path.stem] = json.loads(path.read_text("utf-8"))
        return found

    def drop_draft(self, name: str) -> None:
        """Remove a draft, after its record was saved."""
        self._draft(name).unlink(missing_ok=True)

    def _draft(self, name: str) -> Path:
        if not re.fullmatch(r"[\w.-]+", name):
            raise ValueError(f"not a draft name: {name!r}")
        return self.local / "drafts" / f"{name}.json"


__all__ = ["EDIT", "ConflictError", "DataFolder", "version_name"]
