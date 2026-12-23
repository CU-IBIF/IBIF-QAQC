"""Command line: ``ibifqa app``, ``selftest``, ``race``, ``compare``, ``restore``, ``photos``."""

from __future__ import annotations

import argparse
import csv
import sys
from collections.abc import Sequence
from datetime import date, datetime, timedelta
from pathlib import Path

from ibifqa import __version__, config
from ibifqa.photos.catalogue import Catalogue, CatalogueError, load_catalogue
from ibifqa.photos.evaluate import evaluate, read_answers
from ibifqa.photos.identify import DueTask, suggest
from ibifqa.photos.inbox import Unreadable, scan
from ibifqa.shared.locks import SharedError


def read_tasks(path: Path, catalogue: Catalogue) -> list[DueTask]:
    """Read due tasks from a CSV with columns ``task,due,points`` (points separated by spaces)."""
    tasks = []
    with path.open(newline="", encoding="utf-8-sig") as handle:
        for number, row in enumerate(csv.DictReader(handle), start=2):
            try:
                points = frozenset(row["points"].split())
                task = DueTask(row["task"].strip(), date.fromisoformat(row["due"].strip()), points)
            except (KeyError, AttributeError, ValueError):
                raise ValueError(
                    f"{path.name}, line {number}: needs task, due (YYYY-MM-DD), points"
                ) from None
            if unknown := points - catalogue.points.keys():
                raise ValueError(
                    f"{path.name}, line {number}: unknown points {', '.join(sorted(unknown))}"
                )
            tasks.append(task)
    return tasks


def _reset_password(args: argparse.Namespace, _: Catalogue) -> int:
    from ibifqa.services import people
    from ibifqa.shared.folder import DataFolder
    from ibifqa.shared.home import local_root
    from ibifqa.shared.identity import Actor, account_name, computer_name
    from ibifqa.shared.locks import Session

    folder = DataFolder(args.folder, local_root())
    session = Session(folder.home)
    with folder.read() as reader:
        if not people.has_password(reader):
            print("The Settings page has no password.")
            return 0
        actor = people.me(reader) or Actor(account_name(), account_name(), computer_name())
    folder.change(session, actor, "reset password", lambda w: people.set_password(w, ""))
    print("The Settings password was removed. This is noted in the history.")
    return 0


def _with_data(points: Path | None, home: Path) -> Catalogue:
    """Return what photos can show in the programme of a data folder."""
    from ibifqa.services import programme
    from ibifqa.shared.folder import DataFolder
    from ibifqa.shared.home import local_root

    with DataFolder(home, local_root()).read() as reader:
        own = home / "config" / "inspection_points.yaml"
        return programme.catalogue(reader, points or (own if own.exists() else None))


def _scan(args: argparse.Namespace, catalogue: Catalogue) -> int:
    if not args.folder.is_dir():
        raise ValueError(f"{args.folder} is not a folder that can be reached")
    tasks = read_tasks(args.tasks, catalogue) if args.tasks else []
    count = identified = 0
    for entry in scan(args.folder):
        count += 1
        if isinstance(entry, Unreadable):
            print(f"{entry.path.name}\n  NOT A PHOTO   {entry.reason}")
            continue
        found = suggest(entry, catalogue, tasks, args.asset)
        if found.point is not None:
            identified += 1
            task = f"  [{found.task}]" if found.task else ""
            print(f"{entry.name}\n  suggested     {catalogue.title(found.point)}{task}")
        else:
            print(f"{entry.name}\n  UNIDENTIFIED  possible: {', '.join(found.possible) or '-'}")
        for text in found.reasons:
            print(f"                {text}")
        for text in entry.warnings:
            print(f"                warning: {text}")
    print(f"\n{count} files, {identified} with a suggestion. Nothing was filed or changed.")
    return 0


def _check(args: argparse.Namespace, catalogue: Catalogue) -> int:
    answers = read_answers(args.answers, catalogue)
    result = evaluate(args.folder, answers, catalogue)
    print("\n".join(result.lines()))
    if args.details:
        print("\n".join(["", *result.details]))
    return 0


def _demo(args: argparse.Namespace, catalogue: Catalogue) -> int:
    from ibifqa.photos import synthetic

    args.folder.mkdir(parents=True, exist_ok=True)
    if any(args.folder.iterdir()):
        raise ValueError(f"{args.folder} is not empty")
    taken = datetime(2027, 1, 5, 9, 30)
    lens = next(p for p in catalogue.points.values() if p.stand_in or p.magnification)
    writing = ["Demo Plan Apo", "63x/1.40 Oil", "inf/0.17"]
    tilted = synthetic.Shot(tilt_deg=12, turn_deg=15, blur=2)
    for name, shows, lines, minutes, options in (
        ("image0.jpg", lens.id, [], 0, {}),
        ("image1.jpg", lens.id, writing, 1, {"location": True}),
        ("co2.png", "FAC-CO2", [], 30, {}),
        ("IMG_0980.jpg", "FAC-DESICCANT", [], 31, {"sideways": True}),
    ):
        shot = tilted if lines else None
        picture = synthetic.render(
            catalogue, shows, engraving=lines, shot=shot, size=(2016, 1512), seed=len(name)
        )
        when = taken + timedelta(minutes=minutes)
        synthetic.save(picture, args.folder / name, taken=when, **options)
    (args.folder / "notes.jpg").write_text("not a picture", encoding="utf-8")
    print(f"wrote generated photos to {args.folder}")
    return 0


def _app(args: argparse.Namespace, _: Catalogue) -> int:
    from ibifqa.app.launch import run

    return run(args.port, headless=args.no_browser)


def _restore(args: argparse.Namespace, _: Catalogue) -> int:
    from ibifqa.shared.snapshots import restore

    version = restore(args.snapshot, args.folder)
    print(f"restored version {version} to {args.folder}; choose that folder in the hub")
    return 0


def _selftest(args: argparse.Namespace, _: Catalogue) -> int:
    from ibifqa.reports.render import to_html, to_pdf
    from ibifqa.services import selftest
    from ibifqa.shared.files import atomic_write
    from ibifqa.shared.identity import account_name

    for folder in filter(None, (args.drive, args.snapshots, args.out)):
        if not folder.is_dir():
            raise ValueError(f"{folder} is not a folder that can be reached")
    checks = selftest.run(args.drive, args.snapshots)
    for check in checks:
        print(
            f"{'ok    ' if check.passed else 'FAILED'}  {check.part}  {check.name}: {check.detail}"
        )
    report = selftest.report(checks, args.drive, account_name())
    mark = "From the command line. Run it on the Settings page to have it signed."
    if args.out:
        name = f"{report.id}_{datetime.now():%Y%m%d-%H%M%S}"
        atomic_write(args.out / f"{name}.html", to_html(report, mark))
        atomic_write(args.out / f"{name}.pdf", to_pdf(report, mark))
        print(f"written to {args.out / name}.pdf")
    failed = sum(not c.passed for c in checks)
    print(f"{len(checks)} checks, {failed} failed")
    return 1 if failed else 0


def _race(args: argparse.Namespace, _: Catalogue) -> int:
    from ibifqa.services.selftest import race
    from ibifqa.shared.folder import MARKER, DataFolder
    from ibifqa.shared.home import local_root

    home = args.folder
    if not home.is_dir():
        raise ValueError(f"{home} is not a folder that can be reached")
    if not any(home.iterdir()):
        DataFolder.create(home, local_root())
        print("Made a test folder. Start the same command on the other computers now.")
    if not (home / MARKER).exists():
        raise ValueError(f"{home} is not empty; use a new folder for this test")
    with DataFolder(home, local_root()).read() as reader:
        if reader.all("task") or reader.all("race_done"):
            raise ValueError(f"{home} has been used; choose a new, empty folder")
    try:
        print(race(home, args.computers, args.saves, 1800))
    except AssertionError as exc:
        print(f"FAILED: {exc}")
        return 1
    return 0


def _compare(args: argparse.Namespace, _: Catalogue) -> int:
    from ibifqa.adapters.workbook import WorkbookError
    from ibifqa.services import compare, control
    from ibifqa.services.results import load_metrics
    from ibifqa.shared.files import atomic_write
    from ibifqa.shared.folder import DataFolder
    from ibifqa.shared.home import local_root

    names = (args.first.name, args.second.name)
    try:
        if args.second.is_dir():
            with DataFolder(args.second, local_root()).read() as reader:
                own = args.second / "config" / "metrics.yaml"
                metrics = load_metrics(own if own.exists() else None)
                filled = control.for_export(reader, control.overview(reader, metrics))
                found = compare.with_hub(args.first, reader, filled)
        else:
            found = compare.compare(args.first, args.second)
    except WorkbookError as exc:
        raise ValueError(str(exc)) from None
    for text in found.unread:
        print(f"warning: {text}")
    for d in found.differences if not args.csv else ():
        print(f"{d.sheet}  {d.row}  {d.column or 'whole row'}: {d.first!r} / {d.second!r}")
    if args.csv:
        atomic_write(args.csv, compare.differences_csv(found, names))
    print(f"{len(found.differences)} differences")
    return 1 if found.differences or found.unread else 0


def build_parser() -> argparse.ArgumentParser:
    """Return the argument parser."""
    parser = argparse.ArgumentParser(prog="ibifqa", description="IBIF QA Hub")
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    groups = parser.add_subparsers(dest="group", required=True)
    app = groups.add_parser("app", help="open the hub on this computer")
    app.add_argument("--port", type=int)
    app.add_argument("--no-browser", action="store_true", help="only serve the pages")
    app.set_defaults(run=_app, catalogue=None)
    restore = groups.add_parser("restore", help="rebuild a data folder from a snapshot")
    restore.add_argument("snapshot", type=Path, help="folder of one snapshot")
    restore.add_argument("folder", type=Path, help="an existing, empty folder")
    restore.set_defaults(run=_restore, catalogue=None)
    check = groups.add_parser("selftest", help="check this installation and its drives")
    check.add_argument(
        "drive", type=Path, help="a folder on the shared drive; nothing is left there"
    )
    check.add_argument("--snapshots", type=Path, help="a folder on the drive for snapshots")
    check.add_argument("--out", type=Path, help="folder for the record as HTML and PDF")
    check.set_defaults(run=_selftest, catalogue=None)
    racing = groups.add_parser("race", help="save from several computers at once, as a test")
    racing.add_argument("folder", type=Path, help="the same new, empty folder on each computer")
    racing.add_argument("--computers", type=int, default=2)
    racing.add_argument("--saves", type=int, default=50, help="saves of each computer")
    racing.set_defaults(run=_race, catalogue=None)
    differ = groups.add_parser("compare", help="compare two workbooks, or one with the hub")
    differ.add_argument("first", type=Path, help="a workbook")
    differ.add_argument("second", type=Path, help="another workbook, or the data folder")
    differ.add_argument("--csv", type=Path, help="write the differences to this file")
    differ.set_defaults(run=_compare, catalogue=None)
    forget = groups.add_parser("reset-password", help="remove a forgotten Settings password")
    forget.add_argument("folder", type=Path, help="the data folder")
    forget.set_defaults(run=_reset_password, catalogue=None)
    photos = groups.add_parser("photos", help="inspection photos")
    photos.add_argument("--data", type=Path, help="data folder, for its list of objectives")
    photos.add_argument("--points", type=Path, dest="catalogue", help="inspection-point YAML file")
    commands = photos.add_subparsers(dest="command", required=True)
    scanning = commands.add_parser("scan", help="say what the photos in a folder show")
    scanning.add_argument("folder", type=Path)
    scanning.add_argument("--tasks", type=Path, help="CSV of due tasks: task,due,points")
    scanning.add_argument("--asset", help="the microscope these photos are of, e.g. SP8")
    scanning.set_defaults(run=_scan)
    checking = commands.add_parser(
        "check", help="compare suggestions with your own answers, on this computer; prints totals"
    )
    checking.add_argument("folder", type=Path)
    checking.add_argument("answers", type=Path, help="CSV: file,point (point empty if none)")
    checking.add_argument("--details", action="store_true", help="also list the files by name")
    checking.set_defaults(run=_check)
    demo = commands.add_parser("demo", help="write generated photos to try the scan on")
    demo.add_argument("folder", type=Path)
    demo.set_defaults(run=_demo)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Run the command line; return the exit status."""
    args = build_parser().parse_args(argv)
    try:
        if getattr(args, "data", None):
            catalogue = _with_data(args.catalogue, args.data)
        else:  # nothing says which facility it is
            example = config.path("inspection_points.yaml", example=True)
            catalogue = load_catalogue(args.catalogue or example)
        status: int = args.run(args, catalogue)
    except (ValueError, OSError, CatalogueError, SharedError) as exc:
        print(f"ibifqa: {exc}", file=sys.stderr)
        return 2
    return status


if __name__ == "__main__":
    raise SystemExit(main())
