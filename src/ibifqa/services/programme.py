"""The programme of a facility: its tests, photo points, and weekly minutes (SCH-11).

Nothing about a facility is fixed in the program. The files in ``config`` are what a
new programme starts with; ``config/example`` is one facility's. What is set in the hub
is kept as records, with their history, and goes before both.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import yaml

from ibifqa import config
from ibifqa.photos.catalogue import FACILITY, OBJECTIVE_WORDS, Asset, Catalogue, Point
from ibifqa.photos.catalogue import load_catalogue as read_catalogue
from ibifqa.services import people, schedule, signing
from ibifqa.services.collect import CO2_ERROR, CO2_REFERENCE, Forms, load_forms
from ibifqa.services.objectives import with_objectives
from ibifqa.services.schedule import RuleError
from ibifqa.store.records import Reader, Record, Writer

Row = dict[str, Any]

TEST, POINT = "test", "point"
START = "starting_point"
GENERAL, IBIF = "general", "ibif"
STARTS = {GENERAL: "A general programme", IBIF: "The IBIF programme, as an example"}

TIERS = ("A", "B", "C", "D")
DAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
BEADS, FIBRES, LASERS = "PSFWidget", "MicrotubuleWidget", "PowerWidget"
TOOLS = (BEADS, FIBRES, LASERS)

SERVICE = ("MFG", "PRE", "POST")
"""Service visits and the checks around them; the Service page looks after these."""
RESERVED = frozenset({*SERVICE, "VALID"})

_CHECKS = frozenset({"FAST", "PSF", "PAIR", "MONTH", "OBJ", "SUP", "CO2"})
_TOOLS = {"FAST": BEADS, "PSF": BEADS, "PAIR": FIBRES, "MONTH": LASERS}
_DESTINATIONS = {BEADS: "PSF index", FIBRES: "BPAE pairs", LASERS: "Measurements"}

_CODE = re.compile(r"[A-Z][A-Z0-9]{1,11}")
_POINT = re.compile(r"[A-Z0-9]+(-[A-Z0-9]+)+")
_READING = re.compile(r"(?P<name>[^()]+?)\s*\((?P<unit>[^()]+)\)")


# -------------------------------------------------------------- where it starts


def starting_point(reader: Reader) -> str:
    """Return what the programme started from.

    Unless someone chose, a schedule that came from the workbook means its programme.
    """
    chosen = people.setting(reader, START)
    if chosen in STARTS:
        return str(chosen)
    made_here = ("generated", "by_hand", "reminder")
    imported = any(not any(t.data.get(k) for k in made_here) for t in reader.all("task"))
    return IBIF if imported else GENERAL


def set_starting_point(writer: Writer, chosen: str) -> Record:
    """Choose what the programme starts from; what was set in the hub stays."""
    if chosen not in STARTS:
        raise RuleError("Choose one of the starting points.")
    return people.set_setting(writer, START, chosen, "chosen on the Setup page")


def source(reader: Reader, name: str) -> Path:
    """Return the file with what the programme started from."""
    return config.path(name, example=starting_point(reader) == IBIF)


# --------------------------------------------------------------- weekly minutes


def set_cap(writer: Writer, minutes: float, today: date) -> None:
    """Set the minutes a week may have. Past weeks keep theirs, and so do special ones."""
    if not 1 <= minutes <= 10_000:
        raise RuleError("Give the minutes of a week, 1 to 10,000.")
    before = schedule.cap(writer)
    people.set_setting(writer, schedule.CAP, minutes, f"changed from {before:g}")
    monday = (today - timedelta(days=today.weekday())).isoformat()
    for week in writer.all("week"):
        if str(week.data.get("start") or "") >= monday and week.data.get("cap") == before:
            data = {**week.data, "cap": minutes}
            writer.put("week", week.id, data, base=week.revision, reason="weekly minutes changed")


# ------------------------------------------------------------------------ tests


@dataclass(frozen=True)
class Test:
    """A kind of test: how often, and what it asks for."""

    code: str
    rule: Row
    """As in the cadence file."""
    form: Row
    """As in the forms file."""
    status: bool
    """Whether it says if an instrument can be used."""
    tool: str | None
    """The widget whose results belong to it."""

    __test__ = False  # not a test of this program


def _overlay(reader: Reader) -> dict[str, Record]:
    return {r.id: r for r in reader.all(TEST)}


def rules(reader: Reader, path: Path | None = None) -> dict[str, Row]:
    """Return how often each test is done: the file's, then what was set in the hub."""
    found = yaml.safe_load((path or source(reader, "cadence.yaml")).read_text("utf-8"))["cadence"]
    merged = {str(code): dict(rule) for code, rule in found.items()}
    for code, record in _overlay(reader).items():
        if record.data["removed"]:
            merged.pop(code, None)
        else:
            merged[code] = record.data["rule"]
    return merged


def forms(reader: Reader, path: Path | None = None) -> Forms:
    """Return what each task asks for, and with which reference it is measured."""
    base = load_forms(path or source(reader, "forms.yaml"))
    asked = {k: dict(v) for k, v in base.forms.items()}
    for code, record in _overlay(reader).items():
        asked[code] = {} if record.data["removed"] else dict(record.data["form"])
    for point in reader.all(POINT):
        for code, form in asked.items():
            photos = [p for p in form.get("photos", []) if p != point.id]
            if code in point.data["tests"] and not point.data["removed"]:
                photos.append(point.id)
            if photos != form.get("photos", []):
                form["photos"] = photos
    used = dict(base.references)
    # Active entries last, so that they win over a retired one for the same reading.
    entries = sorted(reader.all("material"), key=lambda m: m.data.get("status") == "Active")
    for material in entries:
        for name in str(material.data.get("used_for") or "").split(";"):
            if name.strip():
                used[name.strip()] = material.id
    if CO2_REFERENCE in used:
        used[CO2_ERROR] = used[CO2_REFERENCE]
    return Forms(asked, base.plausible, used)


def every(
    reader: Reader, cadence: Path | None = None, asked: Path | None = None
) -> dict[str, Test]:
    """Return every kind of test the programme has."""
    try:
        wanted = rules(reader, cadence)
    except (yaml.YAMLError, KeyError, TypeError, ValueError, AttributeError) as exc:
        raise RuleError(f"The cadence file cannot be used: {exc}") from None
    form, own = forms(reader, asked).forms, _overlay(reader)
    found = {}
    for code, rule in wanted.items():
        record = own.get(code)
        status = record.data["status"] if record else code in _CHECKS
        tool = record.data["tool"] if record else _TOOLS.get(code)
        found[code] = Test(code, rule, form.get(code, {}), status, tool)
    return found


def status_codes(reader: Reader) -> frozenset[str]:
    """Return the tests that say whether an instrument can be used."""
    # A test that was removed keeps its meaning for the tasks it already has.
    own = {code: r.data["status"] for code, r in _overlay(reader).items()}
    return frozenset({c for c in _CHECKS if own.get(c, True)} | {c for c, s in own.items() if s})


def tool_codes(reader: Reader, tool: str) -> frozenset[str]:
    """Return the tests that a widget's results belong to, without service and studies."""
    known: dict[str, str | None] = dict(_TOOLS)
    known |= {code: r.data["tool"] for code, r in _overlay(reader).items()}
    return frozenset(code for code, t in known.items() if t == tool)


def row(test: Test) -> Row:
    """Return a test as a line of the table on the Setup page."""

    def named(values: Mapping[str, str]) -> str:
        return "; ".join(f"{name} ({unit})" for name, unit in values.items())

    rule, form = test.rule, test.form
    return {
        "code": test.code,
        "activity": str(rule.get("activity") or ""),
        **{tier: rule.get(tier) for tier in TIERS},
        FACILITY: rule.get("assets", {}).get(FACILITY),
        "days": ", ".join(DAYS[d] for d in rule.get("days", [])),
        "minutes": rule.get("minutes", 10),
        "readings": named(form.get("readings", {})),
        "lines": named(form.get("lines", {})),
        "checks": "; ".join(form.get("checks", [])),
        "objectives": "objectives" in form.get("photos", []),
        "evidence": bool(form.get("evidence")),
        "status": test.status,
        "tool": test.tool,
    }


def _weeks(value: Any, where: str) -> int | None:
    if value in (None, "", 0):
        return None
    if float(value) != int(value) or not 1 <= value <= 60:
        raise RuleError(f"{where}: give 1 to 60 whole weeks, or leave it empty.")
    return int(value)


def _readings(text: Any, where: str) -> dict[str, str]:
    found: dict[str, str] = {}
    for part in _parts(text):
        match = _READING.fullmatch(part)
        if match is None:
            raise RuleError(f"{where}: write each reading with its unit, as Laser power (mW).")
        if match["name"] in found:
            raise RuleError(f"{where}: {match['name']} appears twice.")
        found[match["name"]] = match["unit"].strip()
    return found


def _parts(text: Any) -> list[str]:
    return [p.strip() for p in str(text or "").split(";") if p.strip()]


def _weekdays(text: Any, where: str) -> list[int]:
    found = set()
    for word in re.findall(r"\w+", str(text or "")):
        name = word[:3].capitalize()
        if name not in DAYS:
            raise RuleError(f"{where}: {word} is not a weekday.")
        found.add(DAYS.index(name))
    return sorted(found)


def _changed(code: str, new: Row, old: Test | None) -> Row:
    """Return the record of a test from its line in the table."""
    activity = str(new.get("activity") or "").strip()
    if not activity:
        raise RuleError(f"{code}: say what is to be done.")
    minutes = new.get("minutes")
    if not minutes or not 1 <= float(minutes) <= 1440:
        raise RuleError(f"{code}: give the minutes it takes.")
    tool = new.get("tool") or None
    if tool not in {None, *TOOLS}:
        raise RuleError(f"{code}: choose one of the widgets.")
    readings, lines = _readings(new.get("readings"), code), _readings(new.get("lines"), code)
    if twice := readings.keys() & lines.keys():
        raise RuleError(f"{code}: {', '.join(sorted(twice))} appears twice.")

    rule = dict(old.rule) if old else {}
    for tier in TIERS:
        rule[tier] = _weeks(new.get(tier), code)
    assets = {k: v for k, v in rule.get("assets", {}).items() if k != FACILITY}
    if facility := _weeks(new.get(FACILITY), code):
        assets[FACILITY] = facility
    fields = {
        "activity": activity,
        "minutes": float(minutes),
        "days": _weekdays(new.get("days"), code),
    }
    # Tasks keep the wording and minutes they had, except for what was changed here.
    own = set(rule.get("own", []))
    own |= {k for k, v in fields.items() if old is None or v != (old.rule.get(k) or [])}
    fallback = "Measurements" if readings or lines else "Inspections"
    destination = rule.get("destination") or _DESTINATIONS.get(str(tool), fallback)
    rule |= {**fields, "assets": assets, "own": sorted(own), "destination": destination}

    form = dict(old.form) if old else {}
    photos = [p for p in form.get("photos", []) if p != "objectives"]
    if new.get("objectives"):
        photos.insert(0, "objectives")
    form |= {
        "evidence": bool(new.get("evidence")),
        "readings": readings,
        "lines": lines,
        "checks": _parts(new.get("checks")),
        "photos": photos,
    }
    status = bool(new.get("status"))
    return {"rule": rule, "form": form, "status": status, "tool": tool, "removed": False}


def _put(writer: Writer, kind: str, key: str, data: Row, reason: str) -> None:
    record = writer.get(kind, key)
    base = record.revision if record else 0
    writer.put(kind, key, data, base=base, reason=reason)


def _keys(rows: Sequence[Row], name: str, pattern: re.Pattern[str], say: str) -> list[str]:
    keys = [str(r.get(name) or "").strip().upper() for r in rows]
    if wrong := [k for k in keys if not pattern.fullmatch(k)]:
        raise RuleError(f"{wrong[0] or 'A row without an ID'}: {say}")
    if twice := sorted({k for k in keys if keys.count(k) > 1}):
        raise RuleError(f"{', '.join(twice)} appears twice.")
    return keys


def save_tests(writer: Writer, now: Mapping[str, Test], rows: Sequence[Row], reason: str) -> int:
    """Save the tests as edited in the table; return how many changed.

    ``now`` is what the table was made from. A test missing from ``rows`` is no longer
    planned; the tasks it already has stay as they are.
    """
    if not reason.strip():
        raise RuleError("Please give a reason.")
    say = "a test needs a short code of 2 to 12 capitals and digits, such as LASER."
    codes = _keys(rows, "code", _CODE, say)
    if taken := RESERVED & set(codes) - now.keys():
        raise RuleError(f"{', '.join(sorted(taken))} is used by the hub itself.")
    count = 0
    for code, new in zip(codes, rows, strict=True):
        old = now.get(code)
        new = {**new, "code": code}
        if old is not None and {k: v or None for k, v in row(old).items()} == {
            k: v or None for k, v in new.items()
        }:
            continue
        _put(writer, TEST, code, _changed(code, new, old), reason.strip())
        count += 1
    for code in now.keys() - set(codes):
        old = now[code]
        data = {
            "rule": old.rule,
            "form": old.form,
            "status": old.status,
            "tool": old.tool,
            "removed": True,
        }
        _put(writer, TEST, code, data, reason.strip())
        count += 1
    return count


# ----------------------------------------------------------------- photo points


def catalogue(reader: Reader, path: Path | None = None) -> Catalogue:
    """Return what photos can show: registered instruments, points, and objectives."""
    base = read_catalogue(path or source(reader, "inspection_points.yaml"))
    assets, points = dict(base.assets), dict(base.points)
    for record in reader.all("asset"):
        known = assets.get(record.id)
        words = set(known.words) if known else {record.id.lower()}
        words |= set(re.findall(r"[a-z0-9]+", str(record.data.get("words") or "").lower()))
        name = str(record.data.get("name") or (known.name if known else record.id))
        assets[record.id] = Asset(record.id, name, frozenset(words))
        # Without a tier it is no microscope: the building, or a laser.
        if known is None and record.data.get("tier"):
            name = "Objective (not listed yet)"
            stand_in = Point(f"{record.id}-OBJ", record.id, name, OBJECTIVE_WORDS, stand_in=True)
            points[stand_in.id] = stand_in
    for record in reader.all(POINT):
        data = record.data
        points.pop(record.id, None)
        if not data["removed"] and data["asset"] in assets:
            seen = frozenset(data["words"])
            points[record.id] = Point(record.id, data["asset"], data["name"], seen)
    return with_objectives(replace(base, assets=assets, points=points), reader)


def point_rows(found: Catalogue, asked: Forms) -> list[Row]:
    """Return the photo points as lines of the table; objectives have their own page."""
    return [
        {
            "id": p.id,
            "asset": p.asset,
            "name": p.name,
            "words": ", ".join(sorted(p.words)),
            "tests": ", ".join(c for c, f in asked.forms.items() if p.id in f.get("photos", [])),
        }
        for p in found.points.values()
        if not p.stand_in and not p.magnification
    ]


def save_points(
    writer: Writer, found: Catalogue, asked: Forms, rows: Sequence[Row], reason: str
) -> int:
    """Save the photo points as edited in the table; return how many changed."""
    if not reason.strip():
        raise RuleError("Please give a reason.")
    say = "a photo point needs an ID in capitals with a hyphen, such as FAC-GAS."
    keys = _keys(rows, "id", _POINT, say)
    now = {r["id"]: r for r in point_rows(found, asked)}
    if taken := [k for k in keys if k not in now and k in found.points]:
        raise RuleError(f"{taken[0]} stands for an objective.")
    count = 0
    for key, new in zip(keys, rows, strict=True):
        if now.get(key) == {**new, "id": key}:
            continue
        name = str(new.get("name") or "").strip()
        if not name or new.get("asset") not in found.assets:
            raise RuleError(f"{key}: give the instrument and a name.")
        used = re.findall(r"\w+", str(new.get("tests") or "").upper())
        if unknown := [c for c in used if c not in asked.forms]:
            raise RuleError(f"{key}: there is no test {unknown[0]}.")
        words = sorted(set(re.findall(r"[a-z0-9]+", str(new.get("words") or "").lower())))
        data = {"asset": new["asset"], "name": name, "words": words, "tests": used}
        _put(writer, POINT, key, {**data, "removed": False}, reason.strip())
        count += 1
    for key in now.keys() - set(keys):
        old = now[key]
        data = {"asset": old["asset"], "name": old["name"], "words": [], "tests": []}
        _put(writer, POINT, key, {**data, "removed": True}, reason.strip())
        count += 1
    return count


# ------------------------------------------------------------------ what is left


def steps(reader: Reader) -> list[tuple[bool, str]]:
    """Return what setting up a programme takes, and whether each step is done."""
    approvers = [p for p in signing.approvers(reader) if p.data.get("passphrase")]
    instruments = [
        a
        for a in reader.all("asset")
        if a.data.get("tier") in TIERS and not a.data.get("merged_into")
    ]
    return [
        (bool(instruments), "Instruments, each with a tier (below)"),
        (bool(reader.all(TEST) or reader.all("task")), "Tests, looked through (below)"),
        (bool(approvers), "An approver with a passphrase (**Settings**)"),
        (bool(people.setting(reader, "snapshot_folder")), "A snapshot folder (**Settings**)"),
        (bool(reader.all("task")), "The first schedule (**Schedule**)"),
    ]
