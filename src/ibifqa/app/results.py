"""The Results page: results of the widgets, filed under their tasks."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

import pandas as pd
import streamlit as st

from ibifqa.adapters import widgets
from ibifqa.app import trends
from ibifqa.app.context import PROBLEMS, Context, flash
from ibifqa.services import people, results
from ibifqa.shared import home as homes
from ibifqa.shared import jobs
from ibifqa.shared.files import sha256
from ibifqa.shared.locks import SharedError
from ibifqa.store.records import Writer

NOT_QUALIFIED = "Not for release decisions: these methods are not validated yet."


@st.cache_data(show_spinner="Reading the widgets' results…", max_entries=50)
def _read(path: str, stamp: tuple[int, int]) -> widgets.Results | str:
    """Read a backup once; ``stamp`` makes a changed file count as new."""
    try:
        return widgets.read_apart(Path(path))
    except widgets.BackupError as exc:
        return str(exc)


def folders(ctx: Context) -> list[Path]:
    """Return the folders that hold the widgets' backups."""
    return [Path(p) for p in people.setting(ctx.reader, results.FOLDERS, [])]


def show(ctx: Context) -> None:
    """Show new results with the task each belongs to, and what was filed before."""
    st.title("Results")
    try:
        metrics = results.load_metrics(ctx.config("metrics.yaml"))
        view = ctx.overview()
    except PROBLEMS as exc:
        st.error(str(exc))
        return
    backups: list[widgets.Results] = []
    new, past, pairs = st.tabs(["New", "Trends", "SR and non-SR"])
    with new:
        _new(ctx, metrics, backups)
    with past:
        trends.show(ctx, view)
        _report(ctx, backups)
    with pairs:
        st.caption(
            f"{NOT_QUALIFIED} **SR / non-SR** is the workbook's ratio: below 1 is sharper. "
            "**Non-SR / SR** is MicrotubuleWidget's improvement factor: above 1 is sharper. It "
            "compares matched segments, so it is not exactly the inverse."
        )
        rows = results.ratios(ctx.reader)
        if rows:
            st.dataframe(pd.DataFrame(rows), hide_index=True)
        else:
            st.info("No pairs yet.")


def _new(ctx: Context, metrics: dict[str, results.Metric], backups: list[widgets.Results]) -> None:
    """Read the backups into ``backups`` and offer what is new in them."""
    _run(ctx)
    where = folders(ctx)
    if not where:
        st.info("Choose the folders with the widgets' backups on the **Settings** page first.")
        _waiting(ctx, backups)
        return
    try:
        found, problems = widgets.sources(where)
        said = widgets.delivery(where)
    except OSError as exc:
        st.error(f"The result folders cannot be read: {exc}")
        return
    for source in found:
        try:
            status = source.path.stat()
        except OSError as exc:
            problems.append(f"{source.path.name} cannot be read: {exc}")
            continue
        read = _read(str(source.path), (status.st_mtime_ns, status.st_size))
        if isinstance(read, str):
            problems.append(read)
        else:
            backups.append(read)
    for text in problems:
        st.error(text)
    _computers(found, said)
    unknown = sorted(
        {
            s["instrument_id"]
            for b in backups
            for s in b.sessions
            if results.asset_of(ctx.reader, s["instrument_id"]) is None
        }
    )
    if unknown:
        _map(ctx, unknown)
    lasers = results.unknown_lasers(ctx.reader, backups)
    if lasers:
        _map_lasers(ctx, lasers)
    waiting = [n for n in results.pending(ctx.reader, backups) if n.asset is not None]
    if waiting:
        _file(ctx, waiting, backups, metrics)
    elif not unknown and not lasers:
        st.success("Every result is filed." if found else "There are no backups yet.")
    _waiting(ctx, backups)
    count = results.to_refresh(ctx.reader, backups)
    if count:
        try:
            forms = ctx.forms()
        except PROBLEMS as exc:
            st.error(str(exc))
            return
        st.write(f"{count} filed result(s) were changed in a widget, or can now be paired.")
        if st.button("Take over", disabled=ctx.blocked, help=ctx.why) and ctx.save(
            "refresh results",
            lambda w: results.refresh(w, backups, metrics, forms),
            f"{count} result(s) were updated.",
        ):
            st.rerun()


def _waiting(ctx: Context, backups: list[widgets.Results]) -> None:
    """List filed images that the analysis workstation has not worked on (ANA-13)."""
    found = results.waiting(ctx.reader, backups)
    if not found:
        return
    st.subheader(f"Waiting for analysis: {len(found)}")
    st.dataframe(
        pd.DataFrame(
            [
                {
                    "Task": w.task.id,
                    "Instrument": w.task.data["asset"],
                    "Test": w.task.data["code"],
                    "Files": w.files,
                    "Folder in the image folder": w.folder,
                    "Filed": w.since,
                }
                for w in found
            ]
        ),
        hide_index=True,
    )
    st.caption(
        "Analyse these on the analysis workstation, not at the microscope. A task leaves this "
        "list with its first result."
    )


def _run(ctx: Context) -> None:
    """Start the widgets, on the computer that is set up for it (ANA-05)."""
    local = homes.local_root()
    for job in jobs.load(local):
        text, started = jobs.state(local, job)
        left, right = st.columns([3, 1], vertical_alignment="center")
        when = f" ({started.replace('T', ' ').rstrip('Z')} UTC)" if started else ""
        left.write(f"**{job.name}** on this workstation: {text}{when}")
        if right.button("Analyse new images", key=f"run.{job.name}", disabled=text == "Running"):
            try:
                jobs.start(local, job)
            except (SharedError, OSError) as exc:
                st.error(str(exc))
            else:
                flash(f"{job.name} was started. You can go on working or close the hub.")
                st.rerun()
        log = jobs.log_file(local, job)
        if started and log.exists():
            with st.expander(f"Messages of {job.name}"):
                st.code(log.read_text("utf-8", errors="replace")[-5000:], language=None)


def _computers(found: list[widgets.Source], said: list[widgets.Row]) -> None:
    """Point out computers that stopped delivering or reported errors."""
    for source in results.late(found, datetime.now(UTC)):
        st.warning(f"{source.path.parent}: the newest backup is from {source.made:%d %b %Y}.")
    for entry in said:
        if entry["errors"]:
            st.warning(
                f"{entry['folder']}: {entry['errors']} error(s) in the last run "
                f"({entry['overall']})."
            )


def _map(ctx: Context, unknown: list[str]) -> None:
    """Ask once which instrument each new ID stands for."""
    st.write("**Which instrument is this?** Asked once for each.")
    try:
        catalogue = ctx.catalogue()
    except PROBLEMS as exc:
        st.error(str(exc))
        return
    names = {a.id: a.name for a in catalogue.assets.values()}
    names |= {r.id: str(r.data["name"]) for r in ctx.reader.all("asset")}
    options = list(names)
    for instrument in unknown:
        guess = results.guess_asset(instrument, catalogue)
        left, right = st.columns([3, 1], vertical_alignment="bottom")
        chosen = left.selectbox(
            f"`{instrument}` in the widget",
            options,
            index=options.index(guess) if guess in options else None,
            format_func=lambda i: f"{i} · {names[i]}",
            key=f"map.{instrument}",
        )
        pressed = right.button(
            "Save",
            key=f"map.save.{instrument}",
            disabled=ctx.blocked or chosen is None,
            help=ctx.why,
        )
        if pressed and ctx.save(
            f"instrument {instrument}",
            _assign(instrument, str(chosen), options),
            f"{instrument} is {chosen}.",
        ):
            st.rerun()


def _assign(instrument: str, asset: str, options: list[str]) -> Callable[[Writer], None]:
    return lambda writer: results.map_instrument(writer, instrument, asset, options)


def _map_lasers(ctx: Context, lasers: list[tuple[str, str]]) -> None:
    """Ask once which laser line each of PowerWidget's lasers is (AST-02)."""
    st.write("**Which laser lines are these?** Asked once for each; correct a name if needed.")
    table = pd.DataFrame(
        [
            {
                "instrument": results.asset_of(ctx.reader, instrument),
                "laser": laser,
                "line": results.guess_line(ctx.reader, instrument, laser),
            }
            for instrument, laser in lasers
        ]
    )
    edited = st.data_editor(
        table,
        hide_index=True,
        disabled=["instrument", "laser"],
        column_config={
            "instrument": "Instrument",
            "laser": "Laser in PowerWidget",
            "line": st.column_config.TextColumn("Laser line in the hub"),
        },
        key="lasers." + str(hash(tuple(lasers))),
    )
    lines = {i: str(n or "") for i, n in zip(lasers, edited["line"], strict=True)}
    if st.button(
        f"Save {len(lines)} laser line(s)", disabled=ctx.blocked, help=ctx.why
    ) and ctx.save(
        "laser lines",
        lambda w: results.map_lasers(w, lines),
        "The laser lines were saved.",
    ):
        st.rerun()


def _file(
    ctx: Context,
    waiting: list[results.New],
    backups: list[widgets.Results],
    metrics: dict[str, results.Metric],
) -> None:
    tasks = sorted(t.id for t in ctx.reader.all("task"))
    st.subheader(f"New: {len(waiting)}")
    table = pd.DataFrame(
        [
            {
                "file": n.certain,
                "name": n.data["file_name"],
                "task": n.task,
                "why": n.why,
                "asset": n.asset,
                "day": results.taken(n.data),
                "result": _short(n.data, metrics),
                "mode": n.data["mode"],
            }
            for n in waiting
        ]
    )
    edited = st.data_editor(
        table,
        hide_index=True,
        disabled=["day", "asset", "mode", "name", "result", "why"],
        column_config={
            "file": st.column_config.CheckboxColumn("File it"),
            "day": st.column_config.DateColumn("Taken", format="D MMM"),
            "asset": "Instrument",
            "mode": "Mode",
            "name": "Image or file",
            "result": "Result",
            "task": st.column_config.SelectboxColumn("Task", options=tasks),
            "why": st.column_config.TextColumn("Why this task", width="medium"),
        },
        key="results." + str(hash(tuple(n.data["uuid"] for n in waiting))),
    )
    rows = edited.to_dict("records")
    chosen = [
        (n.data, str(r["task"]) if isinstance(r["task"], str) else "")
        for n, r in zip(waiting, rows, strict=True)
        if r["file"]
    ]
    try:
        forms = ctx.forms()
    except PROBLEMS as exc:
        st.error(str(exc))
        return
    st.caption("The values also go into the workbook's sheets; nothing has to be copied.")
    if st.button(
        f"File {len(chosen)} result(s)",
        type="primary",
        disabled=ctx.blocked or not chosen,
        help=ctx.why,
    ) and ctx.save(
        "file results",
        lambda w: results.file_sessions(w, chosen, backups, metrics, forms),
        f"{len(chosen)} result(s) were filed.",
    ):
        st.rerun()


def _short(session: widgets.Row, metrics: dict[str, results.Metric]) -> str:
    """Return the main values of a session in one line."""
    parts = []
    if session["tool"] == widgets.PW:
        for channel in session["channels"]:
            power = channel["metrics"].get("power_mw")
            if power is not None:
                out = f" (excluded: {channel['excluded']})" if channel["excluded"] else ""
                parts.append(f"{channel['key']}: {power['value']:.4g} {power['unit']}{out}")
        if session["missing"]:
            parts.append(f"not measured: {', '.join(session['missing'])}")
    for channel in session["channels"] if session["tool"] != widgets.PW else ():
        shown = [f"{channel['accepted']} accepted"]
        for name in ("fwhm_x_um", "fwhm_z_um", "lateral_width_mean"):
            value = channel["metrics"].get(name, {}).get(metrics[name].value)
            if value is not None:
                shown.append(f"{metrics[name].name} {value:.3g} {metrics[name].unit}")
        parts.append(", ".join(shown))
    if results.failed(session):
        parts.append("outside the widget's limits")
    if session["excluded"]:
        parts.append(f"excluded: {session['excluded']}")
    return "; ".join(parts)


def _report(ctx: Context, backups: list[widgets.Results]) -> None:
    """Find and check the widget's report of one image (ANA-11)."""
    sessions = ctx.reader.all(results.SESSION)
    names = sorted({str(r.data["file_name"]) for r in sessions})
    chosen = st.selectbox(
        "Widget report of", names, index=None, placeholder="Choose an image or file"
    )
    if chosen is None:
        return
    try:
        mine = {r.id for r in sessions if r.data["file_name"] == chosen}
        found = widgets.reports(folders(ctx), chosen)
        issued = [r for b in backups for r in b.reports if r["uuid"] in mine]
        found += [p for p in widgets.listed(folders(ctx), issued) if p not in found]
        approvals = [a for b in backups for a in b.approvals if a.get("uuid") in {None, *mine}]
        for path in found:
            good, text = widgets.signature(path, sha256(path), approvals)
            icon = {True: ":material/verified:", False: ":material/error:", None: ""}[good]
            st.write(f"{icon} **{path.name}**: {text}")
            st.download_button(
                f"Save a copy of {path.name}", path.read_bytes(), path.name, key=f"report.{path}"
            )
    except OSError as exc:
        st.error(f"The reports cannot be read: {exc}")
        return
    if not found:
        st.info("No report of this result is in the result folders.")


def workstation() -> None:
    """Choose which widgets this computer runs. It is kept on this computer."""
    st.subheader("Analysis on this computer")
    st.caption(
        "Only for the analysis workstation. Leave it empty on the microscopes' computers: "
        "an analysis there keeps people from working."
    )
    local = homes.local_root()
    columns = ["program", "config"]
    rows = [{"program": j.program, "config": j.config} for j in jobs.load(local)]
    edited = st.data_editor(
        pd.DataFrame(rows, columns=columns, dtype=object),
        num_rows="dynamic",
        hide_index=True,
        column_config={
            "program": st.column_config.TextColumn("Widget program (psfwidget or mtwidget)"),
            "config": st.column_config.TextColumn("Its automation configuration (.toml)"),
        },
        key="workstation",
    )
    wanted = [
        jobs.Job(str(r["program"] or "").strip(), str(r["config"] or "").strip())
        for r in edited.fillna("").to_dict("records")
        if r["program"] or r["config"]
    ]
    if st.button("Save for this computer", disabled=wanted == jobs.load(local)):
        try:
            jobs.save(local, wanted)
        except (SharedError, OSError) as exc:
            st.error(str(exc))
        else:
            flash("Saved for this computer.")
            st.rerun()


def setting(ctx: Context) -> None:
    """Choose where the widgets' backups are."""
    st.subheader("Widget results")
    current = "\n".join(map(str, folders(ctx)))
    typed = st.text_area(
        "Folders with the backups and reports of the widgets, one per line",
        current,
    )
    wanted = [line.strip() for line in typed.splitlines() if line.strip()]
    if st.button(
        "Save result folders",
        disabled=ctx.blocked or wanted == current.splitlines(),
        help=ctx.why,
    ):
        missing = [p for p in wanted if not Path(p).is_dir()]
        if missing:
            st.error(f"Cannot be reached: {', '.join(missing)}")
        elif ctx.save(
            "result folders",
            lambda w: people.set_setting(w, results.FOLDERS, wanted, "changed in Settings"),
            "The result folders were saved. The hub only reads them.",
        ):
            st.rerun()
