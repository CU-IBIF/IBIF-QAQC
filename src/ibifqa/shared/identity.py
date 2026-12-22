"""Who is at the computer: the operating system's account, not a login (decision D-10)."""

from __future__ import annotations

import getpass
import platform
import sys
from dataclasses import dataclass
from datetime import UTC, datetime


@dataclass(frozen=True)
class Actor:
    """The person, account, and computer written to every record (REC-02)."""

    person: str
    account: str
    computer: str


def account_name() -> str:
    """Return the signed-in account, on Windows from the system and with its domain.

    ``getpass`` alone reads environment variables, which anyone can set.
    """
    if sys.platform == "win32":
        import ctypes

        size = ctypes.c_ulong(256)
        name = ctypes.create_unicode_buffer(size.value)
        sam_compatible = 2
        if ctypes.windll.secur32.GetUserNameExW(sam_compatible, name, ctypes.byref(size)):
            return name.value
    return getpass.getuser()


def computer_name() -> str:
    """Return this computer's name."""
    return platform.node() or "unknown"


def utc_now() -> str:
    """Return the time in UTC, to the second."""
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
