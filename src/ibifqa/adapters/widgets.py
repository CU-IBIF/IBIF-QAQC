"""Reading the backups of the widgets (ANA-01 to ANA-03, ANA-12, NFR-09).

The widgets write a copy of their results database to shared storage, with its
SHA-256 beside it. The hub copies that file, checks it, and reads the copy; the
backup itself is never opened. Values are passed on as they are stored.
"""

from __future__ import annotations

import contextlib
import glob
import itertools
import json
import re
import shutil
import sqlite3
import statistics
import subprocess
import sys
import tempfile
from collections import Counter
from collections.abc import Iterable, Iterator
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path, PureWindowsPath
from typing import Any

from ibifqa.shared.files import sha256

PSF, MT, PW = "PSFWidget", "MicrotubuleWidget", "PowerWidget"
SUPPORTED = {PSF: 2, MT: 1, PW: 1}
"""Version of each widget's database that this program reads."""

SBR = "hub_sbr_median"
"""Median of the widget's SBR over accepted segments. The widget stores only the parts."""

_NAME = re.compile(r"^(.+)_(\d{8}T\d{6}Z)\.sqlite$")
_UNSAFE = re.compile(r'[<>:"/\\|?*\x00-\x1f]+')
_READ_SECONDS = 120
_USED = "accepted"
_DEPTHS = ("*.sqlite", "*/*.sqlite", "*/*/*.sqlite")
_SETTINGS = (
    "exposure_ms",
    "dwell_us",
    "accumulation",
    "detector_gain",
    "laser_power",
    "pinhole_airy",
    "pinhole_um",
)
"""Acquisition settings that change brightness without the instrument changing."""

Row = dict[str, Any]


class BackupError(RuntimeError):
    """A backup cannot be used; the message says why."""


@dataclass(frozen=True)
class Source:
    """The newest backup of one widget database."""

    path: Path
    made: datetime


@dataclass(frozen=True)
class Results:
    """What a backup holds."""

    tool: str
    sha256: str
    sessions: tuple[Row, ...]
    pairs: tuple[Row, ...]
    approvals: tuple[Row, ...] = ()
    """Signatures under the widget's reports, oldest first."""
    reports: tuple[Row, ...] = ()
    """Reports the widget lists itself, each with its session (PowerWidget only)."""


def sources(folders: Iterable[Path]) -> tuple[list[Source], list[str]]:
    """Return the newest backup of every database in the folders, and what went wrong."""
    newest: dict[tuple[Path, str], Source] = {}
    problems = []
    for folder in folders:
        if not folder.is_dir():
            problems.append(f"{folder} cannot be reached.")
            continue
        for pattern in _DEPTHS:
            for path in folder.glob(pattern):
                match = _NAME.match(path.name)
                if match is None:
                    continue
                made = datetime.strptime(match[2], "%Y%m%dT%H%M%SZ").replace(tzinfo=UTC)
                key = (path.parent, match[1])
                if key not in newest or newest[key].made < made:
                    newest[key] = Source(path, made)
    return sorted(newest.values(), key=lambda s: str(s.path)), problems


def read_backup(path: Path) -> Results:
    """Check a backup against its recorded SHA-256 and read it.

    Raises
    ------
    BackupError
        If the hash is missing or differs, the file is damaged, or it is not a
        database of a supported widget version.
    """
    try:
        recorded = path.with_name(f"{path.name}.sha256").read_text("utf-8").split()[0].lower()
    except FileNotFoundError:
        raise BackupError(f"{path.name}: its .sha256 file is missing") from None
    except (OSError, IndexError, ValueError) as exc:
        raise BackupError(f"{path.name}: its .sha256 file cannot be read: {exc}") from None
    with tempfile.TemporaryDirectory(prefix="ibifqa-") as folder:
        copy = Path(folder) / "backup.sqlite"
        try:
            shutil.copyfile(path, copy)
        except OSError as exc:
            raise BackupError(f"{path.name} cannot be read: {exc}") from None
        digest = sha256(copy)
        if digest != recorded:
            raise BackupError(f"{path.name} does not match its recorded SHA-256")
        try:
            with _open(copy) as db:
                tool = _tool(db, path.name)
                sessions, pairs, issued = _READERS[tool](db)
                approvals = _power_approvals(db, issued) if tool == PW else _approvals(db)
        except (sqlite3.Error, ValueError, KeyError, TypeError) as exc:
            raise BackupError(f"{path.name} cannot be read: {exc}") from None
    return Results(tool, digest, tuple(sessions), tuple(pairs), tuple(approvals), tuple(issued))


def read_apart(path: Path) -> Results:
    """Read a backup in a process of its own (NFR-05).

    A drive that stops answering, or a file that crashes the database library,
    then costs this backup and not the hub.

    Raises
    ------
    BackupError
        As for :func:`read_backup`, or if the process fails or takes too long.
    """
    command = [sys.executable, "-m", "ibifqa.adapters.widgets", str(path)]
    try:
        done = subprocess.run(
            command, capture_output=True, encoding="utf-8", timeout=_READ_SECONDS, check=False
        )
        answer = json.loads(done.stdout)
    except subprocess.TimeoutExpired:
        raise BackupError(f"{path.name} could not be read in {_READ_SECONDS} seconds") from None
    except (OSError, ValueError) as exc:
        raise BackupError(f"{path.name}: reading it failed: {exc}") from None
    if "error" in answer:
        raise BackupError(answer["error"])
    return Results(
        answer["tool"],
        answer["sha256"],
        tuple(answer["sessions"]),
        tuple(answer["pairs"]),
        tuple(answer["approvals"]),
        tuple(answer["reports"]),
    )


@contextlib.contextmanager
def _open(path: Path) -> Iterator[sqlite3.Connection]:
    db = sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True)
    try:
        db.row_factory = sqlite3.Row
        if db.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise sqlite3.DatabaseError("the database is damaged")
        yield db
    finally:
        db.close()


def _tool(db: sqlite3.Connection, name: str) -> str:
    columns = {r[1] for r in db.execute("PRAGMA table_info(schema_version)")}
    if not columns:
        raise BackupError(f"{name} is not a widget database")
    tool = PSF
    if "application" in columns:
        application = db.execute("SELECT application FROM schema_version").fetchone()[0]
        if application != MT.lower():
            raise BackupError(f"{name} is from {application}, which the hub does not know")
        tool = MT
    elif "applied_by" in columns:
        tool = PW
    version = db.execute("SELECT max(version) FROM schema_version").fetchone()[0]
    if version != SUPPORTED[tool]:
        raise BackupError(
            f"{name} has version {version} of the {tool} database; "
            f"this hub reads version {SUPPORTED[tool]}"
        )
    return tool


def _rows(db: sqlite3.Connection, query: str, *values: Any) -> list[Row]:
    return [dict(r) for r in db.execute(query, values)]


def _approvals(db: sqlite3.Connection) -> list[Row]:
    return _rows(
        db,
        "SELECT utc, user, report_name, report_sha256, decision, meaning "
        "FROM approvals ORDER BY id",
    )


Found = tuple[list[Row], list[Row], list[Row]]
"""Sessions, pairs, and the reports a widget lists itself."""


def _common(row: Row, tool: str, mode: tuple[str | None, ...]) -> Row:
    return {
        "tool": tool,
        "uuid": row["uuid"],
        "instrument_id": row["instrument_id"],
        "objective_id": row["objective_id"],
        "mode": " / ".join(m for m in mode if m) or None,
        "acquired": row["acquired_utc"],
        "date_source": row["date_source"],
        "recorded": row["recorded_utc"],
        "host": row["host"],
        "file_name": row["file_name"],
        "file_sha256": row["file_sha256"],
        "selection": [row["series_index"], row["timepoint"], row["tile"]],
        "profile_sha256": row["profile_sha256"],
        "config_sha256": row["config_sha256"],
        "settings": json.loads(row["settings_json"]),
        "excluded": None,
    }


def _psf(db: sqlite3.Connection) -> Found:
    sessions = []
    # The newest entry decides, for a session and for each of its channels.
    excluded = {
        (r["session_id"], r["channel_index"]): r["reason"] if r["action"] == "exclude" else None
        for r in _rows(db, "SELECT * FROM exclusions ORDER BY id")
    }
    for row in _rows(db, "SELECT * FROM sessions ORDER BY id"):
        session = _common(row, PSF, (row["modality"], row["resolution_enhancement"]))
        session["software"] = {PSF: row["software_version"]}
        session["excluded"] = excluded.get((row["id"], None))
        acquired = {c["index"]: c for c in json.loads(row["metadata_json"])["channels"]}
        session["channels"] = []
        for channel in _rows(
            db,
            "SELECT * FROM channel_results WHERE session_id = ? ORDER BY channel_index",
            row["id"],
        ):
            index = channel["channel_index"]
            metrics = _rows(
                db,
                "SELECT metric, n, mean, sd, median, q25, q75 FROM metrics "
                "WHERE channel_result_id = ? ORDER BY metric",
                channel["id"],
            )
            known = acquired.get(index, {})
            session["channels"].append(
                {
                    "index": index,
                    "key": channel["channel_key"],
                    "name": channel["channel_name"],
                    "accepted": channel["accepted"],
                    "candidates": channel["candidates"],
                    "spec_status": channel["spec_status"],
                    "theory": channel["theory_model"],
                    "rejections": json.loads(channel["rejections_json"]),
                    "warnings": json.loads(channel["warnings_json"]),
                    "excluded": excluded.get((row["id"], index)),
                    "acquisition": {k: known[k]["value"] for k in _SETTINGS if known.get(k)},
                    "metrics": {m.pop("metric"): m for m in metrics},
                }
            )
        sessions.append(session)
    return sessions, [], []


def _mt(db: sqlite3.Connection) -> Found:
    excluded = {
        (r["target"], r["target_id"]): r["reason"] if r["action"] == "exclude" else None
        for r in _rows(db, "SELECT * FROM exclusions ORDER BY id")
    }
    sessions, uuids = [], {}
    for row in _rows(db, "SELECT * FROM sessions ORDER BY id"):
        uuids[row["id"]] = row["uuid"]
        session = _common(row, MT, (row["modality"], row["enhancement"], row["processing"]))
        segments = _rows(
            db, "SELECT status, data_json FROM segments WHERE session_id = ?", row["id"]
        )
        counts = Counter(s["status"] for s in segments)
        metrics = _values(db, "field_metrics", "session_id", row["id"])
        parts = [json.loads(s["data_json"]).get("sbr") for s in segments if s["status"] == _USED]
        ratios = [p for p in parts if p is not None]
        if ratios:
            metrics[SBR] = {"value": statistics.median(ratios), "n": len(ratios)}
        session |= {
            "software": json.loads(row["software_json"]),
            "excluded": excluded.get(("session", row["id"])),
            "status": row["status"],
            "slide": row["slide_id"],
            "lot": row["slide_lot"],
            "channels": [
                {
                    "index": row["channel_index"],
                    "key": row["channel_key"],
                    "name": None,
                    "accepted": counts.get("accepted", 0),
                    "candidates": sum(counts.values()),
                    "spec_status": row["spec_status"],
                    "warnings": json.loads(row["warnings_json"]),
                    "excluded": None,
                    "acquisition": {},
                    "metrics": metrics,
                }
            ],
        }
        sessions.append(session)
    pairs = [
        {
            "tool": MT,
            "uuid": row["uuid"],
            "acquired": row["acquired_utc"],
            "recorded": row["recorded_utc"],
            "reference": uuids[row["reference_session_id"]],
            "enhanced": uuids[row["enhanced_session_id"]],
            "kind": row["kind"],
            "status": row["status"],
            "spec_status": row["spec_status"],
            "excluded": excluded.get(("pair", row["id"])),
            "metrics": _values(db, "pair_metrics", "pair_id", row["id"]),
        }
        for row in _rows(db, "SELECT * FROM pairs ORDER BY id")
    ]
    return sessions, pairs, []


def _values(db: sqlite3.Connection, table: str, key: str, row_id: int) -> Row:
    query = f"SELECT metric, value, ci_low, ci_high, n FROM {table} WHERE {key} = ?"
    return {r.pop("metric"): r for r in _rows(db, f"{query} ORDER BY metric", row_id)}


def power_key(laser: str, set_point: float | None) -> str:
    """Name a laser line at a set point; the set point is left out if nobody recorded it."""
    return laser if set_point is None else f"{laser} at {set_point:g} %"


def _power(db: sqlite3.Connection) -> Found:
    """Read PowerWidget's sessions, each as last computed.

    PowerWidget numbers its sessions only within one database, and computes a session
    again when files are added. The hash of the first file names it for good.
    """
    excluded = {
        (r["session_id"], r["laser"]): r["reason"]
        for r in _rows(db, "SELECT * FROM current_exclusions")
    }
    sessions, uuids = [], {}
    for row in _rows(
        db,
        "SELECT c.*, s.instrument FROM current_computations c "
        "JOIN sessions s ON s.id = c.session_id ORDER BY s.id",
    ):
        number = row["session_id"]
        files = _rows(
            db,
            "SELECT f.name, f.path, f.sha256, f.archived_path FROM source_files f "
            "JOIN session_files s ON s.file_id = f.id WHERE s.session_id = ? ORDER BY f.id",
            number,
        )
        known = {
            r["field"]: r["value"]
            for r in _rows(db, "SELECT * FROM current_metadata WHERE session_id = ?", number)
        }
        lasers = json.loads(row["lasers_json"])
        uuids[f"{row['instrument']}/{number}"] = uuid = f"pw-{files[0]['sha256'][:32]}"
        sessions.append(
            {
                "tool": PW,
                "uuid": uuid,
                "instrument_id": row["instrument"],
                "objective_id": None,
                "mode": None if row["plane"] == "unspecified" else row["plane"],
                "acquired": row["start"],
                "date_source": "file",
                "recorded": row["computed_at"],
                "computation": row["id"],
                "host": row["host"],
                "file_name": files[0]["name"],
                "file_sha256": files[0]["sha256"],
                "files": [{k: f[k] for k in ("name", "path", "sha256")} for f in files],
                "archived": all(f["archived_path"] for f in files),
                "selection": [],
                "profile_sha256": row["profile_sha256"],
                "config_sha256": row["settings_sha256"],
                "settings": {
                    **json.loads(row["settings_json"]),
                    "metric_version": row["metric_version"],
                },
                "software": {PW: row["software_version"]},
                "method": {k: row[f"method_{k}"] for k in ("id", "revision", "sha256", "status")},
                "excluded": excluded.get((number, None)),
                "lot": known.get("sensor_serial"),
                "warnings": json.loads(row["warnings_json"]),
                "missing": [k for k, v in lasers.items() if v["expected"] and not v["measured"]],
                "channels": _lines(db, row["id"], number, excluded),
            }
        )
    issued = [
        {
            "id": r["id"],
            "uuid": uuids.get(r["subject"]) if r["kind"] == "session" else None,
            # The path is one of the workstation's, which may be a Windows path.
            "path": PureWindowsPath(r["path"]).as_posix(),
            "sha256": r["sha256"],
        }
        for r in _rows(db, "SELECT * FROM reports ORDER BY id")
    ]
    return sessions, [], issued


def _lines(
    db: sqlite3.Connection, computation: int, session: int, excluded: dict[Any, str]
) -> list[Row]:
    """Return each laser at each set point; what holds for a laser as a whole has none."""
    found: dict[tuple[str, float | None], Row] = {}
    for r in _rows(db, "SELECT * FROM metrics WHERE computation_id = ? ORDER BY id", computation):
        metrics = found.setdefault((r["laser"], r["set_point"]), {})
        metrics[r["metric"]] = {"value": r["value"], "n": r["n"], "unit": r["unit"]}
    channels: list[Row] = []
    for (laser, set_point), metrics in found.items():
        reason = excluded.get((session, laser))
        used = metrics["power_mw"]["n"] if "power_mw" in metrics else 0
        left_out = sum(metrics[k]["value"] for k in ("n_warmup", "n_below_floor") if k in metrics)
        channels.append(
            {
                "index": f"{laser}@{'' if set_point is None else f'{set_point:g}'}",
                "key": power_key(laser, set_point),
                "laser": laser,
                "set_point": set_point,
                "name": None,
                "accepted": used,
                "candidates": used + int(left_out),
                "spec_status": _spec(metrics, reason),
                "warnings": [],
                "excluded": reason,
                "acquisition": {} if set_point is None else {"set_point_pct": set_point},
                "metrics": metrics,
            }
        )
    return channels


def _spec(metrics: Row, excluded: str | None) -> str:
    """Compare a power with its specified minimum, as PowerWidget's status does.

    The widget works this out for its reports and does not store it.
    """
    if excluded is not None or "pct_of_spec" not in metrics:
        return "NOT EVALUATED"
    return "FAIL" if metrics["pct_of_spec"]["value"] < 100 else "PASS"


def _power_approvals(db: sqlite3.Connection, issued: list[Row]) -> list[Row]:
    named = {r["id"]: r for r in issued}
    return [
        {
            "utc": r["signed_at"],
            "user": r["signed_by"],
            "report_name": named[r["report_id"]]["path"].rpartition("/")[2],
            "report_sha256": named[r["report_id"]]["sha256"],
            "decision": r["decision"],
            "meaning": r["meaning"],
            "uuid": named[r["report_id"]]["uuid"],
        }
        for r in _rows(db, "SELECT * FROM approvals ORDER BY id")
    ]


_READERS = {PSF: _psf, MT: _mt, PW: _power}


def listed(folders: Iterable[Path], issued: Iterable[Row]) -> list[Path]:
    """Return the files of reports a widget lists itself, in every format (ANA-11).

    Two instruments may have reports of one name. The folders above a file tell
    them apart, as far as they are the same on the workstation and on the drive.
    """
    places = list(folders)
    found: set[Path] = set()
    for report in issued:
        *above, name = report["path"].split("/")
        stem = name.rpartition(".")[0]
        near: dict[int, set[Path]] = {}
        for path in (p for f in places for p in f.rglob(f"{glob.escape(stem)}.*")):
            if path.suffix.lower() in {".html", ".pdf"}:
                pairs = zip(reversed(above), reversed(path.parent.parts), strict=False)
                same = sum(1 for _ in itertools.takewhile(lambda p: p[0] == p[1], pairs))
                near.setdefault(same, set()).add(path)
        found |= near[max(near)] if near else set()
    return sorted(found)


def reports(folders: Iterable[Path], file_name: str) -> list[Path]:
    """Return the widget reports made of an image; they carry its name (ANA-11)."""
    stem = _UNSAFE.sub("-", Path(file_name).stem.removesuffix(".ome")).strip(" .").lower()
    found = {
        path
        for folder in folders
        for pattern in ("*.html", "*.pdf")
        for path in folder.rglob(pattern)
        if re.search(rf"(?<![a-z0-9]){re.escape(stem)}(?![a-z0-9])", path.stem.lower())
    }
    return sorted(found)


def signature(path: Path, digest: str, approvals: Iterable[Row]) -> tuple[bool | None, str]:
    """Say whether a report is signed and unchanged: yes, no, or (``None``) not signed."""
    known = list(approvals)
    same = [a for a in known if a["report_sha256"] == digest]
    if same:
        last = same[-1]
        return last["decision"] == "approved", (
            f"{last['decision']} by {last['user']} on {last['utc'][:10]}; unchanged since"
        )
    if any(a["report_name"] == path.name for a in known):
        return False, "a report of this name was signed, but this file is not the one"
    return None, "not signed"


def delivery(folders: Iterable[Path]) -> list[Row]:
    """Return what each automated widget last said about itself (ANA-10)."""
    found = []
    for folder in folders:
        for pattern in ("*STATUS.json", "*/*STATUS.json", "*/*/*STATUS.json"):
            for path in sorted(folder.glob(pattern)):
                try:
                    data = json.loads(path.read_text("utf-8"))
                    found.append(
                        {
                            "folder": str(path.parent),
                            "updated": str(data["updated_utc"]),
                            "overall": str(data["overall"]),
                            "errors": int(data["run_errors"]),
                        }
                    )
                except (OSError, ValueError, KeyError, TypeError) as exc:
                    found.append(
                        {"folder": str(path.parent), "overall": f"unreadable: {exc}", "errors": 1}
                    )
    return found


def _main() -> None:
    """Print one backup as JSON, for :func:`read_apart`."""
    try:
        answer = asdict(read_backup(Path(sys.argv[1])))
    except BackupError as exc:
        answer = {"error": str(exc)}
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
    json.dump(answer, sys.stdout)


if __name__ == "__main__":
    _main()
