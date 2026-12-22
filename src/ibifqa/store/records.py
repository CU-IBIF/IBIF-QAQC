"""Records as an append-only list of revisions (REC-01, REC-02, REC-10).

Nothing is updated or deleted: a correction adds a revision with a reason. The
database refuses anything else. Each revision also holds a hash that includes
the one before it, so a row changed or removed with another program is found.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import sqlite3
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ibifqa import __version__
from ibifqa.shared.identity import Actor, utc_now

SCHEMA_VERSION = 1
_COLUMNS = "seq, kind, id, revision, data, reason, person, account, computer, software, at"

_SCHEMA = f"""
CREATE TABLE revision (
    seq INTEGER PRIMARY KEY,
    kind TEXT NOT NULL CHECK (kind <> ''),
    id TEXT NOT NULL CHECK (id <> ''),
    revision INTEGER NOT NULL CHECK (revision >= 1),
    data TEXT NOT NULL CHECK (json_valid(data)),
    reason TEXT NOT NULL CHECK (revision = 1 OR trim(reason) <> ''),
    person TEXT NOT NULL CHECK (trim(person) <> ''),
    account TEXT NOT NULL CHECK (account <> ''),
    computer TEXT NOT NULL,
    software TEXT NOT NULL,
    at TEXT NOT NULL,
    previous_hash TEXT NOT NULL,
    hash TEXT NOT NULL UNIQUE,
    UNIQUE (kind, id, revision)
) STRICT;
CREATE TABLE publication (
    version INTEGER PRIMARY KEY,
    last_seq INTEGER NOT NULL,
    purpose TEXT NOT NULL,
    session TEXT NOT NULL,
    account TEXT NOT NULL,
    computer TEXT NOT NULL,
    at TEXT NOT NULL
) STRICT;
CREATE TRIGGER revision_order BEFORE INSERT ON revision
WHEN NEW.seq IS NOT (SELECT coalesce(max(seq), 0) + 1 FROM revision)
  OR NEW.revision IS NOT (SELECT coalesce(max(revision), 0) + 1 FROM revision
                          WHERE kind = NEW.kind AND id = NEW.id)
BEGIN SELECT raise(ABORT, 'revisions are added in order'); END;
CREATE TRIGGER publication_order BEFORE INSERT ON publication
WHEN NEW.version <= (SELECT coalesce(max(version), 0) FROM publication)
BEGIN SELECT raise(ABORT, 'publications are added in order'); END;
CREATE TRIGGER revision_no_update BEFORE UPDATE ON revision
BEGIN SELECT raise(ABORT, 'records are append-only'); END;
CREATE TRIGGER revision_no_delete BEFORE DELETE ON revision
BEGIN SELECT raise(ABORT, 'records are append-only'); END;
CREATE TRIGGER publication_no_update BEFORE UPDATE ON publication
BEGIN SELECT raise(ABORT, 'records are append-only'); END;
CREATE TRIGGER publication_no_delete BEFORE DELETE ON publication
BEGIN SELECT raise(ABORT, 'records are append-only'); END;
CREATE VIEW latest AS
SELECT {_COLUMNS}, hash FROM revision AS r
WHERE revision = (SELECT max(revision) FROM revision WHERE kind = r.kind AND id = r.id);
PRAGMA user_version = {SCHEMA_VERSION};
"""


UPGRADES: dict[int, str] = {}
"""SQL that brings a database from the version given by its key to the next one.

An upgrade may add tables, indexes, and views, but never change the columns the
hashes cover.
"""


class StoreError(RuntimeError):
    """The database cannot be used; the message says why."""


class OutdatedError(StoreError):
    """The database was written by an older hub and must be upgraded first."""


class ChangedError(StoreError):
    """The record was changed since it was shown."""


@dataclass(frozen=True)
class Record:
    """One revision of a record."""

    seq: int
    kind: str
    id: str
    revision: int
    data: dict[str, Any]
    reason: str
    person: str
    account: str
    computer: str
    software: str
    at: str
    hash: str


def _record(row: tuple[Any, ...]) -> Record:
    seq, kind, record_id, revision, data, *rest = row
    return Record(seq, kind, record_id, revision, json.loads(data), *rest)


def _hash(previous: str, values: tuple[Any, ...]) -> str:
    text = json.dumps([previous, *values], ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(text.encode()).hexdigest()


class Reader:
    """Read access to one version of the database.

    What was read is kept, because a page asks for the same records many times. The
    data of a record must therefore never be changed in place.
    """

    def __init__(self, connection: sqlite3.Connection) -> None:
        self._db = connection
        self._kept: dict[str, list[Record]] = {}
        self._sorted: dict[tuple[str, str], dict[Any, list[Record]]] = {}

    def get(self, kind: str, record_id: str) -> Record | None:
        """Return the latest revision of a record."""
        row = self._db.execute(
            f"SELECT {_COLUMNS}, hash FROM revision WHERE kind = ? AND id = ? "
            "ORDER BY revision DESC LIMIT 1",
            (kind, record_id),
        ).fetchone()
        return _record(row) if row else None

    def all(self, kind: str) -> list[Record]:
        """Return the latest revision of every record of a kind, in the order first added."""
        if kind not in self._kept:
            rows = self._db.execute(
                f"SELECT {_COLUMNS}, hash FROM latest AS l WHERE kind = ? ORDER BY "
                "(SELECT seq FROM revision WHERE kind = l.kind AND id = l.id AND revision = 1)",
                (kind,),
            )
            self._kept[kind] = [_record(row) for row in rows]
        return list(self._kept[kind])

    def of(self, kind: str, field: str, value: str) -> list[Record]:
        """Return the records of a kind whose field has a value, such as those of a task."""
        if (kind, field) not in self._sorted:
            index: dict[Any, list[Record]] = {}
            for record in self.all(kind):
                index.setdefault(record.data.get(field), []).append(record)
            self._sorted[kind, field] = index
        return list(self._sorted[kind, field].get(value, []))

    def history(self, kind: str | None = None, record_id: str | None = None) -> list[Record]:
        """Return revisions, oldest first: all, of a kind, or of one record."""
        rows = self._db.execute(
            f"SELECT {_COLUMNS}, hash FROM revision "
            "WHERE (?1 IS NULL OR kind = ?1) AND (?2 IS NULL OR id = ?2) ORDER BY seq",
            (kind, record_id),
        )
        return [_record(row) for row in rows]

    def last_seq(self) -> int:
        """Return the number of the newest revision."""
        return int(self._db.execute("SELECT coalesce(max(seq), 0) FROM revision").fetchone()[0])

    def version(self) -> int:
        """Return the version under which this database was published."""
        row = self._db.execute("SELECT coalesce(max(version), 0) FROM publication").fetchone()
        return int(row[0])

    def publications(self) -> list[dict[str, Any]]:
        """Return who published what, oldest first."""
        cursor = self._db.execute("SELECT * FROM publication ORDER BY version")
        names = [c[0] for c in cursor.description]
        return [dict(zip(names, row, strict=True)) for row in cursor]


class Writer(Reader):
    """Adds revisions in one transaction, as one person."""

    def __init__(self, connection: sqlite3.Connection, actor: Actor) -> None:
        super().__init__(connection)
        self.actor = actor

    def put(
        self, kind: str, record_id: str, data: dict[str, Any], *, base: int, reason: str = ""
    ) -> Record:
        """Add a revision, or return the existing one if nothing changed.

        Parameters
        ----------
        base
            The revision that was shown to the person; 0 for a new record.

        Raises
        ------
        ChangedError
            If someone changed the record since.
        """
        current = self.get(kind, record_id)
        revision = current.revision if current else 0
        if revision != base:
            what = "already exists" if base == 0 else "was changed by someone else"
            raise ChangedError(f"{kind} {record_id} {what}. Look at it again before saving.")
        if current is not None and current.data == data:
            return current
        if revision and not reason.strip():
            raise StoreError(f"{kind} {record_id}: a correction needs a reason")
        text = json.dumps(data, ensure_ascii=False, sort_keys=True, allow_nan=False)
        row = self._db.execute("SELECT hash FROM revision ORDER BY seq DESC LIMIT 1").fetchone()
        previous = row[0] if row else ""
        actor = self.actor
        values = (
            self.last_seq() + 1,
            kind,
            record_id,
            revision + 1,
            text,
            reason.strip(),
            actor.person,
            actor.account,
            actor.computer,
            __version__,
            utc_now(),
        )
        self._db.execute(
            f"INSERT INTO revision ({_COLUMNS}, previous_hash, hash) "
            f"VALUES ({', '.join('?' * 13)})",
            (*values, previous, _hash(previous, values)),
        )
        self._kept.pop(kind, None)
        self._sorted = {k: v for k, v in self._sorted.items() if k[0] != kind}
        found = self.get(kind, record_id)
        assert found is not None
        return found

    def publish(self, version: int, purpose: str, session: str) -> None:
        """Note under which version, by whom, and why this database is published."""
        self._db.execute(
            "INSERT INTO publication VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                version,
                self.last_seq(),
                purpose,
                session,
                self.actor.account,
                self.actor.computer,
                utc_now(),
            ),
        )


@contextlib.contextmanager
def _connect(target: str, *, uri: bool = False) -> Iterator[sqlite3.Connection]:
    connection = sqlite3.connect(target, uri=uri, isolation_level=None)
    try:
        yield connection
    except sqlite3.Error as exc:
        raise StoreError(f"the database refused the operation: {exc}") from exc
    finally:
        connection.close()


@contextlib.contextmanager
def read(path: Path) -> Iterator[Reader]:
    """Open a local database file for reading."""
    with _connect(f"{path.resolve().as_uri()}?mode=ro", uri=True) as connection:
        check_schema(connection)
        yield Reader(connection)


@contextlib.contextmanager
def write(path: Path, actor: Actor) -> Iterator[Writer]:
    """Open a local working copy; everything is kept or, after an error, nothing."""
    with _connect(str(path)) as connection:
        check_schema(connection)
        connection.execute("BEGIN IMMEDIATE")
        try:
            yield Writer(connection, actor)
        except BaseException:
            connection.execute("ROLLBACK")
            raise
        connection.execute("COMMIT")


def create(path: Path) -> None:
    """Create an empty database."""
    with _connect(str(path)) as connection:
        connection.executescript(_SCHEMA)


def check_schema(connection: sqlite3.Connection, *, old: bool = False) -> None:
    """Refuse a database this program does not know; ``old`` allows one it can upgrade."""
    found = connection.execute("PRAGMA user_version").fetchone()[0]
    if found > SCHEMA_VERSION:
        raise StoreError("the records were written by a newer hub; install that version")
    if 0 < found < SCHEMA_VERSION:
        if old:
            return
        raise OutdatedError("the records were written by an older hub and need an upgrade")
    if found != SCHEMA_VERSION:
        raise StoreError("this is not a hub database")


def upgrade(path: Path, actor: Actor, version: int, session: str) -> None:
    """Bring a working copy of an older database up to date and publish it (REC-10).

    If this fails the copy is unusable; the caller discards it.
    """
    with _connect(str(path)) as connection:
        check_schema(connection, old=True)
        found = connection.execute("PRAGMA user_version").fetchone()[0]
        for step in range(found, SCHEMA_VERSION):
            connection.executescript(UPGRADES[step])
            connection.execute(f"PRAGMA user_version = {step + 1}")
        purpose = f"upgrade from {found} to {SCHEMA_VERSION}"
        Writer(connection, actor).publish(version, purpose, session)


def verify(path: Path, *, old: bool = False) -> int:
    """Check a database file completely; return the number of revisions.

    Raises
    ------
    StoreError
        If the file is damaged, or a row was changed, added, or removed outside the hub.
    """
    with _connect(f"{path.resolve().as_uri()}?mode=ro", uri=True) as connection:
        check_schema(connection, old=old)
        if connection.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise StoreError("the database file is damaged")
        previous, count = "", 0
        # Closed even after an error: Windows does not let go of the file otherwise.
        with contextlib.closing(connection.cursor()) as rows:
            rows.execute(f"SELECT {_COLUMNS}, previous_hash, hash FROM revision ORDER BY seq")
            for row in rows:
                count += 1
                if row[0] != count or row[11] != previous or _hash(previous, row[:11]) != row[12]:
                    raise StoreError(f"revision {row[0]} was changed outside the hub")
                previous = row[12]
        last = connection.execute(
            "SELECT last_seq FROM publication ORDER BY version DESC LIMIT 1"
        ).fetchone()
        if last and last[0] != count:
            raise StoreError("revisions are missing at the end")
    return count
