"""Showing photos.

Streamlit refuses to open a picture on a network drive, so the hub reads it and
hands over the content.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import streamlit as st

from ibifqa.photos.inbox import PhotoError, preview


@st.cache_data(show_spinner=False, max_entries=200)
def _preview(key: str, _source: Path | bytes) -> bytes:
    return preview(_source if isinstance(_source, bytes) else _source.read_bytes())


def show(place: Any, key: str, source: Path | bytes, caption: str | None = None) -> None:
    """Show one photo; one that cannot be read leaves a message and the page goes on.

    Parameters
    ----------
    place
        Column or container.
    key
        Names the content, such as its SHA-256; the same key is read only once.
    source
        The file, or its content.
    caption
        Text below the photo.
    """
    try:
        place.image(_preview(key, source), caption=caption)
    except (OSError, PhotoError) as exc:
        reason = (exc.strerror or exc) if isinstance(exc, OSError) else exc
        place.warning(f"{caption or 'The photo'}: cannot be shown ({reason})")
