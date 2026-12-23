"""The files a programme starts with. Settings made in the hub go before them."""

from __future__ import annotations

from pathlib import Path

HOME = Path(__file__).parent
EXAMPLE = HOME / "example"


def path(name: str, *, example: bool = False) -> Path:
    """Return a file of the example programme if it has one, or else the general one."""
    own = EXAMPLE / name
    return own if example and own.exists() else HOME / name
