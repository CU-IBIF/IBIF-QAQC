"""Snapshots on a different drive, and restoring them (REC-08, NFR-07).

A snapshot is a folder with the database, the configuration files, and a list
of every file's SHA-256. Evidence files never change, so they are kept once,
next to the snapshots, and only new ones are copied.
"""

from __future__ import annotations

import contextlib
import json
import shutil
import tempfile
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from ibifqa.shared.files import atomic_write, copy_to_temp, create_only, sha256
from ibifqa.shared.folder import MARKER, DataFolder, version_name
from ibifqa.shared.locks import SharedError
from ibifqa.store import records

MANIFEST = "manifest.json"
DATABASE = "hub.sqlite"
KEEP_DAILY = 30
"""Newest snapshots to keep; older ones are thinned to the last of each month."""


@dataclass(frozen=True)
class Snapshot:
    """A finished snapshot."""

    path: Path
    at: datetime
    version: int
    revisions: int


def same_drive(first: Path, second: Path) -> bool:
    """Whether two folders are on one drive, so that both would be lost together."""
    return first.resolve().stat().st_dev == second.resolve().stat().st_dev


def _verify(path: Path, *, old: bool = False) -> int:
    """Check a database on a drive through a local copy: SQLite refuses network addresses."""
    with tempfile.TemporaryDirectory() as local:
        copy = Path(local) / DATABASE
        shutil.copyfile(path, copy)
        return records.verify(copy, old=old)


def _root(folder: DataFolder, target: Path) -> Path:
    if not target.is_dir():
        raise SharedError(f"The snapshot folder {target} cannot be reached.")
    home, resolved = folder.home.resolve(), target.resolve()
    if resolved == home or home in resolved.parents:
        raise SharedError("The snapshot folder must be outside the data folder.")
    return target / f"ibifqa-{folder.id[:8]}"


def snapshots(folder: DataFolder, target: Path) -> list[Snapshot]:
    """Return the finished snapshots of this data folder, oldest first."""
    found = []
    for path in _root(folder, target).glob(f"*/{MANIFEST}"):
        with contextlib.suppress(OSError, ValueError, KeyError):
            data = json.loads(path.read_text("utf-8"))
            at = datetime.fromisoformat(data["at"])
            found.append(Snapshot(path.parent, at, int(data["version"]), int(data["revisions"])))
    return sorted(found, key=lambda s: (s.at, s.version))


def create(folder: DataFolder, target: Path, now: datetime | None = None) -> Snapshot:
    """Take a snapshot, check it by reading it back, and thin out old ones."""
    root = _root(folder, target)
    now = (now or datetime.now(UTC)).replace(microsecond=0)
    version, database = folder.local_copy()
    final = root / f"{now:%Y%m%d-%H%M%S}-v{version}"
    work = root / f".unfinished-{final.name}"
    if final.exists():
        raise SharedError(f"The snapshot {final.name} exists already.")
    shutil.rmtree(work, ignore_errors=True)
    try:
        work.mkdir(parents=True)
        shutil.copyfile(database, work / DATABASE)
        shutil.copyfile(folder.home / MARKER, work / MARKER)
        shutil.copytree(folder.home / "config", work / "config")
        revisions = _verify(work / DATABASE)
        files = {p.relative_to(work).as_posix(): sha256(p) for p in work.rglob("*") if p.is_file()}
        if files[DATABASE] != sha256(database):
            raise SharedError("The snapshot differs from the records.")
        evidence = _copy_evidence(folder.home / "evidence", root / "evidence")
        manifest: dict[str, Any] = {
            "at": now.isoformat(),
            "version": version,
            "revisions": revisions,
            "files": files,
            "evidence": evidence,
        }
        (work / MANIFEST).write_text(json.dumps(manifest, indent=1), "utf-8")
        work.rename(final)
    except (OSError, records.StoreError) as exc:
        raise SharedError(f"The snapshot could not be taken: {exc}") from exc
    finally:
        shutil.rmtree(work, ignore_errors=True)
    _thin(folder, target)
    return Snapshot(final, now, version, revisions)


def _copy_evidence(source: Path, target: Path) -> list[str]:
    """Copy new evidence files, checking each against its name; return all names."""
    names = []
    for path in sorted(source.glob("??/*")):
        if path.suffix == ".tmp":
            continue
        name = path.relative_to(source).as_posix()
        names.append(name)
        copy = target / name
        if copy.exists():
            continue
        tmp = copy_to_temp(path, copy)
        try:
            if sha256(tmp) != path.stem:
                raise SharedError(f"The evidence file {name} is damaged.")
            create_only(tmp, copy)
        finally:
            tmp.unlink(missing_ok=True)
    return names


def _thin(folder: DataFolder, target: Path) -> None:
    """Remove old snapshots except the last of each month. Evidence is never removed."""
    every = snapshots(folder, target)
    last_of_month = {f"{s.at:%Y-%m}": s.path for s in every}
    for old in every[:-KEEP_DAILY]:
        if old.path not in last_of_month.values():
            shutil.rmtree(old.path, ignore_errors=True)


def is_due(folder: DataFolder, target: Path, now: datetime | None = None) -> bool:
    """Whether there is no snapshot from the last 24 hours."""
    every = snapshots(folder, target)
    return not every or (now or datetime.now(UTC)) - every[-1].at > timedelta(hours=24)


def restore(snapshot: Path, home: Path) -> int:
    """Rebuild a data folder from a snapshot in a new, empty folder; return its version.

    Nothing is ever restored over existing data.
    """
    if not home.is_dir() or any(home.iterdir()):
        raise SharedError(f"{home} must be an existing, empty folder.")
    try:
        manifest = json.loads((snapshot / MANIFEST).read_text("utf-8"))
        for name, digest in manifest["files"].items():
            if sha256(snapshot / name) != digest:
                raise SharedError(f"{name} in the snapshot is damaged.")
        _verify(snapshot / DATABASE, old=True)
        version = int(manifest["version"])
        for name in ("db", "evidence", "inbox", "state"):
            (home / name).mkdir()
        shutil.copytree(snapshot / "config", home / "config")
        for name in manifest["evidence"]:
            source, copy = snapshot.parent / "evidence" / name, home / "evidence" / name
            copy.parent.mkdir(exist_ok=True)
            shutil.copyfile(source, copy)
            if sha256(copy) != copy.stem:
                raise SharedError(f"The evidence file {name} in the snapshot is damaged.")
        shutil.copyfile(snapshot / DATABASE, home / "db" / version_name(version))
        # Last, so that an interrupted restore is not taken for a data folder.
        atomic_write(home / MARKER, (snapshot / MARKER).read_bytes())
    except (OSError, ValueError, KeyError, records.StoreError) as exc:
        raise SharedError(f"The snapshot cannot be restored: {exc}") from exc
    return version
