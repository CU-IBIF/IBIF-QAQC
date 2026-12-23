"""The Setup page: what the programme of this facility consists of (SCH-11)."""

from __future__ import annotations

from collections.abc import Callable
from datetime import date
from typing import Any

import pandas as pd
import streamlit as st

from ibifqa.app import registers
from ibifqa.app.context import PROBLEMS, Context
from ibifqa.photos.catalogue import FACILITY
from ibifqa.services import programme, schedule
from ibifqa.store.records import Writer


def show(ctx: Context) -> None:
    """Set instruments, tests, photo points, and the minutes of a week."""
    st.title("Setup")
    st.write(
        "Describe the QA programme of your facility here. Then make its schedule on the "
        "**Schedule** page, from any Monday you choose."
    )
    left = [text for done, text in programme.steps(ctx.reader) if not done]
    if left:
        with st.container(border=True):
            st.write("**Still to do**")
            st.markdown("\n".join(f"- {text}" for text in left))
    try:
        tests = programme.every(ctx.reader, ctx.config("cadence.yaml"), ctx.config("forms.yaml"))
        instruments, kinds, photos, general = st.tabs(
            ["Instruments", "Tests", "Photo points", "Weekly minutes and start"]
        )
        with instruments:
            st.caption(
                "The **tier** says how often an instrument is tested: A for the most used, D for "
                "the least. An entry without a tier, such as a laser, gets no tests by itself. "
                "**ID**: capitals and digits; it becomes part of file names."
            )
            registers.instruments(ctx)
        with kinds:
            _tests(ctx, tests)
        with photos:
            _points(ctx)
        with general:
            _general(ctx)
    except PROBLEMS as exc:
        st.error(str(exc))


def _tests(ctx: Context, tests: dict[str, programme.Test]) -> None:
    st.caption(
        "Weeks between two tests, by tier; empty means never. Change single instruments on the "
        "**Schedule** page. Several readings are separated by semicolons: "
        "`Laser power (mW); Humidity (%)`. A change counts for tasks planned from now on."
    )
    text, number = st.column_config.TextColumn, st.column_config.NumberColumn
    config: dict[str, Any] = {
        "code": text("Test", help="2 to 12 capitals and digits", required=True),
        "activity": text("What is done", required=True, width="medium"),
        FACILITY: number(
            "Facility", min_value=1, max_value=60, step=1, help="For the facility as a whole"
        ),
        "days": text("Weekdays", help="Such as Tue, Fri. Empty: the hub chooses."),
        "minutes": number("Minutes", min_value=1, required=True),
        "readings": text("Readings"),
        "lines": text("Readings per laser line"),
        "checks": text("Things to look at", help="Each gets a short answer"),
        "objectives": st.column_config.CheckboxColumn("Photos of objectives"),
        "evidence": st.column_config.CheckboxColumn(
            "Needs evidence", help="A file, photo, reading, or note before it is done"
        ),
        "status": st.column_config.CheckboxColumn(
            "Shows fitness", help="A late one makes the instrument Check due on the Status page"
        ),
        "tool": st.column_config.SelectboxColumn("Analysed with", options=list(programme.TOOLS)),
    }
    config |= {t: number(t, min_value=1, max_value=60, step=1) for t in programme.TIERS}
    rows = [programme.row(t) for t in tests.values()]
    _edit(ctx, "tests", rows, config, lambda w, now, why: programme.save_tests(w, tests, now, why))


def _points(ctx: Context) -> None:
    st.caption(
        "What inspection photos show, besides objectives. **Words** in a photo's name help the "
        "hub to recognise it. **Tests** ask for the photo."
    )
    catalogue, forms = ctx.catalogue(), ctx.forms()
    text = st.column_config.TextColumn
    config: dict[str, Any] = {
        "id": text("ID", help="Capitals with a hyphen, such as FAC-GAS", required=True),
        "asset": st.column_config.SelectboxColumn(
            "Belongs to", options=list(catalogue.assets), required=True
        ),
        "name": text("Name", required=True),
        "words": text("Words"),
        "tests": text("Tests"),
    }
    _edit(
        ctx,
        "photo points",
        programme.point_rows(catalogue, forms),
        config,
        lambda w, now, why: programme.save_points(w, catalogue, forms, now, why),
    )


def _edit(
    ctx: Context,
    name: str,
    rows: list[dict[str, Any]],
    config: dict[str, Any],
    save: Callable[[Writer, list[dict[str, Any]], str], int],
) -> None:
    """Show a table to change in place, with one reason for all changes."""
    key = f"setup.{name}.{ctx.reader.last_seq()}"
    columns = list(rows[0]) if rows else list(config)
    frame = pd.DataFrame(rows, columns=columns)
    for column in columns:
        if column in {*programme.TIERS, FACILITY, "minutes"}:
            frame[column] = pd.to_numeric(frame[column])
    edited = st.data_editor(
        frame, column_config=config, num_rows="dynamic", hide_index=True, key=key
    )
    now = edited.astype(object).where(edited.notna(), None).to_dict("records")
    left, right = st.columns([3, 1], vertical_alignment="bottom")
    reason = left.text_input("Reason for the change", key=f"why.{key}")
    if right.button(f"Save {name}", disabled=ctx.blocked, help=ctx.why) and ctx.save(
        name, lambda w: save(w, now, reason), f"The {name} were saved."
    ):
        st.rerun()


def _general(ctx: Context) -> None:
    before = schedule.cap(ctx.reader)
    minutes = st.number_input("Staff minutes for QA in a week", 1, 10_000, int(before), step=10)
    st.caption("The schedule spreads the tests over the weeks and points out weeks above this.")
    if st.button(
        "Save minutes", disabled=ctx.blocked or minutes == before, help=ctx.why
    ) and ctx.save(
        "weekly minutes",
        lambda w: programme.set_cap(w, minutes, date.today()),
        f"A week now has {minutes} minutes.",
    ):
        st.rerun()

    present = programme.starting_point(ctx.reader)
    options = list(programme.STARTS)
    chosen = str(
        st.radio(
            "Tests and photo points start from",
            options,
            index=options.index(present),
            format_func=programme.STARTS.__getitem__,
        )
    )
    st.caption("What you changed on this page stays, whichever you choose.")
    if st.button("Use this", disabled=ctx.blocked or chosen == present, help=ctx.why) and ctx.save(
        "starting point",
        lambda w: programme.set_starting_point(w, chosen),
        f"Now used: {programme.STARTS[chosen]}.",
    ):
        st.rerun()
