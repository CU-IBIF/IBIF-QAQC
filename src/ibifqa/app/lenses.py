"""The Objectives page: the list of each microscope, made from photos (AST-03, COL-15)."""

from __future__ import annotations

import tempfile
from pathlib import Path
from typing import Any

import streamlit as st

from ibifqa.app import pictures
from ibifqa.app.context import PROBLEMS, Context
from ibifqa.photos.catalogue import Catalogue
from ibifqa.photos.engraving import read_barrel
from ibifqa.photos.inbox import Photo, read_photo, with_text
from ibifqa.services import collect, objectives
from ibifqa.store.records import Record

TYPES = ["png", "tif", "tiff", "jpg", "jpeg"]


@st.cache_data(show_spinner="Reading the text on the barrel…", max_entries=50)
def _texts(content: bytes) -> tuple[str, ...]:
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "photo"
        path.write_bytes(content)
        return with_text(read_photo(path)).texts


def show(ctx: Context) -> None:
    """List the objectives of a microscope and add new ones."""
    st.title("Objectives")
    try:
        catalogue = ctx.catalogue()
    except PROBLEMS as exc:
        st.error(str(exc))
        return
    seen = {p.asset for p in catalogue.points.values() if p.stand_in or p.magnification}
    names = {a.id: a.name for a in catalogue.assets.values() if a.id in seen}
    if not names:
        st.info("There are no instruments yet. Add them on the **Setup** page.")
        return
    asset = st.selectbox(
        "Microscope", list(names), format_func=names.__getitem__, key="lens.scope"
    )
    records = objectives.listed(ctx.reader, asset)
    for record in records:
        _card(ctx, record)
    if not records:
        st.info("None listed yet.")
    _add(ctx, catalogue, asset)


def _card(ctx: Context, record: Record) -> None:
    with st.container(border=True):
        text, top, barrel = st.columns([3, 2, 2])
        text.write(f"**{record.data['name']}**")
        text.caption(record.id)
        if record.data["parts"]:
            text.caption("On the barrel: " + ", ".join(record.data["parts"]))
        for column, view in ((top, "top"), (barrel, "barrel")):
            photo = collect.previous_photo(ctx.reader, record.id, view)
            if photo:
                taken = str(photo.data["taken"] or photo.at)[:10]
                stored = str(photo.data["stored"])
                pictures.show(column, stored, ctx.folder.home / stored, f"{view}, {taken}")
        with text.expander("Take off the list"):
            reason = st.text_input("Reason", key=f"lens.why.{record.id}")
            if st.button(
                "Remove", key=f"lens.off.{record.id}", disabled=ctx.blocked, help=ctx.why
            ) and ctx.save(
                f"remove {record.id}",
                lambda w: objectives.remove(w, record, reason),
                f"{record.id} was taken off the list. Its photos stay.",
            ):
                st.rerun()


def _add(ctx: Context, catalogue: Catalogue, asset: str) -> None:
    st.subheader("Add an objective")
    turn = st.session_state.get("lens.turn", 0)
    left, right = st.columns(2)
    top = left.file_uploader("Top face", type=TYPES, key=f"lens.top.{turn}")
    side = right.file_uploader("Barrel, with its writing", type=TYPES, key=f"lens.barrel.{turn}")
    if side is None:
        st.caption("The barrel photo is needed. Take it straight on, in focus, without glare.")
        return
    try:
        texts = _texts(side.getvalue())
    except PROBLEMS as exc:
        st.error(str(exc))
        return
    if top:
        pictures.show(left, top.file_id, top.getvalue())
    pictures.show(right, side.file_id, side.getvalue())
    read = read_barrel(texts)
    if read is None:
        st.warning("The magnification and NA could not be read. Please type them.")
    else:
        st.success(f"The barrel reads **{read}**. Please check.")
    if texts:
        st.caption("Text found: " + " · ".join(texts))
    key = f"{side.file_id}.{turn}"
    cells = st.columns(3)
    zoom = cells[0].number_input(
        "Magnification",
        0.0,
        250.0,
        float(read.magnification[:-1]) if read else 0.0,
        key=f"z.{key}",
    )
    na = cells[1].number_input("NA", 0.0, 1.7, read.na if read else 0.0, 0.01, key=f"na.{key}")
    # Air objectives carry no word for it, so an unread medium is never taken as air.
    media = objectives.MEDIA
    medium = cells[2].selectbox(
        "Immersion",
        media,
        index=media.index(read.immersion) if read and read.immersion else None,
        key=f"im.{key}",
    )
    name = st.text_input("Name", " ".join(texts[:2]), key=f"name.{key}")
    if not st.button("Add objective", type="primary", disabled=ctx.blocked, help=ctx.why):
        return
    with tempfile.TemporaryDirectory() as folder:
        try:
            barrel = _photo(Path(folder) / "1", side, texts)
            face = _photo(Path(folder) / "2", top, ()) if top else None
        except PROBLEMS as exc:
            st.error(str(exc))
            return

        def apply(writer: Any) -> None:
            objectives.add(
                writer, ctx.folder, catalogue, asset, zoom, na, str(medium), name, barrel, face
            )

        saved = ctx.save("add objective", apply, f"{name or 'The objective'} was added.")
    if saved:
        st.session_state["lens.turn"] = turn + 1
        st.rerun()


def _photo(folder: Path, file: Any, texts: tuple[str, ...]) -> Photo:
    folder.mkdir()
    path = folder / (Path(file.name.replace("\\", "/")).name or "photo")
    path.write_bytes(file.getvalue())
    photo = read_photo(path)
    return Photo(**{**vars(photo), "texts": texts})
