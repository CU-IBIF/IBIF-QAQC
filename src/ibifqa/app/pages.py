"""The pages Today, Forms, Photo inbox, Data, and Settings."""

from __future__ import annotations

import contextlib
import csv
import io
import tempfile
from dataclasses import replace
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

import pandas as pd
import streamlit as st

from ibifqa import __version__
from ibifqa.adapters import workbook
from ibifqa.adapters.layout import BY_KIND, SHEETS, Type
from ibifqa.app import filing, pictures
from ibifqa.app import results as result_page
from ibifqa.app.context import PROBLEMS, Context, flash, sessions
from ibifqa.app.decisions import sign_box
from ibifqa.photos.catalogue import FACILITY, Catalogue
from ibifqa.photos.engraving import read_barrel
from ibifqa.photos.identify import pair_tops, suggest
from ibifqa.photos.inbox import (
    DUPLICATE,
    FORMATS,
    Photo,
    PhotoError,
    Unreadable,
    read_photo,
    with_text,
)
from ibifqa.reports import issue
from ibifqa.services import (
    collect,
    compare,
    control,
    integrity,
    people,
    problems,
    registers,
    results,
    schedule,
    selftest,
    signing,
    status,
    visits,
)
from ibifqa.shared import home as homes
from ibifqa.shared import snapshots
from ibifqa.shared.files import copy_to_temp, create_only
from ibifqa.shared.identity import computer_name
from ibifqa.shared.locks import SharedError, read_events
from ibifqa.store.records import Record, StoreError

PHOTOS_PER_PAGE = 8


def _names(tasks: list[Record]) -> dict[str, str]:
    """Return a readable name for each task ID.

    Made before the widgets: Streamlit calls their label functions again after
    the page has closed the records.
    """
    return {
        t.id: f"{t.id} · {schedule.due(t):%d %b} · {t.data['asset']} · {t.data['code']}"
        for t in tasks
    }


def today(ctx: Context) -> None:
    """Show what is due and this week's minutes; move tasks or change their state."""
    st.title("Today")
    now = date.today()
    every = ctx.reader.all("task")
    if not every:
        st.info(
            "There are no tasks yet. Describe your programme on the **Setup** page, "
            "or import a workbook on the **Data** page."
        )
        return
    left, right = st.columns(2)
    assets = left.multiselect("Asset", sorted({t.data["asset"] for t in every}))
    codes = right.multiselect("Test", sorted({t.data["code"] for t in every}))

    def wanted(tasks: list[Record]) -> list[Record]:
        return [
            t
            for t in tasks
            if (not assets or t.data["asset"] in assets) and (not codes or t.data["code"] in codes)
        ]

    groups = schedule.due_list(ctx.reader, now)
    week = next(
        (w for s, w in schedule.weeks(ctx.reader).items() if 0 <= (now - s).days < 7), None
    )
    cells = st.columns(4)
    cells[0].metric("Overdue", len(wanted(groups.overdue)))
    cells[1].metric("Due today", len(wanted(groups.today)))
    if week:
        cells[2].metric("Planned this week", f"{week.planned:.0f} of {week.cap:.0f} min")
        cells[3].metric("Recorded this week", f"{week.actual:.0f} min")
    _loose_ends(ctx)
    _visits_to_record(ctx, now)
    shown = wanted([*groups.overdue, *groups.today, *groups.this_week])
    more = st.toggle(f"Show later tasks too ({len(wanted(groups.later))})")
    if more:
        shown += wanted(groups.later)
    put_off = wanted(groups.deferred)
    if put_off and st.toggle(f"Show deferred tasks too ({len(put_off)})"):
        shown += put_off
    if shown:
        _check_off(ctx, shown, now)
    else:
        st.success("Nothing is due.")
    if week:
        _this_week(ctx, week.start)
    tasks = wanted([*groups.overdue, *groups.today, *groups.this_week, *groups.later])
    tasks += put_off
    if tasks:
        _change_task(ctx, tasks)


def _visits_to_record(ctx: Context, now: date) -> None:
    """Point out services that were done but not recorded, and make them tasks."""
    found = visits.unrecorded(ctx.reader)
    if not found:
        return
    names = ", ".join(f"{t.data['asset']} ({t.id})" for t in found)
    left, right = st.columns([4, 1], vertical_alignment="center")
    left.info(f"Service done, but the visit is not recorded: {names}.")
    if right.button("Add to tasks", disabled=ctx.blocked, help=ctx.why) and ctx.save(
        "reminders",
        lambda w: visits.remind(w, found, now),
        "Added to the tasks. Recording the visit on the Service page finishes them.",
    ):
        st.rerun()


def _loose_ends(ctx: Context) -> None:
    """Point out open tasks that look finished, and what else needs attention."""
    ends = schedule.loose_ends(ctx.reader)
    if ends:
        lines = [f"- **{t.id}** ({t.data['asset']} {t.data['code']}) {why}" for t, why in ends]
        st.warning("Still open, but looks done:\n" + "\n".join(lines))
    others = registers.attention(ctx.reader, date.today())
    if count := len(problems.unsolved(ctx.reader)):
        others.append(f"{count} open problem(s)")
    if others:
        st.info(" · ".join(others))


def _check_off(ctx: Context, tasks: list[Record], now: date) -> None:
    """Let a person finish or put off many tasks in one table (SCH-04)."""
    try:
        forms = ctx.forms()
    except PROBLEMS as exc:
        st.error(str(exc))
        return
    st.subheader("Due")
    rows = []
    for t in tasks:
        have = [f"{n} {what}" for what, n in collect.evidence(ctx.reader, t.id).items() if n]
        ready = collect.ready(ctx.reader, forms, t)
        form = "form" if collect.has_form(forms, t) else "image files"
        rows.append(
            {
                "task": t.id,
                "due": schedule.due(t),
                "asset": t.data["asset"],
                "code": t.data["code"],
                "activity": t.data["activity"],
                "have": ", ".join(have) or ("" if ready else f"no {form} yet"),
                "outcome": None,
                "minutes": None,
                "note": None,
            }
        )
    frame = pd.DataFrame(rows).astype({"minutes": "float64", "outcome": object, "note": object})
    turn = st.session_state.get("today.turn", 0)
    edited = st.data_editor(
        frame,
        hide_index=True,
        disabled=["task", "due", "asset", "code", "activity", "have"],
        column_config={
            "task": "Task",
            "due": st.column_config.DateColumn("Due", format="D MMM"),
            "asset": "Asset",
            "code": "Test",
            "activity": st.column_config.TextColumn("Activity", width="medium"),
            "have": "Recorded",
            "outcome": st.column_config.SelectboxColumn(
                "Outcome", options=list(schedule.OUTCOMES)
            ),
            "minutes": st.column_config.NumberColumn("Minutes", min_value=0),
            "note": st.column_config.TextColumn("Note", width="medium"),
        },
        key=f"today.table.{turn}.{hash(tuple(t.id for t in tasks))}",
    )
    changed = [r for r in _plain(edited) if r["outcome"]]
    left, right = st.columns([1, 3], vertical_alignment="bottom")
    when = left.date_input("Date of the work", now, max_value=now)
    if right.button(
        f"Save {len(changed)} outcome(s)" if changed else "Save outcomes",
        type="primary",
        disabled=ctx.blocked or not changed,
        help=ctx.why or "Minutes and notes may stay empty.",
    ) and ctx.save(
        "outcomes",
        lambda w: _apply_outcomes(w, tasks, changed, when, forms),
        f"{len(changed)} task(s) were saved.",
    ):
        st.session_state["today.turn"] = turn + 1
        st.rerun()


def _apply_outcomes(
    writer: Any, tasks: list[Record], rows: list[dict[str, Any]], when: date, forms: collect.Forms
) -> None:
    by_id = {t.id: t for t in tasks}
    for row in rows:
        task, note = by_id[row["task"]], str(row["note"] or "")
        if row["outcome"] in {"Done", "Problem"}:
            schedule.finish(
                writer,
                task,
                when,
                row["minutes"],
                note=note,
                problem=row["outcome"] == "Problem",
                evidence=collect.ready(writer, forms, task),
            )
        else:
            schedule.put_off(writer, task, row["outcome"], note)


def _this_week(ctx: Context, start: date) -> None:
    """Sum up the week, in place of a report to write."""
    done = schedule.finished(ctx.reader, start)
    problems = [t for t in done if t.data.get("problem")]
    with st.expander(f"Done this week: {len(done)}, with a problem: {len(problems)}"):
        for task in problems:
            st.warning(f"**{task.id}** {task.data['asset']}: {task.data['evidence']}")
        if done:
            st.dataframe(
                pd.DataFrame(
                    [
                        {
                            "Task": t.id,
                            "Completed": t.data["completed"],
                            "Asset": t.data["asset"],
                            "Test": t.data["code"],
                            "Minutes": t.data["actual_min"],
                            "Note": t.data["evidence"],
                        }
                        for t in done
                    ]
                ),
                hide_index=True,
            )


def _change_task(ctx: Context, tasks: list[Record]) -> None:
    with st.expander("Move a task, or change its status"):
        chosen = st.selectbox(
            "Task", [t.id for t in tasks], format_func=_names(tasks).__getitem__, key="today.task"
        )
        task = next(t for t in tasks if t.id == chosen)
        moved = st.date_input("Due date", schedule.due(task), key=f"due.{task.id}")
        status = st.selectbox(
            "Status", ["(unchanged)", *schedule.CHANGES], key=f"status.{task.id}"
        )
        reason = st.text_input("Reason", key=f"reason.{task.id}")
        warning = schedule.over_cap(ctx.reader, task, moved)
        if warning:
            st.warning(warning)
        if st.button("Save change", disabled=ctx.blocked, help=ctx.why):

            def apply(writer: Any) -> None:
                current = task
                if moved != schedule.due(task):
                    current = schedule.reschedule(writer, current, moved, reason)
                if status not in {"(unchanged)", task.data["status"]}:
                    schedule.set_status(writer, current, status, reason)

            if ctx.save(f"change {task.id}", apply, f"{task.id} was changed."):
                st.rerun()


# ---------------------------------------------------------------------- forms


def _editor(
    ctx: Context, task: Record, kind: str, start: list[dict[str, Any]], keys: list[str]
) -> list[dict[str, Any]]:
    """Show an editable table; what was typed is kept as a draft on this computer (COL-09)."""
    name = f"{task.id}.{kind}"
    state = f"start.{name}"
    if state not in st.session_state:
        draft = ctx.folder.drafts().get(name)
        rows = draft.get("rows") if draft else None
        st.session_state[state] = rows if isinstance(rows, list) else start
        if draft:
            flash_here = f"Continued from the draft on this computer ({draft.get('at')})."
            st.session_state[f"note.{name}"] = flash_here
    if note := st.session_state.get(f"note.{name}"):
        st.caption(note)
    columns = {c.key: c for c in BY_KIND[kind].columns}
    config: dict[str, Any] = {}
    frame = pd.DataFrame(st.session_state[state], columns=keys)
    for key in keys:
        column = columns.get(key)
        title = column.header if column else "Comment"
        kind_of: Type = column.type if column else "text"
        if column and column.choices:
            config[key] = st.column_config.SelectboxColumn(title, options=list(column.choices))
        elif kind_of == "number":
            frame[key] = pd.to_numeric(frame[key], errors="coerce")
            config[key] = st.column_config.NumberColumn(title)
        else:
            frame[key] = frame[key].astype(object).where(frame[key].notna(), None)
            config[key] = st.column_config.TextColumn(title)
    edited = st.data_editor(
        frame, column_config=config, num_rows="dynamic", hide_index=True, key=f"edit.{name}"
    )
    rows = _plain(edited)
    if rows != st.session_state.get(f"last.{name}", _plain(frame)):
        at = f"{datetime.now():%d %b %H:%M}"
        ctx.folder.save_draft(name, {"rows": rows, "at": at})
        st.session_state[f"last.{name}"] = rows
    return rows


def _plain(frame: pd.DataFrame) -> list[dict[str, Any]]:
    """Return a table as rows, with None for empty cells."""
    return [
        {k: (None if pd.isna(v) else v) for k, v in row.items()}
        for row in frame.to_dict("records")
    ]


def _forget(ctx: Context, task: Record, kinds: list[str]) -> None:
    for kind in kinds:
        name = f"{task.id}.{kind}"
        ctx.folder.drop_draft(name)
        for prefix in ("start.", "last.", "edit.", "note."):
            st.session_state.pop(prefix + name, None)


def forms(ctx: Context) -> None:
    """Fill in the readings of the tasks that have some (COL-01)."""
    st.title("Forms")
    st.caption("Only for tasks with readings. Finish all others on the **Today** page.")
    try:
        known = ctx.forms()
    except PROBLEMS as exc:
        st.error(str(exc))
        return
    tasks = [
        t for t in ctx.reader.all("task") if schedule.is_open(t) and collect.has_form(known, t)
    ]
    if not tasks:
        st.info("No open task has a form.")
        return
    tasks.sort(key=lambda t: (abs((schedule.due(t) - date.today()).days), t.id))
    chosen = st.selectbox(
        "Task", [t.id for t in tasks], format_func=_names(tasks).__getitem__, key="forms.task"
    )
    task = next(t for t in tasks if t.id == chosen)
    st.write(task.data["activity"])
    when = st.date_input("Date of the work", date.today(), max_value=date.today())
    asked = collect.form(known, task)
    tables: dict[str, list[dict[str, Any]]] = {}
    if asked.get("lines") or asked.get("readings"):
        keys = ["metric", *(["channel"] if asked.get("lines") else []), "value", "unit"]
        keys += [*asked.get("columns", []), "comment"]
        start = collect.start_rows(ctx.reader, known, task)
        tables["measurement"] = _editor(ctx, task, "measurement", start, keys)
        error = collect.co2_error(tables["measurement"])
        if error is not None:
            st.metric(collect.CO2_ERROR, f"{error:+.2f} percentage points")
    if asked.get("checks"):
        start = [{"item": c} for c in asked["checks"]]
        keys = ["item", "reading", "status", "action"]
        tables["inspection"] = _editor(ctx, task, "inspection", start, keys)
    used = collect.references_for(known, tables.get("measurement", []))
    for text in filter(None, (registers.material_problem(ctx.reader, m, when) for m in used)):
        st.warning(f"{text}. Its readings will be marked. Put it right on the **Registers** page.")
    st.caption("Leave out what was not measured. A row can be added for another laser line.")
    left, right = st.columns([1, 3])
    minutes = left.number_input("Minutes (optional)", 0.0, value=None, key=f"min.{task.id}")
    note = right.text_input("Note (optional)", key=f"note.{task.id}")
    done = st.checkbox("The task is done", value=True, key=f"done.{task.id}")
    have = [f"{n} {what}" for what, n in collect.evidence(ctx.reader, task.id).items() if n]
    if have:
        st.caption(f"Already recorded: {', '.join(have)}.")

    def apply(writer: Any) -> None:
        for kind, rows in tables.items():
            dated = [{**r, "date": when.isoformat()} for r in rows]
            if kind == "inspection":
                dated = [{**r, "inspector": ctx.actor.person} for r in dated]
            collect.save_rows(writer, task, kind, dated, known)
        if done:
            ready = collect.ready(writer, known, task)
            schedule.finish(writer, task, when, minutes, note=note, evidence=ready)

    pressed = st.button("Save", type="primary", disabled=ctx.blocked, help=ctx.why)
    if pressed and ctx.save(f"form of {task.id}", apply, f"{task.id} was saved."):
        _forget(ctx, task, list(tables))
        st.rerun()


# --------------------------------------------------------------------- photos


@st.cache_data(show_spinner=False, max_entries=500)
def _read(path: str, stamp: tuple[int, int]) -> Photo | Unreadable:
    """Read a photo once; ``stamp`` makes a changed file count as new."""
    try:
        return read_photo(Path(path))
    except PhotoError as exc:
        return Unreadable(Path(path), str(exc))


def _add_to_inbox(ctx: Context, name: str, content: bytes) -> None:
    """Put an uploaded photo in the inbox unchanged, never over another file."""
    inbox = ctx.folder.home / "inbox"
    name = Path(name.replace("\\", "/")).name or "photo"
    with tempfile.TemporaryDirectory() as folder:
        source = Path(folder) / "photo"
        source.write_bytes(content)
        for number in range(1000):
            stem, suffix = Path(name).stem, Path(name).suffix
            target = inbox / (name if not number else f"{stem} ({number}){suffix}")
            tmp = copy_to_temp(source, target)
            try:
                create_only(tmp, target)
                return
            except FileExistsError:
                continue
            finally:
                tmp.unlink(missing_ok=True)


def photos(ctx: Context) -> None:
    """Show new photos with a suggestion each, for a person to confirm."""
    st.title("Photo inbox")
    inbox = ctx.folder.home / "inbox"
    st.caption(f"Save photos from e-mail to `{inbox}`, or add them here. Any name will do.")
    with st.expander("Add photos"):
        added = st.file_uploader(
            "PNG, TIFF, or JPEG",
            type=["png", "tif", "tiff", "jpg", "jpeg"],
            accept_multiple_files=True,
            key=f"upload.{st.session_state.get('uploads', 0)}",
        )
        if added and st.button("Put in the inbox"):
            for file in added:
                _add_to_inbox(ctx, file.name, file.getvalue())
            st.session_state["uploads"] = st.session_state.get("uploads", 0) + 1
            st.rerun()
    try:
        catalogue, forms = ctx.catalogue(), ctx.forms()
    except PROBLEMS as exc:
        st.error(str(exc))
        return

    filed = {r.id for r in ctx.reader.all("photo")}
    waiting: list[Photo] = []
    broken: list[Unreadable] = []
    seen: set[str] = set()
    done = twice = 0
    for path in sorted(inbox.iterdir(), key=lambda p: p.name.lower()):
        if not path.is_file() or path.name.startswith(".") or path.suffix.lower() == ".tmp":
            continue
        status = path.stat()
        entry = _read(str(path), (status.st_mtime_ns, status.st_size))
        if isinstance(entry, Unreadable):
            broken.append(entry)
        elif entry.sha256 in filed:
            done += 1
        elif entry.sha256 in seen:
            twice += 1
        else:
            seen.add(entry.sha256)
            waiting.append(entry)
    for bad in broken:
        st.warning(f"**{bad.path.name}**: {bad.reason}")
    if done:
        st.caption(f"{done} file(s) in the folder are already filed and are not shown.")
    if twice:
        st.caption(f"{twice} file(s): {DUPLICATE}.")
    if not waiting:
        st.info("No new photos.")
        return
    _confirm(ctx, waiting, catalogue, forms)


@st.cache_data(show_spinner="Reading the text in the photo…", max_entries=500)
def _with_text(sha256: str, _photo: Photo) -> Photo | Unreadable:
    try:
        return with_text(_photo)
    except PhotoError as exc:
        return Unreadable(_photo.path, str(exc))


def _confirm(
    ctx: Context, waiting: list[Photo], catalogue: Catalogue, forms: collect.Forms
) -> None:
    tasks = collect.due_tasks(ctx.reader, forms, catalogue)
    names = _names(ctx.reader.all("task"))
    scopes = {a.id: a.name for a in catalogue.assets.values() if a.id != FACILITY}
    asset = st.selectbox(
        "Photos of objectives are of this microscope",
        list(scopes),
        index=None,
        format_func=scopes.__getitem__,
        placeholder="Take it from the file name",
    )
    st.caption("For each objective, photograph the top face first, then the barrel.")
    waiting = sorted(waiting, key=lambda p: (p.taken or datetime.max, p.name))
    st.write(f"**{len(waiting)} new.** Check each suggestion, tick it, then file.")
    if len(waiting) > PHOTOS_PER_PAGE:
        st.caption(f"The first {PHOTOS_PER_PAGE} are shown; the others follow.")
    read = [_with_text(p.sha256, p) for p in waiting[:PHOTOS_PER_PAGE]]
    page = [p for p in read if isinstance(p, Photo)]
    tops = pair_tops(page)
    confirmed = []
    for photo in page:
        key = f"{photo.sha256[:16]}.{asset}"
        barrel = tops.get(photo.sha256)
        found = suggest(barrel or photo, catalogue, tasks, asset)
        if barrel:
            why = f"taken just before the barrel photo {barrel.name}"
            found = replace(found, reasons=(why, *found.reasons))
        with st.container(border=True):
            picture, before, answer = st.columns([2, 2, 3])
            pictures.show(picture, photo.sha256, photo.path, photo.name)
            with answer:
                if found.point:
                    st.write(f"Suggested: **{catalogue.title(found.point)}**")
                else:
                    st.write("**Unidentified.** Please choose.")
                st.caption(" · ".join(found.reasons))
                for text in photo.warnings:
                    st.warning(text)
                points = list(dict.fromkeys([*found.possible, *catalogue.points]))
                point = st.selectbox(
                    "Shows",
                    points,
                    index=points.index(found.point) if found.point else None,
                    format_func=catalogue.title,
                    key=f"point.{key}",
                )
                fitting = [t.id for t in tasks if point in t.points]
                options = ["(no task)", *fitting]
                suggested = found.task if found.task in fitting and point == found.point else None
                task = st.selectbox(
                    "For task",
                    options,
                    index=options.index(suggested) if suggested else None,
                    format_func=lambda i: names.get(i, i),
                    key=f"task.{key}.{point}",
                )
                if st.checkbox("This is right", key=f"ok.{key}.{point}.{task}"):
                    if point is None or task is None:
                        st.error("Choose the item and the task first.")
                    else:
                        view = _view(photo, catalogue, point)
                        confirmed.append((photo, point, task, found, view))
            view = _view(photo, catalogue, point) if point else ""
            earlier = collect.previous_photo(ctx.reader, point, view) if point else None
            if earlier:
                stored = str(earlier.data["stored"])
                when = str(earlier.data.get("taken") or earlier.at)[:10]
                pictures.show(before, stored, ctx.folder.home / stored, f"Previous: {when}")

    def apply(writer: Any) -> None:
        for photo, point, task, found, view in confirmed:
            task_id = None if task == "(no task)" else task
            collect.file_photo(writer, ctx.folder, photo, point, task_id, found, catalogue, view)

    label = f"File {len(confirmed)} photo(s)"
    pressed = st.button(
        label, type="primary", disabled=ctx.blocked or not confirmed, help=ctx.why, key="file"
    )
    if pressed and ctx.save("file photos", apply, f"{len(confirmed)} photo(s) were filed."):
        st.rerun()


def _view(photo: Photo, catalogue: Catalogue, point: str) -> str:
    """Return which side of an objective a photo shows; a top face carries no text."""
    if not catalogue.points[point].magnification:
        return ""
    return "barrel" if read_barrel(photo.texts) else "top"


# ----------------------------------------------------------------------- data


def data(ctx: Context) -> None:
    """Import and export the workbook, correct records, and show the history."""
    st.title("Data")
    find, load, save, both, files, fix, past = st.tabs(
        ["Search", "Import", "Export", "Compare", "Check files", "Correct a record", "History"]
    )
    with find:
        _search(ctx)
    with load:
        _import(ctx)
    with save:
        st.write("All records in the workbook's layout, with its formulas.")
        if st.button("Make workbook"):
            with tempfile.TemporaryDirectory() as folder:
                path = Path(folder) / "export.xlsx"
                filled = control.for_export(ctx.reader, ctx.overview())
                counts = workbook.export(ctx.reader, path, filled)
                content = path.read_bytes()
            ctx.session.events.add("export", version=ctx.reader.version(), rows=counts)
            name = f"IBIF_QA_{date.today():%Y%m%d}_v{ctx.reader.version()}.xlsx"
            st.download_button(f"Save {name}", content, name)
    with both:
        _compare(ctx)
        _sample(ctx)
    with files:
        _check_files(ctx)
    with fix:
        _correct(ctx)
    with past:
        _history(ctx)


def _compare(ctx: Context) -> None:
    """Compare a workbook with the hub, or with another workbook (REP-03)."""
    st.write("What differs, by task ID. Nothing is changed.")
    left, right = st.columns(2)
    first = left.file_uploader("Workbook", type="xlsx", key="compare.first")
    second = right.file_uploader(
        "Other workbook (empty: compare with the hub)", type="xlsx", key="compare.second"
    )
    if first is None or not st.button("Compare"):
        return
    names = (first.name, second.name if second else "Hub")
    if names[0] == names[1]:
        names = (f"{names[0]} (left)", f"{names[1]} (right)")
    with tempfile.TemporaryDirectory() as folder, st.spinner("Comparing…"):
        one, two = Path(folder) / "first.xlsx", Path(folder) / "second.xlsx"
        one.write_bytes(first.getvalue())
        try:
            if second:
                two.write_bytes(second.getvalue())
                found = compare.compare(one, two, names)
            else:
                filled = control.for_export(ctx.reader, ctx.overview())
                found = compare.with_hub(one, ctx.reader, filled)
        except workbook.WorkbookError as exc:
            st.error(str(exc))
            return
    for text in found.unread:
        st.warning(text)
    if not found.differences:
        st.success(f"No differences in {sum(a for a, _ in found.rows.values())} rows.")
        return
    st.write(f"**{len(found.differences)} differences**")
    st.dataframe(
        pd.DataFrame(
            [
                (d.sheet, d.row, d.column or "whole row", d.first, d.second)
                for d in found.differences
            ],
            columns=["Sheet", "Row", "Column", *names],
        ),
        hide_index=True,
    )
    st.download_button(
        "Differences as CSV, with a column to explain each",
        compare.differences_csv(found, names),
        f"differences_{date.today():%Y%m%d}.csv",
        on_click="ignore",
    )


def _sample(ctx: Context) -> None:
    """Draw records for a second person to check against their source (HV-03)."""
    with st.expander("Draw a sample to check against the sources"):
        left, middle, right = st.columns(3)
        start = left.date_input("First day", date.today() - timedelta(days=27))
        end = middle.date_input("Last day", date.today())
        wanted = int(right.number_input("Records", 1, 500, 30))
        # Fixed by the records and dates, so that nobody can draw until it looks good.
        seed = ctx.reader.last_seq()
        rows = compare.sample(ctx.reader, start, end, wanted, seed)
        st.write(f"{len(rows)} records, drawn with number {seed}.")
        st.download_button(
            "Sample as CSV",
            compare.sample_csv(rows),
            f"sample_{start}_{end}_{seed}.csv",
            disabled=not rows,
            on_click="ignore",
        )


def _check_files(ctx: Context) -> None:
    """Read all stored files again and compare them with their hashes (REC-09)."""
    last = integrity.last_check(ctx.reader)
    if last is None:
        st.write("The stored files were never checked.")
    else:
        found = last.data["problems"]
        st.write(f"Last check on {last.data['day']}: {last.data['checked']} files.")
        if found:
            st.error(f"{len(found)} missing or changed:")
            st.dataframe(pd.DataFrame({"File": found}), hide_index=True)
        else:
            st.success("All were there and unchanged.")
    st.caption(
        "Reads every photo, report, and filed image file completely. Large images on a "
        "network drive can take a long time; leave the page open."
    )
    if st.button("Check all files now", disabled=ctx.blocked, help=ctx.why):
        bar = st.progress(0.0)
        checked, wrong = integrity.check(ctx.folder, ctx.reader, bar.progress)
        if ctx.save(
            "file check",
            lambda w: integrity.save(w, checked, wrong, date.today()),
            f"{checked} files were checked.",
        ):
            st.rerun()


def _search(ctx: Context) -> None:
    """Find records by any words in them (REC-06)."""
    text = st.text_input(
        "Find", placeholder="Task, instrument, lot, person, status, date (2026-12), …"
    )
    if not text.strip():
        st.caption("All words must be in the record. Results are newest first.")
        return
    found = results.search(ctx.reader, text)
    titles = {s.kind: s.name for s in SHEETS}
    rows = [
        {
            "Kind": titles.get(r.kind, r.kind.replace("_", " ").capitalize()),
            "Record": line,
            "By": r.person,
            "On": r.at[:10],
        }
        for r, line in found
    ]
    st.caption(f"{len(rows)} found" + (" (the newest are shown)" if len(rows) == 200 else ""))
    if rows:
        st.dataframe(pd.DataFrame(rows), hide_index=True)
    tasks = sorted({str(r.id if r.kind == "task" else r.data.get("task") or "") for r, _ in found})
    chosen = st.selectbox(
        "Everything that belongs to one task", [t for t in tasks if t], index=None
    )
    task = ctx.reader.get("task", chosen) if chosen else None
    if task is not None:
        try:
            steps, gaps = status.chain(ctx.reader, ctx.forms(), task)
        except PROBLEMS as exc:
            st.error(str(exc))
            return
        st.markdown("\n".join(f"- {s}" for s in steps))
        for gap in gaps:
            st.warning(f"Missing: {gap}")


def _import(ctx: Context) -> None:
    file = st.file_uploader("QA workbook", type=["xlsx"])
    if file is None:
        st.caption("Nothing is changed until you have seen the check and confirmed it.")
        return
    try:
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / Path(file.name).name
            path.write_bytes(file.getvalue())
            plan = workbook.plan_import(path, ctx.reader)
    except workbook.WorkbookError as exc:
        st.error(str(exc))
        return
    names = {
        "new": "New",
        "changed": "Changed",
        "same": "Same",
        "kept": "Hub newer",
        "conflict": "Conflict",
        "refused": "Refused",
    }
    st.dataframe(
        pd.DataFrame(
            [
                {
                    "Sheet": r.sheet,
                    "Rows read": r.rows,
                    **{title: r.counts[key] for key, title in names.items()},
                    "Not in this file": r.missing,
                    "Adds up": "yes" if r.adds_up else "NO",
                }
                for r in plan.reports
            ]
        ),
        hide_index=True,
    )
    for report in plan.reports:
        for text in report.problems:
            st.warning(f"{report.sheet}, {text}")
        for text in report.notes:
            st.caption(f"{report.sheet}: {text}")
    if not plan.puts:
        st.success("Everything in this workbook is already here.")
        return
    if st.button(
        f"Import {len(plan.puts)} rows", type="primary", disabled=ctx.blocked, help=ctx.why
    ) and ctx.save(
        f"import {plan.name}",
        lambda w: workbook.apply_import(w, plan),
        f"{len(plan.puts)} rows were imported from {plan.name}.",
    ):
        st.rerun()


def _correct(ctx: Context) -> None:
    sheets = {s.name: s for s in SHEETS if ctx.reader.all(s.kind)}
    if not sheets:
        st.info("There are no records yet.")
        return
    sheet = sheets[st.selectbox("Kind", list(sheets))]
    records = {r.id: r for r in ctx.reader.all(sheet.kind)}

    names = {}
    for r in records.values():
        shown = [str(r.data.get(k) or "") for k in sheet.keys]
        names[r.id] = " · ".join(dict.fromkeys([*filter(None, shown), r.id]))
    chosen = st.selectbox("Record", list(records), format_func=names.__getitem__)
    record = records[chosen]
    columns = {c.header: c for c in sheet.columns if not c.formula and c.key not in {"id", "task"}}
    column = columns[st.selectbox("Field", list(columns))]
    st.write(f"Now: {record.data.get(column.key) if record.data.get(column.key) else '(empty)'}")
    value = st.text_input("Correct value", key=f"value.{record.id}.{column.key}")
    reason = st.text_input("Reason", key=f"why.{record.id}.{column.key}")
    if st.button("Save correction", disabled=ctx.blocked, help=ctx.why) and ctx.save(
        f"correct {record.id}",
        lambda w: collect.correct(w, record, column.key, value, reason),
        "The correction was saved. The earlier value stays in the history.",
    ):
        st.rerun()


def _history(ctx: Context) -> None:
    left, right = st.columns(2)
    period = left.date_input("From", date.today().replace(day=1))
    until = right.date_input("To", date.today())
    entries = [
        {
            "UTC": r.at,
            "Person": r.person,
            "Account": r.account,
            "Computer": r.computer,
            "What": f"{r.kind} {r.id}, revision {r.revision}",
            "Reason": r.reason,
        }
        for r in ctx.reader.history()
    ]
    entries += [
        {
            "UTC": e["at"],
            "Person": "",
            "Account": e["account"],
            "Computer": e["computer"],
            "What": e["event"],
            "Reason": str(e.get("lock", "")),
        }
        for e in read_events(ctx.folder.home)
    ]
    shown = [e for e in entries if period.isoformat() <= e["UTC"][:10] <= until.isoformat()]
    shown.sort(key=lambda e: e["UTC"], reverse=True)
    st.caption(f"{len(shown)} entries; the newest 1000 are shown. Dates are UTC.")
    st.dataframe(pd.DataFrame(shown[:1000]), hide_index=True)
    if shown:
        text = io.StringIO()
        writer = csv.DictWriter(text, list(shown[0]))
        writer.writeheader()
        writer.writerows(shown)
        st.download_button("Save all as CSV", text.getvalue().encode("utf-8-sig"), "history.csv")


# ------------------------------------------------------------------- settings


def _unlocked(ctx: Context) -> bool:
    """Ask for the password once per browser window, if there is one (SHR-10)."""
    known = people.setting(ctx.reader, people.PASSWORD)
    if not known or st.session_state.get("unlocked") == known["hash"]:
        return True
    typed = st.text_input("Password", type="password")
    if typed and people.check_password(ctx.reader, typed):
        st.session_state["unlocked"] = known["hash"]
        st.rerun()
    if typed:
        st.error("This is not the password.")
    return False


def _password(ctx: Context) -> None:
    st.subheader("Password for this page")
    st.caption("Keeps settings from being changed by mistake.")
    new = st.text_input("New password; empty for none", type="password", key="password.new")
    if st.button("Save password", disabled=ctx.blocked, help=ctx.why) and ctx.save(
        "settings password", lambda w: people.set_password(w, new), "The password was saved."
    ):
        st.rerun()


def settings(ctx: Context) -> None:
    """Show and change the folders, the people list, and snapshots."""
    st.title("Settings")
    if not _unlocked(ctx):
        return
    st.subheader("Data folder")
    st.code(str(ctx.folder.home), language=None)
    with st.expander("Move the data to another folder"):
        st.write(
            "Copies everything to a new, empty folder and switches everyone to it. "
            "Everyone else must close the hub first. The old folder stays as a copy."
        )
        target = st.text_input("New folder")
        sure = st.checkbox("Move the data for everyone")
        if st.button("Move", disabled=ctx.blocked or not (target and sure), help=ctx.why):
            try:
                homes.move_home(ctx.folder, Path(target), ctx.session)
            except SharedError as exc:
                st.error(f"**Not moved.** {exc}")
            else:
                flash(f"The data is now in {target}.")
                st.rerun()

    filing.setting(ctx)
    result_page.setting(ctx)
    result_page.workstation()

    st.subheader("Snapshots")
    current = people.setting(ctx.reader, "snapshot_folder", "")
    wanted = st.text_input("Snapshot folder, on a different drive", current)
    if st.button("Save folder", disabled=ctx.blocked or wanted == current, help=ctx.why):
        try:
            homes.check_writable(Path(wanted))
            same = snapshots.same_drive(Path(wanted), ctx.folder.home)
        except (SharedError, OSError) as exc:
            st.error(str(exc))
        else:
            if ctx.save(
                "snapshot folder",
                lambda w: people.set_setting(w, "snapshot_folder", wanted, "changed in Settings"),
                "The snapshot folder was saved.",
            ):
                if same:
                    flash("It is on the same drive as the data: both could be lost.", "warning")
                st.rerun()
    if current:
        if st.button("Take a snapshot now"):
            try:
                taken = snapshots.create(ctx.folder, Path(current))
            except SharedError as exc:
                st.error(str(exc))
            else:
                ctx.session.events.add("snapshot", folder=current)
                st.success(f"Taken and checked: {taken.path.name}")
        with contextlib.suppress(SharedError, OSError):
            every = snapshots.snapshots(ctx.folder, Path(current))
            st.dataframe(
                pd.DataFrame([{"Snapshot": s.path.name, "Records": s.revisions} for s in every]),
                hide_index=True,
            )

    _selftest(ctx, current)

    st.subheader("People")
    st.dataframe(
        pd.DataFrame(
            [
                {
                    "Name": p.data["name"],
                    "Account": p.data["account"],
                    "Role": signing.role(p),
                    "Can sign": "yes" if p.data.get("passphrase") else "",
                }
                for p in ctx.reader.all("person")
            ]
        ),
        hide_index=True,
    )
    with st.expander("Add or rename a person"):
        account = st.text_input("Windows account, as shown when they open the hub")
        name = st.text_input("Name", key="person.name")
        if st.button("Save person", disabled=ctx.blocked, help=ctx.why) and ctx.save(
            "people", lambda w: people.add_person(w, account, name), f"{name} was saved."
        ):
            st.rerun()

    _roles(ctx)
    _password(ctx)

    st.subheader("Open now")
    for person in sessions(ctx.folder.home):
        st.write(person.describe())
    formats = ", ".join(sorted(FORMATS - {"MPO"}))
    st.caption(f"Records version {ctx.reader.version()}. Photo formats: {formats}.")


def _selftest(ctx: Context, snapshot_folder: str) -> None:
    """Check this computer and the drives; an approver accepts the result (NFR-10)."""
    st.subheader("Installation check")
    record = ctx.reader.get(selftest.KIND, computer_name())
    if record is None:
        st.write("This computer was not checked yet.")
    else:
        data = record.data
        good = "all passed" if data["passed"] else "**some failed**"
        st.write(
            f"{data['day']}, hub {data['hub']}: {good}. {signing.describe(ctx.reader, record)}"
        )
        if data["hub"] != __version__:
            st.warning(f"The hub is now {__version__}. Check it again.")
        with st.expander("Checks", expanded=not data["passed"]):
            columns = ["Part", "Check", "Passed", "Detail"]
            st.dataframe(pd.DataFrame(data["checks"], columns=columns), hide_index=True)
        if data["passed"] and not data["accepted"]:
            sign_box(
                ctx,
                "Accept this installation",
                f"selftest.{record.revision}",
                lambda w, passphrase, own: selftest.accept(w, record, passphrase, own=own),
                own=signing.made_by_me(ctx.reader, record, ctx.actor.account),
            )
    st.caption("Takes about a minute. It uses its own folders on both drives and removes them.")
    if not st.button("Check this computer", disabled=ctx.blocked, help=ctx.why):
        return
    drive = ctx.folder.home / "state"
    second = Path(snapshot_folder) if snapshot_folder else None
    try:
        with st.status("Checking…") as shown:
            checks = selftest.run(drive, second, lambda name: shown.update(label=f"{name}…"))
    except OSError as exc:
        st.error(f"The check could not run: {exc}")
        return
    report = selftest.report(checks, ctx.folder.home, ctx.actor.person)
    drawn = issue.draw(ctx.reader, report, "checked again")

    def apply(writer: Any) -> None:
        selftest.save(writer, checks, ctx.folder.home)
        issue.issue(writer, ctx.folder, drawn, "checked again" if drawn.base else "")

    if ctx.save("installation check", apply, "The check was recorded, also under **Reports**."):
        st.rerun()


def _roles(ctx: Context) -> None:
    """Name approvers, and let each set the passphrase they sign with (REC-11)."""
    listed = {str(p.data["name"]): p for p in ctx.reader.all("person")}
    with st.expander("Change a role"):
        st.caption(
            "An **Approver** signs schedules, baselines, limits, qualifications, and releases, "
            "for example the manager and a deputy. Once there is one, only approvers can "
            "change roles."
        )
        person = listed[str(st.selectbox("Person", list(listed)))]
        now = signing.role(person)
        options = list(signing.ROLES)
        index = options.index(now) if now in options else 0
        role = str(st.selectbox("Role", options, index=index, key=f"role.{person.id}"))
        if st.button("Save role", disabled=ctx.blocked or role == now, help=ctx.why) and ctx.save(
            "role", lambda w: signing.set_role(w, person, role), f"{role}: {person.data['name']}."
        ):
            st.rerun()
        if (
            person.data.get("passphrase")
            and st.button("Reset their passphrase", disabled=ctx.blocked)
            and ctx.save(
                "passphrase reset",
                lambda w: signing.reset_passphrase(w, person),
                f"{person.data['name']} can set a new passphrase.",
            )
        ):
            st.rerun()
    me = ctx.reader.get("person", ctx.actor.account.lower())
    if signing.role(me) != "Approver":
        return
    known = signing.has_passphrase(ctx.reader, ctx.actor.account)
    with (
        st.expander("Your signing passphrase", expanded=not known),
        st.form("passphrase", clear_on_submit=True),
    ):
        old = st.text_input("Present one", type="password") if known else ""
        new = st.text_input("New one, at least 8 characters", type="password")
        again = st.text_input("Again", type="password")
        if st.form_submit_button("Save passphrase", disabled=ctx.blocked):
            if new != again:
                st.error("The two are not the same.")
            elif ctx.save(
                "signing passphrase",
                lambda w: signing.set_passphrase(w, new, old),
                "Your signing passphrase was saved.",
            ):
                st.rerun()


__all__ = ["StoreError", "data", "forms", "photos", "settings", "today"]
