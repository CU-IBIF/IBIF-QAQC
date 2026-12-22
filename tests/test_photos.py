"""Labels, inbox, and suggestions, on generated photos (COL-04, COL-10 to COL-15)."""

from __future__ import annotations

import hashlib
from dataclasses import replace
from datetime import date, datetime
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from ibifqa.cli import main
from ibifqa.photos import inbox
from ibifqa.photos.catalogue import Catalogue, CatalogueError, load_catalogue, parse_catalogue
from ibifqa.photos.identify import DueTask, name_words, points_from_name, suggest
from ibifqa.photos.inbox import Photo, PhotoError, Unreadable, read_codes, read_photo, scan
from ibifqa.photos.labels import label_pages, parse_payload, payload
from ibifqa.photos.synthetic import Shot, render, save

SMALL = (2016, 1512)
ONE = "assets: {A: {name: x}}\npoints: {A-1: {asset: A, name: y}}\n"
LENS = "SP8-63X-OIL-1.40"
DAY = datetime(2027, 1, 5, 9, 30)
TASKS = (
    DueTask("Q05-01", date(2027, 1, 5), frozenset({"FAC-N2", "FAC-CO2"})),
    DueTask("Q05-02", date(2027, 1, 8), frozenset({"FAC-N2", "FAC-CO2"})),
)


def photo(name: str = "image0.jpg", *labels: str, taken: datetime | None = DAY) -> Photo:
    codes = tuple(payload(label) for label in labels)
    return Photo(Path(name), "0" * 64, "JPEG", 4032, 3024, taken, False, codes, ())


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


@pytest.mark.req("AST-03", "COL-15")
def test_objectives_replace_the_stand_in(catalogue: Catalogue) -> None:
    lenses = [p for p in catalogue.points.values() if p.asset in {"SP8", "710"}]
    assert [(p.id, p.magnification, p.stand_in) for p in lenses] == [
        ("SP8-10X-AIR-0.40", "10x", False),
        (LENS, "63x", False),
        ("SP8-63X-WATER-1.20", "63x", False),
        ("710-OBJ", None, True),
    ]


# --------------------------------------------------------------------- labels


def test_shipped_list_loads_and_prints(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    shipped = load_catalogue()
    assert main(["photos", "labels", "--out", str(tmp_path / "all.pdf")]) == 0
    waiting = [p for p in shipped.points.values() if p.stand_in]
    assert ("no objective labels yet" in capsys.readouterr().out) == bool(waiting)
    for point in waiting[:1]:
        assert main(["photos", "labels", point.id, "--out", str(tmp_path / "x.pdf")]) == 2


@pytest.mark.req("COL-15")
def test_every_printed_label_reads_back(catalogue: Catalogue) -> None:
    points = list(catalogue.points)
    read = {code for page in label_pages(catalogue, points) for code in read_codes(page)}
    assert read == {payload(p) for p in points}


@pytest.mark.req("COL-15")
def test_other_codes_are_not_ours() -> None:
    assert parse_payload("https://example.org") is None
    assert parse_payload(payload("FAC-N2")) == "FAC-N2"


@pytest.mark.req("COL-11", "COL-15")
@pytest.mark.parametrize(
    "shot",
    [
        Shot(),
        Shot(tilt_deg=45),
        Shot(tilt_deg=180),
        Shot(perspective=0.35, tilt_deg=15),
        Shot(label_fraction=0.15),
        Shot(blur=6),
        Shot(brightness=0.3, noise=12),
    ],
    ids=["plain", "tilted", "upside-down", "oblique", "small", "blurred", "dark"],
)
def test_label_is_read_in_a_photo(catalogue: Catalogue, shot: Shot) -> None:
    picture = render(catalogue, "FAC-N2", labels=["FAC-N2"], shot=shot, seed=3)
    assert read_codes(picture) == (payload("FAC-N2"),)


@pytest.mark.req("COL-12")
def test_unreadable_label_gives_no_code(catalogue: Catalogue) -> None:
    shot = Shot(label_fraction=0.04, blur=12)
    assert read_codes(render(catalogue, "FAC-N2", labels=["FAC-N2"], shot=shot)) == ()


# ---------------------------------------------------------------------- inbox


@pytest.mark.req("COL-04", "COL-10")
@pytest.mark.parametrize("suffix", [".jpg", ".png", ".tif"])
def test_formats_keep_time_and_bytes(catalogue: Catalogue, tmp_path: Path, suffix: str) -> None:
    path = tmp_path / f"wéird  name (3){suffix}"
    save(render(catalogue, LENS, labels=[LENS], size=SMALL), path, taken=DAY)
    before = path.read_bytes()
    found = read_photo(path)
    assert (found.taken, found.name) == (DAY, path.name)
    assert suggest(found, catalogue).point == LENS
    assert found.sha256 == hashlib.sha256(before).hexdigest()
    assert path.read_bytes() == before
    assert found.warnings == ()


@pytest.mark.req("COL-10")
@pytest.mark.parametrize("compression", ["tiff_lzw", "tiff_deflate", "jpeg"])
def test_compressed_tiff_is_read(catalogue: Catalogue, tmp_path: Path, compression: str) -> None:
    path = tmp_path / "a.tiff"
    picture = render(catalogue, "FAC-N2", labels=["FAC-N2"], size=SMALL)
    picture.save(path, compression=compression)
    assert read_photo(path).codes == (payload("FAC-N2"),)


@pytest.mark.req("COL-10")
def test_sideways_photo_and_wrong_extension(catalogue: Catalogue, tmp_path: Path) -> None:
    path = tmp_path / "a.jpg"
    save(render(catalogue, "FAC-N2", labels=["FAC-N2"], size=SMALL), path, sideways=True)
    path = path.rename(tmp_path / "a.png")
    found = read_photo(path)
    assert (found.format, found.width, found.height) == ("JPEG", *SMALL)
    assert found.codes == (payload("FAC-N2"),)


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
    good = render(catalogue, "FAC-N2", labels=["FAC-N2"], size=(1200, 900))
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
def test_contradictions_are_never_confident(catalogue: Catalogue) -> None:
    conflict = suggest(photo("axr objective.jpg", LENS), catalogue)
    assert conflict.point is None
    assert conflict.possible == (LENS, "AXR-60X-OIL-1.42")
    zoom = suggest(photo("sp8 40x objective.jpg", LENS), catalogue)
    assert zoom.point is None
    assert zoom.possible[0] == LENS
    agrees = suggest(photo("sp8 63x objective.jpg", LENS), catalogue)
    assert agrees.point == LENS
    two = suggest(photo("image0.jpg", "FAC-N2", "FAC-CO2"), catalogue)
    assert (two.point, two.possible) == (None, ("FAC-CO2", "FAC-N2"))
    stale = suggest(photo("axr objective.jpg", "OLD-POINT"), catalogue)
    assert stale.point is None
    assert "OLD-POINT" in stale.reasons[0]
    mixed = suggest(photo("image0.jpg", "FAC-N2", "OLD-POINT"), catalogue)
    assert (mixed.point, mixed.possible) == (None, ("FAC-N2",))


@pytest.mark.req("COL-11", "COL-12")
def test_time_picks_the_task_but_never_identifies(catalogue: Catalogue) -> None:
    n2 = photo("image0.jpg", "FAC-N2")
    assert suggest(n2, catalogue, TASKS).task == "Q05-01"
    assert suggest(replace(n2, taken=datetime(2027, 1, 7)), catalogue, TASKS).task == "Q05-02"
    assert suggest(replace(n2, taken=datetime(2027, 1, 12)), catalogue, TASKS).task is None
    assert suggest(replace(n2, taken=None), catalogue, TASKS).task is None
    named = photo("q05-02 n2.jpg", "FAC-N2")
    assert suggest(named, catalogue, TASKS).task == "Q05-02"
    twin = (*TASKS, DueTask("X-1", date(2027, 1, 5), frozenset({"FAC-N2"})))
    assert suggest(n2, catalogue, twin).task is None
    unlabelled = suggest(photo("image0.jpg"), catalogue, TASKS)
    assert (unlabelled.identified, unlabelled.possible) == (False, ("FAC-CO2", "FAC-N2"))


# --------------------------------------------------------------- command line


def test_command_line(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    lens = next(p for p in load_catalogue().points.values() if p.stand_in or p.magnification).id
    demo, tasks, sheet = tmp_path / "demo", tmp_path / "tasks.csv", tmp_path / "labels.pdf"
    assert main(["photos", "demo", str(demo)]) == 0
    assert main(["photos", "demo", str(demo)]) == 2  # not empty
    before = {p.name: p.read_bytes() for p in demo.iterdir()}
    tasks.write_text("task,due,points\nQ05-01,2027-01-05,FAC-N2 FAC-DESICCANT\n", "utf-8")
    capsys.readouterr()
    assert main(["photos", "scan", str(demo), "--tasks", str(tasks)]) == 0
    out = capsys.readouterr().out
    assert "Facility: N2 gauge  [Q05-01]" in out
    assert "7 files, 3 with a suggestion" in out
    assert {p.name: p.read_bytes() for p in demo.iterdir()} == before

    answers = tmp_path / "answers.csv"
    answers.write_text(f"file,point\nimage0.jpg,FAC-N2\n{lens}.png,FAC-N2\ngone.jpg,\n")
    assert main(["photos", "check", str(demo), str(answers)]) == 0
    out = capsys.readouterr().out
    assert [line.split() for line in out.splitlines()[1:3]] == [
        ["label", "1", "1", "0", "0"],
        ["no", "label", "1", "0", "1", "0"],
    ]
    assert "unreadable: 1; without an answer: 4; answers without a photo: 1" in out
    assert "image0" not in out
    assert lens not in out
    assert main(["photos", "check", str(demo), str(answers), "--details"]) == 0
    assert f"{lens}.png: answer FAC-N2, suggested {lens}" in capsys.readouterr().out

    assert main(["photos", "labels", "FAC-N2", "--out", str(sheet)]) == 0
    assert sheet.read_bytes().startswith(b"%PDF")
    assert main(["photos", "labels", "--out", str(sheet)]) == 2  # never overwrites
    assert main(["photos", "labels", "NOPE-1", "--out", str(tmp_path / "x.pdf")]) == 2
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
