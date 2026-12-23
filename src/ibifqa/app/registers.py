"""The pages Problems, Service, and Registers."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

import pandas as pd
import streamlit as st

from ibifqa.adapters.layout import BY_KIND
from ibifqa.app import decisions
from ibifqa.app.context import PROBLEMS, Context
from ibifqa.app.decisions import sign_box
from ibifqa.services import problems as problem_list
from ibifqa.services import registers, schedule, signing, visits
from ibifqa.store.records import Record, Writer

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
        state = str(data.get("disposition") or "Open")
        states = list(problem_list.NEXT[state])
        state = right.selectbox(
            "State",
            states,
            key=f"state.{key}",
            help="Hold and Restricted show on the Status page. Only an approver can end them.",
        )
        held = {state, str(data.get("disposition"))} & problem_list.HELD
        if held:
            texts["mode"] = right.text_input(
                "Only this mode (empty: all of it)", data.get("mode") or "", key=f"mode.{key}"
            )
            texts["criterion"] = left.text_input(
                "What has to be shown before release",
                data.get("criterion") or "",
                key=f"criterion.{key}",
            )
        with left.expander("More, if needed"):
            for name in ("impact", "action", "cause"):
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
        if data.get("disposition") in problem_list.HELD:
            _release(ctx, record)


def _release(ctx: Context, record: Record) -> None:
    """End a hold or make it smaller, both by signature (DEV-04)."""
    failed = {a.task for a in ctx.overview().alerts if a.failed}
    lacking = problem_list.not_ready(ctx.reader, record, failed)
    own = signing.made_by_me(ctx.reader, record, ctx.actor.account)
    if lacking:
        st.caption(f"Before release: {', '.join(lacking)}.")
    else:
        sign_box(
            ctx,
            f"Release {record.id}",
            f"release.{record.id}",
            lambda w, p, own: problem_list.release(
                w, record, p, date.today(), failed=failed, own=own
            ),
            own=own,
        )
    with st.expander("Hold less than now"):
        mode = st.text_input("Restrict only this mode (empty: all)", key=f"ease.{record.id}")
        why = st.text_input("Why", key=f"easewhy.{record.id}")
        sign_box(
            ctx,
            f"Ease {record.id}",
            f"ease.{record.id}",
            lambda w, p, own: problem_list.ease(w, record, mode, why, p, own=own),
            own=own,
        )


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
    """Show when each asset is due for maintenance, and record maintenance and repairs."""
    st.title("Service")
    today = date.today()
    entries = [registers.service(r) for r in ctx.reader.all("service")]
    _add_service(ctx, {e.record.data["asset"] for e in entries}, today)
    _add_repair(ctx, today)
    if not entries:
        st.info("No instrument is on the service register yet.")
        _visits(ctx)
        _log(ctx)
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
    _maintenance(ctx, entries, today)
    _visits(ctx)
    _log(ctx)


def _maintenance(ctx: Context, entries: list[registers.Service], today: date) -> None:
    """Book or record the maintenance of one asset, or change how often it is due."""
    names = {s.record.id: f"{s.record.id} · {s.record.data.get('equipment')}" for s in entries}
    chosen = st.selectbox("Asset", list(names), format_func=names.__getitem__)
    entry = next(s for s in entries if s.record.id == chosen)
    planned, happened, how_often = st.columns(3, border=True)
    with planned:
        day = st.date_input("Agreed date", entry.booked or today, key=f"book.{chosen}")
        moves = visits.linked(ctx.reader, chosen, entry.booked, day)
        together = bool(moves) and st.checkbox(
            f"Move its {len(moves)} check(s) too",
            value=True,
            key=f"move.{chosen}.{day}",
        )

        if moves:
            st.caption(", ".join(f"{t.id} to {d:%d %b}" for t, d in moves))

        def book(writer: Writer) -> None:
            registers.book(writer, entry.record, day)
            if together:
                visits.move(writer, moves, day)

        _button(ctx, "Book", chosen, book)
    with happened:
        visit = st.date_input("Visit took place on", today, max_value=today, key=f"visit.{chosen}")
        vendor = st.text_input("Vendor or engineer (optional)", key=f"vendor.{chosen}")
        report = st.text_input("Link to the report (optional)", key=f"report.{chosen}")
        _button(
            ctx,
            "Record visit",
            chosen,
            lambda w: visits.record_visit(w, entry.record, visit, report, today, vendor),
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


def _add_service(ctx: Context, listed: set[str], today: date) -> None:
    free = {
        a.id: str(a.data.get("name") or a.id)
        for a in ctx.reader.all("asset")
        if a.id not in listed and not a.data.get("merged_into")
    }
    if not free:
        return
    with st.expander("Add an instrument to the service register", expanded=not listed):
        left, middle, right = st.columns(3)
        asset = str(left.selectbox("Instrument", list(free), format_func=free.__getitem__))
        months = int(middle.number_input("Months between services", 1, 120, 12, key="new.every"))
        last = right.date_input("Last service, if known", None, max_value=today)
        if st.button("Add to the register", disabled=ctx.blocked, help=ctx.why) and ctx.save(
            f"service of {asset}",
            lambda w: registers.add_service(w, asset, free[asset], months, last, today),
            f"{asset} was added.",
        ):
            st.rerun()


def _add_repair(ctx: Context, today: date) -> None:
    """Record a visit that was not planned maintenance."""
    names = {
        a.id: f"{a.id} · {a.data.get('name') or a.id}"
        for a in ctx.reader.all("asset")
        if not a.data.get("merged_into")
    }
    if not names:
        return
    with st.expander("Record a repair visit"):
        st.caption("The date of the next maintenance stays as it is.")
        count = len(ctx.reader.all(visits.VISIT))  # empties the fields after saving
        left, right = st.columns(2)
        asset = str(
            left.selectbox(
                "Instrument", list(names), format_func=names.__getitem__, key="repair.asset"
            )
        )
        day = right.date_input("Repaired on", today, max_value=today, key="repair.day")
        why = left.text_input("What the repair was for", key=f"repair.why.{count}")
        vendor = right.text_input("Vendor or engineer (optional)", key=f"repair.vendor.{count}")
        report = left.text_input("Link to the report (optional)", key=f"repair.report.{count}")
        same = registers.same_instrument(ctx.reader, asset)
        found = {
            p.id: f"{p.id} · {p.data.get('trigger') or 'no description'}"
            for p in ctx.reader.all("deviation")[::-1]
            if p.data.get("asset") in same
        }
        problem = right.selectbox(
            "Problem it was for (optional)",
            [None, *found],
            format_func=lambda p: found[p] if p else "None",
            key=f"repair.problem.{asset}.{count}",
        )
        if st.button("Record repair", disabled=ctx.blocked, help=ctx.why) and ctx.save(
            f"repair of {asset}",
            lambda w: visits.record_repair(
                w, asset, day, why, today, vendor=vendor, report=report, problem=problem
            ),
            f"The repair of {asset} was recorded.",
        ):
            st.rerun()


def _log(ctx: Context) -> None:
    """List every visit, maintenance and repairs together."""
    found = visits.log(ctx.reader)
    if not found:
        return
    st.subheader("All visits")
    named = sorted({v.data["asset"] for v in found})
    chosen = st.selectbox("Show", [None, *named], format_func=lambda a: a or "All instruments")
    rows = [
        {
            "Day": date.fromisoformat(v.data["day"]),
            "Instrument": v.data["asset"],
            "Kind": visits.kind(v),
            "Vendor": v.data.get("vendor"),
            "For": v.data.get("why"),
            "Changed": v.data["changes"],
            "Report": v.data["report"],
            "Problem": v.data.get("problem"),
            "Released": v.data["released"],
        }
        for v in visits.log(ctx.reader, chosen)
    ]
    st.dataframe(pd.DataFrame(rows), hide_index=True)


def _visits(ctx: Context) -> None:
    """Show visits that are not finished, with what each still lacks."""
    waiting = visits.open_visits(ctx.reader)
    if not waiting:
        return
    st.subheader("Not released after service")
    for record in waiting:
        _visit(ctx, record)


def _visit(ctx: Context, record: Record) -> None:
    data, key = record.data, f"{record.id}.{record.revision}"
    day = date.fromisoformat(data["day"])
    before, after = visits.evidence(ctx.reader, record)
    with st.container(border=True):
        about = [f"**{data['asset']}**, visit of {day}", visits.kind(record)]
        about += [str(data[k]) for k in ("problem",) if data.get(k)]
        st.write(" · ".join(about))
        st.caption(
            f"Checks before: {', '.join(before) or 'none'} · after: {', '.join(after) or 'none'}"
        )
        left, right = st.columns(2)
        texts: dict[str, str | None] = {
            "vendor": left.text_input(
                "Vendor or engineer", data.get("vendor") or "", key=f"ven.{key}"
            ),
            "why": right.text_input("What it was for", data.get("why") or "", key=f"why.{key}"),
            "changes": left.text_input(
                "What was changed", data["changes"] or "", key=f"changes.{key}"
            ),
            "report": left.text_input("Report", data["report"] or "", key=f"rep.{key}"),
            "criterion": right.text_input(
                "What has to be shown before release", data["criterion"] or "", key=f"crit.{key}"
            ),
        }
        options = [None, *visits.EFFECTS]
        texts["effect"] = right.selectbox(
            "For the baselines",
            options,
            index=options.index(data["effect"]),
            format_func=lambda o: o or "Not decided",
            key=f"effect.{key}",
        )
        if st.button(
            "Save visit", key=f"savevisit.{key}", disabled=ctx.blocked, help=ctx.why
        ) and ctx.save(
            f"visit {record.id}",
            lambda w: visits.update(w, record, texts),
            "The visit was saved.",
        ):
            st.rerun()
        same = registers.same_instrument(ctx.reader, data["asset"])
        rows = visits.compare(ctx.overview(), same, day)
        if rows:
            with st.expander("Results before and after"):
                st.dataframe(pd.DataFrame(rows), hide_index=True)
        if lacking := visits.missing(ctx.reader, record):
            st.caption(f"Before release: {', '.join(lacking)}.")
            return
        sign_box(
            ctx,
            f"Release {data['asset']}",
            f"visit.{record.id}",
            lambda w, p, own: visits.release(w, record, p, own=own),
            own=signing.made_by_me(ctx.reader, record, ctx.actor.account),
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
    assets, materials, limits, methods, studies = st.tabs(
        ["Instruments", "References and meters", "Limits", "Methods", "Studies"]
    )
    with limits:
        decisions.limits(ctx)
    with methods:
        decisions.methods(ctx)
    with studies:
        keys = ["id", "study", "status", "owner", "window", "gate", "evidence"]
        tools = ["PSFWidget", "MicrotubuleWidget", "PowerWidget", "Hub", "Facility"]
        extra = {
            "tool": st.column_config.SelectboxColumn(
                "Of", options=tools, help="Every tool counts its studies from VAL-01."
            ),
            "protocol": st.column_config.TextColumn("Protocol version"),
        }
        table(ctx, "study", ctx.reader.all("study"), keys, extra)
    with assets:
        instruments(ctx)
    with materials:
        st.caption(
            "Readings made with an entry that is not **Active**, or is past its due date, are "
            "marked. **Used for** names the readings made with an entry, as they are called on "
            "the Setup page, separated by semicolons, or the widget whose slide it is."
        )
        used = {"used_for": st.column_config.TextColumn("Used for")}
        keys = ["id", "type", "vendor", "lot", "due", "status", "location", "notes"]
        table(ctx, "material", ctx.reader.all("material"), keys, used)


def instruments(ctx: Context) -> None:
    """Show and change the register of instruments."""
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
        "words": st.column_config.TextColumn(
            "Words in file names",
            help="Other names people use for it in the names of images and photos.",
        ),
        "provisional": st.column_config.CheckboxColumn("Provisional"),
    }
    table(ctx, "asset", records, ["id", "name", "tier", "focus"], extra)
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


def table(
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
