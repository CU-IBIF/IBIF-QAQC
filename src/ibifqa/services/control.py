"""Baselines, limits, and what a result means (CTL, DEV-02, ANA-09, STU-02).

Nothing passes or fails without an approver's signature: until a baseline or a
limit is signed, a result is only ``Baseline``, ``Pending``, or ``Invalid``.
"""

from __future__ import annotations

import hashlib
import json
import statistics
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import date
from typing import Any

from ibifqa.adapters.layout import BY_KIND
from ibifqa.adapters.workbook import EXTRA
from ibifqa.services import signing, westgard
from ibifqa.services.registers import same_instrument
from ibifqa.services.results import SESSION, Metric, Point, Series, history
from ibifqa.services.schedule import RuleError, report
from ibifqa.store.records import Reader, Record, Writer

WANTED = 20
"""Independent sessions a baseline should have (PSFWidget's default)."""
FEWEST = 5
"""With fewer there is no useful spread at all (PSFWidget's rule)."""

RELATIVE = "100 × value / baseline mean, v1"
"""How a value relative to its baseline is worked out (ANA-09)."""

NOT_QUALIFIED = "Not for release decisions"
_WORST = ("Fail", "Warning", "Invalid", "Pending", "Baseline", "Pass")


def key(series: Series) -> str:
    """Return a short name for everything that makes results comparable."""
    parts = [
        series.metric,
        series.asset,
        series.objective,
        series.mode,
        series.channel,
        series.lot,
        series.version,
        series.settings,
        series.analysis,
    ]
    return hashlib.sha256(json.dumps(parts).encode()).hexdigest()[:12]


def title(series: Series) -> str:
    """Name a series for people."""
    parts = [series.asset, series.objective, series.mode, series.channel]
    parts.append(f"lot {series.lot}" if series.lot else "lot unknown")
    parts.append(series.settings)
    return " · ".join(p for p in parts if p)


# ------------------------------------------------------------ approved documents


@dataclass(frozen=True)
class Rules:
    """The signed baselines and limits, read once."""

    baselines: Mapping[str, tuple[Record, ...]]
    """By series, oldest first. A baseline holds until the next one starts."""
    limits: tuple[Record, ...]
    same: Mapping[str, frozenset[str]]


def rules(reader: Reader) -> Rules:
    """Read everything that is approved and unchanged since."""
    signed: dict[str, list[Record]] = {}
    for record in reader.all("baseline"):
        if record.data.get("status") == "Approved" and signing.signature(reader, record):
            signed.setdefault(str(record.data.get("series")), []).append(record)
    limits = [
        r
        for r in reader.all("limit")
        if r.data["status"] == "Approved" and signing.signature(reader, r)
    ]
    return Rules(
        {k: tuple(sorted(v, key=lambda r: str(r.data["start"]))) for k, v in signed.items()},
        tuple(limits),
        {r.id: same_instrument(reader, r.id) for r in reader.all("asset")},
    )


def _limit_for(rules: Rules, series: Series, day: date) -> Record | None:
    """Return the most specific limit in force; among equals the newest."""
    fits = [
        r
        for r in rules.limits
        if r.data["metric"] == series.metric
        and r.data["effective"] <= day.isoformat()
        and (
            not r.data["asset"] or r.data["asset"] in rules.same.get(series.asset, {series.asset})
        )
        and (not r.data["channel"] or r.data["channel"] == series.channel)
    ]
    return max(
        fits,
        key=lambda r: (bool(r.data["asset"]), bool(r.data["channel"]), r.data["effective"], r.seq),
        default=None,
    )


# -------------------------------------------------------------------- judgement


@dataclass(frozen=True)
class Judged:
    """A result and what it means."""

    point: Point
    assessment: str
    why: str
    baseline: Record | None = None
    limit: Record | None = None
    z: float | None = None
    relative: float | None = None
    """Percent of the baseline's mean."""


def judge(series: Series, rules: Rules) -> list[Judged]:
    """Assess every result of a series (CTL-02, CTL-06)."""
    baselines = rules.baselines.get(key(series), ())
    in_force = [
        next((b for b in reversed(baselines) if b.data["start"] <= p.day.isoformat()), None)
        for p in series.points
    ]
    scores: list[float | None] = []
    for point, baseline in zip(series.points, in_force, strict=True):
        usable = baseline is not None and point.excluded is None and point.pending is None
        scores.append(
            (point.value - baseline.data["mean"]) / baseline.data["sd"]
            if baseline is not None and usable
            else None
        )
    broken: dict[int, set[westgard.Rule]] = {}
    for baseline in baselines:  # patterns start anew with every baseline
        chosen = [i for i, b in enumerate(in_force) if b is baseline]
        found = westgard.evaluate([scores[i] for i in chosen])
        broken |= dict(zip(chosen, found, strict=True))
    return [
        _judge(series, point, baseline, scores[i], broken.get(i, set()), rules)
        for i, (point, baseline) in enumerate(zip(series.points, in_force, strict=True))
    ]


def _judge(
    series: Series,
    point: Point,
    baseline: Record | None,
    z: float | None,
    broken: set[westgard.Rule],
    rules: Rules,
) -> Judged:
    if point.excluded is not None:
        return Judged(point, "Invalid", f"excluded: {point.excluded}")
    if point.pending is not None:
        return Judged(point, "Pending", point.pending)
    limit = _limit_for(rules, series, point.day)
    relative = 100 * point.value / baseline.data["mean"] if baseline else None
    value: float | None = point.value
    if limit is not None and limit.data["relative"]:
        value = relative
    judged = Judged(point, "Pass", "", baseline, limit, z, relative)
    within = None
    if limit is not None and value is not None:
        low, high = limit.data["low"], limit.data["high"]
        within = (low is None or value >= low) and (high is None or value <= high)
        if not within:
            return replace(judged, assessment="Fail", why=f"outside {limits_text(limit)}")
    if baseline is not None and point.session in baseline.data["points"]:
        return replace(judged, assessment="Baseline", why=f"part of {baseline.id}")
    if baseline is not None and broken:
        names = ", ".join(sorted(broken))
        return replace(judged, assessment="Warning", why=f"{names} against {baseline.id}")
    if baseline is not None or within:
        return judged
    return replace(judged, assessment="Baseline", why="no approved baseline or limit yet")


def limits_text(limit: Record) -> str:
    """Write a limit as a range."""
    low, high = limit.data["low"], limit.data["high"]
    unit = "% of the baseline" if limit.data["relative"] else str(limit.data["unit"])
    if low is None or high is None:
        text = f"at least {low:g}" if high is None else f"at most {high:g}"
    else:
        text = f"{low:g} to {high:g}"
    return f"{text} {unit} ({limit.id})"


# -------------------------------------------------------------------- baselines


def _next_id(reader: Reader, kind: str, start: str) -> str:
    taken = {r.id for r in reader.all(kind)}
    return next(i for n in range(1, 10000) if (i := f"{start}-{n:03d}") not in taken)


def propose_baseline(
    writer: Writer, series: Series, left_out: Mapping[str, str], reason: str = ""
) -> Record:
    """Work out a provisional baseline from a series (CTL-03, CTL-05).

    ``left_out`` maps results not to use to the reason. The first 20 usable
    results after the present baseline's own are taken. A second baseline needs a
    reason, which should name the evidence that bridges the two.
    """
    earlier = rules(writer).baselines.get(key(series), ())
    if earlier and not reason.strip():
        raise RuleError("Say why a new baseline is needed and what connects it to the old one.")
    if any(not why.strip() for why in left_out.values()):
        raise RuleError("Give a reason for each result that is left out.")
    used = {i for b in earlier for i in b.data["points"]}
    after = earlier[-1].data["start"] if earlier else ""
    chosen = [
        p
        for p in series.points
        if p.excluded is None
        and p.pending is None
        and p.session not in left_out
        and p.session not in used
        and p.day.isoformat() > after
    ][:WANTED]
    if len(chosen) < FEWEST:
        raise RuleError(f"A baseline needs at least {FEWEST} usable results; {len(chosen)} are.")
    values = [p.value for p in chosen]
    spread = statistics.stdev(values)
    if spread <= 0:
        raise RuleError("The results do not differ at all, so there is no spread to judge by.")
    record_id = _next_id(writer, "baseline", "BL")
    data: dict[str, Any] = {c.key: None for c in BY_KIND["baseline"].columns if not c.formula}
    data |= {
        "id": record_id,
        "asset": series.asset,
        "objective": series.objective,
        "mode": " / ".join(p for p in (series.mode, series.channel) if p),
        "metric": f"{series.name} ({series.unit})" if series.unit else series.name,
        "preset": f"definition v{series.version}, analysis {series.analysis or 'none'}",
        "lot": series.lot,
        "sessions": "; ".join(p.session for p in chosen),
        "n": len(chosen),
        "mean": statistics.fmean(values),
        "sd": spread,
        "status": "Provisional",
        "change": reason.strip() or None,
        "series": key(series),
        "points": [p.session for p in chosen],
        "left_out": dict(left_out),
        "start": chosen[0].day.isoformat(),
        "replaces": earlier[-1].id if earlier else None,
    }
    return writer.put("baseline", record_id, data, base=0)


def approve_baseline(
    writer: Writer, record: Record, passphrase: str, *, few: str = "", own: bool = False
) -> Record:
    """Freeze a baseline with an approver's signature.

    ``few`` is the reason for approving one with fewer than 20 results.
    """
    if record.data.get("status") != "Provisional" or not record.data.get("series"):
        raise RuleError(f"{record.id} cannot be approved.")
    if record.data["n"] < WANTED and not few.strip():
        raise RuleError(f"It has {record.data['n']} of {WANTED} results. Say why that is enough.")
    meaning = "baseline approved"
    if record.data["n"] < WANTED:
        meaning += f" with {record.data['n']} results: {few.strip()}"
    changes = {
        "status": "Approved",
        "approval": f"{writer.actor.person}, {date.today().isoformat()}",
    }
    return signing.sign(writer, record, changes, meaning, passphrase, own=own)


def withdraw(writer: Writer, record: Record, reason: str) -> Record:
    """Give up a draft baseline or limit. What was approved stays; a new one replaces it."""
    if record.data["status"] == "Approved" and signing.signature(writer, record):
        raise RuleError(f"{record.id} is approved. Replace it with a new one instead.")
    if not reason.strip():
        raise RuleError("Please give a reason.")
    data = {**record.data, "status": "Retired"}
    return writer.put(record.kind, record.id, data, base=record.revision, reason=reason)


# ----------------------------------------------------------------------- limits


def propose_limit(
    writer: Writer,
    metric: str,
    unit: str,
    *,
    asset: str = "",
    channel: str = "",
    low: float | None,
    high: float | None,
    relative: bool = False,
    source: str,
    effective: date,
) -> Record:
    """Enter a specification limit; it counts once an approver has signed it (CTL-04)."""
    if low is None and high is None:
        raise RuleError("Give a lower or an upper limit.")
    if low is not None and high is not None and low >= high:
        raise RuleError("The lower limit must be below the upper one.")
    if not metric or not source.strip():
        raise RuleError("Give the value it applies to and the source of the limit.")
    record_id = _next_id(writer, "limit", "LIM")
    data = {
        "id": record_id,
        "metric": metric,
        "unit": unit,
        "asset": asset,
        "channel": channel.strip(),
        "low": low,
        "high": high,
        "relative": relative,
        "source": source.strip(),
        "effective": effective.isoformat(),
        "status": "Proposed",
    }
    return writer.put("limit", record_id, data, base=0)


def approve_limit(writer: Writer, record: Record, passphrase: str, *, own: bool = False) -> Record:
    """Put a limit into force."""
    if record.data["status"] != "Proposed":
        raise RuleError(f"{record.id} cannot be approved.")
    changes = {"status": "Approved"}
    return signing.sign(writer, record, changes, "limit approved", passphrase, own=own)


# ---------------------------------------------------------------- qualification

QUALIFICATION = "qualification"


@dataclass(frozen=True)
class Method:
    """A way of measuring on one instrument, as it was last used."""

    tool: str
    asset: str
    software: str
    profile: str
    lot: str

    @property
    def id(self) -> str:
        """Return the record ID of its qualification."""
        return f"{self.tool} on {self.asset}"

    def state(self) -> dict[str, str]:
        """Return what a qualification holds for."""
        return {"software": self.software, "profile": self.profile, "lot": self.lot}


def methods(reader: Reader) -> list[Method]:
    """Return each widget and instrument with the version, profile, and lot last used."""
    newest: dict[tuple[str, str], dict[str, Any]] = {}
    for record in reader.all(SESSION):
        data = record.data
        place = (data["tool"], data["asset"])
        if place not in newest or newest[place]["acquired"] < data["acquired"]:
            newest[place] = data
    return [
        Method(
            tool,
            asset,
            "; ".join(f"{k} {v}" for k, v in sorted(d["software"].items())),
            str(d["profile_sha256"] or "none")[:12],
            str(d.get("lot") or "unknown"),
        )
        for (tool, asset), d in sorted(newest.items())
    ]


def qualified(reader: Reader, method: Method) -> tuple[bool, str]:
    """Whether a method may be used for release decisions, and why not (CTL-07, STU-03)."""
    record = reader.get(QUALIFICATION, method.id)
    if record is None or not signing.signature(reader, record):
        return False, f"{method.id} is not qualified"
    changed = [k for k, v in method.state().items() if record.data[k] != v]
    if changed:
        return False, f"{method.id}: {', '.join(changed)} changed since it was qualified"
    return True, signing.describe(reader, record)


def qualify(writer: Writer, method: Method, evidence: str, passphrase: str) -> Record:
    """Say by signature that a method is fit for release decisions (STU-02)."""
    if not evidence.strip():
        raise RuleError("Name the studies or reports this rests on.")
    data = {"tool": method.tool, "asset": method.asset, **method.state()}
    record = writer.get(QUALIFICATION, method.id)
    if record is None:
        record = writer.put(QUALIFICATION, method.id, data | {"evidence": None}, base=0)
    changes = {**data, "evidence": evidence.strip()}
    return signing.sign(
        writer, record, changes, "method qualified", passphrase, decision_only=True
    )


# ----------------------------------------------------------------- review queue


@dataclass(frozen=True)
class Alert:
    """One measurement with something to decide."""

    id: str
    day: date
    asset: str
    task: str
    findings: tuple[str, ...]
    failed: bool
    """Whether a value is outside an approved limit."""


@dataclass(frozen=True)
class Overview:
    """Every result with its assessment."""

    series: tuple[tuple[Series, tuple[Judged, ...]], ...]
    alerts: tuple[Alert, ...]
    """What nobody has decided yet, oldest first."""


def overview(reader: Reader, metrics: Mapping[str, Metric]) -> Overview:
    """Assess everything and list what needs a decision (DEV-02)."""
    approved = rules(reader)
    judged = tuple((s, tuple(judge(s, approved))) for s in history(reader, metrics))
    decided = {r.id: set(r.data["findings"]) for r in reader.all("decision")}
    found: dict[str, list[tuple[Series, Judged]]] = {}
    for series, results in judged:
        for result in results:
            if result.assessment in {"Warning", "Fail"}:
                found.setdefault(result.point.session, []).append((series, result))
    lines = {
        i: [f"{s.name} {r.point.value:.4g} {s.unit}: {r.assessment}, {r.why}" for s, r in items]
        for i, items in found.items()
    }
    alerts = [
        Alert(
            i,
            items[0][1].point.day,
            items[0][0].asset,
            items[0][1].point.task,
            tuple(sorted(lines[i])),
            any(r.assessment == "Fail" for _, r in items),
        )
        for i, items in found.items()
    ]
    for record in reader.all(SESSION):
        bad = [c for c in record.data["channels"] if str(c["spec_status"]).lower() == "fail"]
        if bad and record.id not in found and record.data["excluded"] is None:
            day = date.fromisoformat(record.data["acquired"][:10])
            text = f"outside {record.data['tool']}'s own limits"
            place = (record.data["asset"], record.data["task"])
            alerts.append(Alert(record.id, day, *place, (text,), False))
    open_ones = [a for a in alerts if set(a.findings) - decided.get(a.id, set())]
    return Overview(judged, tuple(sorted(open_ones, key=lambda a: (a.day, a.id))))


ACCEPT, PROBLEM = "Accept", "Open a problem"


def decide(writer: Writer, chosen: Sequence[tuple[Alert, str, str]]) -> list[Record]:
    """Record what was decided about warnings and failures; return the problems opened."""
    problems = []
    for alert, action, reason in chosen:
        reason = reason.strip()
        if action not in {ACCEPT, PROBLEM}:
            raise RuleError(f"{alert.task}: choose what to do.")
        if action == ACCEPT and not reason:
            raise RuleError(f"{alert.task}: say why this can be accepted.")
        deviation = None
        if action == PROBLEM:
            text = "; ".join([*filter(None, [reason]), *alert.findings])
            deviation = report(writer, alert.task, alert.asset, date.today(), text)
            problems.append(deviation)
        record = writer.get("decision", alert.id)
        data = {
            "findings": list(alert.findings),
            "action": action,
            "reason": reason,
            "deviation": deviation.id if deviation else None,
            "task": alert.task,
            "asset": alert.asset,
        }
        base = record.revision if record else 0
        writer.put("decision", alert.id, data, base=base, reason="new findings" if record else "")
    return problems


# ----------------------------------------------------------------------- export


def worst(assessments: Iterable[str]) -> str:
    """Return the assessment that matters most."""
    return min(assessments, key=_WORST.index)


def for_export(reader: Reader, view: Overview) -> dict[tuple[str, str], dict[str, Any]]:
    """Return what the hub worked out, by sheet row, for the exported workbook."""
    decided = {r.id: r for r in reader.all("decision")}
    known = {m.id: qualified(reader, m)[0] for m in methods(reader)}
    tools = {r.id: f"{r.data['tool']} on {r.data['asset']}" for r in reader.all(SESSION)}
    rows: dict[tuple[str, str], dict[str, Any]] = {}
    for series, results in view.series:
        for result in results:
            for place in result.point.rows:
                row = rows.setdefault(place, {"all": []})
                row["all"].append(result.assessment)
                _more(row, place[0], series, result, decided.get(result.point.session))
    filled = {}
    for place, row in rows.items():
        final = worst(row.pop("all"))
        if final not in {"Baseline", "Pending"}:
            row["assessment"] = final
        if row:
            filled[place] = row
    for session, method in tools.items():
        if not known.get(method):
            for kind, start in (("psf", "PSF"), ("intensity", "INT")):
                for record_id in (f"{start}-{session}-{n}" for n in range(16)):
                    if (kind, record_id) in rows or reader.get(kind, record_id):
                        row = filled.setdefault((kind, record_id), {})
                        row.setdefault(EXTRA, {})["Use"] = NOT_QUALIFIED
    for record in reader.all("bpae"):
        pair = reader.get("widget_pair", str(record.data.get("session")))
        if pair is not None and not known.get(tools.get(pair.data["enhanced"], "")):
            row = filled.setdefault(("bpae", record.id), {})
            row.setdefault(EXTRA, {})["Use"] = NOT_QUALIFIED
    for baselines in rules(reader).baselines.values():
        for old in baselines[:-1]:
            filled[("baseline", old.id)] = {"status": "Retired"}
    return filled


def _more(
    row: dict[str, Any], kind: str, series: Series, result: Judged, decision: Record | None
) -> None:
    baseline = result.baseline
    if baseline is not None and kind == "intensity" and series.metric == "integrated_intensity":
        row["baseline"] = baseline.data["mean"]
    if baseline is not None and kind == "measurement":
        row["baseline"] = baseline.id
        row.setdefault(EXTRA, {})["Relative to baseline (%)"] = result.relative
    if decision is not None:
        columns = {c.key for c in BY_KIND[kind].columns}
        named = decision.data["deviation"]
        if "deviation" in columns:
            row |= {"reviewer": decision.person, "review_date": decision.at[:10]}
            row["deviation"] = named
        else:
            row["reviewer"] = " / ".join(filter(None, [decision.person, named]))
