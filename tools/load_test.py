"""Measure pages and saves with five years of made-up data and five open sessions (NFR-03).

    python tools/load_test.py make FOLDER     fills a new, empty folder
    python tools/load_test.py run FOLDER      opens pages and saves from 5 programs

Give a folder on the network drive to measure that drive. Times are of the
program itself; the browser adds a little to each page.
"""

from __future__ import annotations

import json
import os
import random
import statistics
import subprocess
import sys
import tempfile
import time
import uuid
from collections import defaultdict
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from ibifqa.adapters import widgets
from ibifqa.services import people
from ibifqa.services.selftest import SAMPLES
from ibifqa.shared.folder import DataFolder
from ibifqa.shared.home import local_root, remember
from ibifqa.shared.identity import Actor, account_name, computer_name
from ibifqa.shared.locks import Session, SharedError
from ibifqa.store.records import Writer

ASSETS = ("980", "SP8", "AXR", "SD", "710", "IXM", "NWF", "TIRF")
CODES = ("FAST", "FAST", "FAST", "PSF", "PAIR", "MONTH", "ENV", "OBJ", "REVIEW")
WEEKS, TASKS = 260, 13
SESSIONS, SECONDS = 5, 40
PAGES = (
    "pages.today",
    "results.show",
    "decisions.board",
    "decisions.review",
    "registers.problems",
    "registers.service",
    "registers.show",
    "plan.show",
    "pages.data",
    "reporting.show",
)
SCRIPT = """
from ibifqa.app import context, decisions, pages, plan, registers, reporting, results
from ibifqa.services import people
from ibifqa.shared import home
folder = home.open_home(home.local_root())
session = context.app_session(str(folder.home))
with folder.read() as reader:
    ctx = context.Context(folder, session, reader, people.me(reader), None)
    {page}(ctx)
"""


def make(home: Path) -> None:
    """Fill a folder with 260 weeks: tasks, readings, widget results, files, and photos."""
    rng = random.Random(1)
    beads = widgets.read_backup(next(SAMPLES.glob("beads*.sqlite"))).sessions[0]
    last = date.today() - timedelta(days=date.today().weekday())
    folder = DataFolder.create(home, local_root())

    def fill(w: Writer) -> None:
        people.add_me(w, "Load test")
        for asset in ASSETS:
            w.put("asset", asset, {"id": asset, "name": asset, "tier": "A"}, base=0)
        for week in range(WEEKS):
            monday = last - timedelta(weeks=WEEKS - 3 - week)
            entry = {"week": week + 1, "start": monday.isoformat(), "cap": 240}
            w.put("week", str(week + 1), entry, base=0)
            for n in range(TASKS):
                asset, code = ASSETS[(week + n) % len(ASSETS)], CODES[n % len(CODES)]
                one_task(w, week, n, monday + timedelta(days=n % 5), asset, code)

    def one_task(w: Writer, week: int, n: int, day: date, asset: str, code: str) -> None:
        key, text = f"Q{week + 1:02d}-{n + 1:02d}", day.isoformat()
        done = day < date.today()
        task: dict[str, Any] = {
            "id": key,
            "week": week + 1,
            "due": text,
            "asset": asset,
            "code": code,
            "activity": "Made-up task",
            "plan_min": 15,
            "actual_min": 15 if done else None,
            "status": "Done" if done else "Planned",
            "completed": text if done else None,
        }
        w.put("task", key, task, base=0)
        if not done:
            return
        w.put("task", key, {**task, "evidence": "ok"}, base=1, reason="done")
        file = {
            "task": key,
            "path": f"{asset}/{key}.nd2",
            "date": text,
            "sha256": uuid.uuid4().hex,
        }
        w.put("image_file", file["path"], file, base=0)
        if code in {"FAST", "PSF"}:
            names = {
                m: {**v, "mean": v["mean"] * rng.gauss(1, 0.03)} if v.get("mean") else v
                for m, v in beads["channels"][0]["metrics"].items()
            }
            data = {
                **beads,
                "uuid": f"{key}-s",
                "asset": asset,
                "task": key,
                "definitions": {},
                "acquired": f"{text}T10:00:00+00:00",
                "file_name": f"{key}.nd2",
                "channels": [
                    {**beads["channels"][0], "metrics": names, "index": i, "key": k}
                    for i, k in enumerate(("green", "red"))
                ],
            }
            w.put("widget_session", data["uuid"], data, base=0)
        if code in {"MONTH", "ENV", "OBJ"}:
            for i in range(4):
                reading = {
                    "task": key,
                    "date": text,
                    "asset": asset,
                    "metric": "Laser power",
                    "channel": f"{400 + 80 * i} nm",
                    "value": rng.gauss(5, 0.1),
                    "unit": "mW",
                }
                w.put("measurement", f"{key}-{i}", reading, base=0)

    session = Session(home)
    folder.change(session, Actor("Load test", account_name(), computer_name()), "fill", fill)
    session.stop()
    with folder.read() as reader:
        size = folder.local_copy()[1].stat().st_size / 1e6
        print(f"{reader.last_seq()} entries, {size:.0f} MB")


def one_session(home: Path) -> None:
    """Be one open hub: pages in turn, and a save now and then; print the times."""
    from streamlit.testing.v1 import AppTest

    remember(local_root(), home)
    folder, session = DataFolder(home, local_root()), Session(home)
    actor = Actor("Load test", account_name(), computer_name())
    times: dict[str, list[float]] = defaultdict(list)

    def save(key: str) -> None:
        while True:
            try:
                folder.change(session, actor, "load", lambda w: w.put("note", key, {}, base=0))
                return
            except SharedError:  # someone was faster
                time.sleep(0.05)

    end, n = time.monotonic() + SECONDS, 0
    while time.monotonic() < end:
        page = PAGES[n % len(PAGES)]
        start = time.monotonic()
        app = AppTest.from_string(SCRIPT.format(page=page), default_timeout=60).run()
        times[page].append(time.monotonic() - start)
        if app.exception:
            raise SystemExit(f"{page}: {app.exception[0].message}")
        n += 1
        if n % 5 == 0:
            start = time.monotonic()
            save(uuid.uuid4().hex)
            times["save"].append(time.monotonic() - start)
    print(json.dumps(times))


def run(home: Path) -> int:
    """Run five sessions at once and print the 95th percentiles."""
    with tempfile.TemporaryDirectory() as place:
        programs = [
            subprocess.Popen(
                [sys.executable, __file__, "session", str(home)],
                env={**os.environ, "IBIFQA_LOCAL": f"{place}/{i}"},
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            )
            for i in range(SESSIONS)
        ]
        said = [p.communicate(timeout=300) for p in programs]
    times: dict[str, list[float]] = defaultdict(list)
    for out, err in said:
        if not out.strip():
            print(err[-1500:])
            return 1
        for name, found in json.loads(out.splitlines()[-1]).items():
            times[name] += found
    saves = times.pop("save")
    for name, found in [*times.items(), ("all pages", [t for f in times.values() for t in f])]:
        print(f"{name:20} {len(found):4}  median {statistics.median(found):.2f} s  {_p95(found)}")
    print(f"{'save':20} {len(saves):4}  median {statistics.median(saves):.2f} s  {_p95(saves)}")
    return 0


def _p95(found: list[float]) -> str:
    return f"95% within {sorted(found)[max(0, -(-95 * len(found) // 100) - 1)]:.2f} s"


if __name__ == "__main__":
    what, where = sys.argv[1], Path(sys.argv[2]).resolve()
    if what == "make":
        make(where)
    elif what == "session":
        one_session(where)
    else:
        raise SystemExit(run(where))
