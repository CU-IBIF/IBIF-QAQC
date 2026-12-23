"""The pages, run without a browser."""

from __future__ import annotations

import os
import shutil
import socket
import subprocess
import sys
import time
import urllib.request
from collections.abc import Iterator
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
import streamlit as st
from streamlit.elements.lib import image_utils
from streamlit.testing.v1 import AppTest

from conftest import network
from ibifqa.app import context, launch
from ibifqa.config import EXAMPLE
from ibifqa.photos.catalogue import load_catalogue
from ibifqa.photos.synthetic import render, save
from ibifqa.services import collect, people, registers, schedule, signing
from ibifqa.services.schedule import RuleError
from ibifqa.services.selftest import SAMPLES
from ibifqa.shared import home as homes
from ibifqa.shared.folder import DataFolder
from ibifqa.shared.identity import Actor
from ibifqa.shared.locks import Session
from ibifqa.store.records import Writer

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

    # Streamlit shows no picture by its path on a network drive, so no page may give a path.
    def content_only(image: Any, *args: Any) -> str:
        assert isinstance(image, bytes), "give the content of the picture, not its path"
        return to_url(image, *args)

    to_url = image_utils.image_to_url
    monkeypatch.setattr(image_utils, "image_to_url", content_only)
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
            "evidence": None,
            "actual_min": None,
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
    assert "**Setup**" in app.info[0].value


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
from ibifqa.app import context, decisions, filing, lenses, pages
from ibifqa.app import plan, registers, reporting, results, setup
from ibifqa.services import people
from ibifqa.shared import home
folder = home.open_home(home.local_root())
session = context.app_session(str(folder.home))
with folder.read() as reader:
    context.show_flash()
    ctx = context.Context(folder, session, reader, people.me(reader), None)
    {page}(ctx)
"""


PAGES = (
    "pages.today",
    "filing.show",
    "results.show",
    "decisions.board",
    "decisions.review",
    "pages.forms",
    "pages.photos",
    "reporting.show",
    "registers.problems",
    "registers.service",
    "lenses.show",
    "registers.show",
    "plan.show",
    "setup.show",
    "pages.data",
    "pages.settings",
)


def show(page: str) -> AppTest:
    app = AppTest.from_string(PAGE.format(page=page), default_timeout=30).run()
    assert not app.exception
    return app


def add_task(folder: DataFolder, key: str, code: str, asset: str = "980") -> None:
    session = Session(folder.home)
    data = {
        "id": key,
        "due": date.today().isoformat(),
        "asset": asset,
        "code": code,
        "activity": "x",
        "plan_min": 10,
        "status": "Planned",
        "evidence": None,
        "actual_min": None,
    }
    folder.change(session, ANN, "task", lambda w: w.put("task", key, data, base=0))
    session.stop()


@pytest.mark.req("SCH-04")
def test_outcomes_are_saved_from_one_table(folder: DataFolder) -> None:
    from ibifqa.app.pages import _apply_outcomes

    add_task(folder, "Q05-06", "PSF")
    with folder.read() as reader:
        tasks = reader.all("task")
        assert {t.id for t in tasks} == {"Q05-01", "Q05-06"}
    session = Session(folder.home)
    forms = collect.load_forms(EXAMPLE / "forms.yaml")
    rows: list[dict[str, Any]] = [
        {"task": "Q05-01", "outcome": "Done", "minutes": None, "note": None},
        {"task": "Q05-06", "outcome": "Problem", "minutes": 5.0, "note": "dim"},
    ]
    today = date.today()
    folder.change(session, ANN, "x", lambda w: _apply_outcomes(w, tasks, rows, today, forms))
    session.stop()
    app = run()
    assert "dim" in " ".join(w.value for w in app.warning)
    assert any("Done this week: 2, with a problem: 1" in e.label for e in app.expander)


@pytest.mark.req("SCH-04", "COL-01", "COL-09")
def test_form_keeps_a_draft_and_finishes(folder: DataFolder) -> None:
    add_task(folder, "Q05-07", "CO2")
    rows = [
        {"metric": "CO2 readback", "value": 5.2, "unit": "%"},
        {"metric": "CO2 independent reference", "value": 4.9, "unit": "%"},
    ]
    folder.save_draft("Q05-07.measurement", {"rows": rows, "at": "earlier"})
    app = show("pages.forms")
    assert "Continued from the draft" in " ".join(c.value for c in app.caption)
    assert app.metric[0].value == "+0.30 percentage points"
    press(app, "Save")
    assert "was saved" in app.success[0].value
    assert folder.drafts() == {}
    with folder.read() as reader:
        assert len(reader.all("measurement")) == 3
        task = reader.get("task", "Q05-07")
    assert task is not None
    assert task.data["status"] == "Done"


@pytest.mark.req("COL-11", "COL-12")
def test_inbox_files_only_what_is_confirmed(folder: DataFolder) -> None:
    catalogue = load_catalogue(EXAMPLE / "inspection_points.yaml")
    now = datetime.combine(date.today(), datetime.min.time())
    for minutes, name, point in ((0, "n2.png", "FAC-N2"), (1, "image1.png", "FAC-CO2")):
        picture = render(catalogue, point, size=(1200, 900), seed=minutes)
        save(picture, folder.home / "inbox" / name, taken=now + timedelta(minutes=minutes))
    (folder.home / "inbox" / "note.txt").write_text("x")
    app = show("pages.photos")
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
    assert (folder.home / "inbox" / "n2.png").exists()
    assert "already filed" in " ".join(c.value for c in app.caption)


@pytest.mark.req("COL-11", "SHR-10")
def test_photos_on_a_network_drive(folder: DataFolder, tmp_path: Path) -> None:
    home = network(folder.home)
    homes.remember(tmp_path / "local", home)
    catalogue = load_catalogue(EXAMPLE / "inspection_points.yaml")
    picture = render(catalogue, "FAC-N2", size=(1200, 900))
    save(picture, home / "inbox" / "n2.png", taken=datetime.now())
    app = show("pages.photos")
    app.checkbox[0].check().run()
    press(app, "File 1 photo")
    # The next photo is shown beside the one just filed.
    picture = render(catalogue, "FAC-N2", size=(1200, 900), seed=1)
    save(picture, home / "inbox" / "n2 again.tif", taken=datetime.now())
    app = show("pages.photos")
    captions = [i.caption for e in app.get("image") for i in e.proto.imgs]
    assert [c.split(":")[0] for c in captions] == ["n2 again.tif", "Previous"]
    with folder.read() as reader:
        (photo,) = reader.all("photo")
    (home / photo.data["stored"]).unlink()
    st.cache_data.clear()
    assert "cannot be shown" in show("pages.photos").warning[0].value


@pytest.mark.req("SHR-10")
def test_every_page_opens_on_a_network_drive(folder: DataFolder, tmp_path: Path) -> None:
    homes.remember(tmp_path / "local", network(folder.home))
    for page in PAGES:
        show(page)


@pytest.mark.req("COL-05", "COL-16", "COL-17", "SCH-04")
def test_images_are_filed_and_their_task_is_done(folder: DataFolder, tmp_path: Path) -> None:
    add_task(folder, "Q05-06", "PSF")
    images = tmp_path / "images"
    images.mkdir()
    assert "Choose the image folder" in show("filing.show").info[0].value
    session = Session(folder.home)
    setting = str(images)
    folder.change(
        session, ANN, "x", lambda w: people.set_setting(w, "image_folder", setting, "test")
    )
    session.stop()
    path = images / "Q05-06 SR.czi"
    path.write_text("pixels")
    noon = datetime(2026, 12, 7, 12).timestamp()
    os.utime(path, (noon, noon))
    app = show("filing.show")
    target = "Q05-06-PSF-980-20261207-01-SR.czi"
    assert target in str([d.value.to_dict() for d in app.dataframe])
    assert app.multiselect[0].value == ["Q05-06"]
    press(app, "File 1 item")
    assert "1 file(s) were filed and 1 task(s) marked as done" in app.success[0].value
    assert (images / "980" / "Q05-06-PSF-980-20261207" / target).read_text() == "pixels"
    assert not path.exists()
    with folder.read() as reader:
        task = reader.get("task", "Q05-06")
        assert task is not None
        assert (task.data["status"], task.data["completed"]) == ("Done", "2026-12-07")

    # A save that fails puts the file back.
    path.write_text("more")
    os.utime(path, (noon, noon))
    app = show("filing.show")
    with pytest.MonkeyPatch.context() as patch:

        def fail(*_: object) -> None:
            raise RuleError("not today")

        patch.setattr("ibifqa.services.imagefiles.register", fail)
        press(app, "File 1 item")
    assert "not today" in app.error[0].value
    assert path.read_text() == "more"


@pytest.mark.req("COL-15")
def test_objectives_page(folder: DataFolder) -> None:
    assert "None listed yet" in show("lenses.show").info[0].value


@pytest.mark.req("REC-04")
def test_data_and_settings_pages(folder: DataFolder, tmp_path: Path) -> None:
    app = show("pages.data")
    press(app, "Make workbook")
    app = show("pages.settings")
    (tmp_path / "backup").mkdir()
    next(t for t in app.text_input if t.label.startswith("Snapshot")).input(
        str(tmp_path / "backup")
    ).run()
    press(app, "Save folder")
    assert "same drive" in app.warning[0].value
    press(app, "Take a snapshot now")
    assert "Taken and checked" in app.success[-1].value


@pytest.mark.req("DEV-01", "COL-07")
def test_problem_is_followed_up(folder: DataFolder) -> None:
    session = Session(folder.home)

    def fail(writer: Any) -> None:
        task = writer.get("task", "Q05-01")
        schedule.finish(writer, task, date.today(), note="N2 low", problem=True)

    folder.change(session, ANN, "x", fail)
    session.stop()
    assert any("1 open problem" in i.value for i in run().info)
    app = show("registers.problems")
    press(app, "Plan repeat")
    app = show("registers.problems")
    next(t for t in app.text_input if t.label == "What was done").input("bottle changed").run()
    next(s for s in app.selectbox if s.label == "State").select("Closed").run()
    press(app, "Save")
    assert "No open problems" in show("registers.problems").success[0].value
    with folder.read() as reader:
        assert reader.get("task", "Q05-01R1") is not None


@pytest.mark.req("SVC-01", "SVC-02", "AST-01")
def test_service_and_registers(folder: DataFolder) -> None:
    session = Session(folder.home)
    data = {"asset": "SP8", "equipment": "Leica SP8", "last": "Aug 2025", "next_due": "Aug 2026"}
    folder.change(session, ANN, "x", lambda w: w.put("service", "SP8", data, base=0))
    session.stop()
    assert any("Service of SP8: overdue" in i.value for i in run().info)
    app = show("registers.service")
    assert app.dataframe[0].value["Next due"].tolist() == ["≈ Aug 2026"]
    press(app, "Record visit")
    app = show("registers.service")
    assert app.dataframe[0].value["Last service"].tolist() == [date.today().isoformat()]
    app = show("registers.show")
    assert "FAC, SP8" in app.info[0].value
    press(app, "Add them")
    app = show("registers.show")
    assert not any("FAC, SP8" in i.value for i in app.info)
    next(t for t in app.text_input if t.key == "merge.reason").input("test").run()
    press(app, "Merge")
    assert any("same instrument" in c.value for c in show("registers.show").caption)


@pytest.mark.req("SVC-06")
def test_a_repair_is_recorded_without_a_service_register(folder: DataFolder) -> None:
    session = Session(folder.home)
    folder.change(session, ANN, "x", lambda w: w.put("asset", "LS1", {"name": "Sheet"}, base=0))
    session.stop()
    app = show("registers.service")
    next(t for t in app.text_input if t.label == "What the repair was for").input("pump").run()
    next(t for t in app.text_input if (t.key or "").startswith("repair.vendor")).input(
        "Acme"
    ).run()
    press(app, "Record repair")
    app = show("registers.service")
    (row,) = app.dataframe[0].value.to_dict("records")
    assert (row["Kind"], row["Vendor"], row["For"]) == ("Repair", "Acme", "pump")
    assert any("Not released" in s.value for s in app.subheader)


@pytest.mark.req("SHR-10")
def test_settings_ask_for_the_password(folder: DataFolder) -> None:
    session = Session(folder.home)
    folder.change(session, ANN, "x", lambda w: people.set_password(w, "correct horse"))
    session.stop()
    app = show("pages.settings")
    assert not app.button
    app.text_input[0].input("wrong").run()
    assert "not the password" in app.error[0].value
    app.text_input[0].input("correct horse").run()
    assert any(b.label == "Save password" for b in app.button)


@pytest.mark.req("REC-10")
def test_upgrade_is_offered(folder: DataFolder, monkeypatch: pytest.MonkeyPatch) -> None:
    from ibifqa.store import records

    monkeypatch.setattr(records, "SCHEMA_VERSION", 2)
    monkeypatch.setattr(records, "UPGRADES", {1: "CREATE TABLE extra (name TEXT) STRICT;"})
    app = run()
    assert app.title[0].value == "Upgrade"
    press(app, "Upgrade now")
    assert app.title[0].value == "Today"


@pytest.mark.req("ANA-04", "AST-02", "REC-06", "NFR-06")
def test_results_are_filed(folder: DataFolder, tmp_path: Path) -> None:
    add_task(folder, "Q05-06", "PSF")
    add_task(folder, "Q05-08", "PAIR")
    assert "Choose the folders" in show("results.show").info[0].value
    source = SAMPLES
    shutil.copytree(source, tmp_path / "backups")
    (tmp_path / "backups" / "other_20270101T000000Z.sqlite").write_text("x")
    app = show("pages.settings")
    next(t for t in app.text_area).input(str(tmp_path / "backups")).run()
    press(app, "Save result folders")
    app = show("results.show")
    assert "sha256 file is missing" in app.error[0].value
    # The instruments are suggested from their names, the laser lines from the widget's.
    for instrument, asset in (("demo-sp8", "SP8"), ("lsm980", "980"), ("zeiss-lsm980", "980")):
        press(app, "Save")
        assert f"{instrument} is {asset}" in app.success[0].value
        app = show("results.show")
    press(app, "Save 4 laser line(s)")
    app = show("results.show")
    table = next(d.value for d in app.dataframe if "result" in d.value)
    power = table.loc[table["name"].str.startswith("cap2027"), "result"].item()
    assert "488: 0.82 mW" in power
    assert "639: 1.33 mW (excluded: sensor was not centred)" in power
    assert power.endswith("not measured: 561; outside the widget's limits")
    press(app, "File 3 result(s)")
    app = show("results.show")
    assert any("New: 3" in s.value for s in app.subheader)
    with folder.read() as reader:
        assert len(reader.all("widget_session")) == 3
        assert len(reader.all("bpae")) == 1
    app = show("pages.data")
    app.text_input[0].input("Q05-08 airyscan").run()
    assert not app.exception
    assert "2 found" in " ".join(c.value for c in app.caption)


# ------------------------------------------------------- control and decisions


def use(app: AppTest, kind: str, label: str) -> Any:
    """Return the first input whose label starts so."""
    return next(e for e in getattr(app, kind) if e.label.startswith(label))


@pytest.mark.req("REC-11", "REC-12", "CTL-04", "DEV-04", "DEV-05", "DEV-07")
def test_an_approver_signs_on_the_pages(folder: DataFolder) -> None:
    app = show("registers.show")
    assert any("No limit is in force" in i.value for i in app.info)
    use(app, "selectbox", "Value").select("Laser power").run()
    use(app, "number_input", "At most").set_value(0.5).run()
    use(app, "text_input", "Source").input("facility decision").run()
    press(app, "Set limit")
    assert any("needs an approver" in c.value for c in show("registers.show").caption)

    app = show("pages.settings")
    use(app, "selectbox", "Role").select("Approver").run()
    press(app, "Save role")
    app = show("pages.settings")
    use(app, "text_input", "New one").input("correct horse")
    use(app, "text_input", "Again").input("correct horse")
    press(app, "Save passphrase")
    app = show("registers.show")
    use(app, "text_input", "Your signing passphrase").input("wrong")
    press(app, "Approve LIM-001")
    assert "made this yourself" in app.error[0].value or "not right" in app.error[0].value
    use(app, "checkbox", "I made this myself").check()
    use(app, "text_input", "Your signing passphrase").input("correct horse")
    press(app, "Approve LIM-001")
    app = show("registers.show")
    assert not any(b.label.startswith("Approve LIM") for b in app.button)
    # An approver who changes it signs in the same step; both values stay on record.
    use(app, "selectbox", "Value").select("Laser power").run()
    assert use(app, "number_input", "At most").value == 0.5
    use(app, "number_input", "At most").set_value(0.8).run()
    use(app, "text_input", "Why it changes").input("new laser").run()
    use(app, "text_input", "Your signing passphrase; it").input("correct horse").run()
    press(app, "Change limit")
    app = show("registers.show")
    tables = [d.value for d in app.dataframe if "Before" in d.value]
    assert tables[0]["Before"].tolist() == ["at most 0.5 mW (LIM-001)", "none"]
    assert tables[0]["Why"].tolist() == ["new laser", ""]

    session = Session(folder.home)
    data = {"id": "DEV-1", "asset": "FAC", "task": "Q05-01", "trigger": "leak"}
    data |= {"disposition": "Hold", "detected": date.today().isoformat()}
    folder.change(session, ANN, "x", lambda w: w.put("deviation", "DEV-1", data, base=0))
    asset = {"id": "FAC", "name": "Facility", "tier": "A"}
    folder.change(session, ANN, "x", lambda w: w.put("asset", "FAC", asset, base=0))
    session.stop()
    app = show("registers.problems")
    assert any("Before release: what was done" in c.value for c in app.caption)
    app = show("decisions.board")
    assert app.dataframe[0].value["Status"].tolist() == ["✖ On hold"]


@pytest.mark.req("DEV-06", "SCH-08", "CTL-07")
def test_review_and_schedule_pages(folder: DataFolder) -> None:
    app = show("decisions.review")
    assert [m.value for m in app.metric][:2] == ["0", "0"]
    press(app, "Review done")
    with folder.read() as reader:
        assert len(reader.all("review")) == 1
    app = show("plan.show")
    assert app.subheader[0].value == "Cadence"
    assert any("tasks," in m.value for m in app.markdown)


@pytest.mark.req("NFR-14", "ANA-05")
def test_analysis_starts_only_on_the_workstation(folder: DataFolder, tmp_path: Path) -> None:
    from ibifqa.shared import jobs

    assert not any(b.label == "Analyse new images" for b in show("results.show").button)
    for name in ("widget", "beads.toml"):
        (tmp_path / name).write_text("")
    job = jobs.Job(str(tmp_path / "widget"), str(tmp_path / "beads.toml"))
    jobs.save(tmp_path / "local", [job])
    app = show("results.show")
    assert any("on this workstation: Not run" in m.value for m in app.markdown)
    assert any(b.label == "Analyse new images" for b in app.button)


@pytest.mark.req("CTL-01", "CTL-03", "CTL-07")
def test_trends_and_baseline(folder: DataFolder) -> None:
    session = Session(folder.home)

    def fill(w: Any) -> None:
        for n in range(8):
            day = (date(2026, 1, 5) + timedelta(days=7 * n)).isoformat()
            data = {
                "id": f"M{n}",
                "task": "Q05-01",
                "asset": "FAC",
                "metric": "CO2 as-found error",
                "unit": "pp",
                "value": 0.1 * (n % 3),
                "date": day,
                "valid": "Yes",
            }
            w.put("measurement", f"M{n}", data, base=0)

    folder.change(session, ANN, "x", fill)
    session.stop()
    app = show("results.show")
    press(app, "Propose baseline")
    app = show("results.show")
    assert any("BL-001, provisional" in m.value for m in app.markdown)
    assert any("needs an approver" in c.value for c in app.caption)


@pytest.mark.req("REP-04", "REP-06", "REP-03", "REC-09", "SCH-10")
def test_reports_files_and_new_tasks_on_the_pages(folder: DataFolder) -> None:
    app = show("reporting.show")
    press(app, "Show")
    press(app, "Issue")
    app = show("reporting.show")
    issued = [d.value for d in app.dataframe if "Revision" in d.value]
    assert issued[0]["Revision"].tolist() == [1]
    press(app, "Show")
    assert any("Issued before as revision 1" in i.value for i in app.info)
    press(app, "Issue")
    assert "Say why" in app.error[0].value

    app = show("pages.data")
    press(app, "Check all files now")
    app = show("pages.data")
    assert any("All were there" in s.value for s in app.success)

    session = Session(folder.home)
    asset = {"id": "FAC", "name": "Facility", "tier": "A"}
    folder.change(session, ANN, "x", lambda w: w.put("asset", "FAC", asset, base=0))
    session.stop()
    app = show("plan.show")
    use(app, "text_input", "What is to be done").input("Look at the filter").run()
    press(app, "Add task")
    with folder.read() as reader:
        assert "Look at the filter" in {t.data.get("activity") for t in reader.all("task")}


@pytest.mark.req("SCH-11", "SCH-07")
def test_setup_of_a_new_facility(tmp_path: Path) -> None:
    """From an empty folder to a first schedule, on the pages and without a workbook."""
    (tmp_path / "home").mkdir()
    folder = DataFolder.create(tmp_path / "home", tmp_path / "local")
    homes.remember(tmp_path / "local", folder.home)
    session = Session(folder.home)

    def fill(w: Writer) -> None:
        people.add_me(w, "Ann")
        signing.set_role(w, w.all("person")[0], "Approver")

    folder.change(session, ANN, "setup", fill)
    folder.change(session, ANN, "word", lambda w: signing.set_passphrase(w, "correct horse"))
    app = show("setup.show")
    assert app.title[0].value == "Setup"
    assert "Instruments, each with a tier" in " ".join(m.value for m in app.markdown)
    next(n for n in app.number_input if n.label.startswith("Staff minutes")).set_value(90)
    app.run()
    press(app, "Save minutes")
    rows = [{"id": "LS1", "name": "Light sheet", "tier": "A"}]
    folder.change(session, ANN, "assets", lambda w: registers.save_table(w, "asset", rows, ""))
    session.stop()

    for name in ("setup.show", "registers.service", "lenses.show", "registers.show"):
        assert not show(name).error
    app = show("plan.show")
    assert "ready to be planned" in app.info[0].value
    next(d for d in app.date_input if d.label == "First Monday").set_value(date(2031, 3, 3))
    app.run()
    next(n for n in app.number_input if n.label.startswith("Most")).set_value(110)
    next(m for m in app.multiselect if m.label == "Leave out").set_value(["FAC"])
    app.run()
    next(t for t in app.text_input if "passphrase" in t.label).input("correct horse")
    press(app, "Approve and use")
    with folder.read() as reader:
        tasks = reader.all("task")
        assert {t.data["asset"] for t in tasks} == {"LS1"}
        assert min(t.data["due"] for t in tasks) >= "2031-03-03"
        assert schedule.cap(reader) == 110
