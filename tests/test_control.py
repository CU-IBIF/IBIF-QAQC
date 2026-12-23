"""Signatures, baselines, limits, assessments, and the review."""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import replace
from datetime import date, timedelta
from functools import partial
from itertools import pairwise
from pathlib import Path
from typing import Any

import pytest

from ibifqa.adapters.workbook import EXTRA
from ibifqa.config import EXAMPLE
from ibifqa.services import (
    collect,
    control,
    planning,
    problems,
    results,
    schedule,
    signing,
    status,
    visits,
    westgard,
)
from ibifqa.services.control import Judged, Overview, Rules
from ibifqa.services.results import Point, Series
from ibifqa.services.schedule import RuleError
from ibifqa.shared.folder import DataFolder
from ibifqa.shared.identity import Actor
from ibifqa.shared.locks import Session
from ibifqa.store.records import Reader, Record, Writer

SAMPLES = json.loads(Path(__file__).with_name("data").joinpath("westgard.json").read_text())
MAX, DEE, OLA = Actor("Max", "max", "PC1"), Actor("Dee", "dee", "PC2"), Actor("Ola", "ola", "PC3")
"""The manager, the director, and an operator."""
WORD = "correct horse"
START = date(2027, 1, 4)
METRICS = results.load_metrics()
FORMS = collect.load_forms(EXAMPLE / "forms.yaml")
CO2 = "CO2 as-found error"


class Hub:
    """The hub as several people use it."""

    def __init__(self, folder: DataFolder) -> None:
        self.folder = folder

    def __call__(self, actor: Actor, apply: Callable[[Writer], Any]) -> Any:
        session = Session(self.folder.home)
        try:
            return self.folder.change(session, actor, "test", apply)
        finally:
            session.stop()

    def put(self, kind: str, key: str, actor: Actor = OLA, **data: Any) -> Record:
        def apply(w: Writer) -> Record:
            old = w.get(kind, key)
            base = old.revision if old else 0
            return w.put(kind, key, {**(old.data if old else {}), **data}, base=base, reason="t")

        found: Record = self(actor, apply)
        return found

    def task(self, key: str, code: str, day: date, asset: str = "980", **data: Any) -> Record:
        fields = {"id": key, "due": day.isoformat(), "asset": asset, "code": code}
        return self.put("task", key, **{**fields, "status": "Planned", **data})

    def done(self, key: str, code: str, day: date, asset: str = "980", **data: Any) -> Record:
        extra = {"status": "Done", "completed": day.isoformat(), **data}
        return self.task(key, code, day, asset, **extra)

    def read(self, ask: Callable[[Reader], Any]) -> Any:
        with self.folder.read() as reader:
            return ask(reader)

    def get(self, kind: str, key: str) -> Record:
        found = self.read(lambda r: r.get(kind, key))
        assert isinstance(found, Record)
        return found

    def view(self) -> Overview:
        found: Overview = self.read(lambda r: control.overview(r, METRICS))
        return found


@pytest.fixture
def hub(tmp_path: Path) -> Hub:
    (tmp_path / "home").mkdir()
    hub = Hub(DataFolder.create(tmp_path / "home", tmp_path / "local"))
    for actor in (MAX, DEE, OLA):
        hub.put("person", actor.account, actor, name=actor.person, account=actor.account)
    hub(MAX, lambda w: signing.set_role(w, hub.get("person", "max"), "Approver"))
    hub(MAX, lambda w: signing.set_role(w, hub.get("person", "dee"), "Approver"))
    for actor in (MAX, DEE):
        hub(actor, lambda w: signing.set_passphrase(w, WORD))
    hub.put("asset", "980", id="980", name="LSM 980", tier="A", state="Active")
    return hub


def series(values: list[float], **changes: Any) -> Series:
    points = tuple(
        Point(START + timedelta(days=7 * i), v, f"s{i}", f"T{i}", None)
        for i, v in enumerate(values)
    )
    found = Series(
        metric="fwhm",
        asset="980",
        objective="63x",
        mode="Airyscan",
        channel="green",
        lot="A",
        version=1,
        settings="",
        analysis="a",
        name="FWHM",
        unit="nm",
        tool="PSFWidget",
        points=points,
    )
    return replace(found, **changes)


def steady(count: int) -> list[float]:
    return [100 + (1 if i % 2 else -1) for i in range(count)]


def refuses(text: str) -> Any:
    return pytest.raises(RuleError, match=text)


# ------------------------------------------------------------------- signatures


@pytest.mark.req("REC-03", "REC-11", "REC-12")
def test_signatures(hub: Hub) -> None:
    record = hub.put("limit", "X", MAX, status="Proposed")

    def sign(actor: Actor, word: str = WORD, **options: Any) -> Any:
        return hub(actor, lambda w: signing.sign(w, record, {"a": 1}, "ok", word, **options))

    with refuses("Only a listed approver"):
        sign(OLA)
    with refuses("Only a listed approver"):
        sign(Actor("Max", "someone", "PC1"))  # another account, whatever its name
    with refuses("not right"):
        sign(DEE, "wrong horse")
    with refuses("other approver"):
        sign(MAX)
    assert hub.get("limit", "X").revision == 1  # nothing was half done
    signed = sign(DEE)
    assert hub.read(lambda r: signing.signature(r, signed)).person == "Dee"
    assert "Signed by Dee" in hub.read(lambda r: signing.describe(r, signed))
    changed = hub.put("limit", "X", MAX, a=2)
    assert hub.read(lambda r: signing.signature(r, changed)) is None
    assert "no longer valid" in hub.read(lambda r: signing.describe(r, changed))

    record = changed
    own = sign(MAX, own=True)
    assert "their own work" in hub.read(lambda r: signing.describe(r, own))
    assert len(hub.read(lambda r: signing.own_work(r, ""))) == 1


@pytest.mark.req("REC-11")
def test_roles_and_passphrases(hub: Hub) -> None:
    def role(actor: Actor, who: str, new: str) -> None:
        hub(actor, lambda w: signing.set_role(w, hub.get("person", who), new))

    with refuses("Only an approver"):
        role(OLA, "ola", "Approver")
    role(DEE, "max", "Operator")
    with refuses("another approver first"):
        role(DEE, "dee", "Reviewer")
    with refuses("8 characters"):
        hub(DEE, lambda w: signing.set_passphrase(w, "short", WORD))
    with refuses("present passphrase"):
        hub(DEE, lambda w: signing.set_passphrase(w, "another horse"))
    with refuses("Another approver"):
        hub(DEE, lambda w: signing.reset_passphrase(w, hub.get("person", "dee")))
    hub(DEE, lambda w: signing.reset_passphrase(w, hub.get("person", "max")))
    assert not hub.read(lambda r: signing.has_passphrase(r, "max"))
    assert WORD not in str(hub.read(lambda r: [p.data for p in r.all("person")]))


# ------------------------------------------------------------------- the engine


@pytest.mark.req("CTL-02")
def test_rules_are_those_of_psfwidget() -> None:
    for sample in SAMPLES["series"]:
        found = [sorted(str(rule) for rule in rules) for rules in westgard.evaluate(sample["z"])]
        assert found == sample["rules"]


@pytest.mark.req("CTL-02", "CTL-03")
@pytest.mark.parametrize("sample", SAMPLES["baselines"], ids=lambda s: str(len(s["values"])))
def test_baseline_values_are_those_of_psfwidget(hub: Hub, sample: dict[str, Any]) -> None:
    record = hub(MAX, lambda w: control.propose_baseline(w, series(sample["values"]), {}))
    assert record.data["mean"] == pytest.approx(sample["mean"], rel=1e-12)
    assert record.data["sd"] == pytest.approx(sample["sd"], rel=1e-12)


# -------------------------------------------------------------------- baselines


@pytest.mark.req("CTL-03", "CTL-05")
def test_a_baseline_is_provisional_until_signed(hub: Hub) -> None:
    line = series([*steady(20), 140.0])
    with refuses("at least 5"):
        hub(MAX, lambda w: control.propose_baseline(w, series(steady(4)), {}))
    with refuses("do not differ"):
        hub(MAX, lambda w: control.propose_baseline(w, series([1.0] * 6), {}))
    with refuses("reason for each"):
        hub(MAX, lambda w: control.propose_baseline(w, line, {"s0": " "}))
    draft = hub(MAX, lambda w: control.propose_baseline(w, line, {"s0": "bead cluster"}))
    assert (draft.data["n"], draft.data["left_out"]) == (20, {"s0": "bead cluster"})
    hub(MAX, lambda w: control.withdraw(w, draft, "not needed"))
    draft = hub(MAX, lambda w: control.propose_baseline(w, line, {}))
    assert {j.assessment for j in hub.read(lambda r: control.judge(line, control.rules(r)))} == {
        "Baseline"
    }
    hub(DEE, lambda w: control.approve_baseline(w, draft, WORD))
    judged = hub.read(lambda r: control.judge(line, control.rules(r)))
    assert [j.assessment for j in judged[19:]] == ["Baseline", "Warning"]
    assert "1_3s" in judged[-1].why

    # Another configuration, lot, or preset is not judged against it.
    others: tuple[dict[str, Any], ...] = (
        {"lot": "B"},
        {"objective": "40x"},
        {"analysis": "b"},
        {"version": 2},
    )
    for change in others:
        other = replace(line, **change)
        assert control.judge(other, hub.read(control.rules))[-1].baseline is None


@pytest.mark.req("CTL-03")
def test_fewer_than_20_need_a_reason(hub: Hub) -> None:
    draft = hub(MAX, lambda w: control.propose_baseline(w, series(steady(19)), {}))
    with refuses("19 of 20"):
        hub(DEE, lambda w: control.approve_baseline(w, draft, WORD))
    signed = hub(DEE, lambda w: control.approve_baseline(w, draft, WORD, few="new method"))
    assert "19 results: new method" in hub.read(lambda r: signing.describe(r, signed))


@pytest.mark.req("CTL-05", "SVC-05")
def test_a_new_baseline_keeps_the_old_one(hub: Hub) -> None:
    line = series([*steady(20), *[v + 10 for v in steady(20)]])
    first = hub(MAX, lambda w: control.propose_baseline(w, line, {}))
    first = hub(DEE, lambda w: control.approve_baseline(w, first, WORD))
    with refuses("is approved"):
        hub(MAX, lambda w: control.withdraw(w, first, "x"))
    with refuses("why a new baseline"):
        hub(MAX, lambda w: control.propose_baseline(w, line, {}))
    second = hub(MAX, lambda w: control.propose_baseline(w, line, {}, "new detector, see POST"))
    before = hub.read(lambda r: control.judge(line, control.rules(r)))
    assert before[25].assessment == "Warning"
    hub(DEE, lambda w: control.approve_baseline(w, second, WORD))
    judged = hub.read(lambda r: control.judge(line, control.rules(r)))
    assert {j.baseline.id for j in judged[:20] if j.baseline} == {first.id}
    assert {j.baseline.id for j in judged[20:] if j.baseline} == {second.id}
    assert second.data["replaces"] == first.id
    assert hub.get("baseline", first.id) == first
    changed = hub.put("baseline", first.id, mean=90.0)  # edited after the signature
    assert hub.read(lambda r: control.rules(r).baselines[changed.data["series"]])[0] != changed


# ----------------------------------------------------------- limits, assessments


def limit(hub: Hub, metric: str = "fwhm", **changes: Any) -> Record:
    values: dict[str, Any] = {"low": None, "high": 120.0, "source": "maker", "effective": START}
    values |= changes
    found: Record = hub(MAX, lambda w: control.set_limit(w, metric, "nm", **values))
    return found


@pytest.mark.req("CTL-04")
def test_limits_need_source_and_signature(hub: Hub) -> None:
    assert not hub.read(lambda r: r.all("limit"))
    for text, change in (
        ("source", {"source": " "}),
        ("lower or an upper", {"high": None}),
        ("below", {"low": 120.0}),
    ):
        with refuses(text):
            limit(hub, **change)
    record, line = limit(hub), series([130.0])

    def judged(line: Series = line) -> Judged:
        found: Judged = hub.read(lambda r: control.judge(line, control.rules(r)))[0]
        return found

    assert judged().assessment == "Baseline"
    hub(DEE, lambda w: control.approve_limit(w, record, WORD))
    assert judged().assessment == "Fail"
    assert judged(series([110.0])).assessment == "Pass"
    early = replace(line.points[0], day=START - timedelta(days=1))
    assert judged(replace(line, points=(early,))).assessment == "Baseline"
    narrow = limit(hub, asset="980", high=150.0)
    hub(DEE, lambda w: control.approve_limit(w, narrow, WORD))
    assert judged().assessment == "Pass"  # the instrument's own limit counts
    assert judged(replace(line, asset="SP8")).assessment == "Fail"


@pytest.mark.req("CTL-06", "ANA-09")
@pytest.mark.parametrize(
    ("value", "excluded", "pending", "baseline", "limits", "expected"),
    [
        (100, None, None, False, None, "Baseline"),
        (100, None, None, False, (90, 110), "Pass"),
        (120, None, None, False, (90, 110), "Fail"),
        (100, None, None, True, None, "Pass"),
        (108, None, None, True, None, "Warning"),
        (108, None, None, True, (90, 110), "Warning"),
        (120, None, None, True, (90, 110), "Fail"),
        (120, "saturated", None, True, (90, 110), "Invalid"),
        (120, None, "lot expired", True, (90, 110), "Pending"),
        (100, None, "lot expired", False, (90, 110), "Pending"),
        (120, "saturated", "lot expired", False, None, "Invalid"),
    ],
)
def test_every_assessment(
    value: float,
    excluded: str | None,
    pending: str | None,
    baseline: bool,
    limits: tuple[float, float] | None,
    expected: str,
) -> None:
    def record(kind: str, data: dict[str, Any]) -> Record:
        return Record(1, kind, "R", 1, data, "", "", "", "", "", "", "")

    line = series([value])
    line = replace(line, points=(replace(line.points[0], excluded=excluded, pending=pending),))
    base = record("baseline", {"mean": 100.0, "sd": 2.0, "start": "2026-01-01", "points": []})
    bounds = {"metric": "fwhm", "asset": "", "channel": "", "effective": "2026-01-01"}
    for relative in (False, True):
        if limits is None:
            found: tuple[Record, ...] = ()
        else:
            numbers = {"low": limits[0], "high": limits[1], "relative": relative, "unit": "nm"}
            found = (record("limit", bounds | numbers),)
        if relative and not baseline and expected in {"Pass", "Fail"}:
            continue  # a relative limit says nothing without a baseline; see below
        rules = Rules({control.key(line): (base,)} if baseline else {}, found, {})
        judged = control.judge(line, rules)[0]
        assert judged.assessment == expected
        if baseline and expected not in {"Invalid", "Pending"}:
            assert judged.relative == pytest.approx(value)


@pytest.mark.req("CTL-06")
def test_a_relative_limit_needs_a_baseline(hub: Hub) -> None:
    record = limit(hub, relative=True)
    hub(DEE, lambda w: control.approve_limit(w, record, WORD))
    assert hub.read(lambda r: control.judge(series([500.0]), control.rules(r)))[0].assessment == (
        "Baseline"
    )


# ------------------------------------------------------------- alerts and review


def co2(hub: Hub, value: float, task: str = "Q05-03", asset: str = "980") -> None:
    data: dict[str, Any] = {"task": task, "asset": asset, "metric": CO2, "value": value}
    data |= {"id": f"M-{task}", "unit": "pp", "date": START.isoformat(), "valid": "Yes"}
    hub.put("measurement", f"M-{task}", **data)


@pytest.mark.req("DEV-02", "DEV-06", "CTL-06")
def test_failures_wait_for_a_decision(hub: Hub) -> None:
    hub.done("Q05-03", "CO2", START)
    hub.task("Q05-09", "REVIEW", START + timedelta(days=4), "FAC")
    co2(hub, 0.9)
    assert not hub.view().alerts
    record = limit(hub, CO2, high=0.5)
    hub(DEE, lambda w: control.approve_limit(w, record, WORD))
    (alert,) = hub.view().alerts
    assert alert.failed
    with refuses("why this can be accepted"):
        hub(OLA, lambda w: control.decide(w, [(alert, control.ACCEPT, " ")]))
    hub(OLA, lambda w: control.decide(w, [(alert, control.ACCEPT, "probe moved")]))
    assert not hub.view().alerts
    co2(hub, 1.4)  # a corrected value is a new finding
    (alert,) = hub.view().alerts
    (problem,) = hub(OLA, lambda w: control.decide(w, [(alert, control.PROBLEM, "")]))
    assert problem.data["disposition"] == "Open"
    assert problem.data["task"] == "Q05-03"
    assert not hub.view().alerts

    found = hub.read(lambda r: status.summary(r, FORMS, START))
    assert found.new == 1
    assert len(found.problems) == 1
    hub(OLA, lambda w: status.finish_review(w, found, 0, "", START))
    assert hub.get("task", "Q05-09").data["status"] == "Done"
    assert hub.read(lambda r: status.summary(r, FORMS, START).since) == START.isoformat()


# ------------------------------------------------------------ problems, release


def problem(hub: Hub, **data: Any) -> Record:
    fields: dict[str, Any] = {
        "id": "DEV-1",
        "asset": "980",
        "trigger": "FWHM high",
        "disposition": "Open",
    }
    fields |= {"detected": START.isoformat(), "task": "Q05-03"}
    return hub.put("deviation", "DEV-1", **{**fields, **data})


@pytest.mark.req("DEV-03")
@pytest.mark.parametrize("old", problems.NEXT)
@pytest.mark.parametrize("new", [*problems.STATES, "Released"])
def test_every_transition(hub: Hub, old: str, new: str) -> None:
    record = problem(hub, disposition=old, corrective="aligned")

    def move(w: Writer) -> Record:
        return problems.update(w, record, new, {}, START)

    if new in problems.NEXT[old]:
        assert hub(MAX, move).data["disposition"] == new
    else:
        with pytest.raises(RuleError):
            hub(MAX, move)


@pytest.mark.req("DEV-04", "DEV-05")
def test_release_needs_everything(hub: Hub) -> None:
    record = problem(hub, disposition="Hold")

    def release(actor: Actor = DEE, **options: Any) -> Any:
        now = hub.get("deviation", "DEV-1")
        return hub(actor, lambda w: problems.release(w, now, WORD, START, **options))

    with refuses("what was done, the requalification criterion, a finished repeat"):
        release()
    texts = {"corrective": "aligned", "criterion": "FWHM below 120 nm"}
    record = hub(OLA, lambda w: problems.update(w, record, "Hold", texts, START))
    hub.task("Q05-03R1", "PSF", START)
    problem(hub, repeat="Q05-03R1", disposition="Hold")
    with refuses("finished repeat"):
        release()
    hub.done("Q05-03R1", "PSF", START, problem="DEV-2")
    with refuses("finished repeat"):
        release()
    hub.done("Q05-03R1", "PSF", START, problem=None)
    with refuses("finished repeat"):
        release(failed={"Q05-03R1"})
    with refuses("Only a listed approver"):
        release(OLA)
    released = release()
    assert released.data["disposition"] == "Released"
    with refuses("not on hold"):
        release()
    task = hub.done("Q05-03", "PSF", START, evidence="x")
    steps, gaps = hub.read(lambda r: status.chain(r, FORMS, task))
    assert any("Signed by Dee" in s for s in steps)
    assert not gaps
    problem(hub, impact="changed later", disposition="Released")
    assert "no longer valid" in hub.read(lambda r: status.chain(r, FORMS, task))[1][0]


@pytest.mark.req("DEV-04", "DEV-05")
def test_easing_a_hold_needs_a_signature(hub: Hub) -> None:
    record = problem(hub, disposition="Hold")
    with refuses("Only an approver can limit"):
        hub(OLA, lambda w: problems.update(w, record, "Hold", {"mode": "Airyscan"}, START))
    with refuses("Only an approver can ease"):
        hub(OLA, lambda w: problems.update(w, record, "Restricted", {}, START))
    with refuses("Say why"):
        hub(DEE, lambda w: problems.ease(w, record, "Airyscan", "", WORD))
    eased = hub(DEE, lambda w: problems.ease(w, record, "Airyscan", "confocal is fine", WORD))
    assert (eased.data["disposition"], eased.data["mode"]) == ("Restricted", "Airyscan")
    assert eased.data[EXTRA] == {"Only mode": "Airyscan"}


# ----------------------------------------------------------------- status board


@pytest.mark.req("DEV-07", "DEV-05", "AST-07", "NFR-13")
def test_status_board(hub: Hub) -> None:
    today = date.today()
    first = today - timedelta(days=10)

    def line(today: date = today) -> tuple[str, str]:
        (found,) = [
            n for n in hub.read(lambda r: status.board(r, hub.view().alerts, today)) if not n.mode
        ]
        return found.state, found.reason

    assert line() == (status.CHECK, "No finished check on record")
    hub.done("Q05-03", "CO2", first)
    assert line()[0] == status.FIT
    assert line(first + timedelta(days=30))[0] == status.FIT
    assert line(first + timedelta(days=31)) == (status.CHECK, "Last check more than 30 days ago")
    hub.task("Q05-05", "FAST", today - timedelta(days=1))
    assert line() == (status.CHECK, "FAST was due")
    hub.done("Q05-05", "FAST", today - timedelta(days=1), problem="DEV-9")
    hub.put("asset", "980", state="Dormant")
    assert line()[1].startswith("Out of use")
    hub.put("asset", "980", state="Active")
    assert line() == (status.CHECK, "Back in use; no check since")
    today = date.fromisoformat(hub.get("asset", "980").at[:10])  # the day in UTC
    hub.done("Q05-06", "FAST", today)
    assert line(today)[0] == status.FIT

    hub.task("Q05-07", "PSF", today - timedelta(days=1), status="Deferred")
    assert line(today)[1].endswith("; PSF deferred")

    problem(hub, disposition="Hold", mode="Airyscan")
    board = hub.read(lambda r: status.board(r, [], today))
    assert [(n.mode, n.state) for n in board] == [("", status.FIT), ("Airyscan", status.HOLD)]
    problem(hub, disposition="Hold", mode=None, trigger="<b>laser</b>")
    assert line(today) == (status.HOLD, "<b>laser</b> (DEV-1)")
    page = status.page(hub.read(lambda r: status.board(r, [], today)), today)
    assert "✖ On hold" in page
    assert today.isoformat() in page
    assert "<b>laser" not in page
    assert "http" not in page  # nothing is loaded from elsewhere
    assert len(set(status.SYMBOLS.values())) == len(status.SYMBOLS)


@pytest.mark.req("DEV-07")
def test_a_failure_shows_on_the_board_until_decided(hub: Hub) -> None:
    hub.done("Q05-03", "CO2", START)
    co2(hub, 0.9)
    record = limit(hub, CO2, high=0.5)
    hub(DEE, lambda w: control.approve_limit(w, record, WORD))
    alerts = hub.view().alerts
    (line,) = hub.read(lambda r: status.board(r, alerts, START))
    assert (line.state, line.reason) == (status.CHECK, "A result is outside an approved limit")


# ---------------------------------------------------------------- qualification


@pytest.mark.req("STU-02", "STU-03", "CTL-07")
def test_a_method_is_qualified_until_it_changes(hub: Hub) -> None:
    data: dict[str, Any] = {
        "tool": "PSFWidget",
        "asset": "980",
        "acquired": "2027-01-05",
        "channels": [],
    }
    data |= {"software": {"PSFWidget": "1.0"}, "profile_sha256": "a" * 64, "lot": "A"}
    data |= {"excluded": None, "task": "Q05-03", "file_name": "x.czi", "file_sha256": "0"}
    hub.put("widget_session", "s1", **data)

    def state() -> tuple[bool, str]:
        (method,) = hub.read(control.methods)
        found: tuple[bool, str] = hub.read(lambda r: control.qualified(r, method))
        return found

    assert state() == (False, "PSFWidget on 980 is not qualified")
    (method,) = hub.read(control.methods)
    with refuses("Name the studies"):
        hub(DEE, lambda w: control.qualify(w, method, "", WORD))
    with refuses("Only a listed approver"):
        hub(OLA, lambda w: control.qualify(w, method, "VAL-01", WORD))
    hub(DEE, lambda w: control.qualify(w, method, "PSFWidget VAL-01", WORD))
    assert state()[0]
    for name, new in (
        ("software", {"PSFWidget": "1.1"}),
        ("profile_sha256", "b" * 64),
        ("lot", "B"),
    ):
        hub.put("widget_session", "s2", **{**data, "acquired": "2027-01-12", name: new})
        assert "changed since" in state()[1]


# ---------------------------------------------------------------------- service


@pytest.mark.req("SVC-03", "SVC-04", "SVC-05", "DEV-07")
def test_a_visit_is_released_only_when_complete(hub: Hub) -> None:
    day = START + timedelta(days=10)
    entry = hub.put("service", "980", asset="980", equipment="LSM 980")
    hub.done("Q05-20", "PRE", day)
    hub.done("Q05-10", "FAST", START)
    visit = hub(OLA, lambda w: visits.record_visit(w, entry, day, "R-1.pdf", day))
    assert hub.read(lambda r: visits.missing(r, visit)) == [
        "what was changed",
        "a check after",
        "what it means for the baselines",
        "the criterion for release",
    ]
    (line,) = hub.read(lambda r: status.board(r, [], day))
    assert line.reason == "Serviced; not released yet"
    with refuses("Choose what"):
        hub(OLA, lambda w: visits.update(w, visit, {"effect": "none"}))
    texts: dict[str, str | None] = {
        "changes": "piezo",
        "effect": visits.EFFECTS[2],
        "criterion": "FWHM below 120",
    }
    visit = hub(OLA, lambda w: visits.update(w, visit, texts))
    with refuses("a check after"):
        hub(DEE, lambda w: visits.release(w, visit, WORD))
    hub.done("Q05-21", "POST", day)
    assert hub.read(lambda r: visits.evidence(r, visit)) == (["Q05-20", "Q05-10"], ["Q05-21"]) or (
        hub.read(lambda r: visits.evidence(r, visit)) == (["Q05-10", "Q05-20"], ["Q05-21"])
    )
    with refuses("Only a listed approver"):
        hub(OLA, lambda w: visits.release(w, visit, WORD))
    assert hub.read(visits.open_visits)
    visit = hub(DEE, lambda w: visits.release(w, visit, WORD))
    assert not hub.read(visits.open_visits)
    assert not hub.read(lambda r: r.all("baseline"))
    assert hub.get("service", "980").data["post"] == "Q05-21"
    with refuses("cannot be changed"):
        hub(OLA, lambda w: visits.update(w, visit, {"changes": "x"}))


@pytest.mark.req("SVC-06")
def test_a_repair_leaves_maintenance_alone(hub: Hub) -> None:
    today = START + timedelta(days=20)
    day = START + timedelta(days=10)
    hub.put("asset", "980", name="LSM 980")
    entry = hub.put("service", "980", asset="980", visit="2026-10-01", interval_months=6)
    hub.put("deviation", "DEV-1", asset="980", trigger="no laser")
    hub.done("MFG-01", "MFG", day)

    def repair(**more: Any) -> Any:
        given = {"day": day, "why": "laser off", "vendor": "Acme", "problem": "DEV-1", **more}
        when, why = given.pop("day"), given.pop("why")
        return hub(OLA, lambda w: visits.record_repair(w, "980", when, why, today, **given))

    with refuses("what the repair was for"):
        repair(why=" ")
    with refuses("not taken place"):
        repair(day=today + timedelta(days=1))
    with refuses("no problem DEV-9"):
        repair(problem="DEV-9")
    first, second = repair(), repair(vendor="")
    assert first.id != second.id
    assert (first.data["vendor"], first.data["problem"]) == ("Acme", "DEV-1")
    assert second.data["vendor"] is None
    assert hub.get("service", "980").data == entry.data  # maintenance is due when it was
    assert [t.id for t in hub.read(visits.unrecorded)] == ["MFG-01"]  # and still to be recorded
    assert "a check before" not in hub.read(lambda r: visits.missing(r, first))
    assert "a check after" in hub.read(lambda r: visits.missing(r, first))

    hub(OLA, lambda w: visits.record_visit(w, entry, day, "", today, "Zeiss"))
    listed = hub.read(lambda r: visits.log(r, "980"))
    assert sorted(map(visits.kind, listed)) == [visits.PM, visits.REPAIR, visits.REPAIR]
    assert not hub.read(visits.unrecorded)


@pytest.mark.req("SVC-06", "SCH-10")
def test_a_repair_planned_by_hand_needs_one_record(hub: Hub) -> None:
    hub.put("asset", "980", name="LSM 980")
    hub.put("service", "980", asset="980")
    hub.task("Q05-30", "MFG", START, status="Done", completed=START.isoformat(), by_hand=True)
    found = hub.read(visits.unrecorded)
    assert [t.id for t in found] == ["Q05-30"]
    hub(OLA, lambda w: visits.remind(w, found, START))
    hub(OLA, lambda w: visits.record_repair(w, "980", START, "shutter", START))
    task = next(t for t in hub.read(lambda r: r.all("task")) if t.data.get("reminder"))
    assert task.data["status"] == "Done"
    assert not hub.read(visits.unrecorded)


@pytest.mark.req("SVC-04")
def test_results_before_and_after(hub: Hub) -> None:
    line = series([*steady(20), 120.0])
    draft = hub(MAX, lambda w: control.propose_baseline(w, line, {}))
    hub(DEE, lambda w: control.approve_baseline(w, draft, WORD))
    judged = tuple(hub.read(lambda r: control.judge(line, control.rules(r))))
    view = Overview(((line, judged),), ())
    day = line.points[-1].day - timedelta(days=1)
    (row,) = visits.compare(view, frozenset({"980"}), day)
    assert (row["Before"], row["After"], row["Baseline before"]) == (101.0, 120.0, 100.0)
    assert row["Change (%)"] == pytest.approx(100 * 19 / 101)


@pytest.mark.req("SCH-09")
def test_checks_move_with_the_visit(hub: Hub) -> None:
    day = date(2027, 2, 10)
    hub.task("Q10-1", "PRE", day - timedelta(days=1))
    hub.task("Q10-2", "MFG", day)
    hub.task("Q10-3", "POST", day + timedelta(days=1))
    hub.task("Q30-1", "PRE", day + timedelta(days=90))
    hub.done("Q02-1", "PRE", day - timedelta(days=2))
    new = day + timedelta(days=7)
    for old in (day, None):
        moves = hub.read(partial(visits.linked, asset="980", old=old, new=new))
        assert {t.id: d for t, d in moves} == {
            "Q10-1": new - timedelta(days=1),
            "Q10-2": new,
            "Q10-3": new + timedelta(days=1),
        }
    hub(OLA, lambda w: visits.move(w, moves, new))
    assert schedule.due(hub.get("task", "Q10-3")) == new + timedelta(days=1)


# --------------------------------------------------------------------- planning


@pytest.mark.req("SCH-07", "SCH-08")
def test_a_new_period(hub: Hub) -> None:
    for name, tier in (("SP8", "B"), ("CSU", "C"), ("OLD", "D"), ("FAC", None), ("GONE", "A")):
        hub.put("asset", name, id=name, name=name, tier=tier)
    hub.put("asset", "GONE", state="Dormant")
    hub.done("Q01-01", "PSF", START, "SP8", plan_min=33, week=1)
    hub.done("Q01-02", "FAST", START + timedelta(days=1), plan_min=10, week=1)
    wanted = hub.read(planning.cadences)
    assert not [c for c in wanted if c.asset == "GONE"]
    assert {c.weeks for c in wanted if (c.asset, c.code) == ("SP8", "PSF")} == {4}
    assert [c.minutes for c in wanted if (c.asset, c.code) == ("SP8", "PSF")] == [33]

    with refuses("Monday"):
        hub.read(lambda r: planning.draft(r, wanted, START + timedelta(days=1), 26))
    with refuses("already tasks"):
        hub.read(lambda r: planning.draft(r, wanted, START, 26))
    start = START + timedelta(days=7)
    plan = hub.read(lambda r: planning.draft(r, wanted, start, 26))
    assert not plan.over
    assert len({t["id"] for t in plan.tasks}) == len(plan.tasks)
    minutes: dict[int, float] = {}
    for task in plan.tasks:
        minutes[task["week"]] = minutes.get(task["week"], 0) + task["plan_min"]
        assert date.fromisoformat(task["due"]).weekday() < 5
    assert max(minutes.values()) <= schedule.DEFAULT_CAP
    for cadence in wanted:
        weeks = sorted(
            {
                t["week"]
                for t in plan.tasks
                if (t["asset"], t["code"]) == (cadence.asset, cadence.code)
            }
        )
        gaps = {b - a for a, b in pairwise(weeks)}
        assert gaps <= {cadence.weeks}
    first = next(t for t in plan.tasks if (t["asset"], t["code"]) == ("SP8", "PSF"))
    assert date.fromisoformat(first["due"]) <= START + timedelta(weeks=4)

    with refuses("Only a listed approver"):
        hub(OLA, lambda w: planning.adopt(w, plan, WORD))
    assert not hub.read(lambda r: r.all("plan"))
    signed = hub(DEE, lambda w: planning.adopt(w, plan, WORD))
    assert hub.read(lambda r: signing.signature(r, signed))
    assert hub.get("task", plan.tasks[0]["id"]).data["status"] == "Planned"


@pytest.mark.req("SCH-08")
def test_coverage(hub: Hub) -> None:
    fast = [c for c in hub.read(planning.cadences) if (c.asset, c.code) == ("980", "FAST")]

    def problem_on(day: date) -> str:
        found: str = hub.read(lambda r: planning.coverage(r, fast, day))[0].problem
        return found

    hub.done("Q05-01", "FAST", START)
    assert problem_on(START) == "nothing planned"
    hub.task("Q06-01", "FAST", START + timedelta(days=7))
    assert problem_on(START) == ""
    assert problem_on(START + timedelta(days=8)) == "overdue"
    hub.task("Q06-01", "FAST", START + timedelta(days=21))
    assert problem_on(START) == "21 days between checks"


@pytest.mark.req("STU-01")
def test_studies_name_their_tool(hub: Hub) -> None:
    for tool in ("PSFWidget", "MicrotubuleWidget"):
        hub.put("study", f"{tool} VAL-01", id="VAL-01", tool=tool, status="Planned")
    assert len(hub.read(lambda r: r.all("study"))) == 2


# ------------------------------------------------- changing limits and schedule


@pytest.mark.req("CTL-04", "REC-04")
def test_a_changed_limit_keeps_the_one_before_it(hub: Hub) -> None:
    later = START + timedelta(days=10)
    first = limit(hub, "Laser power", high=5.0, passphrase=WORD)
    assert first.data["status"] == "Approved"
    with refuses("why"):
        limit(hub, "Laser power", high=6.0, effective=later)
    with refuses("holds from"):
        limit(hub, "Laser power", high=6.0, reason="x", effective=START - timedelta(days=1))
    change: dict[str, Any] = {"high": 6.0, "reason": "new laser", "effective": later}

    def in_force(day: date) -> list[Any]:
        return [r.data["high"] for r in hub.read(lambda r: control.limits_in_force(r, day))]

    # An operator can enter it; it waits for a signature.
    hub(
        OLA,
        lambda w: control.set_limit(w, "Laser power", "mW", low=None, source="maker", **change),
    )
    assert in_force(later) == [5.0]
    hub(DEE, lambda w: control.approve_limit(w, hub.get("limit", "LIM-002"), WORD))
    assert in_force(later) == [6.0]
    assert in_force(START) == [5.0]
    assert hub.get("limit", first.id) == first
    rows = hub.read(control.limit_history)
    assert [(r["By"], r["Before"], r["Why"]) for r in rows] == [
        ("Ola", "at most 5 nm (LIM-001)", "new laser"),
        ("Max", "none", ""),
    ]
    # Ending it is a change like any other.
    end: dict[str, Any] = {
        "high": None,
        "source": "",
        "reason": "laser removed",
        "passphrase": WORD,
    }
    limit(hub, "Laser power", effective=later + timedelta(days=5), **end)
    assert in_force(later) == [6.0]
    assert in_force(later + timedelta(days=5)) == []
    line = replace(series([5.5] * 4), metric="Laser power")
    judged = hub.read(lambda r: control.judge(line, control.rules(r)))
    assert [j.assessment for j in judged] == ["Fail", "Fail", "Pass", "Baseline"]


@pytest.mark.req("SCH-10")
def test_a_task_is_added_by_hand(hub: Hub) -> None:
    hub.put("week", "5", week=5, start=START.isoformat(), cap=240)
    hub.task("Q05-03", "FAST", START)
    day = START + timedelta(days=2)
    task = hub(OLA, lambda w: schedule.add(w, "980", "PSF", day, "Beads again", 30))
    assert (task.id, task.data["week"], task.data["status"]) == ("Q05-04", 5, "Planned")
    with refuses("what is to be done"):
        hub(OLA, lambda w: schedule.add(w, "980", "PSF", day, " ", 30))


@pytest.mark.req("SVC-03", "SCH-10")
def test_a_service_without_a_visit_becomes_a_task(hub: Hub) -> None:
    hub.put("service", "980", asset="980", equipment="LSM 980")
    hub.done("MFG-01", "MFG", START)
    found = hub.read(visits.unrecorded)
    assert [t.id for t in found] == ["MFG-01"]
    today = START + timedelta(days=5)
    hub(OLA, lambda w: visits.remind(w, found, today))
    assert not hub.read(visits.unrecorded)  # asked once
    task = next(t for t in hub.read(lambda r: r.all("task")) if t.data.get("reminder"))
    assert "MFG-01" in task.data["activity"]
    hub(
        OLA,
        lambda w: visits.record_visit(w, hub.get("service", "980"), START, "R-1", today),
    )
    assert hub.get("task", task.id).data["status"] == "Done"
    assert not hub.read(visits.unrecorded)


@pytest.mark.req("SCH-07")
def test_the_schedule_is_rebuilt(hub: Hub) -> None:
    for n in range(6):
        hub.task(f"Q{n + 1:02d}-01", "FAST", START + timedelta(weeks=n), week=n + 1, plan_min=20)
    hub.done("Q02-01", "FAST", START + timedelta(weeks=1), week=2, plan_min=20)
    keep = {"MFG-1": "MFG", "V-1": "VALID", "Q03-01R1": "FAST", "Q03-09": "PSF"}
    for key, code in keep.items():
        more: dict[str, Any] = {"repeat_of": "Q03-01"} if "R1" in key else {}
        more |= {"by_hand": True} if key == "Q03-09" else {}
        hub.task(key, code, START + timedelta(weeks=2, days=1), week=3, plan_min=200, **more)
    now = hub.read(planning.cadences)
    rows: list[dict[str, Any]] = [{"asset": "980", "code": "FAST", "weeks": 2, "minutes": 25.0}]
    with refuses("reason"):
        hub(OLA, lambda w: planning.set_cadences(w, now, rows, ""))
    with refuses("once"):
        hub(OLA, lambda w: planning.set_cadences(w, now, rows * 2, "x"))
    hub(OLA, lambda w: planning.set_cadences(w, now, rows, "less often"))
    wanted = hub.read(planning.cadences)
    assert [(c.code, c.weeks, c.minutes) for c in wanted] == [("FAST", 2, 25.0)]
    start = START + timedelta(weeks=1)
    with refuses("already tasks"):
        hub.read(lambda r: planning.draft(r, wanted, start, 5))
    plan = hub.read(lambda r: planning.draft(r, wanted, start, 5, rebuild=True))
    assert [t.id for t in plan.replaced] == ["Q03-01", "Q04-01", "Q05-01", "Q06-01"]
    assert len({t["id"] for t in plan.tasks} | {t.id for t in plan.replaced}) == 4 + len(
        plan.tasks
    )
    assert plan.over == ("week of 2027-01-18: 800 min",) or len(plan.over) == 1
    before = hub.read(lambda r: {t.id: t for t in r.all("task")})
    hub(DEE, lambda w: planning.adopt(w, plan, WORD))
    after = hub.read(lambda r: {t.id: t for t in r.all("task")})
    assert {i for i, t in after.items() if i in before and t != before[i]} == {
        "Q03-01",
        "Q04-01",
        "Q05-01",
        "Q06-01",
    }
    assert after["Q03-01"].data["status"] == "Cancelled"
    # Rebuilding again replaces the generated tasks and nothing else.
    again = hub.read(lambda r: planning.draft(r, wanted, start, 5, rebuild=True))
    assert {t.id for t in again.replaced} == {t["id"] for t in plan.tasks}
