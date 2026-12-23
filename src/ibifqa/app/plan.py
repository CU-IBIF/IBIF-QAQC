"""The Schedule page: how the cadence is kept, and the next period (SCH-07, SCH-08)."""

from __future__ import annotations

from datetime import date, timedelta

import pandas as pd
import streamlit as st

from ibifqa.app.context import PROBLEMS, Context
from ibifqa.app.decisions import sign_box
from ibifqa.photos.catalogue import FACILITY
from ibifqa.services import people, planning, programme, schedule


def show(ctx: Context) -> None:
    """Show gaps in the schedule and make the schedule of a new period."""
    st.title("Schedule")
    today = date.today()
    tasks = ctx.reader.all("task")
    try:
        cadences = planning.cadences(ctx.reader, ctx.config("cadence.yaml"))
        everything = planning.cadences(ctx.reader, ctx.config("cadence.yaml"), everything=True)
        found = planning.coverage(ctx.reader, cadences, today)
    except PROBLEMS as exc:
        st.error(str(exc))
        return
    if not everything:
        st.info("No instrument has a test yet. Set them on the **Setup** page.")
        return
    gaps = [c for c in found if c.problem]
    st.subheader("Cadence")
    if not tasks:
        st.info(f"{len(found)} tests are ready to be planned. Nothing is in the schedule yet.")
    elif gaps:
        st.warning(f"{len(gaps)} of {len(found)} tests are not on their cadence.")
    else:
        st.success("Every test is on its cadence.")
    every = st.toggle("Show all")
    if every or (tasks and gaps):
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
    with st.expander("Time and frequency of each test"):
        _cadence(ctx, everything)
    with st.expander("Add a task"):
        _add(ctx)
    st.subheader("New schedule")
    last = max((schedule.due(t) for t in tasks), default=None)
    if last:
        st.caption(f"The present schedule ends on {last}.")
    title = "Continue or rebuild the schedule" if last else "Make the first schedule"
    with st.expander(title, expanded=not last):
        _new_schedule(ctx, everything, last)


def _cadence(ctx: Context, cadences: list[planning.Cadence]) -> None:
    rows = [
        {"asset": c.asset, "code": c.code, "weeks": c.weeks, "minutes": c.minutes}
        for c in cadences
    ]
    assets = sorted({r.id for r in ctx.reader.all("asset")} | {c.asset for c in cadences})
    edited = st.data_editor(
        pd.DataFrame(rows),
        num_rows="dynamic",
        hide_index=True,
        column_config={
            "asset": st.column_config.SelectboxColumn("Instrument", options=assets, required=True),
            "code": st.column_config.SelectboxColumn(
                "Test",
                options=sorted(programme.rules(ctx.reader, ctx.config("cadence.yaml"))),
                required=True,
            ),
            "weeks": st.column_config.NumberColumn(
                "Every … weeks", min_value=1, max_value=60, step=1, required=True
            ),
            "minutes": st.column_config.NumberColumn("Minutes", min_value=1, required=True),
        },
        key=f"cadence.{ctx.reader.last_seq()}",
    )
    now = edited.astype(object).where(edited.notna(), None).to_dict("records")
    st.caption("Delete a row to stop a test. Tasks change only when the schedule is rebuilt.")
    reason = st.text_input("Why", key="cadence.reason")
    if st.button("Save cadence", disabled=ctx.blocked or now == rows, help=ctx.why) and ctx.save(
        "cadence",
        lambda w: planning.set_cadences(w, cadences, now, reason),
        "The cadence was saved. Rebuild the schedule to use it.",
    ):
        st.rerun()


def _add(ctx: Context) -> None:
    codes = {t.data["code"] for t in ctx.reader.all("task")} | programme.RESERVED
    codes |= programme.rules(ctx.reader, ctx.config("cadence.yaml")).keys()
    left, middle, right = st.columns(3)
    asset = left.selectbox(
        "Instrument", sorted({FACILITY} | {r.id for r in ctx.reader.all("asset")})
    )
    code = middle.selectbox("Test", sorted(codes))
    day = right.date_input("Due", date.today())
    activity = left.text_input("What is to be done")
    minutes = middle.number_input("Minutes", 0, 600, 10)
    if st.button("Add task", disabled=ctx.blocked, help=ctx.why) and ctx.save(
        "new task",
        lambda w: schedule.add(
            w, str(asset or ""), str(code or ""), day, activity, minutes, by_hand=True
        ),
        "The task was added.",
    ):
        st.rerun()


def _new_schedule(ctx: Context, cadences: list[planning.Cadence], last: date | None) -> None:
    rebuild = bool(last) and (
        st.radio(
            "What",
            ["Continue after the present schedule", "Rebuild the present schedule"],
            horizontal=True,
        )
        == "Rebuild the present schedule"
    )
    today = date.today()
    monday = (today if rebuild or last is None else last) + timedelta(days=7)
    monday -= timedelta(days=monday.weekday())
    usual = max(1, min(60, (last - monday).days // 7 + 1)) if rebuild and last else 26
    left, right = st.columns(2)
    start = left.date_input("First Monday", monday, key=f"start.{rebuild}")
    weeks = int(right.number_input("Weeks", 1, 60, usual, key=f"weeks.{rebuild}"))
    most = left.number_input(
        "Most minutes in a week",
        1,
        10_000,
        int(schedule.cap(ctx.reader)),
        step=10,
        key=f"most.{rebuild}",
    )
    need: dict[str, float] = {}
    for c in cadences:
        need[c.asset] = need.get(c.asset, 0) + c.minutes * max(1, len(c.days)) / c.weeks
    before = people.setting(ctx.reader, planning.LEFT_OUT, [])
    left_out = right.multiselect(
        "Leave out",
        sorted(need, key=lambda a: (-need[a], a)),
        [a for a in before if a in need],
        format_func=lambda a: f"{a} ({need[a]:.0f} min a week)",
        key=f"without.{rebuild}",
        help="These get no tests until you make a schedule with them again.",
    )
    st.caption(
        "The minutes of each test are set above, under **Time and frequency of each test**."
    )
    spread = st.checkbox(
        "Even out the weeks: the first of a test may be late once",
        key=f"spread.{rebuild}",
        help="Helps when many tests are due at the same time. Later ones keep their interval.",
    )
    try:
        draft = planning.draft(
            ctx.reader,
            cadences,
            start,
            weeks,
            rebuild=rebuild,
            spread=spread,
            most=most,
            left_out=left_out,
        )
    except PROBLEMS as exc:
        st.error(str(exc))
        return
    if not draft.tasks:
        st.info("No test has a cadence, so there is nothing to plan.")
        return
    minutes = pd.DataFrame(draft.tasks).groupby("week")["plan_min"].sum()
    st.write(
        f"{len(draft.tasks)} tasks, {minutes.min():.0f} to {minutes.max():.0f} minutes a week."
    )
    if draft.replaced:
        st.warning(
            f"{len(draft.replaced)} open tasks would be cancelled and replaced. Finished tasks, "
            "repeats, service, validation, and tasks added by hand stay."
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
    sign_box(
        ctx,
        "Approve and use the schedule",
        f"plan.{start}.{weeks}.{rebuild}.{spread}.{most}.{left_out}",
        lambda w, passphrase, own: planning.adopt(w, draft, passphrase),
    )
