"""Where the data folder is, changeable while the hub runs (SHR-01, SHR-10).

Each computer remembers the folder. When the data moves, a note stays in the
old folder, and the other computers follow it the next time they open the hub.
"""

from __future__ import annotations

import json
import os
import shutil
import sys
import uuid
from pathlib import Path

from ibifqa.shared.files import atomic_write, sha256
from ibifqa.shared.folder import MARKER, DataFolder, version_name
from ibifqa.shared.identity import account_name, computer_name, utc_now
from ibifqa.shared.locks import Session, SharedError

MOVED = "moved.json"


def local_root() -> Path:
    """Return this computer's folder for settings, copies, and drafts."""
    if override := os.environ.get("IBIFQA_LOCAL"):
        return Path(override)
    if sys.platform == "win32":
        return Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData/Local")) / "ibifqa"
    return Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local/share")) / "ibifqa"


def remembered(local: Path) -> Path | None:
    """Return the data folder this computer uses, or None if none was chosen."""
    try:
        return Path(json.loads((local / "home.json").read_text("utf-8"))["home"])
    except (OSError, ValueError, KeyError):
        return None


def remember(local: Path, home: Path) -> None:
    """Use this data folder on this computer from now on."""
    atomic_write(local / "home.json", json.dumps({"home": str(home)}).encode())


def open_home(local: Path) -> DataFolder | None:
    """Open this computer's data folder, following notes left by moves."""
    home = remembered(local)
    if home is None:
        return None
    seen = {home}
    while (home / MOVED).exists():
        home = Path(json.loads((home / MOVED).read_text("utf-8"))["to"])
        if home in seen:
            raise SharedError("The notes about the moved data folder form a loop.")
        seen.add(home)
    folder = DataFolder(home, local)
    if len(seen) > 1:
        remember(local, home)
    return folder


def check_writable(folder: Path) -> None:
    """Check that a folder can be reached and written to."""
    if not folder.is_dir():
        raise SharedError(f"{folder} cannot be reached. Check the path and the network drive.")
    probe = folder / f".write-test-{uuid.uuid4().hex[:8]}.tmp"
    try:
        probe.write_bytes(b"test")
        probe.unlink()
    except OSError as exc:
        raise SharedError(f"{folder} cannot be written to: {exc}") from None


def move_home(current: DataFolder, target: Path, session: Session) -> DataFolder:
    """Copy the data to a new, empty folder and switch to it.

    The old folder is left complete, as a copy, with a note that sends everyone
    to the new one. Nobody else may have the hub open.
    """
    check_writable(target)
    old, new = current.home.resolve(), target.resolve()
    if new == old or old in new.parents or new in old.parents:
        raise SharedError("Choose a folder outside the current data folder.")
    if any(target.iterdir()):
        raise SharedError(f"{target} is not empty.")
    with session.maintenance():
        version, _ = current.local_copy()
        names = ["evidence", "inbox", "config", "state/events", "before-upgrade"]
        try:
            for name in ("db", "state", "evidence", "inbox", "config"):
                (target / name).mkdir()
            database = f"db/{version_name(version)}"
            sources = [current.home / database]
            for name in names:
                sources += [p for p in (current.home / name).rglob("*") if p.is_file()]
            for source in sources:
                copy = target / source.relative_to(current.home)
                copy.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(source, copy)
                if sha256(copy) != sha256(source):
                    raise SharedError(f"{source.name} was not copied correctly.")
            atomic_write(target / MARKER, (current.home / MARKER).read_bytes())
            moved = DataFolder(target, current.local.parent)
            moved.local_copy()
            note = {
                "to": str(target),
                "at": utc_now(),
                "account": account_name(),
                "computer": computer_name(),
            }
            session.events.add("data folder moved", to=str(target))
            atomic_write(current.home / MOVED, json.dumps(note).encode())
        except OSError as exc:
            raise SharedError(f"The data was not moved: {exc}") from exc
    remember(current.local.parent, target)
    return moved
