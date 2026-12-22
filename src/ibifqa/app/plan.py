"""The Schedule page: how the cadence is kept, and the next period (SCH-07, SCH-08)."""

from __future__ import annotations

from datetime import date, timedelta

import pandas as pd
import streamlit as st

from ibifqa.app.context import PROBLEMS, Context
from ibifqa.app.decisions import sign_box
from ibifqa.services import planning, schedule


def show(ctx: Context) -> None:
    """Show gaps in the schedule and make the schedule of a new period."""
    st.title("Schedule")
    today = date.today()
    tasks = ctx.reader.all("task")
    if not tasks:
        st.info("There are no tasks yet. Import the workbook on the **Data** page.")
        return
    try:
        cadences = planning.cadences(ctx.reader, ctx.config("cadence.yaml"))
        found = planning.coverage(ctx.reader, cadences, today)
    except PROBLEMS as exc:
        st.error(str(exc))
        return
    gaps = [c for c in found if c.problem]
    st.subheader("Cadence")
    if gaps:
        st.warning(f"{len(gaps)} of {len(found)} tests are not on their cadence.")
    else:
        st.success("Every test is on its cadence.")
    every = st.toggle("Show all")
    if every or gaps:
        st.dataframe(
            pd.DataFrame(
                [
                    {
                        "Instrument": c.cadence.asset,
                        "Test": c.cadence.code,
                        "Every": f"{c.cadence.weeks} week(s)",
                        "Last done": c.last,
                        "Next": c.next,
                        "Gap": c.problem,
                    }
                    for c in (found if every else gaps)
                ]
            ),
            hide_index=True,
        )
    st.subheader("Next period")
    last = max(schedule.due(t) for t in tasks)
    st.caption(f"The present schedule ends on {last}.")
    monday = last + timedelta(days=7 - last.weekday())
    with st.expander("Make the schedule of a new period"):
        left, right = st.columns(2)
        start = left.date_input("First Monday", monday)
        weeks = int(right.number_input("Weeks", 1, 60, 26))
        try:
            draft = planning.draft(ctx.reader, cadences, start, weeks)
        except PROBLEMS as exc:
            st.error(str(exc))
            return
        minutes = pd.DataFrame(draft.tasks).groupby("week")["plan_min"].sum()
        st.write(
            f"{len(draft.tasks)} tasks, {minutes.min():.0f} to {minutes.max():.0f} minutes a week."
        )
        if draft.over:
            st.warning("Above the cap: " + "; ".join(draft.over))
        names = {
            "id": "Task",
            "due": "Due",
            "asset": "Instrument",
            "code": "Test",
            "activity": "Activity",
            "plan_min": "Minutes",
        }
        st.dataframe(pd.DataFrame(draft.tasks)[list(names)].rename(columns=names), hide_index=True)
        st.caption(
            "Service visits and validation work are not in it; add their dates when they are "
            "known. How often each test is done is in the cadence file."
        )
        sign_box(
            ctx,
            "Approve and add the schedule",
            f"plan.{start}.{weeks}",
            lambda w, passphrase, own: planning.adopt(w, draft, passphrase),
        )
