"""Widget results: which instrument and task they belong to, and their history (ANA)."""

from __future__ import annotations

import functools
import hashlib
import json
from collections import defaultdict
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from pathlib import Path, PureWindowsPath
from typing import Any

import yaml

from ibifqa import config
from ibifqa.adapters.layout import BY_KIND
from ibifqa.adapters.widgets import MT, PSF, SBR, Results, Source
from ibifqa.adapters.workbook import EXTRA
from ibifqa.photos.catalogue import FACILITY, Catalogue
from ibifqa.services import programme
from ibifqa.services.collect import Forms
from ibifqa.services.imagefiles import task_in_name
from ibifqa.services.registers import material_problem, same_instrument
from ibifqa.services.schedule import RuleError, due, is_open
from ibifqa.store.records import Reader, Record, Writer

SESSION, PAIR, INSTRUMENT = "widget_session", "widget_pair", "widget_instrument"
FOLDERS = "result_folders"
ANY_TOOL = frozenset({"PRE", "POST", "VALID"})
"""Tasks that results of every widget can belong to, besides the widget's own tests."""

NEAR_DAYS = 7
LATE_HOURS = 72
"""A computer whose newest backup is older is pointed out; it spans a weekend."""

Row = dict[str, Any]


@dataclass(frozen=True)
class Metric:
    """What a metric means."""

    id: str
    tool: str
    name: str
    unit: str
    value: str
    version: int
    definition: str
    caveat: str
    settings: bool
    """Whether it can only be compared at the same acquisition settings."""


def load_metrics(path: Path | None = None) -> dict[str, Metric]:
    """Read the metric definitions."""
    source = path or config.path("metrics.yaml")
    try:
        entries = yaml.safe_load(source.read_text("utf-8"))["metrics"]
        return {
            str(key): Metric(
                str(key),
                str(m["tool"]),
                str(m["name"]),
                str(m["unit"]),
                str(m["value"]),
                int(m["version"]),
                str(m["definition"]),
                str(m["caveat"]),
                bool(m.get("settings", False)),
            )
            for key, m in entries.items()
        }
    except (yaml.YAMLError, KeyError, TypeError, ValueError, AttributeError) as exc:
        raise RuleError(f"The metrics file cannot be used: {exc}") from None


# ------------------------------------------------------------------ instruments


def asset_of(reader: Reader, instrument_id: str) -> str | None:
    """Return the asset a widget's instrument ID stands for, if someone has said so."""
    record = reader.get(INSTRUMENT, instrument_id)
    return None if record is None else str(record.data["asset"])


def map_instrument(writer: Writer, instrument_id: str, asset: str, assets: Iterable[str]) -> None:
    """Say which asset an instrument ID stands for (AST-02)."""
    if asset not in set(assets):
        raise RuleError(f"There is no asset {asset}.")
    record = writer.get(INSTRUMENT, instrument_id)
    writer.put(
        INSTRUMENT,
        instrument_id,
        {"asset": asset},
        base=record.revision if record else 0,
        reason="mapping changed" if record else "",
    )


def guess_asset(instrument_id: str, catalogue: Catalogue) -> str | None:
    """Return the only asset whose words are in an instrument ID."""
    text = "".join(c for c in instrument_id.lower() if c.isalnum())
    found = [
        a.id
        for a in catalogue.assets.values()
        if a.id != FACILITY and any(w in text for w in (*a.words, a.id.lower()))
    ]
    return found[0] if len(found) == 1 else None


# --------------------------------------------------------------------- matching


@dataclass(frozen=True)
class New:
    """A widget session that is not in the hub yet."""

    data: Row
    asset: str | None
    task: str | None
    certain: bool
    """The file itself or its name names the task; a near date alone does not."""
    why: str


def taken(session: Mapping[str, Any]) -> date:
    """Return the local day a session was acquired."""
    moment = datetime.fromisoformat(session["acquired"])
    return (moment if moment.tzinfo else moment.replace(tzinfo=UTC)).astimezone().date()


def pending(reader: Reader, results: Sequence[Results]) -> list[New]:
    """Return the sessions that are not in the hub, each with its probable task."""
    known = {r.id for r in reader.all(SESSION)}
    tasks = {t.id: t for t in reader.all("task")}
    by_hash = {str(r.data["sha256"]): str(r.data["task"]) for r in reader.all("image_file")}
    new: dict[str, New] = {}
    for backup in results:
        for session in backup.sessions:
            if session["uuid"] not in known and session["uuid"] not in new:
                data = {**session, "backup_sha256": backup.sha256}
                new[session["uuid"]] = _match(reader, data, tasks, by_hash)
    return sorted(new.values(), key=lambda n: n.data["acquired"])


def _match(reader: Reader, session: Row, tasks: dict[str, Record], by_hash: dict[str, str]) -> New:
    asset = asset_of(reader, session["instrument_id"])
    if asset is None:
        return New(session, None, None, False, "say first which instrument this is")
    same = same_instrument(reader, asset)
    named, why = by_hash.get(session["file_sha256"] or ""), "the filed image is the same file"
    if named is None:
        named, why = task_in_name(session["file_name"]), "task ID in the file name"
    if named in tasks:
        if tasks[named].data["asset"] not in same:
            other = tasks[named].data["asset"]
            return New(session, asset, None, False, f"{why} is {named}, but that is for {other}")
        return New(session, asset, named, True, why)
    day = taken(session)
    codes = programme.tool_codes(reader, session["tool"]) | ANY_TOOL
    near = [
        (abs((due(t) - day).days), t.id)
        for t in tasks.values()
        if t.data["asset"] in same
        and t.data["code"] in codes
        and abs((due(t) - day).days) <= NEAR_DAYS
        and (is_open(t) or t.data.get("completed"))
    ]
    near.sort()
    if near and (len(near) == 1 or near[0][0] < near[1][0]):
        return New(session, asset, near[0][1], False, "nearest due date; please check")
    return New(session, asset, None, False, "no single task fits")


IMAGES = (".czi", ".nd2", ".lif", ".tif", ".tiff")
"""Formats the widgets read."""


@dataclass(frozen=True)
class Waiting:
    """A task whose images are filed but have no result yet (ANA-13)."""

    task: Record
    files: int
    folder: str
    since: date


def waiting(reader: Reader, backups: Sequence[Results]) -> list[Waiting]:
    """Return what the analysis workstation still has to do, oldest first.

    One result is enough for a task: not every image of a visit is analysed.
    """
    done = {r.data["task"] for r in reader.all(SESSION)}
    hashes = {s["file_sha256"] for b in backups for s in b.sessions}
    codes = programme.tool_codes(reader, PSF) | programme.tool_codes(reader, MT)
    files: dict[str, list[Record]] = defaultdict(list)
    for file in reader.all("image_file"):
        if str(file.data["path"]).lower().endswith(IMAGES):
            files[str(file.data["task"])].append(file)
    found = []
    for task_id, mine in files.items():
        task = reader.get("task", task_id)
        if task is None or task_id in done or task.data["code"] not in codes:
            continue
        if any(f.data["sha256"] in hashes for f in mine):
            continue  # analysed; it is among the new results
        folder = PureWindowsPath(mine[0].data["path"]).parent
        since = date.fromisoformat(min(f.at for f in mine)[:10])
        found.append(Waiting(task, len(mine), folder.as_posix(), since))
    return sorted(found, key=lambda w: (w.since, w.task.id))


# ----------------------------------------------------------------------- filing


def file_sessions(
    writer: Writer,
    chosen: Sequence[tuple[Row, str]],
    results: Sequence[Results],
    metrics: Mapping[str, Metric],
    forms: Forms,
) -> None:
    """File sessions under their tasks, and every pair whose two sessions are filed."""
    for session, task_id in chosen:
        asset = asset_of(writer, session["instrument_id"])
        if asset is None:
            raise RuleError(f"{session['instrument_id']} has not been assigned to an instrument.")
        task = writer.get("task", task_id)
        if task is None:
            raise RuleError(f"{session['file_name']}: choose the task.")
        if task.data["asset"] not in same_instrument(writer, asset):
            raise RuleError(
                f"{session['file_name']} is from {asset}, but {task_id} is for "
                f"{task.data['asset']}."
            )
        data = {
            **session,
            "asset": asset,
            "task": task_id,
            "definitions": {
                m: metrics[m].version
                for c in session["channels"]
                for m in c["metrics"]
                if m in metrics
            },
        }
        _reference(writer, data, forms)
        writer.put(SESSION, session["uuid"], data, base=0)
        if session["tool"] == PSF:
            _psf_rows(writer, data)
    refresh(writer, results)


def _reference(writer: Writer, data: Row, forms: Forms) -> None:
    """Note the slide and its lot, and whether it was valid (AST-04, AST-05)."""
    slide = data.get("slide") or forms.references.get(data["tool"])
    if not slide:
        return
    record = writer.get("material", str(slide))
    data["slide"] = slide
    data["lot"] = data.get("lot") or (record.data.get("lot") if record else None)
    problem = material_problem(writer, str(slide), taken(data))
    if problem:
        data["reference_problem"] = problem


def refresh(writer: Writer, results: Sequence[Results]) -> int:
    """Take over later exclusions and new pairs of sessions already filed; return how many."""
    changed = 0
    for backup in results:
        for session in backup.sessions:
            record = writer.get(SESSION, session["uuid"])
            if record is not None and _excluded(record.data) != _excluded(session):
                _exclude(writer, record, session, backup.sha256)
                changed += 1
        for pair in backup.pairs:
            changed += _file_pair(writer, pair, backup.sha256)
    return changed


def to_refresh(reader: Reader, results: Sequence[Results]) -> int:
    """Count what :func:`refresh` would change."""
    sessions = {r.id: r for r in reader.all(SESSION)}
    pairs = {r.id: r for r in reader.all(PAIR)}
    count = 0
    for backup in results:
        for session in backup.sessions:
            record = sessions.get(session["uuid"])
            count += record is not None and _excluded(record.data) != _excluded(session)
        for pair in backup.pairs:
            record = pairs.get(pair["uuid"])
            if record is None:
                count += {pair["reference"], pair["enhanced"]} <= sessions.keys()
            else:
                count += record.data["excluded"] != pair["excluded"]
    return count


def _excluded(data: Mapping[str, Any]) -> list[Any]:
    return [data["excluded"], *(c["excluded"] for c in data["channels"])]


def _why_excluded(data: Mapping[str, Any], channel: Mapping[str, Any]) -> str | None:
    reason: str | None = data["excluded"] or channel["excluded"]
    return reason


def failed(data: Mapping[str, Any]) -> bool:
    """Return whether the widget found a result outside its own limits (NFR-06)."""
    return any(str(c["spec_status"]).lower() == "fail" for c in data["channels"])


def _exclude(writer: Writer, record: Record, session: Row, backup: str) -> None:
    channels = [
        {**old, "excluded": new["excluded"]}
        for old, new in zip(record.data["channels"], session["channels"], strict=True)
    ]
    data = {**record.data, "excluded": session["excluded"], "channels": channels}
    reason = f"changed in the widget (backup {backup[:12]})"
    writer.put(SESSION, record.id, data, base=record.revision, reason=reason)
    for channel in channels:
        for kind, start in (("psf", "PSF"), ("intensity", "INT")):
            row = writer.get(kind, f"{start}-{record.id}-{channel['index']}")
            if row is not None:
                state = "Invalid" if _why_excluded(data, channel) else "Pending"
                changed = {**row.data, "assessment": state}
                writer.put(kind, row.id, changed, base=row.revision, reason=reason)


def _row(kind: str, data: Row, **values: Any) -> Row:
    row: Row = {c.key: None for c in BY_KIND[kind].columns if not c.formula}
    row |= {
        "task": data["task"],
        "session": data["uuid"],
        "date": taken(data).isoformat(),
        "asset": data["asset"],
        "lot": data.get("lot"),
    }
    extra = {}
    if data.get("reference_problem"):
        extra["Reference not valid"] = data["reference_problem"]
    if failed(data):
        extra["Widget limits"] = "FAIL"
    return row | ({EXTRA: extra} if extra else {}) | values


def _psf_rows(writer: Writer, data: Row) -> None:
    """Fill the workbook's sheets, so that nobody has to copy values into them."""
    software = str(data["software"][PSF])
    profile = str(data["profile_sha256"] or "")[:12] or None
    for channel in data["channels"]:
        shared = {
            "objective": data["objective_id"],
            "mode": data["mode"],
            "channel": channel["key"],
            "preset": profile,
            "assessment": "Invalid" if _why_excluded(data, channel) else "Pending",
        }
        counts = f"{channel['accepted']}/{channel['candidates'] - channel['accepted']}"
        raw = f"{data['file_name']} (SHA-256 {str(data['file_sha256'])[:12]})"
        row = _row("psf", data, **shared, software=software, raw=raw, n=counts)
        writer.put("psf", f"PSF-{data['uuid']}-{channel['index']}", row, base=0)
        bright = channel["metrics"].get("integrated_intensity")
        if bright is None:
            continue
        spread = 100 * bright["sd"] / bright["mean"] if bright["sd"] and bright["mean"] else None
        behind = channel["metrics"].get("background") or {}
        row = _row(
            "intensity",
            data,
            **shared,
            raw=raw,
            median=bright["median"],
            cv=spread,
            background=behind.get("median"),
            n=bright["n"],
        )
        writer.put("intensity", f"INT-{data['uuid']}-{channel['index']}", row, base=0)


def _file_pair(writer: Writer, pair: Row, backup: str) -> bool:
    record = writer.get(PAIR, pair["uuid"])
    key = f"PAIR-{pair['uuid']}"
    if record is not None:
        if record.data["excluded"] == pair["excluded"]:
            return False
        reason = f"changed in the widget (backup {backup[:12]})"
        now = {**record.data, "excluded": pair["excluded"]}
        writer.put(PAIR, record.id, now, base=record.revision, reason=reason)
        sheet = writer.get("bpae", key)
        if sheet is not None:
            state = "Invalid" if pair["excluded"] else "Pending"
            changed = {**sheet.data, "assessment": state}
            writer.put("bpae", key, changed, base=sheet.revision, reason=reason)
        return True
    plain, better = (writer.get(SESSION, pair[k]) for k in ("reference", "enhanced"))
    if plain is None or better is None:
        return False
    filed = {
        **pair,
        "asset": better.data["asset"],
        "task": better.data["task"],
        "backup_sha256": backup,
    }
    writer.put(PAIR, pair["uuid"], filed, base=0)

    def value(record: Record, metric: str) -> float | None:
        found = record.data["channels"][0]["metrics"].get(metric)
        return None if found is None or found["value"] is None else float(found["value"])

    count = pair["metrics"].get("improvement_lateral", {}).get("n")
    row = _row(
        "bpae",
        {**better.data, "uuid": pair["uuid"]},
        objective=f"{better.data['objective_id']} / {better.data['channels'][0]['key']}",
        field=pair["kind"],
        mode_nonsr=plain.data["mode"],
        mode_sr=better.data["mode"],
        raw=f"{plain.data['file_name']}; {better.data['file_name']}",
        software="; ".join(f"{k} {v}" for k, v in better.data["software"].items()),
        width_nonsr=value(plain, "lateral_width_mean"),
        width_sr=value(better, "lateral_width_mean"),
        snr_nonsr=value(plain, "snr_median"),
        snr_sr=value(better, "snr_median"),
        sbr_nonsr=value(plain, SBR),
        sbr_sr=value(better, SBR),
        n=None if count is None else str(count),
        assessment="Invalid" if pair["excluded"] else "Pending",
    )
    writer.put("bpae", key, row, base=0)
    _adopt_definitions(writer)
    return True


DEFINITIONS = {
    "BPAE SNR": "MicrotubuleWidget: fitted peak / SD of the fit's residuals; median of segments",
    "BPAE SBR": "MicrotubuleWidget: fitted peak / background; median of accepted segments",
}
"""Agreed for the programme on 2026-12-22, in place of the workbook's proposal (F-05)."""


def _adopt_definitions(writer: Writer) -> None:
    """Let the workbook's definitions say what the filed values are (ANA-08)."""
    for name, text in DEFINITIONS.items():
        record = writer.get("metric", name)
        if record is not None and record.data.get("definition") != text:
            data = {**record.data, "definition": text}
            reason = "the widget's definition was agreed on 2026-12-22"
            writer.put("metric", name, data, base=record.revision, reason=reason)


# ---------------------------------------------------------------------- history


@dataclass(frozen=True)
class Point:
    """One value of a series."""

    day: date
    value: float
    session: str
    """The record it comes from: a widget session, a pair, or a reading."""
    task: str
    excluded: str | None
    pending: str | None = None
    """Why it cannot be judged yet, such as an expired reference."""
    rows: tuple[tuple[str, str], ...] = ()
    """The workbook rows it stands in."""


@dataclass(frozen=True)
class Series:
    """Results that may be compared with each other (ANA-06)."""

    metric: str
    asset: str
    objective: str | None
    mode: str | None
    channel: str
    lot: str | None
    version: int
    settings: str
    analysis: str
    """Short hash of the analysis settings."""
    name: str
    unit: str
    tool: str
    points: tuple[Point, ...]


READINGS = "Readings"
"""Stands for the tool where a person read the value from a meter."""

Groups = dict[tuple[Any, ...], list[tuple[str, Point]]]


def history(reader: Reader, metrics: Mapping[str, Metric]) -> list[Series]:
    """Return all results as series, split wherever they are not alike."""
    into = {r.id: str(r.data.get("merged_into") or r.id) for r in reader.all("asset")}
    groups: Groups = defaultdict(list)
    sessions = {r.id: r.data for r in reader.all(SESSION)}
    pairs = reader.all(PAIR)
    rows: dict[str, list[tuple[str, str]]] = defaultdict(list)
    for pair in pairs:
        for record_id in (pair.id, pair.data["reference"], pair.data["enhanced"]):
            rows[record_id].append(("bpae", f"PAIR-{pair.id}"))

    @functools.cache
    def pending(material: str | None, day: date) -> str | None:
        # As the register is now: a reference confirmed later also counts for earlier results.
        return material_problem(reader, material, day) if material else None

    def add(record_id: str, data: Mapping[str, Any], channel: Mapping[str, Any]) -> None:
        analysis = hashlib.sha256(json.dumps(data["settings"], sort_keys=True).encode())
        used = sorted(channel["acquisition"].items())
        known = ", ".join(f"{k} {json.dumps(v)}" for k, v in used)
        day = taken(data)
        for name, found in channel["metrics"].items():
            metric = metrics.get(name)
            value = None if metric is None else found.get(metric.value)
            if metric is None or value is None:
                continue
            settings = (
                (known or "settings not recorded, do not compare") if metric.settings else ""
            )
            key = (
                metric.id,
                into.get(data["asset"], data["asset"]),
                data["objective_id"],
                data["mode"],
                channel["key"],
                data.get("lot"),
                data["definitions"].get(metric.id, metric.version),
                settings,
                analysis.hexdigest()[:6],
                metric.name,
                metric.unit,
                metric.tool,
            )
            kind, start = ("intensity", "INT") if metric.settings else ("psf", "PSF")
            own = [(kind, f"{start}-{record_id}-{channel['index']}")]
            point = Point(
                day,
                value,
                record_id,
                data["task"],
                _why_excluded(data, channel),
                pending(data.get("slide"), day),
                tuple(rows[record_id] if metric.tool == MT else own),
            )
            groups[key].append((data["acquired"], point))

    for record_id, data in sessions.items():
        for channel in data["channels"]:
            add(record_id, data, channel)
    for pair in pairs:
        better = sessions[pair.data["enhanced"]]
        whole = {**better, **{k: pair.data[k] for k in ("asset", "task", "excluded")}}
        add(pair.id, whole, {**better["channels"][0], "metrics": pair.data["metrics"]})
    for record in reader.all("measurement"):
        _add_reading(groups, record, into, pending)
    ordered = sorted(groups.items(), key=lambda item: str(item[0]))
    return [
        Series(*key, points=tuple(p for _, p in sorted(found, key=lambda i: i[0])))  # type: ignore[misc]
        for key, found in ordered
    ]


def _add_reading(
    groups: Groups,
    record: Record,
    into: Mapping[str, str],
    pending: Callable[[str | None, date], str | None],
) -> None:
    data = record.data
    value = data.get("value")
    if isinstance(value, bool) or not isinstance(value, int | float):
        return
    day = date.fromisoformat(str(data.get("date") or record.at)[:10])
    asset, name = str(data.get("asset") or ""), str(data.get("metric") or "")
    key = (
        name,
        into.get(asset, asset),
        data.get("objective"),
        None,
        str(data.get("channel") or ""),
        data.get("meter"),
        1,
        str(data.get("preset") or ""),
        "",
        name,
        str(data.get("unit") or ""),
        READINGS,
    )
    point = Point(
        day,
        float(value),
        record.id,
        str(data.get("task") or ""),
        "marked as invalid" if data.get("assessment") == "Invalid" else None,
        pending(data.get("meter"), day),
        (("measurement", record.id),),
    )
    groups[key].append((f"{day}-{record.seq:09d}", point))


def series(reader: Reader, metric: Metric) -> list[Series]:
    """Return one widget metric's history."""
    return [s for s in history(reader, {metric.id: metric}) if s.metric == metric.id]


def ratios(reader: Reader) -> list[Row]:
    """Return each pair with both ratios in use, named by their direction (ANA-07)."""
    rows = []
    for row in reader.all("bpae"):
        pair = reader.get(PAIR, str(row.data["session"]))
        if pair is None:
            continue
        wide, narrow = row.data["width_nonsr"], row.data["width_sr"]
        factor = pair.data["metrics"].get("improvement_lateral", {})
        rows.append(
            {
                "Date": row.data["date"],
                "Task": row.data["task"],
                "Instrument": row.data["asset"],
                "Non-SR": row.data["mode_nonsr"],
                "SR": row.data["mode_sr"],
                "Width non-SR (nm)": wide,
                "Width SR (nm)": narrow,
                "Width SR / non-SR": narrow / wide if wide and narrow is not None else None,
                "Improvement non-SR / SR": factor.get("value"),
                "95% from": factor.get("ci_low"),
                "95% to": factor.get("ci_high"),
                "Excluded": pair.data["excluded"],
            }
        )
    return rows


def late(sources: Sequence[Source], now: datetime) -> list[Source]:
    """Return the databases that have not been backed up for a while (ANA-10)."""
    return [s for s in sources if now - s.made > timedelta(hours=LATE_HOURS)]


def search(reader: Reader, text: str, limit: int = 200) -> list[tuple[Record, str]]:
    """Return the records that hold every word, newest first, each with a line of text (REC-06)."""
    words = text.lower().split()
    if not words:
        return []
    found = []
    for kind in (*BY_KIND, "image_file", "photo", "objective", SESSION, PAIR):
        for record in reader.all(kind):
            shown = [str(v) for v in record.data.values() if isinstance(v, str | int | float)]
            line = " · ".join(dict.fromkeys([record.id, *filter(None, shown)]))
            whole = f"{line} {record.person} {record.at}".lower()
            if all(w in whole for w in words):
                found.append((record, line))
    found.sort(key=lambda item: item[0].seq, reverse=True)
    return found[:limit]
