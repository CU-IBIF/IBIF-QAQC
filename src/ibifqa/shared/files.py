"""Writing files on a network drive so that others see the old file or the new one, never part."""

from __future__ import annotations

import errno
import hashlib
import os
import shutil
import time
import uuid
from pathlib import Path

REPLACE_TRIES = 5


def temp_name(path: Path) -> Path:
    """Return a unique temporary name in the same folder."""
    return path.with_name(f"{path.name}.{uuid.uuid4().hex[:8]}.tmp")


def _replace(tmp: Path, path: Path) -> None:
    for attempt in range(REPLACE_TRIES):
        try:
            os.replace(tmp, path)
            return
        except PermissionError:  # Windows: open elsewhere for a moment
            if attempt == REPLACE_TRIES - 1:
                raise
            time.sleep(0.05 * 4**attempt)


def atomic_write(path: Path, data: bytes) -> None:
    """Write a file in one step, replacing any existing one."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = temp_name(path)
    try:
        with tmp.open("wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        _replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def create_only(tmp: Path, path: Path) -> None:
    """Give a finished temporary file its name, only if nobody has used that name.

    The file server decides, so of several computers exactly one succeeds.

    Raises
    ------
    FileExistsError
        If the name is taken; the temporary file is left for the caller.
    """
    if os.name == "nt":
        os.rename(tmp, path)  # never replaces on Windows
        return
    try:
        os.link(tmp, path)
    except OSError as exc:
        if exc.errno in {errno.EPERM, errno.ENOTSUP, errno.EMLINK}:
            raise OSError(exc.errno, "this drive cannot create a file exclusively") from exc
        raise
    tmp.unlink()


def copy_to_temp(source: Path, target: Path) -> Path:
    """Copy a file next to its target under a temporary name, flushed to disk."""
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = temp_name(target)
    try:
        with source.open("rb") as src, tmp.open("wb") as dst:
            shutil.copyfileobj(src, dst, 1 << 20)
            dst.flush()
            os.fsync(dst.fileno())
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    return tmp


def sha256(path: Path) -> str:
    """Return the SHA-256 of a file."""
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()
