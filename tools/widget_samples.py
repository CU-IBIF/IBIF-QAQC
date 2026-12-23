"""Write the widget backups that the tests read (``src/ibifqa/samples``).

Needs the widget whose backup is written; the hub itself needs none. All images
and power files are simulated. Run it again when the hub is to support a new
widget version, for all widgets or for one::

    python tools/widget_samples.py src/ibifqa/samples
    python tools/widget_samples.py src/ibifqa/samples power

The power sample was made with PowerWidget commit 57ff352 (its pull request 5), database version 1.
"""

from __future__ import annotations

import sys
import tempfile
from datetime import UTC, datetime, timedelta
from pathlib import Path

MADE = datetime(2027, 1, 9, 2, tzinfo=UTC)
OPTICS = (
    "numerical_aperture=1.4",
    "immersion_ri=1.518",
    "modality=widefield",
    "channel.0.emission_nm=520",
    "channel.0.name=green",
    "channel.0.exposure_ms=50",
    "instrument_id=zeiss-lsm980",
    "objective_id=63x-oil",
    "bead_diameter_nm=100",
)
BEADS = (
    ("Q05-06-PSF-980-20270105-01.tif", datetime(2027, 1, 5, 15, tzinfo=UTC)),
    ("beads-friday.tif", datetime(2027, 1, 8, 15, tzinfo=UTC)),
)


def bead_backup(out: Path, work: Path) -> None:
    """Analyse simulated bead images; exclude the second session."""
    import numpy as np
    import tifffile
    from psfwidget import synthetic
    from psfwidget.analysis import analyze_stack
    from psfwidget.automation.backup import backup_database
    from psfwidget.io import parse_assignments, read_stack
    from psfwidget.tracking.store import ResultsDatabase

    spec = synthetic.FieldSpec(
        shape=(25, 96, 96),
        voxel_size_um=(0.15, 0.05, 0.05),
        background_photons=20,
        offset=100,
        read_noise=2,
        bit_depth=12,
    )
    rng = np.random.default_rng(7)
    with ResultsDatabase(work / "beads.sqlite") as db:
        for name, taken in BEADS:
            field = synthetic.make_bead_field(
                spec, 4, (0.6, 0.22, 0.22), 4e4, rng, margin_fwhm=2.0, min_separation_fwhm=4.0
            )
            tifffile.imwrite(
                work / name,
                field.data,
                imagej=True,
                resolution=(20, 20),
                metadata={"axes": "ZYX", "spacing": 0.15, "unit": "um"},
            )
            values = [*OPTICS, f"acquired_utc={taken.isoformat()}"]
            stack = read_stack(work / name, overrides=parse_assignments(values))
            session = db.record(analyze_stack(stack), user="demo")
        db.set_excluded(session, True, "slide was dirty", user="demo")
    backup_database(work / "beads.sqlite", out, 5, MADE)


def pair_backup(out: Path, work: Path) -> None:
    """Store a confocal and an Airyscan field, and the pair they make."""
    from microtubulewidget.tracking.metrics import MetricValue
    from microtubulewidget.tracking.store import (
        FieldRecord,
        MTConfiguration,
        PairRecord,
        ResultsStore,
        SegmentRow,
    )

    def field(name: str, enhancement: str | None, width: float, snr: float) -> FieldRecord:
        return FieldRecord(
            configuration=MTConfiguration(
                "zeiss-lsm980",
                "63x-oil",
                "488/515",
                "confocal",
                enhancement,
                "sr" if enhancement else "raw",
            ),
            acquired_utc=datetime(2027, 1, 7, 16, tzinfo=UTC),
            date_source="metadata",
            channel_index=0,
            file_name=name,
            file_path=f"/data/{name}",
            file_sha256=("ab" if enhancement else "cd") * 32,
            series=0,
            timepoint=0,
            tile=0,
            status="EVALUATED",
            spec_status="NOT EVALUATED",
            metrics={
                "lateral_width_mean": MetricValue(width, width - 3, width + 3, 20),
                "snr_median": MetricValue(snr, n=20),
                "signal_level": MetricValue(1000.0),
                "axial_width_mean": MetricValue(None),
            },
            segments=(
                SegmentRow(0, "accepted", 4.0, width, 3 * width, {"snr": snr, "sbr": snr / 10}),
            ),
            slide_id="BPAE-01",
            slide_lot="F36924-7",
            software={"microtubulewidget": "sample"},
        )

    with ResultsStore(work / "pairs.sqlite") as store:
        first = store.record_field(field("Q05-08-PAIR-980-20270107-01.czi", None, 260, 20), "demo")
        name = "Q05-08-PAIR-980-20270107-02-Airyscan.czi"
        second = store.record_field(field(name, "Airyscan", 182, 31), "demo")
        store.record_pair(
            PairRecord(
                reference_session_id=first.session_id,
                enhanced_session_id=second.session_id,
                kind="paired",
                rule_id=None,
                status="EVALUATED",
                spec_status="NOT EVALUATED",
                metrics={"improvement_lateral": MetricValue(1.43, 1.35, 1.51, 18)},
            ),
            "demo",
        )
        target = out / f"pairs_{MADE:%Y%m%dT%H%M%SZ}.sqlite"
        digest = store.backup(target)
    text = f"{digest}  {target.name}\n"
    target.with_name(f"{target.name}.sha256").write_text(text, encoding="utf-8")


POWER_CONFIG = {
    "instruments/lsm980.yaml": """
version: 1
id: lsm980
name: Demo confocal
mapping: thorlabs_pm400_opm
power_meter: {console: Demo meter, sensor_model: S170C, sensor_serial: "DEMO-1"}
lasers:
  - {id: "405", wavelength_nm: 405, spec_min_mw: 3}
  - {id: "488", wavelength_nm: 488, spec_min_mw: 1}
  - {id: "561", wavelength_nm: 561}
  - {id: "639", wavelength_nm: 639}
""",
    "instruments/sp8.yaml": """
version: 1
id: demo-sp8
name: Demo confocal with set points
timezone: America/Denver
mapping: demo_table
method: demo-sample-plane
power_meter: {console: Demo meter, sensor_model: S170C, sensor_serial: "DEMO-1"}
lasers:
  - {id: "488", wavelength_nm: 488}
""",
    "methods/demo.yaml": """
version: 1
id: demo-sample-plane
revision: 2
status: draft
title: Power at the sample plane
instrument: demo-sp8
measurement_plane: sample plane, 10x
lasers:
  - {laser: "488"}
""",
    "mappings/demo.yaml": """
version: 1
id: demo_table
description: One row for each laser and set point
signature: {columns: ["Laser", "Set Point (%)", "Power"]}
header_block:
  until_line_matching: "^Laser,"
  separator: ":"
  fields:
    measured_at: {key: "Date", type: datetime}
    sensor_serial: {key: "Sensor S/N"}
datetime_formats: ["%Y-%m-%d %H:%M:%S"]
table:
  fields:
    laser: {column: "Laser", key: true}
    set_point: {column: "Set Point (%)", type: number, key: true}
    power: {column: "Power", type: number, key: true}
    unit: {column: "Unit"}
""",
}


def power_backup(out: Path, work: Path) -> None:
    """Ingest simulated power files of two instruments; exclude a laser, sign a report.

    The first instrument has one file for each laser, no recorded set points, no
    time zone, a laser below its specification, and one that was not measured.
    The second has a table of set points.
    """
    from powerwidget.api import issue_session_report, open_workspace
    from powerwidget.automation.backup import backup_database
    from powerwidget.ingest import ingest
    from powerwidget.synthetic import write_opm_csv

    root = work / "power"
    for name, text in POWER_CONFIG.items():
        path = root / "config" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text.lstrip(), encoding="utf-8")
    first = root / "Q05-07-MONTH-980-20270107"
    second = root / "incoming"
    first.mkdir()
    second.mkdir()
    start = datetime(2027, 1, 7, 20, 30)
    for n, (line, power) in enumerate(((405, 3.27e-3), (488, 0.82e-3), (639, 1.33e-3))):
        when = start + timedelta(minutes=n)
        write_opm_csv(
            first / f"cap{when:%Y_%m_%d_%H_%M_%S}_0.csv",
            wavelength_nm=line,
            start=when,
            power_w=power,
            noise_w=power * 5e-4,
            seed=n,
            sensor_serial="DEMO-1",
        )
    rows = [f"488,{p},{0.1 * p + d},mW" for p in (1, 10, 50) for d in (-0.002, 0, 0.002)]
    head = [
        "Date: 2027-01-08 09:14:00",
        "Sensor S/N: DEMO-1",
        "",
        "Laser,Set Point (%),Power,Unit",
    ]
    (second / "power-table.csv").write_text("\n".join([*head, *rows]) + "\n", encoding="utf-8")
    config, db = open_workspace(root / "config", "demo")
    with db:
        for folder, instrument in ((first, "lsm980"), (second, "demo-sp8")):
            summary = ingest(db, config, [folder], instrument=instrument)
            if summary.rejected:
                raise RuntimeError(f"PowerWidget refused {summary.rejected}")
        db.set_excluded(1, True, "sensor was not centred", laser="639")
        report, _ = issue_session_report(db, config, 1)
        db.approve(report.report_id, "approved", "reviewed")
        database = db.path
    made = backup_database(database, work / "made", 5, MADE).path
    for path in (made, made.with_name(f"{made.name}.sha256")):
        (out / path.name).write_bytes(path.read_bytes())


SAMPLES = {"beads": bead_backup, "pairs": pair_backup, "power": power_backup}


def main() -> None:
    """Write the backups of all widgets, or of those named."""
    out = Path(sys.argv[1])
    out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="widget-samples-") as work:
        for name in sys.argv[2:] or SAMPLES:
            SAMPLES[name](out, Path(work))


if __name__ == "__main__":
    main()
