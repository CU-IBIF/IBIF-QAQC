"""Command line: ``ibifqa app``, ``ibifqa restore``, ``ibifqa photos ...``."""

from __future__ import annotations

import argparse
import csv
import sys
from collections.abc import Sequence
from datetime import date, datetime
from pathlib import Path

from ibifqa import __version__
from ibifqa.photos.catalogue import Catalogue, CatalogueError, load_catalogue
from ibifqa.photos.evaluate import evaluate, read_answers
from ibifqa.photos.identify import DueTask, suggest
from ibifqa.photos.inbox import Unreadable, scan
from ibifqa.photos.labels import write_label_sheet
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


def _labels(args: argparse.Namespace, catalogue: Catalogue) -> int:
    waiting = [p.asset for p in catalogue.points.values() if p.stand_in]
    wanted = args.points or [p.id for p in catalogue.points.values() if not p.stand_in]
    if unknown := [p for p in wanted if p not in catalogue.points]:
        raise ValueError(f"unknown inspection points: {', '.join(unknown)}")
    if early := [p for p in wanted if catalogue.points[p].stand_in]:
        raise ValueError(f"list the objectives before printing: {', '.join(early)}")
    if args.out.exists():
        raise ValueError(f"{args.out} exists; choose another name")
    pages = write_label_sheet(catalogue, wanted, args.out)
    print(f"wrote {len(wanted)} labels on {pages} page(s) to {args.out}; print at 100%")
    if waiting and not args.points:
        print(f"no objective labels yet for {', '.join(waiting)}: list their objectives first")
    return 0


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
        found = suggest(entry, catalogue, tasks)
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
    tilted = synthetic.Shot(tilt_deg=20, perspective=0.2, blur=2)
    lenses = [p for p in catalogue.points.values() if p.stand_in or p.magnification]
    lens = lenses[0]
    other = next(p for p in lenses if p.asset != lens.asset)
    for name, shows, labels, shot, options in (
        ("image0.jpg", "FAC-N2", ["FAC-N2"], tilted, {"taken": taken, "location": True}),
        ("IMG_0980.jpg", "FAC-DESICCANT", ["FAC-DESICCANT"], None, {"taken": taken}),
        (f"{lens.id}.png", lens.id, [], None, {"taken": taken}),
        ("image0 (1).jpg", "FAC-CO2", [], None, {"taken": taken}),
        ("both gauges.tif", "FAC-N2", ["FAC-N2", "FAC-CO2"], None, {}),
        (f"{other.id}.jpg", lens.id, [lens.id], None, {"taken": taken, "sideways": True}),
    ):
        picture = synthetic.render(
            catalogue, shows, labels=labels, shot=shot, size=(2016, 1512), seed=len(name)
        )
        synthetic.save(picture, args.folder / name, **options)
    (args.folder / "notes.jpg").write_text("not a picture", encoding="utf-8")
    print(f"wrote generated photos to {args.folder}")
    return 0


def _app(args: argparse.Namespace, _: Catalogue) -> int:
    from ibifqa.app.launch import run

    return run(args.port)


def _restore(args: argparse.Namespace, _: Catalogue) -> int:
    from ibifqa.shared.snapshots import restore

    version = restore(args.snapshot, args.folder)
    print(f"restored version {version} to {args.folder}; choose that folder in the hub")
    return 0


def build_parser() -> argparse.ArgumentParser:
    """Return the argument parser."""
    parser = argparse.ArgumentParser(prog="ibifqa", description="IBIF QA Hub")
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    groups = parser.add_subparsers(dest="group", required=True)
    app = groups.add_parser("app", help="open the hub on this computer")
    app.add_argument("--port", type=int)
    app.set_defaults(run=_app, catalogue=None)
    restore = groups.add_parser("restore", help="rebuild a data folder from a snapshot")
    restore.add_argument("snapshot", type=Path, help="folder of one snapshot")
    restore.add_argument("folder", type=Path, help="an existing, empty folder")
    restore.set_defaults(run=_restore, catalogue=None)
    photos = groups.add_parser("photos", help="inspection photos")
    photos.add_argument("--points", type=Path, dest="catalogue", help="inspection-point YAML file")
    commands = photos.add_subparsers(dest="command", required=True)
    labels = commands.add_parser("labels", help="write a PDF of printed labels")
    labels.add_argument("points", nargs="*", help="point IDs (default: all)")
    labels.add_argument("--out", type=Path, default=Path("labels.pdf"))
    labels.set_defaults(run=_labels)
    scanning = commands.add_parser("scan", help="say what the photos in a folder show")
    scanning.add_argument("folder", type=Path)
    scanning.add_argument("--tasks", type=Path, help="CSV of due tasks: task,due,points")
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
        status: int = args.run(args, load_catalogue(args.catalogue))
    except (ValueError, OSError, CatalogueError, SharedError) as exc:
        print(f"ibifqa: {exc}", file=sys.stderr)
        return 2
    return status


if __name__ == "__main__":
    raise SystemExit(main())
