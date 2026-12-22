"""Suggesting what a photo shows, for a person to confirm (COL-11, COL-12).

A suggestion is confident only when the photo carries exactly one known label,
or its file name plainly names one inspection point, and nothing contradicts
it. Everything else is unidentified, with the possibilities listed. The time
taken picks between due tasks but never identifies a photo on its own. Nothing
here files a photo.
"""

from __future__ import annotations

import re
from collections.abc import Collection, Sequence
from dataclasses import dataclass
from datetime import date

from ibifqa.photos.catalogue import FACILITY, Catalogue, Point
from ibifqa.photos.inbox import Photo
from ibifqa.photos.labels import parse_payload

TASK_WINDOW_DAYS = 3
"""A task is suggested when its due date is at most this far from the day of the photo."""

_TASK_ID = re.compile(r"(?<![A-Z0-9])[A-Z]+\d*-\d+(?!\d)")
# Names that cameras, phones, and mail programs give. Their numbers mean nothing:
# IMG_980.jpg is not the LSM 980.
_MACHINE_NAMES = re.compile(
    r"""[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}
      | (?<![a-z])(?:img|image|dsc|dscn|dscf|pxl|photo|picture|screenshot|attachment)
        (?:[ _-]*\d+)+
      | \d{4}[-_.]?\d{2}[-_.]?\d{2}(?:[ _t.-]*(?:at\ )?\d{2}[-_.:]?\d{2}(?:[-_.:]?\d{2,5})?)?
      | \(\d+\)""",
    re.IGNORECASE | re.VERBOSE,
)


@dataclass(frozen=True)
class DueTask:
    """A scheduled task that needs photos of some inspection points."""

    id: str
    due: date
    points: frozenset[str]


@dataclass(frozen=True)
class Suggestion:
    """What a photo probably shows, and why."""

    point: str | None
    """The inspection point, only when confident; None means unidentified."""
    task: str | None
    possible: tuple[str, ...]
    """Points to offer when unidentified; empty when nothing is known."""
    reasons: tuple[str, ...]

    @property
    def identified(self) -> bool:
        """Whether there is a confident suggestion."""
        return self.point is not None


def name_words(file_name: str) -> frozenset[str]:
    """Return the meaningful words of a file name, in lower case."""
    stem = file_name.rsplit(".", 1)[0]
    return frozenset(re.findall(r"[a-z0-9]+", _MACHINE_NAMES.sub(" ", stem).lower()))


def points_from_name(catalogue: Catalogue, file_name: str) -> tuple[str, ...]:
    """Return the points a file name can mean; one when it is plain.

    The name must give the item, or only the instrument (then all its points are
    possible). An item without an instrument means the facility's own, if it has one.
    """
    words = name_words(file_name)
    upper = file_name.upper()
    exact = [p for p in catalogue.points if re.search(rf"(?<![A-Z0-9]){p}(?![A-Z0-9])", upper)]
    if exact:
        return tuple(exact)
    assets = {a.id for a in catalogue.assets.values() if a.words & words}
    items = [p for p in catalogue.points.values() if p.words & words]

    def ids(points: Collection[Point]) -> tuple[str, ...]:
        return tuple(p.id for p in points)

    if assets and items:
        # "980 co2": the instrument's CO2, not the facility's. No match is a contradiction.
        matching = [p for p in items if p.asset in assets]
        return ids(matching or items)
    if items:
        return ids([p for p in items if p.asset == FACILITY] or items)
    return ids([p for p in catalogue.points.values() if p.asset in assets])


def _name_is_plain(catalogue: Catalogue, file_name: str, found: Sequence[str]) -> bool:
    """Whether a name means one point without a contradicting instrument."""
    if len(found) != 1:
        return False
    if found[0] in file_name.upper():
        return True
    words = name_words(file_name)
    named = {a.id for a in catalogue.assets.values() if a.words & words}
    return named <= {catalogue.points[found[0]].asset}


def _task_for(point: str, photo: Photo, tasks: Sequence[DueTask]) -> tuple[str | None, str]:
    """Return the task for an identified photo, and the reason."""
    wanting = [t for t in tasks if point in t.points]
    named = {m for m in _TASK_ID.findall(photo.name.upper())}
    for task in wanting:
        if task.id in named:
            return task.id, f"task {task.id} is in the file name"
    if photo.taken is None:
        return None, "no task suggested: the photo has no time taken"
    day = photo.taken.date()
    near = [(abs((t.due - day).days), t) for t in wanting]
    near = [pair for pair in near if pair[0] <= TASK_WINDOW_DAYS]
    if not near:
        return None, f"no task for this item is due within {TASK_WINDOW_DAYS} days of {day}"
    closest = min(distance for distance, _ in near)
    best = [t for distance, t in near if distance == closest]
    if len(best) > 1:
        return None, "several tasks fit equally: " + ", ".join(sorted(t.id for t in best))
    return best[0].id, f"taken {day}, task {best[0].id} due {best[0].due}"


def suggest(photo: Photo, catalogue: Catalogue, tasks: Sequence[DueTask] = ()) -> Suggestion:
    """Suggest the inspection point and task of one photo."""
    reasons: list[str] = []
    labels = {p for p in map(parse_payload, photo.codes) if p is not None}
    known = sorted(labels & catalogue.points.keys())
    unknown = sorted(labels - catalogue.points.keys())
    named = points_from_name(catalogue, photo.name)
    plain = _name_is_plain(catalogue, photo.name, named)
    point: str | None = None
    possible: tuple[str, ...] = ()

    if unknown:
        reasons.append("label not in the list of inspection points: " + ", ".join(unknown))
    if len(known) > 1:
        reasons.append("several labels in the picture: " + ", ".join(known))
        possible = tuple(known)
    elif known and unknown:
        possible = tuple(known)
    elif known:
        reasons.append(f"label {known[0]} in the picture")
        if named and known[0] not in named:
            reasons.append("the file name says something else: " + ", ".join(named))
            possible = (known[0], *named)
        else:
            point = known[0]
    elif named:
        reasons.append(
            "file name matches " + (", ".join(named) if len(named) <= 3 else f"{len(named)} items")
        )
        if plain and not unknown:
            point = named[0]
        else:
            possible = named
    if not reasons:
        reasons.append("no label in the picture and nothing useful in the file name")

    if point is not None:
        task, why = _task_for(point, photo, tasks)
        return Suggestion(point, task, (), (*reasons, why) if tasks else tuple(reasons))
    if not possible and photo.taken is not None:
        day = photo.taken.date()
        due = {p for t in tasks if t.due == day for p in t.points}
        if due:
            possible = tuple(sorted(due))
            reasons.append(f"items due on {day}")
    return Suggestion(None, None, possible, tuple(reasons))
