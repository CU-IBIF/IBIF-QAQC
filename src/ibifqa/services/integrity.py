"""Checking that stored files are still there and unchanged (REC-09)."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from ibifqa.services.people import setting
from ibifqa.shared.files import sha256
from ibifqa.shared.folder import DataFolder
from ibifqa.store import records
from ibifqa.store.records import Reader, Record, Writer

KIND = "file_check"
REMIND_DAYS = 30


@dataclass(frozen=True)
class Stored:
    """A file that a record relies on."""

    record: str
    path: Path
    sha256: str


def listed(reader: Reader, home: Path) -> list[Stored]:
    """Return every file the records rely on: photos, reports, and image files."""
    found = [
        Stored(f"photo {p.id[:8]}", home / p.data["stored"], p.id) for p in reader.all("photo")
    ]
    for report in reader.history("report"):
        name = f"report {report.id} revision {report.revision}"
        for kind in ("pdf", "html"):
            place, digest = report.data[kind], report.data[f"{kind}_sha256"]
            found.append(Stored(f"{name} ({kind})", home / place, digest))
    root = Path(str(setting(reader, "image_folder", "") or "."))
    for file in reader.all("image_file"):
        digest = str(file.data.get("sha256") or "")
        path = Path(file.data["path"])
        if digest:
            found.append(
                Stored(f"image {file.id}", path if path.is_absolute() else root / path, digest)
            )
    return found


def check(
    folder: DataFolder, reader: Reader, progress: Callable[[float], Any] = lambda _: None
) -> tuple[int, list[str]]:
    """Read every file again and compare; return how many, and what is wrong."""
    problems = []
    try:
        records.verify(folder.local_copy()[1])
    except records.StoreError as exc:
        problems.append(f"The records: {exc}")
    files = listed(reader, folder.home)
    for number, stored in enumerate(files, start=1):
        try:
            if sha256(stored.path) != stored.sha256:
                problems.append(f"{stored.record}: changed since it was stored ({stored.path})")
        except FileNotFoundError:
            problems.append(f"{stored.record}: missing ({stored.path})")
        except OSError as exc:
            problems.append(f"{stored.record}: cannot be read ({exc.strerror})")
        progress(number / len(files))
    return len(files), problems


def save(writer: Writer, checked: int, problems: list[str], today: date) -> Record:
    """Record a check."""
    key = f"CHECK-{today.isoformat()}"
    data = {"day": today.isoformat(), "checked": checked, "problems": problems}
    old = writer.get(KIND, key)
    return writer.put(KIND, key, data, base=old.revision if old else 0, reason="checked")


def last_check(reader: Reader) -> Record | None:
    """Return the newest check."""
    return max(reader.all(KIND), key=lambda r: str(r.data["day"]), default=None)


def reminder(reader: Reader, today: date) -> str | None:
    """Return a line if files were not checked for longer than 30 days, or were wrong."""
    last = last_check(reader)
    if last is not None and last.data["problems"]:
        count = len(last.data["problems"])
        return f"{count} stored files were missing or changed on {last.data['day']}"
    kinds = ("photo", "image_file", "report")
    if last is None:
        first = min((r.at[:10] for k in kinds for r in reader.all(k)), default="")
        if first and date.fromisoformat(first) < today - timedelta(days=REMIND_DAYS):
            return "Stored files were never checked (Data, Check files)"
        return None
    if date.fromisoformat(last.data["day"]) < today - timedelta(days=REMIND_DAYS):
        return f"Stored files were last checked on {last.data['day']} (Data, Check files)"
    return None
