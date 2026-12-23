"""The Reports page: look at a report, issue it, and find earlier ones (REP-04, REP-06)."""

from __future__ import annotations

from datetime import date, timedelta

import pandas as pd
import streamlit as st

from ibifqa.app.context import PROBLEMS, Context
from ibifqa.reports import content, issue
from ibifqa.reports.content import KINDS, Report
from ibifqa.reports.render import to_html, to_pdf
from ibifqa.services import planning, visits
from ibifqa.store.records import Record

CHOICES = ("WEEK", "MONTH", "INSTRUMENT", "VISIT")


def show(ctx: Context) -> None:
    """Make a report, or open an issued one."""
    st.title("Reports")
    new, old = st.tabs(["Make a report", "Issued"])
    with new:
        try:
            _new(ctx)
        except PROBLEMS as exc:
            st.error(str(exc))
    with old:
        _issued(ctx)


def _choose(ctx: Context) -> tuple[str, list[str]] | None:
    """Ask what the report is about; return its kind and what tells it apart."""
    today = date.today()
    left, middle, right = st.columns(3)
    kind = str(left.selectbox("Report", CHOICES, format_func=KINDS.__getitem__))
    if kind == "WEEK":
        day = middle.date_input("Any day of the week", today - timedelta(days=today.weekday()))
        return kind, [str(day - timedelta(days=day.weekday()))]
    if kind == "MONTH":
        day = middle.date_input("Any day of the month", today)
        return kind, [str(day.replace(day=1))]
    if kind == "INSTRUMENT":
        assets = [r for r in ctx.reader.all("asset") if not r.data.get("merged_into")]
        if not assets:
            st.info("No instruments are registered yet.")
            return None
        asset = str(middle.selectbox("Instrument", [a.id for a in assets]))
        start = middle.date_input("From", today - timedelta(days=182))
        end = right.date_input("To", today)
        if start > end:
            st.error("The first day is after the last.")
            return None
        return kind, [asset, str(start), str(end)]
    found = visits.log(ctx.reader)
    if not found:
        st.info("No visit is recorded yet. Record it on the **Service** page.")
        return None
    names = {v.id: f"{v.data['asset']}, {v.data['day']}, {visits.kind(v)}" for v in found}
    return kind, [str(middle.selectbox("Visit", list(names), format_func=names.__getitem__))]


def _make(ctx: Context, kind: str, what: list[str]) -> Report:
    today, actor, view = date.today(), ctx.actor.person, ctx.overview()
    if kind == "WEEK":
        return content.weekly(ctx.reader, view, date.fromisoformat(what[0]), actor, today)
    if kind == "MONTH":
        cadences = planning.cadences(ctx.reader, ctx.config("cadence.yaml"))
        day = date.fromisoformat(what[0])
        return content.monthly(ctx.reader, view, day, cadences, actor, today)
    if kind == "INSTRUMENT":
        start, end = map(date.fromisoformat, what[1:])
        return content.instrument(ctx.reader, view, what[0], start, end, actor, today)
    visit = ctx.reader.get("visit", what[0])
    assert visit is not None
    return content.visit(ctx.reader, view, visit, actor)


def _new(ctx: Context) -> None:
    chosen = _choose(ctx)
    if chosen is None:
        return
    # A change of the records or the choice needs a new look.
    wanted = (*chosen[1], chosen[0], ctx.reader.last_seq(), str(date.today()))
    if st.button("Show"):
        with st.spinner("Making the report…"):
            st.session_state["report"] = (wanted, _make(ctx, *chosen))
    kept, report = st.session_state.get("report", (None, None))
    if kept != wanted or report is None:
        return
    before = ctx.reader.get(issue.KIND, report.id)
    reason = ""
    if before:
        st.info(
            f"Issued before as revision {before.revision} on {before.at[:10]}. It will be kept."
        )
        reason = st.text_input("Why it is issued again")
    left, right = st.columns([1, 3])
    if left.button("Issue", type="primary", disabled=ctx.blocked, help=ctx.why):
        drawn = issue.draw(ctx.reader, report, reason)
        if ctx.save(
            f"report {report.id}",
            lambda w: issue.issue(w, ctx.folder, drawn, reason),
            f"{report.title} was issued. It is on the **Issued** tab.",
        ):
            st.rerun()
    right.download_button(
        "Draft as PDF",
        lambda: to_pdf(report, issue.DRAFT),
        f"DRAFT_{report.id}.pdf",
        on_click="ignore",
    )
    st.iframe(to_html(report, issue.DRAFT).decode(), height=900)


def _issued(ctx: Context) -> None:
    every = issue.issued(ctx.reader)
    if not every:
        st.info("No report has been issued yet.")
        return
    st.dataframe(
        pd.DataFrame(
            [
                {
                    "Report": r.data["title"],
                    "About": r.data["subject"],
                    "Revision": r.revision,
                    "Issued": r.at[:10],
                    "By": r.person,
                    "Replaces": r.data["replaces"],
                    "Why": r.reason if r.revision > 1 else "",
                }
                for r in every
            ]
        ),
        hide_index=True,
    )
    names = {r.seq: f"{r.data['title']}, revision {r.revision}" for r in every}
    chosen = st.selectbox("Open", list(names), format_func=names.__getitem__)
    record = next(r for r in every if r.seq == chosen)
    left, right = st.columns(2)
    for place, kind in ((left, "pdf"), (right, "html")):
        place.download_button(
            f"Save {kind.upper()}",
            lambda kind=kind: _file(ctx, record, kind),  # type: ignore[misc]
            issue.file_name(record, kind),
            key=f"{kind}.{record.seq}",
            on_click="ignore",
        )


def _file(ctx: Context, record: Record, kind: str) -> bytes:
    return bytes((ctx.folder.home / record.data[kind]).read_bytes())
