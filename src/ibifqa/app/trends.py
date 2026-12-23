"""Charts of results over time, with their baselines (CTL-01, CTL-03)."""

from __future__ import annotations

from datetime import date

import pandas as pd
import streamlit as st

from ibifqa.app.context import Context
from ibifqa.app.decisions import sign_box
from ibifqa.reports.charts import chart, picture
from ibifqa.services import control, signing
from ibifqa.services.control import Judged, Overview
from ibifqa.services.registers import same_instrument
from ibifqa.services.results import READINGS, Series
from ibifqa.store.records import Record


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
            st.download_button(
                "Chart as PNG",
                lambda series=series, judged=judged, days=days: picture(  # type: ignore[misc]
                    series, judged, days, f"records version {ctx.reader.version()}"
                ),
                f"{series.asset}_{series.metric}_{control.key(series)}.png",
                key=f"png.{control.key(series)}",
                on_click="ignore",
                help="With what the results have in common, the baseline, and the limits.",
            )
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
