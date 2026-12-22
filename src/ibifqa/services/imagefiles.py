"""Naming and filing the microscope's image files (COL-05, COL-16, COL-17).

The name pattern is the one already used at the instruments::

    Q01-08-PAIR-980-20261207-01-SR.czi
    task   code asset date   no note

The task ID alone is enough: test and instrument come from the schedule, so a
name with parts missing, in another order, or with the day and month swapped
can still be put right. A person sees every new name before a file is moved.
"""

from __future__ import annotations

import contextlib
import os
import re
import time
from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import date, datetime
from pathlib import Path, PurePosixPath
from typing import Any

from ibifqa.photos.catalogue import Catalogue
from ibifqa.services.schedule import RuleError
from ibifqa.shared.files import create_only, sha256
from ibifqa.store.records import Reader, Record, Writer

KIND = "image_file"
STILL_WRITING_SECONDS = 120
"""A file changed more recently than this may still be being written."""

FAR_DAYS = 7
"""A date in a name this far from the file's own date is pointed out."""

_TASK = re.compile(r"^([A-Z]+\d*-\d+(?:R\d+)?)(?![A-Z0-9])", re.IGNORECASE)
"""A task ID; a repeat adds ``R1``, ``R2``, and so on."""

_MODES = frozenset({"nsparc", "airyscan"})
"""Words that name an instrument and also a mode; they are kept in the note."""

_SKIP = frozenset({".tmp", ".part", ".partial", ".ini", ".db", ".lnk", ".lock"})
_RESERVED = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


@dataclass(frozen=True)
class Found:
    """A file, or a folder of files, that is not filed yet."""

    path: Path
    modified: datetime
    size: int
    is_folder: bool
    task: str | None
    """Task ID in the name, whether or not the schedule has it."""
    day: date
    """Day of the image: from the name if that makes sense, else from the file."""
    number: int | None
    note: str
    remarks: tuple[str, ...]


@dataclass(frozen=True)
class Proposal:
    """Where one file would go."""

    found: Found
    task: str | None
    target: PurePosixPath | None
    """Path below the image folder; None if it cannot be filed yet."""
    problem: str = ""


@dataclass
class Moved:
    """Files that were moved, so that they can be moved back."""

    pairs: list[tuple[Path, Path]] = field(default_factory=list)


def _read_date(text: str, modified: date) -> tuple[date, str]:
    """Return the day an 8-digit text means, and a remark if it was not plain.

    ``20262112`` can only be 21 December. ``20261112`` can be either; the
    file's own date decides.
    """
    readings: dict[str, date] = {}
    for name, pattern in (("plain", "%Y%m%d"), ("swapped", "%Y%d%m")):
        with contextlib.suppress(ValueError):
            readings[name] = datetime.strptime(text, pattern).date()
    if not readings:
        return modified, f"{text} is not a date; the file's own date is used"
    # Plain wins unless the swapped reading is the file's own day and plain is far from it.
    if "plain" in readings and not (
        "swapped" in readings
        and abs((readings["swapped"] - modified).days) <= 1
        and abs((readings["plain"] - modified).days) > FAR_DAYS
    ):
        day = readings["plain"]
        far = abs((day - modified).days) > FAR_DAYS
        return day, f"the file itself is from {modified}" if far else ""
    return readings["swapped"], f"{text} has day and month swapped"


def parse(
    path: Path, modified: datetime, size: int, words: Collection[str], codes: Collection[str]
) -> Found:
    """Read what a name says; ``words`` name instruments and ``codes`` tests."""
    is_folder = path.is_dir()
    stem = path.name if is_folder else path.stem
    match = _TASK.match(stem)
    remarks: list[str] = []
    note: list[str] = []
    day, number = modified.date(), None
    dated = False
    rest = stem[match.end() :] if match else stem
    tokens = [t for t in re.split(r"[\s_-]+", rest) if t]
    for i, token in enumerate(tokens):
        low = token.lower()
        if not dated and re.fullmatch(r"\d{8}", token):
            day, remark = _read_date(token, modified.date())
            remarks += [remark] if remark else []
            dated = True
        elif dated and number is None and not note and re.fullmatch(r"\d{1,3}", token):
            number = int(token)
        elif (not dated and token.upper() in codes and i == 0) or (
            not dated and low in words and low not in _MODES
        ):
            continue
        else:
            note.append(token)
    if match and not dated:
        remarks.append("no date in the name; the file's own date is used")
    return Found(
        path,
        modified,
        size,
        is_folder,
        match[1].upper() if match else None,
        day,
        number,
        clean_note(" ".join(note)),
        tuple(remarks),
    )


def clean_note(text: str) -> str:
    """Return a note as it can stand in a file name."""
    return "-".join(re.split(r"[\s_-]+", _RESERVED.sub(" ", text).strip(" .-_"))).strip(".-")


def task_in_name(name: str) -> str | None:
    """Return the task ID a file name starts with, whether or not there is such a task."""
    match = _TASK.match(name)
    return match[1].upper() if match else None


def _files(path: Path) -> list[Path]:
    """Return the files of an entry: itself, or everything in a folder."""
    return sorted(p for p in path.rglob("*") if p.is_file()) if path.is_dir() else [path]


def scan(folder: Path, catalogue: Catalogue, codes: Collection[str]) -> list[Found]:
    """Read the names in the top level of the image folder; filed ones lie deeper."""
    words = {w for a in catalogue.assets.values() for w in (*a.words, a.id.lower())}
    shelves = {a.upper() for a in catalogue.assets}
    found = []
    try:
        entries = sorted(folder.iterdir(), key=lambda p: p.name.lower())
        for path in entries:
            if path.name.startswith((".", "~$")) or path.suffix.lower() in _SKIP:
                continue
            if path.is_dir() and (path.name.upper() in shelves or not _TASK.match(path.name)):
                continue
            states = [p.stat() for p in _files(path)]
            if not states:
                continue
            modified = datetime.fromtimestamp(max(s.st_mtime for s in states))
            size = sum(s.st_size for s in states)
            found.append(parse(path, modified, size, words, codes))
    except OSError as exc:
        raise RuleError(f"The image folder cannot be read: {exc.strerror or exc}") from None
    return found


def visit_name(task: Record, day: date) -> str:
    """Return the start of every name of one visit, e.g. ``Q01-08-PAIR-980-20261207``."""
    return f"{task.id}-{task.data['code']}-{task.data['asset']}-{day:%Y%m%d}"


def propose(
    found: Sequence[Found], tasks: Mapping[str, Record], root: Path, *, now: float | None = None
) -> list[Proposal]:
    """Return the new name of each file; numbers follow the order the files were made."""
    now = time.time() if now is None else now
    results: dict[int, Proposal] = {}
    used: dict[PurePosixPath, set[int]] = {}
    targets: set[str] = set()
    # Names that already have a number keep it, so they go first.
    order = sorted(
        range(len(found)), key=lambda i: (found[i].number is None, found[i].modified, i)
    )
    for i in order:
        item = found[i]
        task = tasks.get(item.task or "")
        if task is None:
            text = f"the schedule has no task {item.task}" if item.task else "choose the task"
            results[i] = Proposal(item, None, None, text)
            continue
        if abs(now - item.modified.timestamp()) < STILL_WRITING_SECONDS:
            text = "changed a moment ago; it may still be being written"
            results[i] = Proposal(item, task.id, None, text)
            continue
        visit = visit_name(task, item.day)
        shelf = PurePosixPath(str(task.data["asset"])) / visit
        numbers = used.setdefault(shelf, _numbers(root / shelf, visit))
        if item.is_folder:
            target = shelf / (item.note or "files")
        else:
            number = item.number or next(n for n in range(1, 1000) if n not in numbers)
            numbers.add(number)
            note = f"-{item.note}" if item.note else ""
            target = shelf / f"{visit}-{number:02d}{note}{item.path.suffix.lower()}"
        if str(target).lower() in targets or (root / target).exists():
            text = f"{target.name} is taken; change the note"
            results[i] = Proposal(item, task.id, None, text)
            continue
        targets.add(str(target).lower())
        results[i] = Proposal(item, task.id, target)
    return [results[i] for i in range(len(found))]


def _numbers(folder: Path, visit: str) -> set[int]:
    if not folder.is_dir():
        return set()
    pattern = re.compile(re.escape(visit) + r"-(\d+)", re.IGNORECASE)
    return {int(m[1]) for p in folder.iterdir() if (m := pattern.match(p.name))}


def fingerprint(
    proposals: Sequence[Proposal], progress: Callable[[int], None] = lambda _: None
) -> dict[Path, tuple[int, str]]:
    """Return size and SHA-256 of every file, telling ``progress`` the bytes done.

    Raises
    ------
    RuleError
        If a file cannot be read, or changed while it was read.
    """
    result = {}
    done = 0
    for proposal in proposals:
        for path in _files(proposal.found.path):
            try:
                before = path.stat()
                digest = sha256(path)
                after = path.stat()
            except OSError as exc:
                raise RuleError(f"{path.name} cannot be read: {exc.strerror or exc}") from None
            if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
                raise RuleError(f"{path.name} is still being written.")
            result[path] = (after.st_size, digest)
            done += after.st_size
            progress(done)
    return result


def move(proposals: Sequence[Proposal], root: Path) -> Moved:
    """Give every file its new name, or none of them.

    Files are renamed on the same drive, so their content is not touched, and
    never onto an existing name.
    """
    moved = Moved()
    for proposal in proposals:
        if proposal.target is None:
            raise RuleError(f"{proposal.found.path.name}: {proposal.problem}")
        source, target = proposal.found.path, root / proposal.target
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            _rename(source, target)
        except OSError as exc:
            stuck = move_back(moved)
            why = "that name is taken" if isinstance(exc, FileExistsError) else exc.strerror
            text = f"{source.name} cannot be moved ({why or exc}). Is it open in a program?"
            if stuck:
                text += f" These could not be moved back: {', '.join(stuck)}."
            raise RuleError(text) from None
        moved.pairs.append((source, target))
    return moved


def _rename(source: Path, target: Path) -> None:
    if source.is_dir():
        if target.exists():
            raise FileExistsError(str(target))
        os.rename(source, target)
    else:
        create_only(source, target)


def move_back(moved: Moved) -> list[str]:
    """Undo a move; return the names that could not be moved back."""
    stuck = []
    for source, target in reversed(moved.pairs):
        try:
            _rename(target, source)
        except OSError:
            stuck.append(target.name)
        else:
            with contextlib.suppress(OSError):
                target.parent.rmdir()  # only if this left it empty
    moved.pairs.clear()
    return stuck


def register(
    writer: Writer, proposals: Sequence[Proposal], prints: Mapping[Path, tuple[int, str]]
) -> list[Record]:
    """Record every filed file with its old name, size, and hash (COL-05)."""
    records = []
    for proposal in proposals:
        found, target = proposal.found, proposal.target
        if target is None or proposal.task is None:
            raise RuleError(f"{found.path.name}: {proposal.problem}")
        for path in _files_of(found.path, prints):
            size, digest = prints[path]
            inside = path.relative_to(found.path).as_posix() if found.is_folder else ""
            stored = str(target / inside) if inside else str(target)
            data: dict[str, Any] = {
                "task": proposal.task,
                "path": stored,
                "received_name": f"{found.path.name}/{inside}" if inside else found.path.name,
                "date": found.day.isoformat(),
                "modified": found.modified.isoformat(timespec="seconds"),
                "size": size,
                "sha256": digest,
            }
            old = writer.get(KIND, stored)
            base = old.revision if old else 0
            records.append(writer.put(KIND, stored, data, base=base, reason="filed"))
    return records


def _files_of(path: Path, prints: Mapping[Path, tuple[int, str]]) -> list[Path]:
    """Return an entry's files from the hashes; the files themselves have moved."""
    return [p for p in prints if p == path or path in p.parents]


def of_task(reader: Reader, task_id: str) -> list[Record]:
    """Return the filed image files of a task."""
    return [r for r in reader.all(KIND) if r.data["task"] == task_id]


def with_choice(found: Found, task: str | None, note: str) -> Found:
    """Return an entry with the task and note a person gave."""
    return replace(found, task=task or None, note=clean_note(note))


def strays(
    root: Path, catalogue: Catalogue, reader: Reader, tasks: Mapping[str, Record]
) -> list[Proposal]:
    """Return files in the filed folders that no record names."""
    known = {str(r.data["path"]).lower() for r in reader.all(KIND)}
    found = []
    try:
        shelves = [p for p in root.iterdir() if p.is_dir() and p.name in catalogue.assets]
        for visit in (v for shelf in shelves for v in shelf.iterdir() if v.is_dir()):
            match = _TASK.match(visit.name)
            task = tasks.get(match[1].upper()) if match else None
            if task is None:
                continue
            for path in _files(visit):
                target = PurePosixPath(path.relative_to(root).as_posix())
                if str(target).lower() in known or path.suffix.lower() in _SKIP:
                    continue
                state = path.stat()
                modified = datetime.fromtimestamp(state.st_mtime)
                day = parse(visit, modified, 0, (), ()).day
                item = Found(path, modified, state.st_size, False, task.id, day, None, "", ())
                found.append(Proposal(item, task.id, target))
    except OSError as exc:
        raise RuleError(f"The image folder cannot be read: {exc.strerror or exc}") from None
    return found
