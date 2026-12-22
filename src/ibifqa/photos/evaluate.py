"""Checking suggestions against a person's answers, offline (NFR-02, HV-12).

Runs on the computer that holds the photos. The summary holds only counts, so
it can be shared without sharing photos, file names, or places.
"""

from __future__ import annotations

import csv
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

from ibifqa.photos.catalogue import FACILITY, Catalogue
from ibifqa.photos.engraving import read_barrel
from ibifqa.photos.identify import suggest
from ibifqa.photos.inbox import Photo, Unreadable, scan


@dataclass
class Evaluation:
    """Counts per group (``barrel`` text read, or ``other``) and outcome."""

    counts: Counter[tuple[str, str]] = field(default_factory=Counter)
    warnings: int = 0
    unreadable: int = 0
    unanswered: int = 0
    missing: int = 0
    details: list[str] = field(default_factory=list)
    """One line per photo that needs a look; names files, so not for sharing."""

    def lines(self) -> list[str]:
        """Return the summary as text."""
        out = [f"{'':10}{'photos':>8}{'right':>8}{'wrong':>8}{'unidentified':>14}"]
        for group in ("barrel", "other"):
            right, wrong, none = (
                self.counts[group, k] for k in ("right", "wrong", "unidentified")
            )
            out.append(f"{group:10}{right + wrong + none:>8}{right:>8}{wrong:>8}{none:>14}")
        out.append(
            f"with a warning: {self.warnings}; unreadable: {self.unreadable}; "
            f"without an answer: {self.unanswered}; answers without a photo: {self.missing}"
        )
        return out


def read_answers(path: Path, catalogue: Catalogue) -> dict[str, str]:
    """Read ``file,point`` rows; an empty point means the photo shows no known item."""
    answers: dict[str, str] = {}
    with path.open(newline="", encoding="utf-8-sig") as handle:
        for number, row in enumerate(csv.DictReader(handle), start=2):
            name, point = (row.get("file") or "").strip(), (row.get("point") or "").strip()
            if not name or "point" not in row:
                raise ValueError(f"{path.name}, line {number}: needs file and point")
            if point and point not in catalogue.points:
                raise ValueError(f"{path.name}, line {number}: unknown point {point}")
            if name in answers:
                raise ValueError(f"{path.name}, line {number}: {name} is listed twice")
            answers[name] = point
    return answers


def evaluate(folder: Path, answers: dict[str, str], catalogue: Catalogue) -> Evaluation:
    """Compare the suggestion for each photo in a folder with the answers."""
    result = Evaluation()
    unseen = set(answers)
    for entry in scan(folder):
        if entry.path == folder / "answers.csv":
            continue
        unseen.discard(entry.path.name)
        if isinstance(entry, Unreadable):
            result.unreadable += 1
            result.details.append(f"unreadable: {entry.path.name}: {entry.reason}")
        elif entry.name not in answers:
            result.unanswered += 1
        else:
            _count(result, entry, answers[entry.name], catalogue)
    result.missing = len(unseen)
    return result


def _count(result: Evaluation, photo: Photo, answer: str, catalogue: Catalogue) -> None:
    # On the page a person chooses the microscope, so it is given here too.
    point = catalogue.points.get(answer)
    asset = point.asset if point is not None and point.asset != FACILITY else None
    found = suggest(photo, catalogue, asset=asset)
    outcome = (
        "unidentified" if found.point is None else "right" if found.point == answer else "wrong"
    )
    result.counts["barrel" if read_barrel(photo.texts) else "other", outcome] += 1
    result.warnings += bool(photo.warnings)
    if outcome != "right":
        result.details.append(
            f"{outcome}: {photo.name}: answer {answer or '-'}, suggested {found.point or '-'}"
        )
