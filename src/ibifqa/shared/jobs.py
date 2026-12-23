"""Widget runs on the analysis workstation, apart from the hub (ANA-05, NFR-05).

Which widgets this computer runs is remembered on this computer only. On every
other one, and on the microscopes' computers above all, there is nothing to start.
A run is a process of its own: closing the hub or an error in it changes nothing.
"""

from __future__ import annotations

import json
import subprocess
import sys
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from ibifqa.shared.files import atomic_write
from ibifqa.shared.identity import utc_now
from ibifqa.shared.locks import SharedError

BEAT_SECONDS = 5.0
STALE_SECONDS = 60.0
OUTCOMES = {0: "Finished", 5: "Finished, with an alert", 6: "Already running"}
"""Exit codes both widgets use for ``run``."""


@dataclass(frozen=True)
class Job:
    """A widget with its automation configuration on this computer."""

    program: str
    config: str

    @property
    def name(self) -> str:
        """Return a short name, also used for its files."""
        return Path(self.config).stem

    def command(self) -> list[str]:
        """Return what is run: analyse new images, then deliver the backup."""
        jobs = ["--job", "ingest", "--job", "backup"]
        return [self.program, "run", "--config", self.config, *jobs, "--fail-on-alert"]


def load(local: Path) -> list[Job]:
    """Return the widgets this computer runs; none unless someone entered them here."""
    try:
        entries = json.loads((local / "analysis.json").read_text("utf-8"))
        return [Job(str(e["program"]), str(e["config"])) for e in entries]
    except (OSError, ValueError, KeyError, TypeError):
        return []


def save(local: Path, jobs: list[Job]) -> None:
    """Remember the widgets of this computer."""
    for job in jobs:
        for what, path in (("program", job.program), ("configuration", job.config)):
            if not Path(path).is_file():
                raise SharedError(f"The {what} {path or '(empty)'} cannot be found.")
    if len({j.name for j in jobs}) != len(jobs):
        raise SharedError("Two configurations have the same file name.")
    entries = [{"program": j.program, "config": j.config} for j in jobs]
    atomic_write(local / "analysis.json", json.dumps(entries).encode())


def _state_file(local: Path, job: Job) -> Path:
    return local / "analysis" / f"{job.name}.json"


def log_file(local: Path, job: Job) -> Path:
    """Return where a run's messages go."""
    return local / "analysis" / f"{job.name}.log"


def state(local: Path, job: Job) -> tuple[str, str]:
    """Return what the last run did or is doing, and when it started."""
    path = _state_file(local, job)
    try:
        data = json.loads(path.read_text("utf-8"))
        age = time.time() - path.stat().st_mtime
        started, code = str(data["started"]), data["code"]
    except (OSError, ValueError, KeyError, TypeError):
        return "Not run from here yet", ""
    if code is None:
        return ("Running" if age < STALE_SECONDS else "Stopped before it finished"), started
    return OUTCOMES.get(code, f"Failed (code {code})"), started


def start(local: Path, job: Job) -> None:
    """Start a run and return at once."""
    if state(local, job)[0] == "Running":
        raise SharedError(f"{job.name} is running already.")
    _write(local, job, utc_now(), None)
    command = [sys.executable, "-m", "ibifqa.shared.jobs", str(local), job.program, job.config]
    flags: dict[str, Any] = {"start_new_session": True}
    if sys.platform == "win32":
        own = subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP
        flags = {"creationflags": own}
    quiet = subprocess.DEVNULL
    subprocess.Popen(command, stdin=quiet, stdout=quiet, stderr=quiet, **flags)


def _write(local: Path, job: Job, started: str, code: int | None) -> None:
    path = _state_file(local, job)
    path.parent.mkdir(parents=True, exist_ok=True)
    atomic_write(path, json.dumps({"started": started, "code": code}).encode())


def run(local: Path, job: Job) -> int:
    """Run a widget to its end, writing down that it is still alive."""
    started = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    _write(local, job, started, None)
    with log_file(local, job).open("wb") as log:
        try:
            process = subprocess.Popen(job.command(), stdout=log, stderr=subprocess.STDOUT)
        except OSError as exc:
            log.write(str(exc).encode())
            _write(local, job, started, -1)
            return -1
        while True:
            try:
                code = process.wait(BEAT_SECONDS)
                break
            except subprocess.TimeoutExpired:
                _write(local, job, started, None)
    _write(local, job, started, code)
    return code


if __name__ == "__main__":
    run(Path(sys.argv[1]), Job(sys.argv[2], sys.argv[3]))
