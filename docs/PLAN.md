# IBIF QA Hub: Project Plan

**Status:** Draft v0.1, for facility review
**Date:** 2026-12-22
**Working name:** IBIF QA Hub ("the hub"); Python package `ibifqa`
**Companion documents:** [V&V Plan](VV_PLAN.md) · [Source review](SOURCE_REVIEW.md) · [Trace matrices](TRACE_MATRICES.md) (generated) · [traceability.csv](traceability.csv) (generated)

---

## 1. Purpose and scope

The IBIF / AVT QA/QC programme runs on a written protocol, a 16-sheet Excel
workbook, and two analysis tools, PSFWidget (beads) and MicrotubuleWidget
(BPAE cells). The workbook holds the schedule and every record; the widgets
hold their own databases on the acquisition PCs. People carry results from
one to the other by hand.

The hub is a Streamlit web application that connects these parts:

- **Collect:** show what is due, and record each task with its readings,
  photos, and links to raw images.
- **Analyse:** bring in PSFWidget and MicrotubuleWidget results, start their
  analyses, and chart every other measurement against approved limits.
- **Store:** keep one attributable, append-only, backed-up record that links
  task → raw data → result → review → deviation → release.

The hub **does not measure images itself**. PSFWidget stays authoritative for
PSF and bead brightness, and MicrotubuleWidget for microtubule widths.

### 1.1 In scope (v1.0)

- The 10 instruments, the Mai Tai laser, and the facility-level checks of the
  operating protocol v0.3 (7 December 2026 to 6 June 2027), and generating
  the schedule of the next cycle.
- Every record type of workbook v0.3.
- Import from the workbook, and export back to its layout.
- Validation-study tracking for the hub and for both widgets.

### 1.2 Out of scope (v1.0)

- New image-analysis algorithms, and bead-by-bead or segment-by-segment
  review (these stay in the widgets' napari interfaces).
- Automatic release of an instrument, automatic re-baselining, and automatic
  failure of an instrument on a statistical limit alone.
- Reading gauges or desiccant colour from photos (the protocol asks for
  manual verification until such a method is validated).
- Direct control of microscopes, or direct connection to the PM400 meter
  (hardware connection not yet verified).
- Billing, booking, and user training records.
- Email, Teams, or Slack notifications (needs IT; candidate for v1.1).

---

## 2. Stakeholders and user needs

### 2.1 Stakeholders

| Role | Interest |
|---|---|
| **Facility manager** | Runs the programme within 240 staff minutes a week; reviews results; decides on limits, holds, and releases |
| **Operator** (staff or volunteer) | Knows what to do today, records it once at the microscope, moves on |
| **Reviewer / QA** | Attributable, complete records; can follow any result back to its raw data |
| **Service engineer** (external) | Before and after evidence around a visit |
| **Microscope user** | Whether an instrument or mode is fit for use today |
| **IT administrator** | Simple deployment, backups that restore, controlled access |
| **Developer** | Clear interfaces to both widgets; changes that do not break records |

### 2.2 User needs

Every requirement in §3 traces to at least one need, and every need to at
least one validation study ([VV_PLAN §4](VV_PLAN.md#4-validation-studies)).

| ID | User need | Source |
|---|---|---|
| UN-01 | See **what QA work is due**, on which instrument, with which procedure, and keep the week inside the 240-minute cap. | Facility manager, operator |
| UN-02 | **Record a check once, at the instrument**, quickly, with readings, photos, and notes in the right place. | Operator |
| UN-03 | Get **bead and microtubule results into the record without retyping**, with the widgets remaining the source of truth. | Facility manager, operator |
| UN-04 | **See drift early**: every metric trended per configuration, against its own baseline and approved limits. | Facility manager |
| UN-05 | Trust that limits and baselines are **deliberate and approved**, and that invalid or insufficient data never count as a pass or a failure. | Facility manager, reviewer |
| UN-06 | Take a problem from **warning to documented release**: hold, investigate, correct, repeat, release. | Facility manager, engineer |
| UN-07 | **Prepare for and close out service visits**: due dates, evidence before and after, engineer report, release. | Facility manager, engineer |
| UN-08 | Know the **identity and status of every asset and reference material**: objectives, profiles, bead and slide lots, meters, calibration due dates. | Facility manager, operator |
| UN-09 | **Follow any result back** to its task, raw file, settings, software version, reference lot, and reviewer, and find any record later. | Reviewer |
| UN-10 | Keep records that are **attributable, never overwritten, and reviewable**, consistent with the GLP conformance of both widgets. | Reviewer |
| UN-11 | Know that data are **stored safely** and can be restored. | IT administrator, facility manager |
| UN-12 | **Move from the workbook without losing or double-entering data**, and be able to go back to it. | Facility manager |
| UN-13 | See at a glance **which instruments and modes are fit for use**, restricted, or on hold. | Microscope user, operator |
| UN-14 | **Report** programme status, trends, and time spent to management, users, and auditors. | Facility manager |
| UN-15 | **Track the validation** of the methods and of the tool itself, so it is clear which results may support decisions. | Facility manager, reviewer |
| UN-16 | Run the tool with **little maintenance**, without disturbing acquisition, and with access limited to the right people. | IT administrator |

---

## 3. Requirements

Priority: **M** must, **S** should, **C** could (v1.0). *MS* is the milestone
(§6) at which the requirement is verified. "Append-only" means that
corrections add a revision and the original stays readable.

### 3.1 Assets and reference materials (AST)

| ID | Requirement | Pri | MS | Needs |
|---|---|---|---|---|
| AST-01 | The system shall hold a register of assets (ID, name, tier A–D, platform focus, monthly use hours, active or dormant), including non-microscope assets such as the Mai Tai laser and the facility itself. | M | M1 | UN-08 |
| AST-02 | The system shall map each asset and objective to its PSFWidget and MicrotubuleWidget instrument and objective IDs, and shall refuse to file a result whose ID has no mapping. | M | M2 | UN-03, UN-08 |
| AST-03 | The system shall hold objectives, channels, and modes per asset, with the primary objective and channel used for the sensitivity check. | M | M1 | UN-08, UN-04 |
| AST-04 | The system shall hold a register of reference materials and meters (type, vendor, lot or serial, dates, calibration or expiry due, status) and link each measurement to the item used. | M | M1 | UN-08, UN-09 |
| AST-05 | The system shall warn when a measurement uses an expired, retired, or pending reference or meter, and shall mark the record accordingly. | M | M1 | UN-08, UN-05 |
| AST-06 | The system shall let an asset be marked provisional and later merged with another, keeping both histories (the Axioplan / THC question). | S | M1 | UN-08 |
| AST-07 | The system shall list assets with no recorded use for more than 30 days and require a return-to-service check before they are shown as fit for use. | S | M3 | UN-13, UN-08 |

### 3.2 Schedule and workload (SCH)

| ID | Requirement | Pri | MS | Needs |
|---|---|---|---|---|
| SCH-01 | The system shall import the 337 tasks of the workbook schedule, keeping task IDs unchanged. | M | M1 | UN-01, UN-12 |
| SCH-02 | The system shall show tasks due today, this week, and overdue, filtered by asset, test, and operator, each with its procedure, planned minutes, and expected records. | M | M1 | UN-01 |
| SCH-03 | The system shall let one task cover several tests (e.g. a monthly check that includes the sensitivity check) and shall list the record each test still needs. | M | M1 | UN-01, UN-02 |
| SCH-04 | A task shall be marked Done only when each expected record is present or has a stated reason for its absence. | M | M1 | UN-02, UN-10 |
| SCH-05 | The system shall let a task be rescheduled, deferred, or cancelled with a reason, keeping its ID and original due date. | M | M1 | UN-01, UN-10 |
| SCH-06 | The system shall show planned, actual, and reserve minutes per week against the cap (240 by default), and warn before a change takes a week over it. | M | M1 | UN-01 |
| SCH-07 | The system shall generate a schedule for a new period from tier and cadence rules, for review and approval before use. | M | M3 | UN-01 |
| SCH-08 | The system shall report cadence coverage per asset and test: last done, next due, and gaps longer than the required interval. | S | M3 | UN-01, UN-14 |
| SCH-09 | When a service visit date changes, the system shall propose moving the linked before and after checks with it. | S | M3 | UN-07, UN-01 |

### 3.3 Data collection (COL)

| ID | Requirement | Pri | MS | Needs |
|---|---|---|---|---|
| COL-01 | The system shall provide a guided form per test type (sensitivity, PSF, BPAE pair, power, grid, objective, gas and desiccant, live-cell and cooling, CO₂, maintenance, service), with only the fields that test needs. | M | M1 | UN-02 |
| COL-02 | Forms shall prefill asset, objective, reference lot, meter, and geometry from the task and the last approved setup, and show them for confirmation. | M | M1 | UN-02 |
| COL-03 | Forms shall check units, plausible ranges, and required fields on entry, and accept an out-of-range value only with a comment. | M | M1 | UN-02, UN-05 |
| COL-04 | The system shall accept photos from a phone or tablet camera and from files, store them with SHA-256, and show the reference photo beside the new one. | M | M1 | UN-02, UN-09 |
| COL-05 | The system shall register raw microscope files **in place** on shared storage by path, size, and SHA-256, without uploading them through the browser. | M | M2 | UN-09, UN-02 |
| COL-06 | The system shall record actual minutes per task with an optional start/stop timer. | M | M1 | UN-01, UN-14 |
| COL-07 | A repeat measurement shall link to the original with a reason; the original shall stay visible. | M | M1 | UN-10, UN-06 |
| COL-08 | The CO₂ form shall record setpoint, readback, independent reference value, reference ID and calibration due, temperature, and compute the as-found error in percentage points. | M | M1 | UN-02, UN-08 |
| COL-09 | An unsubmitted form shall survive a page reload or lost connection as a draft of that operator. | S | M4 | UN-02 |

### 3.4 Analysis and widget integration (ANA)

| ID | Requirement | Pri | MS | Needs |
|---|---|---|---|---|
| ANA-01 | The system shall read PSFWidget and MicrotubuleWidget results **read-only** from the verified database backups that each acquisition PC writes to shared storage, checking their recorded SHA-256. | M | M2 | UN-03, UN-11 |
| ANA-02 | Imported results shall keep the widget's session UUID, file hash, software version, profile hash, settings, accepted and rejected counts, status, and warnings; importing the same backup again shall add nothing. | M | M2 | UN-03, UN-09 |
| ANA-03 | The system shall never change a widget value; hub values shall be equal to the widget's stored values, with units shown. | M | M2 | UN-03, UN-05 |
| ANA-04 | The system shall propose the task each imported session belongs to (asset, date, test) and let the operator confirm or change it; unmatched sessions shall be listed. | M | M2 | UN-03, UN-01 |
| ANA-05 | The system shall start a PSFWidget or MicrotubuleWidget analysis of a registered file as a background job through their command lines, with the approved profile, and show its progress, log, and exit status. | S | M2 | UN-03 |
| ANA-06 | The system shall index the sensitivity check (median integrated bead intensity, CV, background) from PSFWidget sessions and shall not trend together results that differ in objective, channel, acquisition settings, bead lot, or metric type. | M | M2 | UN-04, UN-05 |
| ANA-07 | The system shall show paired SR and non-SR results with their ratios, each labelled with its definition and direction (workbook: SR / non-SR; MicrotubuleWidget improvement factor: confocal / SR). | M | M2 | UN-04, UN-05 |
| ANA-08 | Every metric shall have a versioned definition (name, unit, formula, source tool, caveats); a changed definition shall start a new series. | M | M2 | UN-05, UN-09 |
| ANA-09 | The system shall compute derived values of hub-recorded measurements (power relative to baseline, grid scale error by axis, CO₂ error) from the stored readings, and store the formula version. | M | M3 | UN-04 |
| ANA-10 | The system shall show when each acquisition PC last delivered results, the widgets' `STATUS.json` state, and flag a PC that is late. | S | M2 | UN-03, UN-16 |
| ANA-11 | The system shall link to the widget report (HTML or PDF) of each session, and show the hash check of a signed report. | S | M2 | UN-09, UN-14 |

### 3.5 Baselines and control (CTL)

| ID | Requirement | Pri | MS | Needs |
|---|---|---|---|---|
| CTL-01 | The system shall show a Levey-Jennings chart per metric and configuration (asset, objective, mode, channel, preset, reference lot), with mean, ±1/2/3 SD, approved specification limits, and events. | M | M3 | UN-04 |
| CTL-02 | For widget metrics the system shall show the control state evaluated by the widgets' engine; for hub-recorded metrics it shall use the same PSFWidget engine and Westgard rules. | M | M3 | UN-04, UN-05 |
| CTL-03 | The system shall create a baseline from selected independent sessions (20 by default), record exclusions with reasons, and keep it **Provisional** until a named approver freezes it. | M | M3 | UN-05 |
| CTL-04 | Statistical limits and specification limits shall be separate; specification limits shall need an approver, a source, and an effective date, and none shall ship by default. | M | M3 | UN-05 |
| CTL-05 | Re-baselining shall need a documented reason and a bridging record, and shall keep the earlier baseline. | M | M3 | UN-05, UN-10 |
| CTL-06 | Every result shall carry one assessment: Baseline, Pass, Warning, Fail, Invalid, or Pending. Missing, insufficient, or unapproved-limit data shall be Baseline, Invalid, or Pending, never Pass or Fail. | M | M3 | UN-05, UN-13 |
| CTL-07 | Results of a method that is not yet qualified shall be labelled "not for release decisions" wherever they appear. | M | M3 | UN-05, UN-15 |

### 3.6 Review, deviations, and release (DEV)

| ID | Requirement | Pri | MS | Needs |
|---|---|---|---|---|
| DEV-01 | The system shall keep a deviation register with the fields of the workbook sheet, linked to the task, results, and asset or mode concerned. | M | M1 | UN-06 |
| DEV-02 | A Warning or Fail shall create an entry in the review queue; the reviewer shall close it with a reason or open a deviation from it. | M | M3 | UN-06, UN-04 |
| DEV-03 | A deviation shall follow defined states (Open, Hold, Restricted, Monitoring, Released, Closed) with permitted transitions only. | M | M3 | UN-06 |
| DEV-04 | Release from Hold or Restricted shall need linked repeat evidence, the requalification criterion, and an electronic signature by an authorised person; the system shall never release on its own. | M | M3 | UN-06, UN-10 |
| DEV-05 | A hold or restriction shall apply to an asset or to a single mode, and shall show at once on the status board. | M | M3 | UN-13, UN-06 |
| DEV-06 | The weekly review shall list new results, alerts, overdue tasks, open deviations, and missing links on one page, and record that the review was done. | M | M3 | UN-04, UN-06 |
| DEV-07 | The status board shall show each instrument and mode as fit for use, restricted, on hold, or check due, with date and reason, in a read-only view for users. | M | M3 | UN-13 |

### 3.7 Service and maintenance (SVC)

| ID | Requirement | Pri | MS | Needs |
|---|---|---|---|---|
| SVC-01 | The system shall keep the manufacturer maintenance register (last visit and its confidence, next due, coverage, booking status, contract) and show overdue and unconfirmed items. | M | M1 | UN-07 |
| SVC-02 | The next due date shall be computed from the actual visit date and the asset's interval; inferred dates shall be shown as inferred. | M | M1 | UN-07 |
| SVC-03 | A visit shall link before-service evidence, engineer report, changes and parts, after-service evidence, and the release decision; missing parts shall be listed. | M | M3 | UN-07, UN-06 |
| SVC-04 | The system shall show before and after results side by side per configuration against the last approved baseline. | M | M3 | UN-07, UN-04 |
| SVC-05 | A completed visit shall add an event to the affected charts and require an assessment of bridging or requalification; it shall not reset baselines or release the asset. | M | M3 | UN-07, UN-05 |

### 3.8 Validation tracking (STU)

| ID | Requirement | Pri | MS | Needs |
|---|---|---|---|---|
| STU-01 | The system shall track validation studies of PSFWidget, MicrotubuleWidget, and the hub (protocol version, status, owner, evidence, approval), with IDs qualified by tool because both widgets use VAL-01 onward. | M | M3 | UN-15 |
| STU-02 | The system shall hold the qualification status per method, configuration, and software version, set by signed approval only; it drives CTL-07. | M | M3 | UN-15, UN-05 |
| STU-03 | A change of widget version, profile, or reference lot shall flag the affected qualifications for assessment. | S | M3 | UN-15, UN-09 |

### 3.9 Records, storage, and security (REC)

| ID | Requirement | Pri | MS | Needs |
|---|---|---|---|---|
| REC-01 | Records shall be append-only, enforced in the database; a correction shall add a revision with a reason, and the history shall be viewable. | M | M1 | UN-10 |
| REC-02 | Every record, revision, and signature shall carry the signed-in person (or service account) and a UTC time stamp from the server. | M | M1 | UN-10 |
| REC-03 | An electronic signature shall state its meaning, be tied to the record's content hash, need fresh confirmation of identity, and become visibly invalid if the record is revised. | M | M3 | UN-10, UN-06 |
| REC-04 | An audit trail of all changes, sign-ins, exports, and configuration changes shall be viewable and exportable for a period. | M | M1 | UN-10, UN-14 |
| REC-05 | From any result, the system shall show the chain task → raw file → analysis → review → deviation → release, and list broken links. | M | M3 | UN-09 |
| REC-06 | The system shall search and filter records by asset, date, test, lot, person, status, and ID. | M | M2 | UN-09 |
| REC-07 | The database shall be on the server's local disk, never on a network share; evidence files shall be on controlled shared storage under names derived from their hash. | M | M1 | UN-11 |
| REC-08 | The system shall back up the database and evidence manifest daily to separate storage, verify each backup, apply a retention setting, and show the age of the last good backup. | M | M1 | UN-11 |
| REC-09 | A scheduled check shall re-hash stored evidence and registered raw files, and report missing or changed ones. | S | M4 | UN-11, UN-09 |
| REC-10 | Schema upgrades shall be versioned, back up first, and refuse to open a database newer than the software. | M | M1 | UN-11, UN-16 |
| REC-11 | The system shall require sign-in through the institution's identity provider and enforce the roles Viewer, Operator, Reviewer, Approver, and Administrator on the server side for every action. | M | M4 | UN-16, UN-10 |
| REC-12 | The person who made a record shall not be the only one to review it; where staffing prevents this, the exception shall be recorded. | S | M3 | UN-10 |

### 3.10 Migration, reporting, and export (REP)

| ID | Requirement | Pri | MS | Needs |
|---|---|---|---|---|
| REP-01 | The system shall import every sheet of workbook v0.3 with a dry run, a report of accepted, changed, and refused rows, and a reconciliation of counts per sheet; importing again shall not duplicate rows. | M | M1 | UN-12 |
| REP-02 | The system shall export all records to an XLSX file in the workbook's sheet and column layout. | M | M1 | UN-12, UN-14 |
| REP-03 | The system shall compare two workbooks, or a workbook with the hub, and list differences by task ID. | M | M4 | UN-12 |
| REP-04 | The system shall produce a weekly summary, a monthly programme report, an instrument history, and a service visit report as HTML and PDF, with provenance and status. | M | M4 | UN-14 |
| REP-05 | Any table shall be exportable as CSV, and charts as PNG with their configuration and limits stated. | S | M4 | UN-14 |
| REP-06 | An issued report shall never be overwritten; a re-issue shall get a new revision that names the one it replaces. | M | M4 | UN-10, UN-14 |
| REP-07 | The monthly report shall compare planned with actual minutes by test type, to correct the time estimates. | S | M4 | UN-14, UN-01 |

### 3.11 Non-functional requirements (NFR)

Numbers marked † are proposals to be approved at M0.

| ID | Requirement | Pri | MS | Needs |
|---|---|---|---|---|
| NFR-01 | **Entry time:** a trained operator shall record a routine inspection in 2 minutes or less† (median), photo included. | M | M4 | UN-02 |
| NFR-02 | **Phone and tablet use:** the forms for inspections and photos shall work on a phone browser over HTTPS. | M | M4 | UN-02 |
| NFR-03 | **Response:** with 5 years of data, pages shall load in 3 seconds or less† (95th percentile) with 5 people signed in†. | S | M4 | UN-02, UN-16 |
| NFR-04 | **Concurrency:** two people editing the same record shall not lose data; the second shall be told of the newer revision. | M | M1 | UN-10, UN-11 |
| NFR-05 | **Isolation:** analysis, import, and backup jobs shall run in a worker process, so that a page reload or a failed job does not affect the application or acquisition PCs. | M | M2 | UN-16 |
| NFR-06 | **Failure handling:** a corrupt backup, unreachable share, or failed analysis shall be reported with its cause, shall not stop other jobs, and shall never appear as a pass. | M | M2 | UN-05, UN-16 |
| NFR-07 | **Recovery:** after loss of the server, records shall be restorable to at most 24 hours before the loss†, within one working day†. | M | M4 | UN-11 |
| NFR-08 | **Configuration:** assets, cadences, forms, metrics, and roles shall be data or versioned files, changeable without code changes; the version in force shall be recorded with each result. | M | M1 | UN-16, UN-09 |
| NFR-09 | **Compatibility:** the hub shall declare the supported PSFWidget and MicrotubuleWidget versions and database schema versions, and refuse others with a clear message. | M | M2 | UN-03, UN-16 |
| NFR-10 | **Installation check:** a `selftest` command shall exercise database, storage, widgets, and backup on synthetic data, and write an IQ/OQ record. | M | M4 | UN-15, UN-16 |
| NFR-11 | **Maintainability:** business rules shall be in a package with no Streamlit import, typed, with at least 85% line coverage. | S | M1 | UN-16 |
| NFR-12 | **Licensing:** dependencies shall be compatible with the repository's licence. | M | M0 | UN-16 |
| NFR-13 | **Accessibility:** status shall never be shown by colour alone. | S | M3 | UN-13 |

---

## 4. Architecture

### 4.1 Overview

```
 ACQUISITION PCs (each: microscope software + widgets)      SHARED STORAGE
 ┌──────────────────────────────────────────┐   files     ┌───────────────────────────┐
 │ PSFWidget      local SQLite, napari GUI  │ ──────────► │ raw images                │
 │ MicrotubuleWidget  local SQLite, napari  │   backups,  │ widget backups (.sha256)  │
 └──────────────────────────────────────────┘   reports   │ widget reports, STATUS    │
                                                          │ evidence photos           │
 PHONE / TABLET / PC browser                              │ hub backups (or separate) │
        │ HTTPS                                           └─────────▲─────────────────┘
        ▼                                                           │ read-only for images
 HUB SERVER                                                         │ and widget outputs
 ┌──────────────────────────────────────────────────────────────────┴───────┐
 │ Streamlit pages ─► services (ibifqa, no Streamlit) ─► SQLite, local disk │
 │                          ▲                                   ▲           │
 │                          └── worker process: import, analysis, backup ───┤
 └──────────────────────────────────────────────────────────────────────────┘
```

The widgets already require a **local** database on each acquisition PC and
allow only reports, status files, and backups on network folders (PSFWidget
and MicrotubuleWidget NFR-11/NFR-12). The hub therefore reads those backups
and does not open live widget databases.

### 4.2 Components

| Component | Content |
|---|---|
| `ibifqa.model` | Record types, states, permitted transitions, metric definitions |
| `ibifqa.store` | SQLite schema, append-only triggers, revisions, migrations, backup |
| `ibifqa.services` | Schedule, collection, baselines, deviations, service, signatures; every permission check |
| `ibifqa.adapters` | PSFWidget, MicrotubuleWidget (backup reader, command-line runner), workbook import and export |
| `ibifqa.worker` | Job queue in the database, scheduled jobs |
| `ibifqa.reports` | HTML, PDF, and XLSX output, built on PSFWidget's report blocks |
| `ibifqa.app` | Streamlit pages only: input, display, and calls to services |

### 4.3 Pages

| Page | Main users | Content |
|---|---|---|
| **Today** | Operator | Due and overdue tasks, week budget, start a task |
| **Record** | Operator | Guided form for the task, photo, reference photo, timer |
| **Results inbox** | Operator, reviewer | New widget sessions, proposed task match, late PCs |
| **Trends** | Manager | Levey-Jennings charts, baselines, events |
| **Weekly review** | Reviewer | Queue, missing evidence, sign the review |
| **Deviations** | Manager | Register, state changes, release |
| **Service** | Manager | Due dates, visits, before and after comparison |
| **Status board** | Everyone | Fit for use per instrument and mode |
| **Registers** | Manager | Assets, objectives, materials, metrics, studies |
| **Reports and data** | Manager, QA | Reports, search, export, audit trail |
| **Administration** | IT | Roles, jobs, backups, versions, import |

### 4.4 Data model (main records)

| Record | Key links | Workbook sheet replaced |
|---|---|---|
| Asset, Objective, Mode, AssetAlias | widget instrument and objective IDs | Instruments |
| TestType, CadenceRule | expected records per test | QA matrix |
| Task, TaskTest | asset, period, original and current due date | Schedule, Weekly budget |
| Observation (reading, unit, meter, geometry) | task, material | Measurements, Inspections |
| RawFile, Evidence | path, size, SHA-256 | URI columns |
| WidgetSession, WidgetMetric, PairResult | session UUID, file hash, versions | PSF index, Intensity, BPAE pairs |
| MetricDefinition | version, formula, source tool | Metric definitions |
| Baseline, SpecLimit | configuration, sessions, approval | Baselines |
| ReviewItem, Deviation, Transition | results, tasks, holds | Deviations |
| ServicePlan, ServiceVisit | before and after evidence | Manufacturer PM |
| Material | lot, calibration due | Materials |
| Study, Qualification | tool, version, evidence | Validation |
| Revision, Signature, AuditEntry, Job | any record | (new) |

### 4.5 Technology baseline

Python 3.12 or later (required by both widgets), Streamlit (1.69 is current
on PyPI and needs Python 3.11 or later; Apache-2.0), SQLite in WAL mode,
openpyxl for the workbook, Plotly or Altair for charts (decided in M1), and
the pytest, ruff, and mypy setup of the two widgets.

---

## 5. Work breakdown

| ID | Work package | Main content | Milestone |
|---|---|---|---|
| WP0 | Foundation | Package layout, CI (lint, types, tests, trace check), licence, synthetic programme data, page mock-ups with the facility | M0–M1 |
| WP1 | Store and records | Schema, append-only triggers, revisions, audit, backup, migrations | M1 |
| WP2 | Workbook adapter | Import with dry run and reconciliation, export, later comparison | M1, M4 |
| WP3 | Schedule and forms | Today, Record, registers, budget, photos | M1 |
| WP4 | Widget adapters and worker | Backup readers, ID mapping, task matching, analysis jobs, inbox | M2 |
| WP5 | Control and decisions | Charts, baselines, limits, review queue, deviations, holds, signatures | M3 |
| WP6 | Service and studies | Visits, before and after comparison, qualification status, schedule generator | M3 |
| WP7 | Reports and deployment | Reports, sign-in and roles, server install, self-test, integrity check, manuals | M4 |
| WP8 | Validation | Parallel run and studies HV-01 to HV-10 | M5–M6 |

---

## 6. Milestones

Windows follow the 26-week programme calendar (week 1 starts 7 December
2026). They are set by facility reviews, service visits, and the study
windows already in the schedule, and are proposals until M0 is signed.

| Milestone | Target | Content | Exit evidence |
|---|---|---|---|
| **M0 Plan baseline** | 8 Jan 2027 (week 5) | Needs, requirements, V&V plan, answers to the "before M1" questions in §8, page mock-ups reviewed | Plan approved by the facility manager; trace check passes; licence chosen |
| **M1 Records core** | 22 Jan 2027 (week 7) | Workbook import and export, Today, Record, registers, deviation and service registers, audit, backup | All 337 tasks and every sheet reconciled (HV-01 part 1); restore on a second machine works; one real week entered as a trial |
| **M2 Widget integration** | 5 Feb 2027 (week 9) | Results inbox, both widget adapters, analysis jobs, search | Real backup from at least one acquisition PC imported; hub values equal widget values; a corrupt backup is refused |
| **M3 Control and decisions** | 5 Mar 2027 (week 13) | Charts, baselines, limits, weekly review, deviations, release, service visits, status board, schedule generator | Fault scenarios run from warning to signed release; February Zeiss visit entered as a worked example, if it took place |
| **M4 Ready for parallel run** | 26 Mar 2027 (week 16) | Sign-in and roles, reports, workbook comparison, self-test, server install, manuals | IQ/OQ record signed; restore drill passed; HV protocols approved; no open Critical or Major anomaly |
| **M5 Parallel run** | 29 Mar to 23 Apr 2027 (weeks 17–20) | Hub and workbook side by side for 4 weeks, next to the PSFWidget parallel run already planned for these weeks | HV-03 report: every difference explained |
| **M6 Validated v1.0** | 21 May 2027 (week 24) | Remaining studies, V&V summary, release, cut-over | V&V summary signed; hub becomes the record; workbook frozen read-only |
| **M7 Next cycle** | 4 Jun 2027 (week 26) | Schedule from 7 June 2027 generated, approved, and loaded | Approved schedule in the hub (HV-10) |

**Until M6 the workbook and the existing QC stay the official record.** If a
gate slips, the programme continues in the workbook and nothing is lost,
because the hub can export to the workbook layout at any time.

Identity, roles, and signatures are part of the design from M1. M1 to M3 run
on trial data with a test sign-in; the institution's sign-in is connected and
verified at M4 (REC-11), before any record counts.

### 6.1 Staff time

The schedule plans 5,902 of the 6,240 available minutes, which leaves 338
minutes for all 26 weeks (13 a week on average) and none in weeks 2, 5, 13,
and 25. Weeks 17–20 have 118 minutes in reserve.

Consequences for this plan:

- Typing records twice during the parallel run is not affordable. In M5 each
  record is entered **once**: in the workbook for two weeks, then in the hub
  for two weeks, with import and export filling the other side (HV-03).
- Reviews, user sessions, and sign-offs for this project need time **outside**
  the 240-minute budget, or tasks must be deferred (question 9).

---

## 7. Decisions

| ID | Decision | Rationale | Status |
|---|---|---|---|
| D-01 | **The hub orchestrates; the widgets measure.** No measurement code is copied. | One validated implementation per metric; keeps the protocol's rule that PSFWidget is authoritative. | Proposed |
| D-02 | **Read widget backups from shared storage**, not live databases. | The widgets forbid databases on shares; backups are already checksum-verified. Results are at most one backup interval old; a shorter interval is a widget setting. | Proposed |
| D-03 | **One server, one hub database** (SQLite, local disk, WAL). | Few users and low write rates; same technology as the widgets; simple backup. The store is behind one interface, so PostgreSQL is possible if NFR-03 or NFR-04 fails. | Proposed |
| D-04 | **Rules live outside Streamlit**, and long jobs in a worker. | Streamlit reruns a page on each interaction, so logic in pages is hard to test and long work is fragile. | Proposed |
| D-05 | **Raw images are registered in place.** | Stacks are too large for browser upload, and moving originals weakens traceability. | Proposed |
| D-06 | **Workbook compatibility is a requirement until cut-over.** | Gives a fallback, makes the parallel run affordable, and avoids lock-in. | Proposed |
| D-07 | **People decide.** The hub proposes status; holds, limits, baselines, qualification, and release need a named person. | Operating protocol §4, §6, and §9. | Proposed |
| D-08 | **Analysis jobs call the widgets' command lines** in a pinned environment. | Same code path as unattended runs; a crash stays outside the hub. | Proposed |

---

## 8. Open questions for the facility

**Before M1**

1. **Which workbook is live?** The attached copy has all 337 tasks as
   "Planned" and empty record sheets, although 30 tasks were due before 22
   December. Is there a filled-in copy to import?
2. **Where will the hub run?** A facility server or virtual machine, Windows
   or Linux, with IT support, HTTPS, and a daily backup target?
3. **Is institutional sign-in (OpenID Connect) available** for the hub? If
   not, what does IT accept for M4?
4. **Who holds which role?** In particular, who may approve limits and
   release instruments, and who reviews when the manager made the record?
5. **Licence:** MIT as for both widgets, or internal only (this repository is
   private, the widgets are public)?

**Before M2**

6. **Is PSFWidget or MicrotubuleWidget running on any acquisition PC now**,
   and may its backups go to a share the hub can read? Which PC is first?
7. **Exact IDs:** objective IDs, and which widget instrument ID each asset
   uses. Is the Axioplan the same instrument as the Zeiss THC widefield? On
   which microscope is the Mai Tai?
8. **File formats** from the ImageXpress, Olympus TIRF, and widefield systems:
   the widgets read ND2, LIF, CZI, and TIFF only.

**Before M3**

9. **Staff time:** how many hours outside the weekly 240 minutes are
   available for review and validation (§6.1)?
10. **SNR and SBR definitions** for BPAE: adopt MicrotubuleWidget's, or have
    the workbook's added to it ([source review](SOURCE_REVIEW.md) F-05)?
11. **Limits:** which specification limits exist today (power, CO₂, grid,
    temperature), and from which source?
12. **Retention:** how long are records and raw images kept, and by whose
    policy?

---

## 9. Risks

Each risk is controlled by requirements that are verified like any other. L
and I are likelihood and impact (H, M, L).

| ID | Risk | L | I | Controls |
|---|---|---|---|---|
| RK-01 | A wrong or unqualified result is taken as a pass, and a faulty instrument stays in use | M | H | ANA-03, CTL-06, CTL-07, STU-02, NFR-06 |
| RK-02 | Results are filed under the wrong instrument, objective, or task | M | H | AST-02, ANA-04, COL-02, REC-05 |
| RK-03 | Unlike results are trended together (lot, preset, metric definition), hiding or faking drift | M | H | ANA-06, ANA-07, ANA-08, CTL-01 |
| RK-04 | Drift is hidden by re-baselining or by discarding failed results | L | H | CTL-05, COL-07, REC-01, SVC-05 |
| RK-05 | Records are lost or corrupted | L | H | REC-07, REC-08, REC-09, REC-10, NFR-07 |
| RK-06 | Rows are lost or changed when the workbook is imported | M | H | REP-01, REP-02, REP-03 |
| RK-07 | Entry takes longer than in the workbook, so staff stop using the hub | M | H | COL-01, COL-02, NFR-01, NFR-02, SCH-06 |
| RK-08 | A widget update changes metrics or its database schema | H | M | NFR-09, ANA-08, STU-03 |
| RK-09 | An acquisition PC stops delivering results unnoticed | M | M | ANA-10, NFR-06 |
| RK-10 | Someone without authority approves or releases | L | H | REC-03, REC-11, DEV-04, REC-12 |
| RK-11 | An instrument is released after service without evidence | M | H | SVC-03, SVC-05, DEV-04 |
| RK-12 | An expired calibration or reference makes measurements worthless | M | M | AST-04, AST-05 |

Project risks:

| Risk | Response |
|---|---|
| Neither widget has been released or validated; MicrotubuleWidget pins PSFWidget to one commit | The hub pins both to exact commits, moves to releases when they exist, and labels unqualified results (CTL-07) |
| No server or sign-in in time for M4 | Decide at M0; M1–M3 can be shown on a workstation with trial data |
| Facility time is taken by service visits and widget validation | Milestones have no penalty for slipping; the workbook remains valid until M6 |
| Scope grows towards a general laboratory system | §1.2; changes go through the requirements table |
