"""What every page needs: the data folder, one version of the records, and saving."""

from __future__ import annotations

import atexit
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import streamlit as st

from ibifqa.photos.catalogue import Catalogue, CatalogueError, load_catalogue
from ibifqa.photos.inbox import PhotoError
from ibifqa.services import control
from ibifqa.services.collect import Forms, load_forms
from ibifqa.services.control import Overview
from ibifqa.services.objectives import with_objectives
from ibifqa.services.people import setting
from ibifqa.services.results import Metric, load_metrics
from ibifqa.services.schedule import RuleError
from ibifqa.shared import snapshots
from ibifqa.shared.folder import DataFolder
from ibifqa.shared.identity import Actor
from ibifqa.shared.locks import EDIT, IDLE_WARNING_MINUTES, Holder, Session, SharedError
from ibifqa.shared.locks import read_lock as read_lock
from ibifqa.shared.locks import sessions as sessions
from ibifqa.store.records import Reader, StoreError, Writer

PROBLEMS = (SharedError, StoreError, RuleError, CatalogueError, PhotoError)
"""Errors whose text is written for the person at the computer."""


@dataclass
class Context:
    """One page run."""

    folder: DataFolder
    session: Session
    reader: Reader
    actor: Actor
    holder: Holder | None
    """Someone else who is editing."""

    @property
    def blocked(self) -> bool:
        """Whether controls that change something are disabled (SHR-02)."""
        return self.holder is not None

    @property
    def why(self) -> str | None:
        """Tooltip of a disabled control."""
        return None if self.holder is None else f"Editing now: {self.holder.describe()}"

    def config(self, name: str) -> Path | None:
        """Return the data folder's own version of a configuration file, if it has one."""
        own = self.folder.home / "config" / name
        return own if own.exists() else None

    def catalogue(self) -> Catalogue:
        """Return the inspection points, with the listed objectives."""
        return with_objectives(load_catalogue(self.config("inspection_points.yaml")), self.reader)

    def forms(self) -> Forms:
        """Return the forms: the folder's own, or the draft."""
        return load_forms(self.config("forms.yaml"))

    def overview(self) -> Overview:
        """Return every result with its assessment, worked out once for each version."""
        metrics = load_metrics(self.config("metrics.yaml"))
        version = (str(self.folder.home), self.reader.last_seq(), repr(metrics))
        return _overview(version, self.reader, metrics)

    def save(self, purpose: str, apply: Callable[[Writer], Any], done: str) -> bool:
        """Save a change and say so, or show why nothing was saved."""
        warning = self._daily_snapshot()
        try:
            with st.spinner("Saving…"):
                self.folder.change(self.session, self.actor, purpose, apply)
        except PROBLEMS as exc:
            st.error(f"**Not saved.** {exc}")
            return False
        flash(done)
        if warning:
            flash(warning, "warning")
        return True

    def _daily_snapshot(self) -> str | None:
        """Take a snapshot before the day's first change (REC-08)."""
        target = setting(self.reader, "snapshot_folder")
        if not target:
            return None
        try:
            if snapshots.is_due(self.folder, Path(target)):
                with st.spinner("Taking the daily snapshot…"):
                    snapshots.create(self.folder, Path(target))
                self.session.events.add("snapshot", folder=target)
        except (SharedError, OSError) as exc:
            return f"The daily snapshot could not be taken: {exc}"
        return None


@st.cache_resource(show_spinner=False, max_entries=4)
def _overview(
    version: tuple[str, int, str], _reader: Reader, _metrics: dict[str, Metric]
) -> Overview:
    return control.overview(_reader, _metrics)


def flash(text: str, kind: str = "success") -> None:
    """Show a message on the next page run."""
    st.session_state.setdefault("flash", []).append((kind, text))


def show_flash() -> None:
    """Show messages left by the previous run."""
    # The container stays when the messages go; otherwise what follows would move up
    # and tabs would jump back to their first one.
    with st.container():
        for kind, text in st.session_state.pop("flash", []):
            (st.warning if kind == "warning" else st.success)(text)


@st.cache_resource(show_spinner=False)
def app_session(home: str) -> Session:
    """Return this program's session: one, however many browser tabs are open."""
    session = Session(Path(home)).start()
    atexit.register(session.stop)
    return session


def _start(session: Session, take_over: bool = False) -> None:
    try:
        session.take(take_over=take_over)
    except SharedError as exc:
        flash(str(exc), "warning")


def sidebar(folder: DataFolder, session: Session, reader: Reader, actor: Actor) -> Holder | None:
    """Show who is here and who is editing; return another editor, if any."""
    session.touch()
    holder = read_lock(folder.home)
    other = holder if holder and holder.session != session.id else None
    with st.sidebar:
        st.caption(f"{actor.person} ({actor.account}) on {actor.computer}")
        if session.notice:
            st.warning(session.notice)
            session.notice = None
        if other:
            st.warning(f"**View only.** {other.describe()} is editing.")
            if other.stale:
                sure = st.checkbox("I have checked that they are not using the hub", key="sure")
                st.button(
                    "Take over editing",
                    disabled=not sure,
                    on_click=_start,
                    args=(session, True),
                )
        elif EDIT in session.held:
            st.success("**You are editing.** Others can only view.")
            st.button("Done editing", on_click=session.release)
        else:
            st.button(
                "Start editing",
                on_click=_start,
                args=(session,),
                help="Keeps others from changing anything while you work. "
                "Single saves do not need it.",
            )
        here = [s for s in sessions(folder.home) if s.session != session.id]
        for person in here:
            st.caption(f"Also open: {person.describe()}")
        _snapshot_age(folder, reader)
        _watch(folder, session, reader.version(), other.session if other else None)
    return other


def _snapshot_age(folder: DataFolder, reader: Reader) -> None:
    target = setting(reader, "snapshot_folder")
    if not target:
        st.warning("No snapshot folder is set (Settings).")
        return
    try:
        every = snapshots.snapshots(folder, Path(target))
    except (SharedError, OSError) as exc:
        st.warning(str(exc))
        return
    if every:
        hours = (datetime.now(UTC) - every[-1].at).total_seconds() / 3600
        age = f"{hours:.0f} hours" if hours < 48 else f"{hours / 24:.0f} days"
        st.caption(f"Last snapshot: {age} ago")
    else:
        st.caption("No snapshot yet")


@st.fragment(run_every=30)
def _watch(folder: DataFolder, session: Session, shown: int, holder: str | None) -> None:
    """Every 30 seconds: say when others changed the data or the lock (SHR-07)."""
    try:
        now = read_lock(folder.home)
        changed = folder.version() != shown
    except (SharedError, OSError) as exc:
        st.error(f"The data folder cannot be reached: {exc}")
        return
    current = now.session if now and now.session != session.id else None
    if changed or current != holder:
        st.info("The records or the editor changed since this page was shown.")
        if st.button("Refresh"):
            st.rerun(scope="app")
    left = session.idle_left()
    if left is not None and left < IDLE_WARNING_MINUTES * 60:
        st.warning("Editing stops soon because nothing has been done for a while.")
        st.button("Keep editing", on_click=session.touch)
