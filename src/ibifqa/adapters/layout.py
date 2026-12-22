"""The sheets and columns of the QA workbook v0.3, and the record kind of each."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

Type = Literal["text", "number", "date", "loose"]
"""``date`` must be a date; ``loose`` is a date if it reads as one, otherwise text."""

ASSESSMENTS = ("Baseline", "Pass", "Warning", "Fail", "Invalid", "Pending")
INSPECTION_STATES = ("Pass", "Warning", "Fail", "Invalid", "Pending", "Not applicable")
TASK_STATES = (
    "Planned",
    "In progress",
    "Done",
    "Deferred",
    "Not applicable",
    "Cancelled",
    "Blocked",
)
"""Union of the two lists in the workbook (source review F-03)."""


@dataclass(frozen=True)
class Column:
    """One column of a sheet."""

    header: str
    key: str
    type: Type = "text"
    choices: tuple[str, ...] = ()
    formula: str = ""
    """Excel formula with ``{r}`` for the row; such a column is computed, never imported."""


@dataclass(frozen=True)
class Sheet:
    """One sheet; each row is one record."""

    name: str
    kind: str
    columns: tuple[Column, ...]
    keys: tuple[str, ...]
    """Columns that tell rows apart."""
    unique: bool = True
    """Whether the first key is an ID that may appear only once."""
    prefix: str = ""
    """Start of the record ID where rows have no ID of their own."""

    def column(self, key: str) -> Column:
        """Return a column by key."""
        return next(c for c in self.columns if c.key == key)


C = Column


def _ratio(a: str, b: str, factor: str = "") -> str:
    return f'=IF(OR({a}{{r}}="",{b}{{r}}="",{b}{{r}}<=0),"",{factor}{a}{{r}}/{b}{{r}})'


def _limit(sign: str) -> str:
    return f'=IF(OR(J{{r}}="",K{{r}}="",K{{r}}<=0),"",J{{r}}{sign}2*K{{r}})'


MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul")

SHEETS: tuple[Sheet, ...] = (
    Sheet(
        "Start here",
        "note",
        (C("IBIF / AVT QA • working workbook", "topic"), C("Instructions", "text")),
        ("topic",),
    ),
    Sheet(
        "Instruments",
        "asset",
        (
            C("ID", "id"),
            C("Instrument", "name"),
            C("Tier", "tier", choices=("A", "B", "C", "D")),
            *(C(m, m.lower(), "number") for m in MONTHS),
            C("Avg h/mo", "avg", formula='=IF(COUNT(D{r}:J{r})=0,"",AVERAGE(D{r}:J{r}))'),
            C("Platform focus", "focus"),
        ),
        ("id",),
    ),
    Sheet(
        "QA matrix",
        "test_type",
        (
            C("Code", "code"),
            C("Test", "test"),
            C("Cadence", "cadence"),
            C("Output", "output"),
            C("Record destination", "destination"),
            C("Controls", "controls"),
            C("Intervention", "intervention"),
        ),
        ("code",),
    ),
    Sheet(
        "Schedule",
        "task",
        (
            C("Task ID", "id"),
            C("Week", "week", "number"),
            C("Due date", "due", "date"),
            C("Asset", "asset"),
            C("Code", "code"),
            C("Activity", "activity"),
            C("Plan min", "plan_min", "number"),
            C("Record destination", "destination"),
            C("Status", "status", choices=TASK_STATES),
            C("Actual min", "actual_min", "number"),
            C("Completed date", "completed", "date"),
            C("Evidence / deviation ID", "evidence"),
        ),
        ("id",),
    ),
    Sheet(
        "Weekly budget",
        "week",
        (
            C("Week", "week", "number"),
            C("Week starting", "start", "date"),
            C("Cycle", "cycle", "number"),
            C(
                "Planned min",
                "planned",
                formula="=SUMIF(Schedule!$B$2:$B${n},A{r},Schedule!$G$2:$G${n})",
            ),
            C("Cap min", "cap", "number"),
            C("Reserve min", "reserve", formula="=E{r}-D{r}"),
            C(
                "Actual min",
                "actual",
                formula="=SUMIF(Schedule!$B$2:$B${n},A{r},Schedule!$J$2:$J${n})",
            ),
            C(
                "Done tasks",
                "done",
                formula='=COUNTIFS(Schedule!$B$2:$B${n},A{r},Schedule!$I$2:$I${n},"Done")',
            ),
            C("Total tasks", "total", formula="=COUNTIF(Schedule!$B$2:$B${n},A{r})"),
        ),
        ("week",),
    ),
    Sheet(
        "Validation",
        "study",
        (
            C("ID", "id"),
            C("Window", "window"),
            C("Study", "study"),
            C("Execution / inputs", "execution"),
            C("Gate / evidence", "gate"),
            C("Owner", "owner"),
            C(
                "Status",
                "status",
                choices=("Planned", "In progress", "Blocked", "Complete", "Deferred"),
            ),
            C("Evidence / approval", "evidence"),
        ),
        ("id",),
    ),
    Sheet(
        "PSF index",
        "psf",
        (
            C("Task ID", "task"),
            C("Session ID", "session"),
            C("Date", "date", "date"),
            C("Instrument", "asset"),
            C("Objective ID", "objective"),
            C("Mode", "mode"),
            C("Channel / emission", "channel"),
            C("Bead slide/lot", "lot"),
            C("Preset/profile version", "preset"),
            C("Software commit", "software"),
            C("Raw file / hash", "raw"),
            C("DB / report path", "report"),
            C("Accepted/rejected n", "n"),
            C("Widget assessment", "assessment", choices=ASSESSMENTS),
            C("Reviewer", "reviewer"),
            C("Review date", "review_date", "date"),
            C("Deviation ID", "deviation"),
        ),
        ("task", "session", "date", "asset", "objective", "mode", "channel"),
        unique=False,
        prefix="PSF",
    ),
    Sheet(
        "Intensity",
        "intensity",
        (
            C("Task ID", "task"),
            C("Session ID", "session"),
            C("Date", "date", "date"),
            C("Instrument", "asset"),
            C("Objective ID", "objective"),
            C("Mode", "mode"),
            C("Channel", "channel"),
            C("Slide/lot", "lot"),
            C("Preset / profile / metric version", "preset"),
            C("Median integrated PSF bead intensity (AU)", "median", "number"),
            C("Bead CV (%)", "cv", "number"),
            C("Background (AU)", "background", "number"),
            C("Baseline median (AU)", "baseline", "number"),
            C("Relative to baseline (%)", "relative", formula=_ratio("J", "M", "100*")),
            C("Accepted n", "n", "number"),
            C("PSFWidget report / raw URI", "raw"),
            C("Assessment", "assessment", choices=ASSESSMENTS),
            C("Reviewer / deviation", "reviewer"),
        ),
        ("task", "session", "date", "asset", "objective", "mode", "channel"),
        unique=False,
        prefix="INT",
    ),
    Sheet(
        "BPAE pairs",
        "bpae",
        (
            C("Task ID", "task"),
            C("Pair ID", "session"),
            C("Date", "date", "date"),
            C("Instrument", "asset"),
            C("Objective / channel", "objective"),
            C("Slide/lot", "lot"),
            C("Field / ROI match", "field"),
            C("Non-SR mode / preset", "mode_nonsr"),
            C("SR mode / preset", "mode_sr"),
            C("Raw + processed URIs", "raw"),
            C("Algorithm version", "software"),
            C("Width non-SR (nm)", "width_nonsr", "number"),
            C("Width SR (nm)", "width_sr", "number"),
            C("SNR non-SR", "snr_nonsr", "number"),
            C("SNR SR", "snr_sr", "number"),
            C("SBR non-SR", "sbr_nonsr", "number"),
            C("SBR SR", "sbr_sr", "number"),
            C("Width SR/non-SR", "width_ratio", formula=_ratio("M", "L")),
            C("SNR SR/non-SR", "snr_ratio", formula=_ratio("O", "N")),
            C("SBR SR/non-SR", "sbr_ratio", formula=_ratio("Q", "P")),
            C("n profiles / fields", "n"),
            C("Assessment", "assessment", choices=ASSESSMENTS),
            C("Reviewer / deviation", "reviewer"),
        ),
        ("task", "session", "date", "asset", "objective", "field"),
        unique=False,
        prefix="PAIR",
    ),
    Sheet(
        "Measurements",
        "measurement",
        (
            C("Task ID", "task"),
            C("Session ID", "session"),
            C("Date", "date", "date"),
            C("Instrument", "asset"),
            C("Objective / mode", "objective"),
            C("Metric", "metric"),
            C("Channel / line", "channel"),
            C("Value", "value", "number"),
            C("Unit", "unit"),
            C("Preset / geometry", "preset"),
            C("Reference or meter ID", "meter"),
            C("Calibration due", "calibration_due", "loose"),
            C("Raw / report URI", "raw"),
            C("Baseline ID", "baseline"),
            C("Assessment", "assessment", choices=ASSESSMENTS),
            C("Reviewer / deviation", "reviewer"),
        ),
        ("task", "session", "date", "asset", "objective", "metric", "channel"),
        unique=False,
        prefix="MEAS",
    ),
    Sheet(
        "Inspections",
        "inspection",
        (
            C("Task ID", "task"),
            C("Date/time", "date", "loose"),
            C("Asset / location", "asset"),
            C("Item / component ID", "item"),
            C("Inspection / PM type", "type"),
            C("Reading / observed condition", "reading"),
            C("Unit / colour", "unit"),
            C("Photo URI", "photo"),
            C("Reference photo URI", "reference_photo"),
            C("Status", "status", choices=INSPECTION_STATES),
            C("Action / next due", "action"),
            C("Inspector", "inspector"),
            C("Deviation ID", "deviation"),
        ),
        ("task", "date", "asset", "item", "type"),
        unique=False,
        prefix="INSP",
    ),
    Sheet(
        "Deviations",
        "deviation",
        (
            C("Deviation ID", "id"),
            C("Detected date", "detected", "date"),
            C("Task / session ID", "task"),
            C("Asset / affected mode", "asset"),
            C("Trigger / evidence", "trigger"),
            C("Impact / hold scope", "impact"),
            C("Immediate action", "action"),
            C("Cause investigation", "cause"),
            C("Corrective action", "corrective"),
            C("Repeat / evidence", "repeat"),
            C("Requalification criterion", "criterion"),
            C(
                "Disposition",
                "disposition",
                choices=("Open", "Hold", "Restricted", "Monitoring", "Released", "Closed"),
            ),
            C("Released by / date", "released"),
            C("Closure date", "closed", "date"),
        ),
        ("id",),
    ),
    Sheet(
        "Baselines",
        "baseline",
        (
            C("Baseline ID", "id"),
            C("Asset", "asset"),
            C("Objective ID", "objective"),
            C("Mode / channel", "mode"),
            C("Metric / unit", "metric"),
            C("Preset / software version", "preset"),
            C("Reference lot", "lot"),
            C("Included sessions / manifest", "sessions"),
            C("N independent sessions", "n", "number"),
            C("Mean", "mean", "number"),
            C("SD", "sd", "number"),
            C("Warning low", "warning_low", formula=_limit("-")),
            C("Warning high", "warning_high", formula=_limit("+")),
            C("Spec low (approved)", "spec_low", "number"),
            C("Spec high (approved)", "spec_high", "number"),
            C("Status", "status", choices=("Provisional", "Approved", "Retired")),
            C("Approval / date", "approval"),
            C("Change / bridge record", "change"),
        ),
        ("id",),
    ),
    Sheet(
        "Materials",
        "material",
        (
            C("Reference / asset ID", "id"),
            C("Type", "type"),
            C("Vendor / catalogue", "vendor"),
            C("Lot / serial", "lot"),
            C("Date prepared / received", "received", "loose"),
            C("Storage / location", "location"),
            C("Calibration / expiry due", "due", "loose"),
            C("QC / bridge evidence", "evidence"),
            C("Status", "status", choices=("Pending", "Active", "Expired", "Retired")),
            C("Notes", "notes"),
        ),
        ("id",),
    ),
    Sheet(
        "Metric definitions",
        "metric",
        (C("Metric", "id"), C("Definition / use", "definition"), C("Caveats", "caveats")),
        ("id",),
    ),
    Sheet(
        "Manufacturer PM",
        "service",
        (
            C("Asset", "asset"),
            C("Equipment", "equipment"),
            C("Last PM (reported)", "last"),
            C("Basis / confidence", "basis"),
            C("Expected next due", "next_due"),
            C(
                "Coverage",
                "coverage",
                choices=("Confirm", "Unknown", "Under contract", "Not under contract"),
            ),
            C("Planning action / window", "planning"),
            C("Booking status", "booking"),
            C("Actual visit date", "visit", "loose"),
            C("Vendor / report link", "report"),
            C("Pre-service evidence", "pre"),
            C("Post-service evidence", "post"),
            C("Release / next due", "release"),
            C("Notes", "notes"),
        ),
        ("asset",),
    ),
)

BY_KIND = {sheet.kind: sheet for sheet in SHEETS}
BY_NAME = {sheet.name: sheet for sheet in SHEETS}
