"""Write the widget backups that the tests read (``tests/data/widgets``).

Needs PSFWidget and MicrotubuleWidget; the hub itself does not. All images are
simulated. Run it again when the hub is to support a new widget version::

    python tools/widget_samples.py tests/data/widgets
"""

from __future__ import annotations

import sys
import tempfile
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import tifffile
from microtubulewidget.tracking.metrics import MetricValue
from microtubulewidget.tracking.store import (
    FieldRecord,
    MTConfiguration,
    PairRecord,
    ResultsStore,
    SegmentRow,
)
from psfwidget import synthetic
from psfwidget.analysis import analyze_stack
from psfwidget.automation.backup import backup_database
from psfwidget.io import parse_assignments, read_stack
from psfwidget.tracking.store import ResultsDatabase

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


def main() -> None:
    """Write both backups into an empty folder."""
    out = Path(sys.argv[1])
    out.mkdir(parents=True)
    with tempfile.TemporaryDirectory(prefix="widget-samples-") as work:
        bead_backup(out, Path(work))
        pair_backup(out, Path(work))


if __name__ == "__main__":
    main()
