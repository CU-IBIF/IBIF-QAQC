"""Entry point of the Streamlit app; start it with ``ibifqa app``."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import streamlit as st
from streamlit.navigation.page import StreamlitPage as Page

from ibifqa.app import decisions, filing, lenses, pages, plan, registers, reporting, results, setup
from ibifqa.app.context import PROBLEMS, Context, app_session, flash, show_flash, sidebar
from ibifqa.services import people
from ibifqa.shared import home as homes
from ibifqa.shared.folder import DataFolder, UpgradeNeededError
from ibifqa.shared.identity import Actor, account_name, computer_name
from ibifqa.shared.locks import MAINTENANCE, Session, SharedError, read_lock


def _choose_folder(local: Path) -> None:
    st.title("IBIF QA Hub")
    st.write("Choose the shared data folder on the network drive. You can change it later.")
    path = st.text_input("Folder")
    use, make = st.columns(2)
    if use.button("Use this data folder", type="primary", disabled=not path):
        _switch(local, lambda: DataFolder(Path(path), local))
    if make.button("Create a new one in this empty folder", disabled=not path):
        _switch(local, lambda: DataFolder.create(Path(path), local))


def _switch(local: Path, open_folder: Callable[[], DataFolder]) -> None:
    try:
        folder = open_folder()
        homes.check_writable(folder.home)
    except (SharedError, OSError) as exc:
        st.error(str(exc))
        return
    homes.remember(local, folder.home)
    st.rerun()


def _introduce(folder: DataFolder) -> None:
    """Ask a new account for a name, once."""
    st.title("Welcome")
    account = account_name()
    st.write(f"The account **{account}** is not on the people list yet.")
    name = st.text_input("Your name, as it should appear on records")
    if st.button("Add me", type="primary", disabled=not name.strip()):
        actor = Actor(name.strip(), account, computer_name())
        try:
            session = app_session(str(folder.home))
            folder.change(session, actor, "people", lambda w: people.add_me(w, name))
        except PROBLEMS as exc:
            st.error(str(exc))
        else:
            flash(f"Hello {name.strip()}.")
            st.rerun()


def main() -> None:
    """Show the page that fits this computer's state."""
    st.set_page_config("IBIF QA Hub", layout="wide")
    local = homes.local_root()
    try:
        folder = homes.open_home(local)
    except (SharedError, OSError, ValueError) as exc:
        st.error(str(exc))
        st.caption("Drafts stay on this computer.")
        st.button("Try again")
        with st.expander("Use another data folder"):
            _choose_folder(local)
        return
    if folder is None:
        _choose_folder(local)
        return
    try:
        session = app_session(str(folder.home))
        busy = read_lock(folder.home, MAINTENANCE)
        if busy and not busy.stale and busy.session != session.id:
            st.info(f"Maintenance is running: {busy.describe()}. Try again in a few minutes.")
            st.button("Try again")
            return
        with folder.read() as reader:
            actor = people.me(reader)
            if actor is None:
                _introduce(folder)
                return
            holder = sidebar(folder, session, reader, actor)
            context = Context(folder, session, reader, actor, holder)
            _navigate(context)
    except UpgradeNeededError as exc:
        _upgrade(folder, session, str(exc))
    except (SharedError, OSError) as exc:
        st.error(str(exc))
        st.button("Try again")


def _upgrade(folder: DataFolder, session: Session, why: str) -> None:
    """Offer to upgrade the records of an older hub (REC-10)."""
    st.title("Upgrade")
    st.write(f"{why} Everyone else must close the hub first. A copy of the old records is kept.")
    if st.button("Upgrade now", type="primary"):
        account = account_name()
        try:
            folder.upgrade(session, Actor(account, account, computer_name()))
        except SharedError as exc:
            st.error(str(exc))
        else:
            flash("The records were upgraded.")
            st.rerun()


def _navigate(context: Context) -> None:
    def page(show: Callable[[Context], None], title: str, *, default: bool = False) -> Page:
        def run() -> None:
            show_flash()
            show(context)

        return st.Page(run, title=title, url_path=title.lower().replace(" ", "-"), default=default)

    chosen = st.navigation(
        {
            "Daily": [
                page(pages.today, "Today", default=True),
                page(filing.show, "Image files"),
                page(results.show, "Results"),
                page(decisions.board, "Status"),
                page(decisions.review, "Review"),
                page(pages.forms, "Forms"),
                page(pages.photos, "Photo inbox"),
            ],
            "Now and then": [
                page(reporting.show, "Reports"),
                page(registers.problems, "Problems"),
                page(registers.service, "Service"),
                page(lenses.show, "Objectives"),
                page(registers.show, "Registers"),
                page(plan.show, "Schedule"),
            ],
            "Hub": [
                page(setup.show, "Setup"),
                page(pages.data, "Data"),
                page(pages.settings, "Settings"),
            ],
        },
        expanded=True,
    )
    chosen.run()


if __name__ == "__main__":
    main()
