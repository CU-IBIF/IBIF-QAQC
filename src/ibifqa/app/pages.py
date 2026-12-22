"""The pages of M1: Today, Record, Photo inbox, Data, and Settings."""

from __future__ import annotations

import contextlib
import csv
import io
import tempfile
import time
from datetime import date, datetime
from pathlib import Path
from typing import Any

import pandas as pd
import streamlit as st

from ibifqa.adapters import workbook
from ibifqa.adapters.layout import BY_KIND, BY_NAME, SHEETS, Type
from ibifqa.app.context import PROBLEMS, Context, flash, sessions
from ibifqa.photos.identify import suggest
from ibifqa.photos.inbox import DUPLICATE, FORMATS, Photo, PhotoError, Unreadable, read_photo
from ibifqa.photos.labels import write_label_sheet
from ibifqa.services import collect, people, schedule
from ibifqa.shared import home as homes
from ibifqa.shared import snapshots
from ibifqa.shared.files import copy_to_temp, create_only
from ibifqa.shared.locks import SharedError, read_events
from ibifqa.store.records import Record, StoreError

PHOTOS_PER_PAGE = 8


def _task_table(tasks: list[Record]) -> pd.DataFrame:
    return pd.DataFrame(
        [
            {
                "Task": t.id,
                "Due": schedule.due(t),
                "Asset": t.data["asset"],
                "Code": t.data["code"],
                "Activity": t.data["activity"],
                "Plan min": t.data["plan_min"],
                "Status": t.data["status"],
            }
            for t in tasks
        ]
    )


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
        st.info("There are no tasks yet. Import the workbook on the **Data** page.")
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
    for title, tasks in (
        ("Due today", groups.today),
        ("Overdue", groups.overdue),
        ("Later this week", groups.this_week),
    ):
        shown = wanted(tasks)
        if shown:
            st.subheader(title)
            st.dataframe(_task_table(shown), hide_index=True)
    with st.expander("Later"):
        st.dataframe(_task_table(wanted(groups.later)), hide_index=True)

    tasks = wanted([*groups.today, *groups.overdue, *groups.this_week, *groups.later])
    if not tasks:
        return
    st.subheader("Work on a task")
    chosen = st.selectbox(
        "Task", [t.id for t in tasks], format_func=_names(tasks).__getitem__, key="today.task"
    )
    task = next(t for t in tasks if t.id == chosen)
    st.write(task.data["activity"])
    if st.button("Record results", type="primary"):
        st.session_state["record.task"] = task.id
        st.switch_page(st.session_state["page.record"])
    _change_task(ctx, task)


def _change_task(ctx: Context, task: Record) -> None:
    with st.expander("Move it, or change its status"):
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


# --------------------------------------------------------------------- record

_WIDE = {"raw", "report", "photo", "reference_photo", "deviation", "reviewer", "review_date"}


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


def record(ctx: Context) -> None:
    """Fill in a task's records, and mark it as done."""
    st.title("Record")
    tasks = [t for t in ctx.reader.all("task") if schedule.is_open(t)]
    if not tasks:
        st.info("There are no open tasks.")
        return
    tasks.sort(key=lambda t: (abs((schedule.due(t) - date.today()).days), t.id))
    ids = [t.id for t in tasks]
    if st.session_state.get("record.task") not in ids:
        st.session_state.pop("record.task", None)
    chosen = st.selectbox("Task", ids, format_func=_names(tasks).__getitem__, key="record.task")
    task = next(t for t in tasks if t.id == chosen)
    st.write(task.data["activity"])
    test = ctx.reader.get("test_type", str(task.data["code"]))
    if test:
        st.caption(f"{test.data['test']}. Controls: {test.data['controls']}")
    try:
        forms, catalogue = ctx.forms(), ctx.catalogue()
    except PROBLEMS as exc:
        st.error(str(exc))
        return

    expected = schedule.expected(task)
    found = schedule.records_of(ctx.reader, task.id)
    when = st.date_input("Date of the work", date.today(), key=f"when.{task.id}")
    tables: dict[str, list[dict[str, Any]]] = {}
    for sheet in expected:
        kind = BY_NAME[sheet].kind
        st.subheader(sheet)
        if found[sheet]:
            st.caption(f"Already saved: {len(found[sheet])}")
            st.dataframe(_records_table(kind, found[sheet]), hide_index=True)
        start, keys = _form(ctx, task, kind, forms, catalogue)
        if kind in {"psf", "intensity", "bpae"}:
            st.caption("Entered by hand until the widgets' results are read directly (M2).")
        with st.expander("Add records", expanded=not found[sheet]):
            tables[kind] = _editor(ctx, task, kind, start, keys)
            if kind == "measurement" and (error := collect.co2_error(tables[kind])) is not None:
                st.metric(collect.CO2_ERROR, f"{error:+.2f} percentage points")

    def apply(writer: Any) -> None:
        for kind, rows in tables.items():
            dated = [{**r, "date": when.isoformat()} for r in rows]
            if kind == "inspection":
                dated = [{**r, "inspector": ctx.actor.person} for r in dated]
            collect.save_rows(writer, task, kind, dated, forms)

    pressed = tables and st.button(
        "Save records", type="primary", disabled=ctx.blocked, help=ctx.why
    )
    done = f"The records of {task.id} were saved."
    if pressed and ctx.save(f"records of {task.id}", apply, done):
        _forget(ctx, task, list(tables))
        st.rerun()
    _finish(ctx, task, when)


def _form(
    ctx: Context, task: Record, kind: str, forms: collect.Forms, catalogue: Any
) -> tuple[list[dict[str, Any]], list[str]]:
    code, asset = str(task.data["code"]), str(task.data["asset"])
    if kind == "inspection":
        items = collect.items_for(forms, catalogue, code, asset)
        keys = ["item", "reading", "unit", "status", "action"]
        return [{"item": i} for i in items], keys
    if kind == "measurement":
        metrics = collect.metrics_for(forms, code)
        keys = ["metric", "channel", "value", "unit", "objective", "preset", "meter"]
        keys += ["calibration_due", "assessment", "comment"]
        return [{"metric": m, "unit": u} for m, u in metrics.items()], keys
    skip = {"task", "date", "asset", *_WIDE}
    keys = [c.key for c in BY_KIND[kind].columns if not c.formula and c.key not in skip]
    return [{}], keys


def _records_table(kind: str, records: list[Record]) -> pd.DataFrame:
    columns = [c for c in BY_KIND[kind].columns if not c.formula and c.key != "task"]
    rows = [{c.header: r.data.get(c.key) for c in columns} for r in records]
    return pd.DataFrame(rows).dropna(axis=1, how="all").astype(str).replace("None", "")


def _finish(ctx: Context, task: Record, when: date) -> None:
    st.subheader("Finish the task")
    needed = schedule.still_needed(ctx.reader, task)
    timer = f"timer.{task.id}"
    left, right = st.columns(2)
    with left:
        if timer not in st.session_state:
            if st.button("Start timer"):
                st.session_state[timer] = time.time()
                st.rerun()
        elif st.button("Stop timer"):
            minutes = max(round((time.time() - st.session_state.pop(timer)) / 60), 1)
            st.session_state[f"minutes.{task.id}"] = float(minutes)
            st.rerun()
        else:
            st.caption("The timer is running.")
    with right:
        spent = st.number_input(
            f"Minutes spent (planned: {task.data['plan_min']})",
            min_value=0.0,
            value=None,
            step=1.0,
            key=f"minutes.{task.id}",
        )
    absent = {
        sheet: st.text_input(f"No {sheet} record because", key=f"absent.{task.id}.{sheet}")
        for sheet in needed
    }
    if st.button("Mark as done", disabled=ctx.blocked, help=ctx.why):
        if spent is None:
            st.error("Please give the minutes spent.")
        elif ctx.save(
            f"finish {task.id}",
            lambda w: schedule.finish(w, task, when, spent, absent),
            f"{task.id} is done.",
        ):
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
    _labels(catalogue)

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


def _confirm(ctx: Context, waiting: list[Photo], catalogue: Any, forms: collect.Forms) -> None:
    tasks = collect.due_tasks(ctx.reader, forms, catalogue)
    names = _names(ctx.reader.all("task"))
    st.write(f"**{len(waiting)} new.** Check each suggestion, tick it, then file.")
    if len(waiting) > PHOTOS_PER_PAGE:
        st.caption(f"The first {PHOTOS_PER_PAGE} are shown; the others follow.")
    confirmed = []
    for photo in waiting[:PHOTOS_PER_PAGE]:
        key = photo.sha256[:16]
        found = suggest(photo, catalogue, tasks)
        with st.container(border=True):
            picture, before, answer = st.columns([2, 2, 3])
            picture.image(str(photo.path), caption=photo.name)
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
                        confirmed.append((photo, point, task, found))
            earlier = collect.previous_photo(ctx.reader, point) if point else None
            if earlier:
                before.image(
                    str(ctx.folder.home / earlier.data["stored"]),
                    caption=f"Previous: {earlier.data.get('taken') or earlier.at}"[:26],
                )

    def apply(writer: Any) -> None:
        for photo, point, task, found in confirmed:
            task_id = None if task == "(no task)" else task
            collect.file_photo(writer, ctx.folder, photo, point, task_id, found, catalogue)

    label = f"File {len(confirmed)} photo(s)"
    pressed = st.button(
        label, type="primary", disabled=ctx.blocked or not confirmed, help=ctx.why, key="file"
    )
    if pressed and ctx.save("file photos", apply, f"{len(confirmed)} photo(s) were filed."):
        st.rerun()


def _labels(catalogue: Any) -> None:
    with st.expander("Print labels"):
        ready = [p.id for p in catalogue.points.values() if not p.stand_in]
        waiting = [p.asset for p in catalogue.points.values() if p.stand_in]
        if waiting:
            st.caption(f"No objectives are listed yet for: {', '.join(waiting)}.")
        chosen = st.multiselect("Labels", ready, format_func=catalogue.title)
        if chosen and st.button("Make PDF"):
            with tempfile.TemporaryDirectory() as folder:
                path = Path(folder) / "labels.pdf"
                write_label_sheet(catalogue, chosen, path)
                st.download_button("Save labels.pdf", path.read_bytes(), "labels.pdf")
            st.caption("Print at 100%.")


# ----------------------------------------------------------------------- data


def data(ctx: Context) -> None:
    """Import and export the workbook, correct records, and show the history."""
    st.title("Data")
    load, save, fix, past = st.tabs(["Import", "Export", "Correct a record", "History"])
    with load:
        _import(ctx)
    with save:
        st.write("All records in the workbook's layout, with its formulas.")
        if st.button("Make workbook"):
            with tempfile.TemporaryDirectory() as folder:
                path = Path(folder) / "export.xlsx"
                counts = workbook.export(ctx.reader, path)
                content = path.read_bytes()
            ctx.session.events.add("export", version=ctx.reader.version(), rows=counts)
            name = f"IBIF_QA_{date.today():%Y%m%d}_v{ctx.reader.version()}.xlsx"
            st.download_button(f"Save {name}", content, name)
    with fix:
        _correct(ctx)
    with past:
        _history(ctx)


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


def settings(ctx: Context) -> None:
    """Show and change the folders, the people list, and snapshots."""
    st.title("Settings")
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

    st.subheader("People")
    st.dataframe(
        pd.DataFrame(
            [
                {"Name": p.data["name"], "Account": p.data["account"]}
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

    st.subheader("Open now")
    for person in sessions(ctx.folder.home):
        st.write(person.describe())
    formats = ", ".join(sorted(FORMATS - {"MPO"}))
    st.caption(f"Records version {ctx.reader.version()}. Photo formats: {formats}.")


__all__ = ["StoreError", "data", "photos", "record", "settings", "today"]
