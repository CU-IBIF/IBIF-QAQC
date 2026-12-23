"""Starting the pages on this computer only (SHR-01)."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path


def command(port: int | None = None, *, headless: bool = False) -> list[str]:
    """Return the command that serves the pages at 127.0.0.1, without usage statistics."""
    options = {
        "global.developmentMode": "false",  # a packaged Streamlit takes itself for a checkout
        "server.address": "127.0.0.1",
        "server.headless": str(headless).lower(),
        "server.fileWatcherType": "none",
        "server.maxUploadSize": "200",
        "browser.gatherUsageStats": "false",
        "client.toolbarMode": "viewer",
        "client.showErrorDetails": "type",
    }
    if port is not None:
        options["server.port"] = str(port)
    page = Path(__file__).with_name("main.py")
    arguments = [f"--{name}={value}" for name, value in options.items()]
    return [sys.executable, "-m", "streamlit", "run", str(page), *arguments]


def run(port: int | None = None, *, headless: bool = False) -> int:
    """Serve the pages until the window is closed."""
    try:
        return subprocess.call(command(port, headless=headless))
    except KeyboardInterrupt:
        return 0
