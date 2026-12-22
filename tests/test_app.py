"""The pages, run without a browser."""

from __future__ import annotations

import socket
import subprocess
import sys
import time
import urllib.request
from collections.abc import Iterator
from datetime import date, datetime
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from ibifqa.app import context, launch
from ibifqa.photos.catalogue import load_catalogue
from ibifqa.photos.synthetic import render, save
from ibifqa.services import people
from ibifqa.shared import home as homes
from ibifqa.shared.folder import DataFolder
from ibifqa.shared.identity import Actor
from ibifqa.shared.locks import Session

MAIN = str(Path(launch.__file__).with_name("main.py"))
ANN = Actor("Ann", "LAB\\ann", "PC1")


@pytest.fixture(autouse=True)
def computer(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setenv("IBIFQA_LOCAL", str(tmp_path / "local"))
    monkeypatch.setattr("ibifqa.services.people.account_name", lambda: "LAB\\ann")
    monkeypatch.setattr("ibifqa.app.main.account_name", lambda: "LAB\\ann")
    opened: list[Session] = []
    start = Session.start

    def note(session: Session) -> Session:
        opened.append(session)
        return start(session)

    monkeypatch.setattr(Session, "start", note)
    # The page tester replaces the main module, which would break tests that start processes.
    program = sys.modules["__main__"]
    yield
    sys.modules["__main__"] = program
    for session in opened:
        session.stop()
    context.app_session.clear()


@pytest.fixture
def folder(tmp_path: Path) -> DataFolder:
    (tmp_path / "home").mkdir()
    folder = DataFolder.create(tmp_path / "home", tmp_path / "local")
    homes.remember(tmp_path / "local", folder.home)
    session = Session(folder.home)

    def fill(writer: object) -> None:
        from ibifqa.store.records import Writer

        assert isinstance(writer, Writer)
        people.add_me(writer, "Ann")
        data = {
            "id": "Q05-01",
            "due": date.today().isoformat(),
            "asset": "FAC",
            "code": "ENV",
            "activity": "N2/CO2 gauges",
            "plan_min": 10,
            "destination": "Inspections",
            "status": "Planned",
        }
        writer.put("task", "Q05-01", data, base=0)

    folder.change(session, ANN, "setup", fill)
    session.stop()
    return folder


def run() -> AppTest:
    app = AppTest.from_file(MAIN, default_timeout=30).run()
    assert not app.exception
    return app


def press(app: AppTest, label: str) -> AppTest:
    next(b for b in app.button if b.label.startswith(label)).click()
    app.run()
    assert not app.exception
    return app


@pytest.mark.req("SHR-10")
def test_first_start(tmp_path: Path) -> None:
    (tmp_path / "new").mkdir()
    app = run()
    app.text_input[0].input(str(tmp_path / "missing")).run()
    press(app, "Use this")
    assert "cannot be reached" in app.error[0].value
    app.text_input[0].input(str(tmp_path / "new")).run()
    press(app, "Create")
    assert app.title[0].value == "Welcome"
    app.text_input[0].input("Ann").run()
    press(app, "Add me")
    assert app.title[0].value == "Today"
    assert "Import the workbook" in app.info[0].value


@pytest.mark.req("SCH-02", "SCH-05")
def test_today_moves_a_task(folder: DataFolder) -> None:
    app = run()
    assert app.metric[1].value == "1"
    app.selectbox(key="status.Q05-01").select("Blocked").run()
    press(app, "Save change")
    assert "reason" in app.error[0].value
    app.text_input(key="reason.Q05-01").input("no access").run()
    press(app, "Save change")
    assert "was changed" in app.success[0].value
    with folder.read() as reader:
        task = reader.get("task", "Q05-01")
        assert task is not None
        assert (task.data["status"], task.reason, task.person) == ("Blocked", "no access", "Ann")


@pytest.mark.req("SHR-02")
def test_someone_else_is_editing(folder: DataFolder) -> None:
    other = Session(folder.home)
    other.take()
    app = run()
    assert "View only" in app.sidebar.warning[0].value
    assert next(b for b in app.button if b.label == "Save change").disabled
    other.stop()
    app.run()
    assert not next(b for b in app.button if b.label == "Save change").disabled
    press(app, "Start editing")
    assert "You are editing" in app.sidebar.success[0].value
    press(app, "Done editing")


def test_unreachable_folder(folder: DataFolder) -> None:
    folder.home.rename(folder.home.with_name("gone"))
    app = run()
    assert "cannot be reached" in app.error[0].value


@pytest.mark.req("SHR-01")
def test_server_answers_only_this_computer(tmp_path: Path) -> None:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    server = subprocess.Popen(
        launch.command(port, headless=True), stdout=subprocess.PIPE, stderr=subprocess.STDOUT
    )
    try:
        for _ in range(150):
            try:
                url = f"http://127.0.0.1:{port}/_stcore/health"
                with urllib.request.urlopen(url, timeout=1) as answer:
                    assert answer.status == 200
                break
            except OSError:
                time.sleep(0.2)
        else:
            pytest.fail("the hub did not start")
        with pytest.raises(OSError, match=r".*"):
            socket.create_connection(("127.0.0.2", port), timeout=1).close()
    finally:
        server.terminate()
        server.wait(10)


PAGE = """
from ibifqa.app import context, pages
from ibifqa.services import people
from ibifqa.shared import home
folder = home.open_home(home.local_root())
session = context.app_session(str(folder.home))
with folder.read() as reader:
    context.show_flash()
    ctx = context.Context(folder, session, reader, people.me(reader), None)
    pages.{page}(ctx)
"""


def show(page: str) -> AppTest:
    app = AppTest.from_string(PAGE.format(page=page), default_timeout=30).run()
    assert not app.exception
    return app


@pytest.mark.req("SCH-04", "COL-09", "COL-02")
def test_record_page_keeps_a_draft_and_finishes(folder: DataFolder) -> None:
    rows = [{"item": "FAC-N2", "reading": "120", "unit": "psi", "status": "Pass"}]
    folder.save_draft("Q05-01.inspection", {"rows": rows, "at": "earlier"})
    app = show("record")
    assert "Continued from the draft" in " ".join(c.value for c in app.caption)
    app.number_input(key="minutes.Q05-01").set_value(7).run()
    press(app, "Mark as done")
    assert "Still missing: Inspections" in app.error[0].value
    press(app, "Save records")
    assert "were saved" in app.success[0].value
    assert folder.drafts() == {}
    press(app, "Mark as done")
    with folder.read() as reader:
        (record,) = reader.all("inspection")
        task = reader.get("task", "Q05-01")
    assert (record.data["reading"], record.data["inspector"]) == ("120", "Ann")
    assert task is not None
    assert (task.data["status"], task.data["actual_min"]) == ("Done", 7)


@pytest.mark.req("COL-11", "COL-12")
def test_inbox_files_only_what_is_confirmed(folder: DataFolder) -> None:
    catalogue = load_catalogue()
    now = datetime.combine(date.today(), datetime.min.time())
    for name, point, labels in (
        ("image0.png", "FAC-N2", ["FAC-N2"]),
        ("image1.png", "FAC-CO2", []),
    ):
        picture = render(catalogue, point, labels=labels, size=(1200, 900), seed=len(labels))
        save(picture, folder.home / "inbox" / name, taken=now)
    (folder.home / "inbox" / "note.txt").write_text("x")
    app = show("photos")
    text = " ".join(m.value for m in app.markdown)
    assert "Suggested: **Facility: N2 gauge**" in text
    assert "Unidentified" in text
    assert "note.txt" in app.warning[0].value
    assert next(b for b in app.button if b.key == "file").disabled
    app.checkbox[1].check().run()
    assert "Choose the item" in app.error[0].value
    app.checkbox[0].check().run()
    press(app, "File 1 photo")
    with folder.read() as reader:
        (photo,) = reader.all("photo")
    assert (photo.data["point"], photo.data["task"]) == ("FAC-N2", "Q05-01")
    assert (folder.home / "inbox" / "image0.png").exists()
    assert "already filed" in " ".join(c.value for c in app.caption)


@pytest.mark.req("REC-04")
def test_data_and_settings_pages(folder: DataFolder, tmp_path: Path) -> None:
    app = show("data")
    press(app, "Make workbook")
    app = show("settings")
    (tmp_path / "backup").mkdir()
    app.text_input[1].input(str(tmp_path / "backup")).run()
    press(app, "Save folder")
    assert "same drive" in app.warning[0].value
    press(app, "Take a snapshot now")
    assert "Taken and checked" in app.success[-1].value
