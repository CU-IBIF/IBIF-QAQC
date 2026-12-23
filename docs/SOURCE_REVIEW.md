# IBIF QA Hub: Source Review

**Date:** 2026-12-22 (updated the same day: PowerWidget, `rrdb`, and facility answers added)
**Purpose:** list the inputs of the [plan](PLAN.md), show where each of their
demands went, and record what was found that the design must handle.

---

## 1. Inputs reviewed

| Input | Version | Identification |
|---|---|---|
| IBIF AVT QA Operating Protocol (Word) | draft v0.3 | SHA-256 `3167eed5b32051082b08fcff0a9ffa5b765a5bedb0e28ab24d44f3cb8031cea6` |
| IBIF AVT QA 6-month workbook (Excel) | draft v0.3 | SHA-256 `30f4c8a123ac73e52c01d75e4cf3ff8bb711d5ed771efd0fd6150f5cf8889c9a` |
| [PSFWidget](https://github.com/CU-IBIF/PSFWidget) | `main`, pre-release | commit `9c0f285` |
| [MicrotubuleWidget](https://github.com/CU-IBIF/MicrotubuleWidget) | `main`, not released | commit `b32bbf0` |
| [PowerWidget](https://github.com/CU-IBIF/PowerWidget) | `main`, milestone M0; its database in pull request 5 (added 2026-12-23) | commits `e87b2ce`, `57ff352` |
| [Reservation Reporting Database](https://github.com/CU-IBIF/ReservationReportingDatabase) (`rrdb`) | `main`, 0.1.0 | commit `4aa51dc` |
| Facility answers | 2026-12-22 | [Plan §8.1](PLAN.md#81-answered-2026-12-22) |

An updated workbook is expected on 2026-12-23; this review covers the copy above.

The Word and Excel files are not stored in this repository; the hashes
identify the exact copies reviewed.

---

## 2. Source coverage

Where each part of the inputs is taken up. `tools/traceability.py` checks that
every requirement named here exists.

| ID | Source | What it asks for | Requirements |
|---|---|---|---|
| SRC-01 | Protocol §1 Purpose | Early detection; 240 minutes a week; existing QC decides until methods are qualified | SCH-06, CTL-01, CTL-07 |
| SRC-02 | Protocol §2 Rotation | Four-week cycle by tier; objective inspections; dormant instruments checked before use | SCH-02, SCH-07, SCH-08, AST-07 |
| SRC-03 | Protocol §3 Records | Task ID links image, settings, lot, report, and review; keep failed results and link repeats; controlled storage | REC-01, REC-05, REC-07, REC-08, COL-07 |
| SRC-04 | Protocol §4 Measurement | Per-test procedures; trend per configuration only; CO₂ against an independent reference | COL-01, COL-08, ANA-06, ANA-07, ANA-09 |
| SRC-05 | Protocol §4 Baselines | 20 sessions; approved and frozen; ±2 SD warns, ±3 SD and Westgard investigate; separate specification limits | CTL-01, CTL-02, CTL-03, CTL-04, CTL-05, CTL-06 |
| SRC-06 | Protocol §5 Qualification | Study plan and evidence through June 2027 | STU-01, STU-02 |
| SRC-07 | Protocol §6 Deviation and release | Confirm, repeat with reason, restrict, correct, requalify, release with a named reviewer | DEV-01, DEV-02, DEV-03, DEV-04, DEV-05 |
| SRC-08 | Protocol §7 Workbook use | Completion, minutes, and evidence per task | SCH-04, COL-06, REP-01 |
| SRC-09 | Protocol §8 Immediate decisions | Confirm assets, lots, presets, calibration, retention, software commit | AST-01, AST-03, AST-04, NFR-08 |
| SRC-10 | Protocol §9 Service | Due dates, before and after evidence, engineer report; no automatic reset or release | SVC-01, SVC-02, SVC-03, SVC-04, SVC-05, SVC-06, SCH-09 |
| SRC-11 | Workbook: Instruments, Materials | Assets, tiers, hours; reference materials | AST-01, AST-04, AST-06 |
| SRC-12 | Workbook: QA matrix | 12 test codes with cadence, output, controls, intervention | SCH-03, SCH-07, COL-01 |
| SRC-13 | Workbook: Schedule, Weekly budget | 337 tasks; planned, actual, and reserve minutes | SCH-01, SCH-02, SCH-05, SCH-06, REP-07 |
| SRC-14 | Workbook: PSF index, Intensity | Index of PSFWidget sessions and interim sensitivity | ANA-01, ANA-02, ANA-04, ANA-06, ANA-11 |
| SRC-15 | Workbook: BPAE pairs | Paired width, SNR, SBR, and ratios | ANA-07, ANA-08 |
| SRC-16 | Workbook: Measurements, Inspections | Readings with meter, geometry, calibration due; photos with reference | COL-01, COL-03, COL-04, AST-05 |
| SRC-17 | Workbook: Baselines, Deviations | Control and specification limits; incident register | CTL-03, CTL-04, DEV-01 |
| SRC-18 | Workbook: Validation, Metric definitions | Study register; definitions with caveats | STU-01, ANA-08 |
| SRC-19 | Workbook: Manufacturer PM | Register with confidence and booking status | SVC-01, SVC-02 |
| SRC-20 | PSFWidget | Append-only local database; verified backups; command line; Westgard engine; signed reports | ANA-01, ANA-02, ANA-05, ANA-10, CTL-02, NFR-09 |
| SRC-21 | MicrotubuleWidget | Same record model; paired comparison; needs the matching PSFWidget version | ANA-01, ANA-05, ANA-07, NFR-09 |
| SRC-22 | The widgets' QA requirements | GLP-conformant records (OECD GLP No. 17): identity, UTC, hashes, signatures, audit trail | REC-02, REC-03, REC-04, REC-08, NFR-10 |
| SRC-23 | PowerWidget | Laser power per session with an audited database (planned); wants a common QA overview | ANA-12, AST-02, DEV-07 |
| SRC-24 | `rrdb` shared use (SU-1 to SU-22) | Local program, shared folder, edit and maintenance locks, takeover, local copies, snapshots | SHR-01, SHR-02, SHR-03, SHR-04, SHR-05, SHR-07, SHR-08, SHR-09, REC-08 |
| SRC-25 | Facility answers, 2026-12-22 | No server; a manager approves, no user system; MIT | SHR-01, SHR-06, REC-03, REC-11, REC-12, NFR-12 |
| SRC-26 | Facility answers, 2026-12-22, second set | Folders set at runtime; personal logins; director as stand-in; photos by e-mail at full resolution with metadata as PNG or TIFF, flexible names, and identification; training only offline, no real photos given to development | SHR-10, REC-11, REC-12, COL-10, COL-11, COL-12, COL-13, COL-14, COL-15, NFR-02 |
| SRC-27 | Facility answers, 2026-12-22, third set, with the updated workbook and a list of image files | Less to record; forms only for complex tasks; order in image file names; objectives identified from photos of top face and barrel, no labels | SCH-03, SCH-04, SCH-05, COL-01, COL-05, COL-06, COL-11, COL-13, COL-15, COL-16, COL-17 |
| SRC-28 | Facility answers, 2026-12-22, fourth set | The widgets run on a workstation away from the microscopes, so that access is not blocked; MicrotubuleWidget's SNR and SBR are used | ANA-05, ANA-08, ANA-13, NFR-14 |
| SRC-29 | Facility answers, 2026-12-22, fourth set | The workstation reads and writes the network drive; limits are entered by users with a record of every change; the SP8 service becomes a task, and the schedule may have to be rebuilt | CTL-04, SCH-07, SCH-10, ANA-05 |
| SRC-30 | Facility answers, 2026-12-23 | The hub is for the QA programme of any microscopy facility; dates, users, and resources are set at runtime | SCH-11 |

---

## 3. Findings

What the design must handle, found by checking the workbook against the
protocol and the widgets' code.

| ID | Finding | Effect on the plan |
|---|---|---|
| F-01 | All 337 due dates are stored as **text**, not dates. | Import converts and reports them; export writes real dates. |
| F-02 | A task ID shows the **original** week, not the current one: Q01-12 is in week 3, Q03-11 in week 7, and Q26-13 in week 23. | IDs are kept as opaque labels; the week comes from the date (SCH-01, SCH-05). |
| F-03 | The Schedule status column has **two overlapping lists**: rows 2–311 have both "Planned, Done, Deferred, Not applicable, Blocked" and "Planned, In progress, Done, Deferred, Cancelled, Blocked"; rows 312–324 have only the second; rows 325–338 have none. | The hub uses the union of both; the workbook should get one list. |
| F-04 | One task often covers several tests. Monthly tasks of tier C include the sensitivity check, objective images of tier A/B are inside FAST, PSF, or MONTH tasks, and eight tasks are recorded in "All relevant logs". | A task holds a list of tests, each with its expected record (SCH-03); cadence cannot be read from the Code column alone. |
| F-05 | **BPAE metrics differ between workbook and MicrotubuleWidget.** SNR: workbook (mean signal − mean background) / background SD; widget fitted peak amplitude / residual SD of the fit. SBR: workbook mean signal / mean background; widget peak / background. Width ratio: workbook SR / non-SR (below 1 is better); widget confocal / SR (above 1 is better). SNR and SBR ratios of a pair are not among the widget's pair metrics. | Values must not share a chart or column without a named definition (ANA-07, ANA-08). **Decided 2026-12-22:** the widget's SNR and SBR are used, in the workbook's columns too, with their definition stated. |
| F-06 | PSFWidget, MicrotubuleWidget, and PowerWidget all number their studies from **VAL-01**, with different content: VAL-05 is the parallel run in PSFWidget and perturbation in MicrotubuleWidget. The workbook means PSFWidget's. | IDs are qualified by tool (STU-01); the hub's own studies are HV-xx. |
| F-07 | Asset IDs differ: workbook "980", "SD", "AXR"; widget example profiles "lsm980", "csu-livesr", "axr-nsparc". | Explicit mapping (AST-02). |
| F-08 | Widget databases must be on a local disk, not on a network share. PSFWidget's own plan expects them on each acquisition PC; the facility runs the widgets on one workstation instead. | The hub reads the verified backups (plan D-02), and the workflow separates taking, analysing, and reviewing (plan D-14). One database per widget then holds all instruments; the hub tells them apart by the widget's instrument ID (AST-02). |
| F-09 | The widgets read ND2, LIF, CZI, and TIFF. The ImageXpress, Olympus TIRF, and older widefield systems may write other formats or TIFFs without optical metadata. | These need a TIFF export and a profile with all optics; plan question 8. |
| F-10 | The Mai Tai laser and the facility (FAC) have tasks but are not in the Instruments sheet; codes REVIEW and VALID are not in the QA matrix. | The register accepts non-microscope assets and these task types (AST-01). |
| F-11 | The schedule leaves 338 minutes of reserve in 26 weeks. VAL-03 has 40 planned minutes (Q14-13 and Q15-11) for 10 repeat acquisitions plus 3 operators on 5 days. | The hub's own validation cannot rely on the routine budget (plan §6.1). The VAL-03 workload should be reviewed regardless of the hub. |
| F-12 | The Baselines sheet computes ±2 SD only; ±3 SD and Westgard limits have no columns. | Limits follow PSFWidget's rules (CTL-02). |
| F-13 | In the attached copy every task is "Planned" and all record sheets are empty, although 30 tasks were due before 22 December 2026. | **Answered:** the updated copy of 22 December has 15 tasks done, 13 deferred, and 2 not applicable; the record sheets are still empty. F-01 to F-04 still hold (330 due dates are text). See F-18. |
| F-14 | Neither widget has a release, and MicrotubuleWidget is pinned to PSFWidget commit `9c0f285e`. | The hub installs the matching pair at exact commits (NFR-09). |
| F-15 | PowerWidget already reads the LSM 980's PM400 files of 7 December 2026 and has a draft measurement method. In that set the **561 nm laser was not measured**. | Power has a source tool, so the hub will not build its own analysis (ANA-12). Task Q01-07 asked for all lines and may need a repeat or a stated reason. |
| F-16 | The `rrdb` repository has no licence file. | **Answered:** the facility permits reuse of its shared-use modules here under MIT. Adding a licence file there would make this visible. |
| F-17 | `rrdb` takes the user from the operating system and says that this is "a record, not a login check". Its lock allows one editor at a time. | Same basis for the hub, with its limits stated (plan D-10, RK-14); drafts are added so that operators do not wait for each other (D-11). |
| F-18 | In the updated copy, tasks were closed with a status, a date, sometimes the minutes, and a short note. Five deferred tasks have "NA" as completed date. **Q02-05** has a completed date but is still "Planned". **Q04-13** is gone and **Q01-14** is new. | Finishing a task asks for no more than that (SCH-04). "NA" is read as empty. The hub points out tasks that look done but are open, and rows missing from a workbook. |
| F-19 | The image files follow one name pattern, with variations: "SPD-CSU" for the asset SD, notes before or after the date, the day and month swapped (20262112), and an impossible date (20262113). **Q03-05** has three images of 11 December but is still "Planned". | The hub proposes the full name from the task ID (COL-16) and points out open tasks that have images. |
