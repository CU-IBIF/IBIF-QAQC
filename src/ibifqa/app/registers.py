"""The pages Problems, Service, and Registers."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

import pandas as pd
import streamlit as st

from ibifqa.adapters.layout import BY_KIND
from ibifqa.app.context import PROBLEMS, Context
from ibifqa.services import problems as problem_list
from ibifqa.services import registers, schedule
from ibifqa.store.records import Record

# --------------------------------------------------------------------- problems


def problems(ctx: Context) -> None:
    """Follow up problems; each was opened by finishing a task with the outcome Problem."""
    st.title("Problems")
    st.caption("Choosing **Problem** on the **Today** page adds an entry here.")
    found = problem_list.unsolved(ctx.reader)
    if not found:
        st.success("No open problems.")
    for record in found:
        _problem(ctx, record)
    closed = [r for r in ctx.reader.all("deviation") if r not in found]
    if closed:
        with st.expander(f"Closed ({len(closed)})"):
            keys = ("id", "detected", "task", "asset", "trigger", "corrective", "closed")
            titles = {k: BY_KIND["deviation"].column(k).header for k in keys}
            rows = [{titles[k]: r.data.get(k) for k in keys} for r in closed[::-1]]
            st.dataframe(pd.DataFrame(rows), hide_index=True)
    _repeat(ctx)


def _problem(ctx: Context, record: Record) -> None:
    data, key = record.data, f"{record.id}.{record.revision}"
    columns = BY_KIND["deviation"]
    with st.container(border=True):
        st.write(
            f"**{record.id}** · {data.get('asset')} · {data.get('task')} · {data['detected']}"
        )
        left, right = st.columns([3, 1])
        texts = {
            "trigger": left.text_input(
                "What happened", data.get("trigger") or "", key=f"trigger.{key}"
            ),
            "corrective": left.text_input(
                "What was done", data.get("corrective") or "", key=f"corrective.{key}"
            ),
        }
        states = list(dict.fromkeys([str(data.get("disposition")), *problem_list.STATES]))
        state = right.selectbox(
            "State",
            states,
            key=f"state.{key}",
            help="Hold and Restricted end only with an approver's release.",
        )
        with left.expander("More, if needed"):
            for name in problem_list.FIELDS[2:]:
                title = columns.column(name).header
                texts[name] = st.text_input(title, data.get(name) or "", key=f"{name}.{key}")
        if data.get("repeat"):
            left.caption(f"Repeat: {data['repeat']}")
        if left.button(
            "Save", key=f"save.{key}", type="primary", disabled=ctx.blocked, help=ctx.why
        ) and ctx.save(
            f"problem {record.id}",
            lambda w: problem_list.update(w, record, state, texts, date.today()),
            f"{record.id} was saved.",
        ):
            st.rerun()
        due = right.date_input(
            "Repeat the task on", date.today() + timedelta(days=1), key=f"due.{key}"
        )
        if right.button("Plan repeat", key=f"again.{key}", disabled=ctx.blocked) and ctx.save(
            f"repeat for {record.id}",
            lambda w: problem_list.repeat_for(w, record, due),
            f"The repeat was added to the schedule for {due:%d %b}.",
        ):
            st.rerun()


def _repeat(ctx: Context) -> None:
    """Repeat a task that had no problem noted."""
    done = [t for t in ctx.reader.all("task") if t.data["status"] == "Done"]
    if not done:
        return
    done.sort(key=lambda t: str(t.data.get("completed")), reverse=True)
    names = {
        t.id: f"{t.id} · {t.data['asset']} · {t.data['code']} · {t.data.get('completed')}"
        for t in done
    }
    with st.expander("Repeat another task"):
        chosen = st.selectbox("Task", list(names), format_func=names.__getitem__)
        due = st.date_input("Due", date.today() + timedelta(days=1))
        reason = st.text_input("Reason", key="repeat.reason")
        task = next(t for t in done if t.id == chosen)
        if st.button("Add repeat", disabled=ctx.blocked, help=ctx.why) and ctx.save(
            f"repeat {chosen}",
            lambda w: schedule.repeat(w, task, due, reason),
            f"The repeat of {chosen} was added. The original stays.",
        ):
            st.rerun()


# ---------------------------------------------------------------------- service


def service(ctx: Context) -> None:
    """Show when each asset is due for manufacturer service, and record visits."""
    st.title("Service")
    today = date.today()
    entries = [registers.service(r) for r in ctx.reader.all("service")]
    if not entries:
        st.info("There are no entries yet. Import the workbook on the **Data** page.")
        return
    order = ("Overdue", "Due soon", "Booked", "OK", "Unknown")
    entries.sort(key=lambda s: (order.index(s.state(today)), s.due or date.max))
    st.dataframe(
        pd.DataFrame(
            [
                {
                    "Asset": s.record.id,
                    "Equipment": s.record.data.get("equipment"),
                    "State": s.state(today),
                    "Next due": _shown(s.due, s.inferred),
                    "Booked": s.booked,
                    "Last service": _shown(s.last, s.inferred),
                    "Every": f"{s.interval} months" if s.interval else None,
                    "Contract": s.record.data.get("coverage"),
                }
                for s in entries
            ]
        ),
        hide_index=True,
    )
    st.caption("≈ is worked out from the month reported in the workbook, not from a visit.")
    names = {s.record.id: f"{s.record.id} · {s.record.data.get('equipment')}" for s in entries}
    chosen = st.selectbox("Asset", list(names), format_func=names.__getitem__)
    entry = next(s for s in entries if s.record.id == chosen)
    planned, happened, how_often = st.columns(3, border=True)
    with planned:
        day = st.date_input("Agreed date", entry.booked or today, key=f"book.{chosen}")
        _button(ctx, "Book", chosen, lambda w: registers.book(w, entry.record, day))
    with happened:
        visit = st.date_input("Visit took place on", today, max_value=today, key=f"visit.{chosen}")
        report = st.text_input("Link to the report (optional)", key=f"report.{chosen}")
        _button(
            ctx,
            "Record visit",
            chosen,
            lambda w: registers.visited(w, entry.record, visit, report, today),
        )
    with how_often:
        months = st.number_input(
            "Months between services", 1, 120, entry.interval or 12, key=f"every.{chosen}"
        )
        _button(
            ctx,
            "Set interval",
            chosen,
            lambda w: registers.set_interval(w, entry.record, int(months)),
        )


def _shown(day: date | None, inferred: bool) -> str:
    if day is None:
        return ""
    return f"≈ {day:%b %Y}" if inferred else day.isoformat()


def _button(ctx: Context, label: str, asset: str, apply: Any) -> None:
    pressed = st.button(label, key=f"{label}.{asset}", disabled=ctx.blocked, help=ctx.why)
    if pressed and ctx.save(f"service of {asset}", apply, f"{asset} was saved."):
        st.rerun()


# -------------------------------------------------------------------- registers


def show(ctx: Context) -> None:
    """Show and change the registers of instruments and of references and meters."""
    st.title("Registers")
    assets, materials = st.tabs(["Instruments", "References and meters"])
    with assets:
        _assets(ctx)
    with materials:
        st.caption(
            "Readings made with an entry that is not **Active**, or is past its due date, are "
            "marked. Which reading uses which entry is set in the forms file."
        )
        keys = ["id", "type", "vendor", "lot", "due", "status", "location", "notes"]
        _table(ctx, "material", ctx.reader.all("material"), keys, {})


def _assets(ctx: Context) -> None:
    records = ctx.reader.all("asset")
    missing = registers.unlisted(ctx.reader)
    if missing:
        st.info(f"Used in the schedule but not listed: {', '.join(missing)}.")
        if st.button("Add them", disabled=ctx.blocked, help=ctx.why):
            try:
                names = {a.id: a.name for a in ctx.catalogue().assets.values()}
            except PROBLEMS as exc:
                st.error(str(exc))
                return
            if ctx.save(
                "add assets",
                lambda w: registers.add_unlisted(w, names),
                f"Added: {', '.join(missing)}.",
            ):
                st.rerun()
    lenses = [r.id for r in ctx.reader.all("objective") if not r.data.get("removed")]
    extra = {
        "state": st.column_config.SelectboxColumn("In use", options=list(registers.STATES)),
        "primary_objective": st.column_config.SelectboxColumn(
            "Objective for the sensitivity check", options=lenses
        ),
        "primary_channel": st.column_config.TextColumn("Channel for it"),
        "modes": st.column_config.TextColumn("Modes"),
        "provisional": st.column_config.CheckboxColumn("Provisional"),
    }
    _table(ctx, "asset", records, ["id", "name", "tier", "focus"], extra)
    merged = [r for r in records if r.data.get("merged_into")]
    for record in merged:
        st.caption(f"{record.id} is the same instrument as {record.data['merged_into']}.")
    if len(records) < 2:
        return
    with st.expander("Two entries are the same instrument"):
        names = {r.id: f"{r.id} · {r.data['name']}" for r in records}
        chosen = st.selectbox("Entry", list(names), format_func=names.__getitem__)
        record = next(r for r in records if r.id == chosen)
        reason = st.text_input("Reason", key="merge.reason")
        if record.data.get("merged_into"):
            if st.button("Separate again", disabled=ctx.blocked, help=ctx.why) and ctx.save(
                f"separate {chosen}",
                lambda w: registers.separate(w, record, reason),
                f"{chosen} is on its own again.",
            ):
                st.rerun()
            return
        others = [i for i in names if i != chosen]
        into = st.selectbox("Is the same as", others, format_func=names.__getitem__)
        st.caption("Both keep their records; the hub treats them as one from now on.")
        if st.button("Merge", disabled=ctx.blocked, help=ctx.why) and ctx.save(
            f"merge {chosen}",
            lambda w: registers.merge(w, record, str(into), reason),
            f"{chosen} is now the same instrument as {into}.",
        ):
            st.rerun()


def _table(
    ctx: Context, kind: str, records: list[Record], keys: list[str], extra: dict[str, Any]
) -> None:
    """Show a register as a table to change in place, with one reason for all changes."""
    sheet = BY_KIND[kind]
    config: dict[str, Any] = dict(extra)
    for name in keys:
        column = sheet.column(name)
        if column.choices:
            present = [str(r.data[name]) for r in records if r.data.get(name)]
            options = list(dict.fromkeys([*column.choices, *present]))
            config[name] = st.column_config.SelectboxColumn(column.header, options=options)
        else:
            config[name] = st.column_config.TextColumn(column.header)
    names = [*keys, *extra]
    rows = [{n: r.data.get(n) for n in names} for r in records]
    frame = pd.DataFrame(rows, columns=names).astype(object)
    if "provisional" in frame:
        frame["provisional"] = frame["provisional"].fillna(False).astype(bool)
    newest = max((r.seq for r in records), default=0)
    edited = st.data_editor(
        frame,
        column_config=config,
        num_rows="dynamic",
        hide_index=True,
        key=f"table.{kind}.{newest}",
    )
    after = [
        {k: (None if pd.isna(v) or v == "" else v) for k, v in row.items()}
        for row in edited.to_dict("records")
    ]
    before = {str(r.id): r for r in records}
    changed = [
        row
        for row in after
        if (old := before.get(str(row["id"]))) is None
        or any((old.data.get(k) or None) != (v or None) for k, v in row.items())
    ]
    if set(before) - {str(row["id"]) for row in after}:
        st.warning("A removed row stays in the register. Change its status instead.")
    left, right = st.columns([3, 1], vertical_alignment="bottom")
    reason = left.text_input("Reason for the change", key=f"reason.{kind}.{newest}")
    if right.button(
        f"Save {len(changed)} change(s)" if changed else "Save",
        key=f"save.{kind}",
        disabled=ctx.blocked or not changed,
        help=ctx.why,
    ) and ctx.save(
        f"register {sheet.name}",
        lambda w: registers.save_table(w, kind, changed, reason),
        f"{len(changed)} row(s) were saved.",
    ):
        st.rerun()
