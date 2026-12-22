"""Inbox, barrel text, and suggestions, on generated photos (COL-04, COL-10 to COL-15)."""

from __future__ import annotations

import hashlib
from dataclasses import replace
from datetime import date, datetime, timedelta
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from ibifqa.cli import main
from ibifqa.photos import inbox
from ibifqa.photos.catalogue import Catalogue, CatalogueError, parse_catalogue
from ibifqa.photos.engraving import Barrel, part_numbers, read_barrel, read_text
from ibifqa.photos.identify import DueTask, name_words, pair_tops, points_from_name, suggest
from ibifqa.photos.inbox import Photo, PhotoError, Unreadable, read_photo, scan, with_text
from ibifqa.photos.synthetic import Shot, render, save

SMALL = (2016, 1512)
ONE = "assets: {A: {name: x}}\npoints: {A-1: {asset: A, name: y}}\n"
LENS = "SP8-63X-OIL-1.40"
WRITING = ("Demo Plan Apo", "63x/1.40 Oil", "inf/0.17", "11506350")
DAY = datetime(2027, 1, 5, 9, 30)
TASKS = (
    DueTask("Q05-01", date(2027, 1, 5), frozenset({"FAC-N2", "FAC-CO2"})),
    DueTask("Q05-02", date(2027, 1, 8), frozenset({"FAC-N2", "FAC-CO2"})),
)


def photo(name: str = "image0.jpg", *texts: str, taken: datetime | None = DAY) -> Photo:
    return Photo(Path(name), "0" * 64, "JPEG", 4032, 3024, taken, False, (), texts)


# ------------------------------------------------------------------ catalogue


@pytest.mark.req("NFR-08")
@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("assets: {}", "non-empty 'assets'"),
        ("a: [", "not valid YAML"),
        ("assets: {980: {name: x}}\npoints: {}", "in quotes"),
        ("assets: {A: {name: x}}\npoints: {B-1: {asset: B, name: y}}", "unknown asset"),
        ("assets: {A: {name: x}}\npoints: {b1: {asset: A, name: y}}", "capitals"),
        ("assets: {A: {name: x, words: ['two words']}}\npoints: {}", "single words"),
        ("assets: {A: {words: []}}\npoints: {}", "needs a name"),
        (f"{ONE}objectives: {{B: {{10x-air-0.3: x}}}}", "unknown instrument"),
        (f"{ONE}objectives: {{A: {{10-air: x}}}}", "like 63x-oil-1.40"),
        (f"{ONE}objectives: {{A: {{10x-air-0.3: }}}}", "needs a name"),
        (f"{ONE}objectives: {{A: [10x-air-0.3]}}", "ID: name"),
        (f"{ONE}objectives: [A]", "under each instrument"),
        (f"{ONE}objectives: {{A: {{10x-air-0.3: x, 10x-air-0.3: y}}}}", "listed twice"),
        (ONE.replace("A-1", "A-OBJ"), "made from the objectives"),
    ],
)
def test_wrong_catalogue_is_refused(text: str, message: str) -> None:
    with pytest.raises(CatalogueError, match=message):
        parse_catalogue(text)


@pytest.mark.req("AST-03")
def test_objectives_replace_the_stand_in(catalogue: Catalogue) -> None:
    lenses = [p for p in catalogue.points.values() if p.asset in {"SP8", "710"}]
    assert [(p.id, p.magnification, p.stand_in) for p in lenses] == [
        ("SP8-10X-AIR-0.40", "10x", False),
        (LENS, "63x", False),
        ("SP8-63X-WATER-1.20", "63x", False),
        ("710-OBJ", None, True),
    ]


# --------------------------------------------------------------- text on barrels


@pytest.mark.req("COL-11", "COL-15")
@pytest.mark.parametrize(
    ("lines", "barrel"),
    [
        (["Plan-Apochromat", "63x/1.40 Oil DIC", "∞/0.17"], Barrel("63x", 1.4, "oil")),
        (["63/1.40 OIL CS2", "00/0.17"], Barrel("63x", 1.4, "oil")),  # "x" and "∞" misread
        (["100x/1,45 Oil"], Barrel("100x", 1.45, "oil")),
        (["60x WI", "NA 1.27"], Barrel("60x", 1.27, "water")),
        (["40x/1.2 W Korr"], Barrel("40x", 1.2, "water")),
        (["25x/0.8 Imm Korr"], Barrel("25x", 0.8, "multi")),
        (["10x/0.30", "WD 5.2"], Barrel("10x", 0.3, None)),  # no word for air
        (["2.5x/0.075"], Barrel("2.5x", 0.075, None)),
        (["160/0.17"], None),
        (["63x/1.40 Oil", "10x/0.3"], None),  # two objectives
        (["10x/1.99"], None),
        (["N2 1200 psi"], None),
    ],
)
def test_what_a_barrel_says(lines: list[str], barrel: Barrel | None) -> None:
    assert read_barrel(lines) == barrel


@pytest.mark.req("COL-11", "COL-13", "COL-15")
@pytest.mark.parametrize(
    "shot",
    [
        Shot(),
        Shot(turn_deg=25, tilt_deg=8),
        Shot(tilt_deg=90),
        Shot(tilt_deg=180),
        Shot(blur=6),
        Shot(brightness=0.4, noise=12),
    ],
    ids=["plain", "turned", "sideways", "upside-down", "blurred", "dark"],
)
def test_barrel_is_read_offline(
    catalogue: Catalogue, shot: Shot, monkeypatch: pytest.MonkeyPatch
) -> None:
    def refuse(*_: object) -> None:
        raise AssertionError("the network was used")

    monkeypatch.setattr("socket.socket.connect", refuse)
    texts = read_text(render(catalogue, LENS, engraving=WRITING, shot=shot, size=SMALL, seed=3))
    assert read_barrel(texts) == Barrel("63x", 1.4, "oil")
    assert part_numbers(texts) == {"11506350"}


@pytest.mark.req("COL-12")
def test_unreadable_barrel_and_top_face(catalogue: Catalogue) -> None:
    blurred = render(catalogue, LENS, engraving=WRITING, shot=Shot(blur=60), size=SMALL)
    assert read_barrel(read_text(blurred)) is None
    assert read_barrel(read_text(render(catalogue, LENS, size=SMALL))) is None


# ---------------------------------------------------------------------- inbox


@pytest.mark.req("COL-04", "COL-10")
@pytest.mark.parametrize("suffix", [".jpg", ".png", ".tif"])
def test_formats_keep_time_and_bytes(catalogue: Catalogue, tmp_path: Path, suffix: str) -> None:
    path = tmp_path / f"wéird  name (3){suffix}"
    save(render(catalogue, LENS, engraving=WRITING, size=SMALL), path, taken=DAY)
    before = path.read_bytes()
    found = with_text(read_photo(path))
    assert (found.taken, found.name) == (DAY, path.name)
    assert suggest(found, catalogue, asset="SP8").point == LENS
    assert found.sha256 == hashlib.sha256(before).hexdigest()
    assert path.read_bytes() == before
    assert found.warnings == ()


@pytest.mark.req("COL-10")
@pytest.mark.parametrize("compression", ["tiff_lzw", "tiff_deflate", "jpeg"])
def test_compressed_tiff_is_read(catalogue: Catalogue, tmp_path: Path, compression: str) -> None:
    path = tmp_path / "a.tiff"
    render(catalogue, "FAC-N2", size=SMALL).save(path, compression=compression)
    assert (read_photo(path).format, read_photo(path).width) == ("TIFF", 2016)


@pytest.mark.req("COL-10")
def test_sideways_photo_and_wrong_extension(catalogue: Catalogue, tmp_path: Path) -> None:
    path = tmp_path / "a.jpg"
    save(render(catalogue, LENS, engraving=WRITING, size=SMALL), path, sideways=True)
    path = path.rename(tmp_path / "a.png")
    found = read_photo(path)
    assert (found.format, found.width, found.height) == ("JPEG", *SMALL)
    assert read_barrel(with_text(found).texts) == Barrel("63x", 1.4, "oil")


@pytest.mark.req("COL-14")
def test_warnings_and_hidden_location(catalogue: Catalogue, tmp_path: Path) -> None:
    picture = render(catalogue, "FAC-N2", size=(1024, 768))
    save(picture, tmp_path / "a.jpg", location=True)
    (tmp_path / "b.jpg").write_bytes((tmp_path / "a.jpg").read_bytes())
    first, second = scan(tmp_path)
    assert isinstance(first, Photo)
    assert isinstance(second, Photo)
    assert first.warnings == (inbox.NO_TIME, inbox.REDUCED)
    assert second.warnings == (inbox.DUPLICATE, inbox.NO_TIME, inbox.REDUCED)
    assert first.has_location
    assert not any("GPS" in name or "position" in name for name in vars(first))
    (again, _) = scan(tmp_path, filed={first.sha256})
    assert isinstance(again, Photo)
    assert inbox.DUPLICATE in again.warnings


@pytest.mark.req("COL-10", "NFR-06")
def test_bad_files_are_reported_and_do_not_stop_the_scan(
    catalogue: Catalogue, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    good = render(catalogue, "FAC-N2", size=(1200, 900))
    save(good, tmp_path / "z.png")
    (tmp_path / "cut.png").write_bytes((tmp_path / "z.png").read_bytes()[:20000])
    (tmp_path / "empty.jpg").touch()
    (tmp_path / "heic.jpg").write_bytes(b"\0\0\0\x18ftypheic" + bytes(20))
    Image.fromarray(np.zeros((9, 9), np.uint16)).save(tmp_path / "microscope.tif")
    good.save(tmp_path / "web.gif")
    (tmp_path / "Thumbs.db").touch()
    (tmp_path / "folder").mkdir()
    entries = {e.path.name: e for e in scan(tmp_path)}
    reasons = {n: e.reason for n, e in entries.items() if isinstance(e, Unreadable)}
    assert set(entries) - set(reasons) == {"z.png"}
    assert "damaged" in reasons["cut.png"]
    assert reasons["empty.jpg"] == "not a picture"
    assert "export it as PNG or TIFF" in reasons["heic.jpg"]
    assert "microscopes" in reasons["microscope.tif"]
    assert "GIF" in reasons["web.gif"]
    monkeypatch.setattr(Image, "MAX_IMAGE_PIXELS", 1000)
    with pytest.raises(PhotoError, match="too many pixels"):
        read_photo(tmp_path / "z.png")
    with pytest.raises(PhotoError, match="cannot be read"):
        read_photo(tmp_path / "gone.png")
    with pytest.raises(PhotoError, match="cannot be read"):
        with_text(photo("gone.png"))


# ---------------------------------------------------------------- suggestions


@pytest.mark.req("COL-10", "COL-11")
@pytest.mark.parametrize(
    ("name", "words"),
    [
        ("IMG_980.jpg", set()),
        ("IMG_20261222_071012.jpg", set()),
        ("2026-12-22 at 07.10.12.png", set()),
        ("3F2504E0-4F89-11D3-9A0C-0305E82C3301.jpg", set()),
        ("image0 (2).jpg", set()),
        ("SP8 Objective 2026-12-22.tif", {"sp8", "objective"}),
        ("710_lens.png", {"710", "lens"}),
    ],
)
def test_machine_names_carry_no_meaning(name: str, words: set[str]) -> None:
    assert name_words(name) == words


@pytest.mark.req("COL-11", "COL-12")
@pytest.mark.parametrize(
    ("name", "point"),
    [
        ("710 objective.jpg", "710-OBJ"),  # stands in until its objectives are listed
        ("axr objective.jpg", "AXR-60X-OIL-1.42"),
        ("axr 60x.png", "AXR-60X-OIL-1.42"),
        ("axr 40x objective.png", None),  # it has no 40x
        ("sp8_10X_lens.tif", "SP8-10X-AIR-0.40"),
        ("sp8 63x objective.png", None),  # oil or water
        ("sp8 63x oil on lens.png", None),  # residue, not immersion
        ("SP8-63X-OIL-1.40.png", "SP8-63X-OIL-1.40"),
        ("980-63x-oil-1.40-2.png", None),  # the second one, or a second photo
        ("10x.jpg", None),  # no instrument
        ("chiller.jpg", None),
        ("co2 63x.jpg", None),
        ("sp8 objective.jpg", None),  # three objectives
        ("FAC-DESICCANT.png", "FAC-DESICCANT"),
        ("co2.jpg", "FAC-CO2"),
        ("980 co2.jpg", "980-CO2"),
        ("N2 gauge tuesday.jpg", "FAC-N2"),
        ("980.jpg", None),  # three items
        ("objective.jpg", None),  # any instrument
        ("sp8 co2.jpg", None),  # the SP8 has no CO2 item
        ("lunch.jpg", None),
        ("980 and 710 objective.jpg", None),
    ],
)
def test_file_names(catalogue: Catalogue, name: str, point: str | None) -> None:
    assert suggest(photo(name), catalogue).point == point


def test_name_with_only_the_instrument_offers_its_items(catalogue: Catalogue) -> None:
    assert set(points_from_name(catalogue, "980.jpg")) == {
        "980-CO2",
        "980-COOLING",
        "980-63X-OIL-1.40",
        "980-63X-OIL-1.40-2",
    }
    assert points_from_name(catalogue, "sp8 63x.png") == (LENS, "SP8-63X-WATER-1.20")
    assert points_from_name(catalogue, "axr 40x objective.png") == ("AXR-60X-OIL-1.42",)


@pytest.mark.req("COL-11", "COL-12")
def test_barrel_needs_its_microscope(catalogue: Catalogue) -> None:
    barrel = photo("image0.jpg", "63x/1.40 Oil")
    assert suggest(barrel, catalogue, asset="SP8").point == LENS
    assert suggest(photo("sp8.jpg", "63x/1.40 Oil"), catalogue).point == LENS
    alone = suggest(barrel, catalogue)  # the 980 has two like it
    assert (alone.point, set(alone.possible)) == (
        None,
        {LENS, "980-63X-OIL-1.40", "980-63X-OIL-1.40-2"},
    )
    # Only one listed objective fits, but the 710's are not listed yet.
    unsure = suggest(photo("image0.jpg", "10x/0.40"), catalogue)
    assert (unsure.point, unsure.possible) == (None, ("SP8-10X-AIR-0.40",))
    points = {k: p for k, p in catalogue.points.items() if not p.stand_in}
    complete = replace(catalogue, points=points)
    assert suggest(photo("image0.jpg", "10x/0.40"), complete).point == "SP8-10X-AIR-0.40"


@pytest.mark.req("COL-11", "COL-12")
def test_equal_objectives_are_told_apart_by_number(catalogue: Catalogue) -> None:
    first, second = "980-63X-OIL-1.40", "980-63X-OIL-1.40-2"
    numbered = dict(catalogue.points)
    numbered[first] = replace(numbered[first], parts=frozenset({"111111"}))
    numbered[second] = replace(numbered[second], parts=frozenset({"222222"}))
    known = replace(catalogue, points=numbered)
    assert suggest(photo("a", "63x/1.40 Oil", "222222"), known, asset="980").point == second
    found = suggest(photo("a", "63x/1.40 Oil"), known, asset="980")
    assert (found.point, found.possible) == (None, (first, second))


@pytest.mark.req("COL-11", "COL-12")
@pytest.mark.parametrize(
    ("name", "text", "asset", "reason"),
    [
        ("axr objective.jpg", "63x/1.40 Oil", "SP8", "another instrument"),
        ("sp8 10x.jpg", "63x/1.40 Oil", None, "another magnification"),
        ("sp8.jpg", "40x/1.30 Oil", None, "no such objective is listed for SP8"),
        ("sp8.jpg", "63x/1.40 Water", None, "no such objective"),
        ("SP8-63X-WATER-1.20.jpg", "63x/1.40 Oil", None, "something else"),
    ],
)
def test_contradictions_are_never_confident(
    catalogue: Catalogue, name: str, text: str, asset: str | None, reason: str
) -> None:
    found = suggest(photo(name, text), catalogue, asset=asset)
    assert found.point is None
    assert reason in " ".join(found.reasons)


def series(*kinds: str, gap: int = 20) -> list[Photo]:
    """Return photos in order; ``t`` is a top face and ``b`` a barrel."""
    return [
        replace(
            photo(f"image{i}.jpg", *(["63x/1.40 Oil"] if kind == "b" else [])),
            sha256=str(i),
            taken=DAY + timedelta(seconds=gap * i),
        )
        for i, kind in enumerate(kinds)
    ]


@pytest.mark.req("COL-11", "COL-12")
def test_top_faces_go_with_the_barrel_after_them() -> None:
    def pairs(photos: list[Photo]) -> dict[str, str]:
        return {top: barrel.sha256 for top, barrel in pair_tops(photos).items()}

    assert pairs(series(*"tbtb")[::-1]) == {"0": "1", "2": "3"}
    for wrong in ("btbt", "tbb", "ttb", "t", "b", "tbt"):
        assert pairs(series(*wrong)) == {}, wrong
    assert pairs(series(*"tb", gap=600)) == {}
    assert pairs([replace(p, taken=None) for p in series(*"tb")]) == {}
    # A gap ends a series, so one incomplete pair does not spoil the next.
    late = [replace(p, sha256=f"x{p.sha256}") for p in series(*"tb")]
    late = [replace(p, taken=DAY + timedelta(hours=i + 1)) for i, p in enumerate(late[:1])]
    assert pairs([*series(*"tb"), *late]) == {"0": "1"}


@pytest.mark.req("COL-11", "COL-12")
def test_time_picks_the_task_but_never_identifies(catalogue: Catalogue) -> None:
    n2 = photo("n2.jpg")
    assert suggest(n2, catalogue, TASKS).task == "Q05-01"
    assert suggest(replace(n2, taken=datetime(2027, 1, 7)), catalogue, TASKS).task == "Q05-02"
    assert suggest(replace(n2, taken=datetime(2027, 1, 12)), catalogue, TASKS).task is None
    assert suggest(replace(n2, taken=None), catalogue, TASKS).task is None
    assert suggest(photo("q05-02 n2.jpg"), catalogue, TASKS).task == "Q05-02"
    twin = (*TASKS, DueTask("X-1", date(2027, 1, 5), frozenset({"FAC-N2"})))
    assert suggest(n2, catalogue, twin).task is None
    unnamed = suggest(photo("image0.jpg"), catalogue, TASKS)
    assert (unnamed.identified, unnamed.possible) == (False, ("FAC-CO2", "FAC-N2"))


# --------------------------------------------------------------- command line


def test_command_line(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    demo, tasks, answers = tmp_path / "demo", tmp_path / "tasks.csv", tmp_path / "answers.csv"
    assert main(["photos", "demo", str(demo)]) == 0
    assert main(["photos", "demo", str(demo)]) == 2  # not empty
    before = {p.name: p.read_bytes() for p in demo.iterdir()}
    tasks.write_text("task,due,points\nQ05-01,2027-01-05,FAC-N2 FAC-CO2\n", "utf-8")
    capsys.readouterr()
    assert main(["photos", "scan", str(demo), "--tasks", str(tasks)]) == 0
    out = capsys.readouterr().out
    assert "Facility: CO2 supply gauge  [Q05-01]" in out
    assert "the barrel reads 63x/1.40 oil" in out
    assert "5 files, 1 with a suggestion" in out
    assert {p.name: p.read_bytes() for p in demo.iterdir()} == before

    answers.write_text("file,point\nimage1.jpg,\nco2.png,FAC-N2\ngone.jpg,\n")
    assert main(["photos", "check", str(demo), str(answers)]) == 0
    out = capsys.readouterr().out
    assert [line.split() for line in out.splitlines()[1:3]] == [
        ["barrel", "1", "0", "0", "1"],
        ["other", "1", "0", "1", "0"],
    ]
    assert "unreadable: 1; without an answer: 2; answers without a photo: 1" in out
    assert "co2" not in out
    assert main(["photos", "check", str(demo), str(answers), "--details"]) == 0
    assert "co2.png: answer FAC-N2, suggested FAC-CO2" in capsys.readouterr().out
    assert main(["photos", "scan", str(tmp_path / "none")]) == 2


@pytest.mark.parametrize(
    "text",
    [
        "task,due\nA,2027-01-05\n",
        "task,due,points\nA,5 Jan,FAC-N2\n",
        "task,due,points\nA,2027-01-05,X-1\n",
    ],
)
def test_wrong_task_file(tmp_path: Path, text: str) -> None:
    path = tmp_path / "t.csv"
    path.write_text(text)
    assert main(["photos", "scan", str(tmp_path), "--tasks", str(path)]) == 2


@pytest.mark.parametrize(
    "text", ["file,point\n,FAC-N2\n", "file\na\n", "file,point\na,X-1\n", "file,point\na,\na,\n"]
)
def test_wrong_answer_file(tmp_path: Path, text: str) -> None:
    path = tmp_path / "answers.csv"
    path.write_text(text)
    assert main(["photos", "check", str(tmp_path), str(path)]) == 2


@pytest.mark.req("COL-13")
def test_photo_code_has_no_network_access() -> None:
    folder = Path(inbox.__file__).parent
    text = "".join(p.read_text("utf-8") for p in folder.glob("*.py"))
    assert not [
        m for m in ("requests", "urllib", "http.client", "socket") if f"import {m}" in text
    ]
