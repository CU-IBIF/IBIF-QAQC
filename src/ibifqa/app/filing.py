"""The Image files page: name, file, and finish in one step (COL-05, COL-16, COL-17)."""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any

import pandas as pd
import streamlit as st

from ibifqa.app.context import PROBLEMS, Context
from ibifqa.services import imagefiles, people, schedule
from ibifqa.services.schedule import RuleError
from ibifqa.store.records import Record

SETTING = "image_folder"


def _size(count: int) -> str:
    return f"{count / 1e9:.1f} GB" if count >= 1e9 else f"{count / 1e6:.0f} MB"


def show(ctx: Context) -> None:
    """Show new image files with a proposed name each, and file those a person confirms."""
    st.title("Image files")
    root = people.setting(ctx.reader, SETTING, "")
    if not root:
        st.info("Choose the image folder on the **Settings** page first.")
        return
    folder = Path(root)
    st.caption(
        f"Save images in `{folder}`. A name that starts with the task ID is enough, "
        "for example `Q01-08.czi` or `Q01-08 SR.czi`. The hub adds the rest."
    )
    tasks = {t.id: t for t in ctx.reader.all("task")}
    try:
        catalogue = ctx.catalogue()
        codes = {str(t.data["code"]).upper() for t in tasks.values()}
        found = imagefiles.scan(folder, catalogue, codes)
        strays = imagefiles.strays(folder, catalogue, ctx.reader, tasks)
    except PROBLEMS as exc:
        st.error(str(exc))
        return
    if strays:
        _record_strays(ctx, strays)
    if found:
        _file(ctx, folder, found, tasks)
    else:
        st.success("Every image file is filed.")
    _filed(ctx)


def _file(
    ctx: Context, root: Path, found: list[imagefiles.Found], tasks: dict[str, Record]
) -> None:
    st.subheader(f"New: {len(found)}")
    first = imagefiles.propose(found, tasks, root)
    table = pd.DataFrame(
        [
            {
                "file": p.target is not None,
                "now": f.path.name + ("/" if f.is_folder else ""),
                "task": f.task if f.task in tasks else None,
                "note": f.note,
                "size": _size(f.size),
                "remarks": "; ".join(f.remarks),
            }
            for f, p in zip(found, first, strict=True)
        ]
    )
    edited = st.data_editor(
        table,
        hide_index=True,
        disabled=["now", "size", "remarks"],
        column_config={
            "file": st.column_config.CheckboxColumn("File it"),
            "now": st.column_config.TextColumn("Name now", width="large"),
            "task": st.column_config.SelectboxColumn("Task", options=sorted(tasks)),
            "note": st.column_config.TextColumn("Note in the name"),
            "size": st.column_config.TextColumn("Size"),
            "remarks": st.column_config.TextColumn("Please check", width="large"),
        },
        key="files.table." + str(hash(tuple(str(f.path) for f in found))),
    )
    rows = edited.to_dict("records")
    chosen = [
        imagefiles.with_choice(f, r["task"], str(r["note"] or ""))
        for f, r in zip(found, rows, strict=True)
        if r["file"]
    ]
    if not chosen:
        st.caption("Tick the files to file.")
        return
    proposals = imagefiles.propose(chosen, tasks, root)
    st.write("**New names**")
    st.dataframe(
        pd.DataFrame(
            [
                {
                    "Folder": str(p.target.parent) if p.target else "",
                    "New name": p.target.name if p.target else f"NOT YET: {p.problem}",
                }
                for p in proposals
            ]
        ),
        hide_index=True,
    )
    good = all(p.target for p in proposals)
    days: dict[str, date] = {}
    for p in proposals:
        if p.task and schedule.is_open(tasks[p.task]):
            days[p.task] = max(p.found.day, days.get(p.task, p.found.day))
    names = {
        t: f"{t} · {tasks[t].data['asset']} · {tasks[t].data['code']} · {d:%d %b}"
        for t, d in days.items()
    }
    finish = st.multiselect(
        "Also mark these tasks as done",
        list(names),
        default=list(names),
        format_func=names.__getitem__,
        key="files.done." + "|".join(names),
    )
    total = sum(f.size for f in chosen)
    label = f"File {len(chosen)} item(s), {_size(total)}"
    if st.button(label, type="primary", disabled=ctx.blocked or not good, help=ctx.why):
        _go(ctx, root, proposals, {t: days[t] for t in finish}, max(total, 1))


def _go(
    ctx: Context,
    root: Path,
    proposals: list[imagefiles.Proposal],
    finish: dict[str, date],
    total: int,
) -> None:
    bar = st.progress(0.0, "Reading the files, to be able to prove later that they are unchanged…")

    def progress(done: int) -> None:
        bar.progress(min(done / total, 1.0))

    def apply(writer: Any) -> None:
        imagefiles.register(writer, proposals, prints)
        for task_id, day in finish.items():
            task = writer.get("task", task_id)
            if task is not None and schedule.is_open(task):
                schedule.finish(writer, task, day)

    saved = False
    try:
        prints = imagefiles.fingerprint(proposals, progress)
        text = f"{len(prints)} file(s) were filed" + (
            f" and {len(finish)} task(s) marked as done." if finish else "."
        )
        with ctx.session.editing():
            moved = imagefiles.move(proposals, root)
            try:
                saved = ctx.save("file images", apply, text)
            finally:
                if not saved and (stuck := imagefiles.move_back(moved)):
                    st.error(f"These files could not be moved back: {', '.join(stuck)}")
    except PROBLEMS as exc:
        st.error(f"**Nothing was filed.** {exc}")
    finally:
        bar.empty()
    if saved:
        st.rerun()


def _record_strays(ctx: Context, strays: list[imagefiles.Proposal]) -> None:
    st.warning(
        f"{len(strays)} file(s) are in the filed folders but not in the records, for example "
        f"`{strays[0].target}`. They were put there by hand, or filing was interrupted."
    )
    if st.button("Record them where they are", disabled=ctx.blocked, help=ctx.why):
        try:
            prints = imagefiles.fingerprint(strays)
        except RuleError as exc:
            st.error(str(exc))
            return
        if ctx.save(
            "record images",
            lambda w: imagefiles.register(w, strays, prints),
            f"{len(strays)} file(s) were recorded.",
        ):
            st.rerun()


def _filed(ctx: Context) -> None:
    records = ctx.reader.all(imagefiles.KIND)
    if not records:
        return
    with st.expander(f"Filed: {len(records)}"):
        st.dataframe(
            pd.DataFrame(
                [
                    {
                        "Task": r.data["task"],
                        "Date": r.data["date"],
                        "File": r.data["path"],
                        "Size": _size(r.data["size"]),
                        "Name before": r.data["received_name"],
                    }
                    for r in sorted(records, key=lambda r: r.seq, reverse=True)
                ]
            ),
            hide_index=True,
        )


def setting(ctx: Context) -> None:
    """Let a person choose the image folder, on the Settings page."""
    st.subheader("Image folder")
    current = people.setting(ctx.reader, SETTING, "")
    wanted = st.text_input("Folder where the microscopes' images are saved", current)
    if st.button("Save image folder", disabled=ctx.blocked or wanted == current, help=ctx.why):
        if not Path(wanted).is_dir():
            st.error(f"{wanted} cannot be reached from this computer.")
        elif ctx.save(
            "image folder",
            lambda w: people.set_setting(w, SETTING, wanted, "changed in Settings"),
            "The image folder was saved.",
        ):
            st.rerun()
