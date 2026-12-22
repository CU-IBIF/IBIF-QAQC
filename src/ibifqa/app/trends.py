"""Charts of results over time, with their baselines (CTL-01, CTL-03)."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

import altair as alt
import pandas as pd
import streamlit as st

from ibifqa.app.context import Context
from ibifqa.app.decisions import sign_box
from ibifqa.services import control, signing
from ibifqa.services.control import Judged, Overview
from ibifqa.services.registers import same_instrument
from ibifqa.services.results import READINGS, Series
from ibifqa.store.records import Record

INK, GREY, LINE, WARN, BAD = "#191919", "#666666", "#257de0", "#fbb315", "#dc3c3d"
LOOKS = {
    "Pass": (LINE, "circle"),
    "Baseline": (LINE, "square"),
    "Pending": ("#9c9c9c", "circle"),
    "Warning": (WARN, "triangle-up"),
    "Fail": (BAD, "cross"),
    "Invalid": ("#c2c2c2", "diamond"),
}
"""Colour and shape of each assessment, so that neither is needed alone (NFR-13)."""


def chart(series: Series, judged: list[Judged], visits: list[date]) -> alt.LayerChart:
    """Draw a Levey-Jennings chart."""
    unit = f"{series.name} ({series.unit})" if series.unit else series.name
    points = pd.DataFrame(
        [
            {
                "day": pd.Timestamp(j.point.day),
                "value": j.point.value,
                "assessment": j.assessment,
                "why": j.why,
                "task": j.point.task,
            }
            for j in judged
        ]
    )
    x = alt.X("day:T", title=None, axis=alt.Axis(grid=False, format="%d %b %y", labelFlush=False))
    lined = any(result.baseline for result in judged)  # the SD lines serve as the grid
    axis = alt.Axis(gridColor="#e7e7e7", format="~g", grid=not lined)
    y = alt.Y(
        "value:Q",
        title=unit,
        scale=alt.Scale(zero=False),
        axis=axis,
    )
    layers: list[Any] = [*_limits(judged)]
    if visits:
        marks = pd.DataFrame({"day": pd.to_datetime(visits), "event": "Service"})
        rule = alt.Chart(marks).encode(x="day:T")
        layers.append(rule.mark_rule(color=GREY, strokeWidth=1.5))
        layers.append(rule.mark_text(align="left", dx=4, y=8, color=GREY).encode(text="event:N"))
    base = alt.Chart(points)
    usable = base.transform_filter(alt.datum.assessment != "Invalid")
    layers.append(usable.mark_line(color=LINE, strokeWidth=2).encode(x=x, y=y))
    present = [a for a in LOOKS if a in set(points["assessment"])]
    layers.append(
        base.mark_point(size=90, filled=True, opacity=1, stroke="white", strokeWidth=1).encode(
            x=x,
            y=y,
            color=alt.Color(
                "assessment:N",
                title=None,
                scale=alt.Scale(domain=present, range=[LOOKS[a][0] for a in present]),
            ),
            shape=alt.Shape(
                "assessment:N",
                title=None,
                scale=alt.Scale(domain=present, range=[LOOKS[a][1] for a in present]),
            ),
            tooltip=[
                alt.Tooltip("day:T", title="Taken"),
                alt.Tooltip("value:Q", title=unit, format=".4~g"),
                alt.Tooltip("assessment:N", title="Assessment"),
                alt.Tooltip("why:N", title="Why"),
                alt.Tooltip("task:N", title="Task"),
            ],
        )
    )
    drawn: alt.LayerChart = (
        alt.layer(*layers).properties(height=320).configure_legend(orient="top")
    )
    return drawn


def _limits(judged: list[Judged]) -> list[alt.Chart]:
    """Return lines for mean, 1 to 3 SD, and approved limits, each over the time it held."""
    rows, last = [], judged[-1].point.day + timedelta(days=7)
    spans: dict[tuple[str, str], tuple[Any, date, date]] = {}
    for result in judged:
        for kind, record in (("baseline", result.baseline), ("limit", result.limit)):
            if record is not None:
                first = spans.get((kind, record.id), (record, result.point.day, last))[1]
                spans[kind, record.id] = (record, first, result.point.day)
    newest = {k: max(s[2] for (n, _), s in spans.items() if n == k) for k in {n for n, _ in spans}}
    for (kind, _), (record, first, end) in spans.items():
        until = last if end == newest[kind] else end
        data = record.data
        if kind == "baseline":
            for n in range(-3, 4):
                name = "mean" if n == 0 else f"{n:+d} SD"
                rows.append((data["mean"] + n * data["sd"], name, first, until, "spread"))
            continue
        scale = 1.0
        if data["relative"]:
            means = [r.baseline.data["mean"] for r in judged if r.limit is record and r.baseline]
            if not means:
                continue
            scale = means[-1] / 100
        for side in ("low", "high"):
            if data[side] is not None:
                label = f"limit {data[side] * scale:.4g}"
                rows.append((data[side] * scale, label, first, until, "limit"))
    if not rows:
        return []
    frame = pd.DataFrame(rows, columns=["value", "name", "from", "to", "kind"])
    frame["from"], frame["to"] = pd.to_datetime(frame["from"]), pd.to_datetime(frame["to"])
    lines = alt.Chart(frame).encode(x="from:T", x2="to:T", y="value:Q")
    inner = frame["name"].isin(["-1 SD", "+1 SD"])
    names = alt.Chart(frame[(~inner) & (frame["to"] == frame["to"].max())])
    return [
        lines.transform_filter(alt.datum.kind == "spread").mark_rule(
            color="#c2c2c2", strokeWidth=1
        ),
        lines.transform_filter(alt.datum.kind == "limit").mark_rule(
            color=GREY, strokeWidth=1.5, strokeDash=[6, 4]
        ),
        names.mark_text(align="left", dx=4, color=GREY).encode(
            x="to:T", y="value:Q", text="name:N"
        ),
    ]


def show(ctx: Context, view: Overview) -> None:
    """Choose a value and see its history, one chart for each comparable series."""
    if not view.series:
        st.info("No results yet.")
        return
    names = {s.metric: s.name for s, _ in view.series}
    left, right = st.columns(2)
    chosen = left.selectbox("Value", list(names), format_func=names.__getitem__)
    mine = [(s, list(j)) for s, j in view.series if s.metric == chosen]
    assets = sorted({s.asset for s, _ in mine})
    asset = right.selectbox("Instrument", assets)
    mine = [(s, j) for s, j in mine if s.asset == asset]
    same = same_instrument(ctx.reader, str(asset))
    visits = [
        date.fromisoformat(v.data["day"])
        for v in ctx.reader.all("visit")
        if v.data["asset"] in same
    ]
    known = {m.id: control.qualified(ctx.reader, m) for m in control.methods(ctx.reader)}
    st.caption("Results that differ in anything named above a chart are never put together.")
    for series, judged in mine:
        with st.container(border=True):
            st.write(f"**{control.title(series)}**")
            if series.tool != READINGS:
                good, why = known.get(f"{series.tool} on {series.asset}", (False, "not qualified"))
                if not good:
                    st.caption(f"{control.NOT_QUALIFIED}: {why}.")
            days = [v for v in visits if v >= judged[0].point.day]
            st.altair_chart(chart(series, judged, days), theme=None)
            with st.expander("Values"):
                st.dataframe(_table(series, judged), hide_index=True)
            _baseline(ctx, series, judged)


def _table(series: Series, judged: list[Judged]) -> pd.DataFrame:
    return pd.DataFrame(
        [
            {
                "Taken": j.point.day,
                f"{series.name} ({series.unit})" if series.unit else series.name: j.point.value,
                "Of baseline (%)": j.relative,
                "SD from mean": j.z,
                "Assessment": j.assessment,
                "Why": j.why,
                "Task": j.point.task,
            }
            for j in reversed(judged)
        ]
    )


def _baseline(ctx: Context, series: Series, judged: list[Judged]) -> None:
    """Show the baseline, propose one, or approve what is proposed."""
    key = control.key(series)
    every = [r for r in ctx.reader.all("baseline") if r.data.get("series") == key]
    for record in every:
        if record.data["status"] == "Approved":
            st.caption(
                f"{record.id} from {record.data['start']}. {signing.describe(ctx.reader, record)}"
            )
    drafts = [r for r in every if r.data["status"] == "Provisional"]
    for record in drafts:
        _draft(ctx, record)
    if not drafts:
        _propose(ctx, series, judged, replaces=bool(every), key=key)


def _draft(ctx: Context, record: Record) -> None:
    """Approve a provisional baseline, or give it up."""
    data = record.data
    st.write(
        f"**{record.id}, provisional:** mean {data['mean']:.4g}, SD {data['sd']:.2g}, "
        f"from {data['n']} of {control.WANTED} results."
    )
    few = ""
    if data["n"] < control.WANTED:
        few = st.text_input("Why fewer results are enough", key=f"few.{record.id}")
    sign_box(
        ctx,
        f"Approve {record.id}",
        record.id,
        lambda w, p, own: control.approve_baseline(w, record, p, few=few, own=own),
        own=signing.made_by_me(ctx.reader, record, ctx.actor.account),
    )
    if st.button("Give it up", key=f"drop.{record.id}", disabled=ctx.blocked) and ctx.save(
        f"baseline {record.id}",
        lambda w: control.withdraw(w, record, "given up before approval"),
        f"{record.id} was given up.",
    ):
        st.rerun()


def _propose(
    ctx: Context, series: Series, judged: list[Judged], *, replaces: bool, key: str
) -> None:
    usable = [j for j in judged if j.assessment not in {"Invalid", "Pending"}]
    if len(usable) < control.FEWEST:
        st.caption(f"A baseline needs at least {control.FEWEST} usable results.")
        return
    with st.expander("New baseline" if replaces else "Set a baseline"):
        st.caption(f"The first {control.WANTED} usable results are taken.")
        names = {
            j.point.session: f"{j.point.day} · {j.point.value:.4g} · {j.point.task}"
            for j in usable
        }
        out = st.multiselect(
            "Leave out", list(names), format_func=names.__getitem__, key=f"out.{key}"
        )
        why = st.text_input("Why they are left out", key=f"why.{key}") if out else ""
        reason = ""
        if replaces:
            reason = st.text_input(
                "Why a new baseline, and what connects it to the old one", key=f"bridge.{key}"
            )
        if st.button(
            "Propose baseline", key=f"propose.{key}", disabled=ctx.blocked, help=ctx.why
        ) and ctx.save(
            "baseline",
            lambda w: control.propose_baseline(w, series, dict.fromkeys(out, why), reason),
            "The baseline was proposed. It counts once an approver has signed it.",
        ):
            st.rerun()
