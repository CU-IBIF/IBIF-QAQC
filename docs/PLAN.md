# IBIF QA Hub: Project Plan

**Status:** Draft v0.7, for facility review (v0.7: less to record, image files named and filed, objectives read from photos instead of labels; v0.6: M1 in progress, how a change is saved in §4.1; v0.5: one label per objective; v0.4: photos as PNG or TIFF, training only offline, photo inbox started; v0.3: photos by e-mail with identification, director as second approver, folders set at runtime; earlier answers in §8.1)
**Date:** 2026-12-22
**Working name:** IBIF QA Hub ("the hub"); Python package `ibifqa`
**Companion documents:** [V&V Plan](VV_PLAN.md) · [Source review](SOURCE_REVIEW.md) · [Trace matrices](TRACE_MATRICES.md) (generated) · [traceability.csv](traceability.csv) (generated)

---

## 1. Purpose and scope

The IBIF / AVT QA/QC programme runs on a written protocol, a 16-sheet Excel
workbook, and three analysis tools: PSFWidget (beads), MicrotubuleWidget
(BPAE cells), and PowerWidget (laser power, at an early stage). The workbook
holds the schedule and every record; the widgets hold their own databases.
People carry results from one to the other by hand.

The hub is a Streamlit application that connects these parts. It runs on each
person's own computer, with no server, and all copies share one data folder on
the network drive, as the
[Reservation Reporting Database](https://github.com/CU-IBIF/ReservationReportingDatabase)
(`rrdb`) does. It is built to:

- **Collect:** show what is due, and record each task with its readings,
  photos, and links to raw images.
- **Analyse:** bring in the widgets' results, start their analyses, and chart every other measurement against approved limits.
- **Store:** keep one attributable, append-only, backed-up record that links
  task → raw data → result → review → deviation → release.

The hub **does not measure images itself**. PSFWidget stays authoritative for
PSF and bead brightness, MicrotubuleWidget for microtubule widths, and
PowerWidget for laser power.

### 1.1 In scope (v1.0)

- The 10 instruments, the Mai Tai laser, and the facility-level checks of the
  operating protocol v0.3 (7 December 2026 to 6 June 2027), and generating
  the schedule of the next cycle.
- Every record type of workbook v0.3.
- Import from the workbook, and export back to its layout.
- Validation-study tracking for the hub and the widgets.

### 1.2 Out of scope (v1.0)

- New image-analysis algorithms, and bead-by-bead or segment-by-segment
  review (these stay in the widgets' napari interfaces).
- Automatic release of an instrument, automatic re-baselining, and automatic
  failure of an instrument on a statistical limit alone.
- Reading gauges or desiccant colour from photos (the protocol asks for
  manual verification until such a method is validated). Identifying *what* a
  photo shows is in scope (COL-11 to COL-13).
- Direct control of microscopes or of the PM400 meter (PowerWidget reads the
  files the meter software exports).
- A hosted web server, access over HTTP from other devices, and phone or
  tablet browsers.
- User accounts with sign-in. The design leaves room for them (D-10).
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
| **Tool administrator** (facility staff; IT for the share) | Simple installation and upgrades, backups that restore, no server to run |
| **Developer** | Clear interfaces to the widgets; changes that do not break records |

### 2.2 User needs

Every requirement in §3 traces to at least one need, and every need to at
least one validation study ([VV_PLAN §4](VV_PLAN.md#4-validation-studies)).

| ID | User need | Source |
|---|---|---|
| UN-01 | See **what QA work is due**, on which instrument, with which procedure, and keep the week inside the 240-minute cap. | Facility manager, operator |
| UN-02 | **Record a check once, at the instrument**, quickly, with readings, photos, and notes in the right place. | Operator |
| UN-03 | Get **bead, microtubule, and power results into the record without retyping**, with the widgets remaining the source of truth. | Facility manager, operator |
| UN-04 | **See drift early**: every metric trended per configuration, against its own baseline and approved limits. | Facility manager |
| UN-05 | Trust that limits and baselines are **deliberate and approved**, and that invalid or insufficient data never count as a pass or a failure. | Facility manager, reviewer |
| UN-06 | Take a problem from **warning to documented release**: hold, investigate, correct, repeat, release. | Facility manager, engineer |
| UN-07 | **Prepare for and close out service visits**: due dates, evidence before and after, engineer report, release. | Facility manager, engineer |
| UN-08 | Know the **identity and status of every asset and reference material**: objectives, profiles, bead and slide lots, meters, calibration due dates. | Facility manager, operator |
| UN-09 | **Follow any result back** to its task, raw file, settings, software version, reference lot, and reviewer, and find any record later. | Reviewer |
| UN-10 | Keep records that are **attributable, never overwritten, and reviewable**, consistent with the GLP conformance of the widgets. | Reviewer |
| UN-11 | Know that data are **stored safely** and can be restored. | Tool administrator, facility manager |
| UN-12 | **Move from the workbook without losing or double-entering data**, and be able to go back to it. | Facility manager |
| UN-13 | See at a glance **which instruments and modes are fit for use**, restricted, or on hold. | Microscope user, operator |
| UN-14 | **Report** programme status, trends, and time spent to management, users, and auditors. | Facility manager |
| UN-15 | **Track the validation** of the methods and of the tool itself, so it is clear which results may support decisions. | Facility manager, reviewer |
| UN-16 | Run the tool with **little maintenance and no server**, without disturbing acquisition, with approvals limited to the manager and the director. | Tool administrator, facility manager |
| UN-17 | **Use it from several computers at once** without overwriting each other's work, and know who is changing what. | All staff |
| UN-18 | **Analyse away from the microscopes.** Images are taken at the microscope and analysed on a separate workstation, so that QA analysis never keeps users from an instrument, and nothing gets lost between the two. | Microscope user, operator, facility manager |

---

## 3. Requirements

Priority: **M** must, **S** should, **C** could (v1.0). *MS* is the milestone
(§6) at which the requirement is verified. "Append-only" means that
corrections add a revision and the original stays readable.

### 3.1 Assets and reference materials (AST)

| ID | Requirement | Pri | MS | Needs |
|---|---|---|---|---|
| AST-01 | The system shall hold a register of assets (ID, name, tier A–D, platform focus, monthly use hours, active or dormant), including non-microscope assets such as the Mai Tai laser and the facility itself. | M | M1 | UN-08 |
| AST-02 | The system shall map each asset and objective to its instrument and objective IDs in PSFWidget, MicrotubuleWidget, and PowerWidget, and shall refuse to file a result whose ID has no mapping. | M | M2 | UN-03, UN-08 |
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
| SCH-03 | The system shall show what a task already has (image files, photos, readings), and whether it still needs any, without asking for a record per test. | M | M1 | UN-01, UN-02 |
| SCH-04 | Tasks shall be finished from one list with an outcome (Done, Problem, Deferred, Not applicable) and an optional note. Done shall need an image file, a photo, a reading, or a note where the forms file asks for evidence; Problem and Not applicable shall always need a note. | M | M1 | UN-02, UN-10 |
| SCH-05 | The system shall let a task be rescheduled or cancelled with a reason, or deferred, keeping its ID and original due date. | M | M1 | UN-01, UN-10 |
| SCH-06 | The system shall show planned, actual, and reserve minutes per week against the cap (240 by default), and warn before a change takes a week over it. | M | M1 | UN-01 |
| SCH-07 | The system shall generate a schedule from tier and cadence rules, which can be changed on a page, for a new period or in place of the open tasks of the present one, for review and approval before use. Finished tasks, repeats, service, validation, and tasks added by hand shall stay. | M | M3 | UN-01 |
| SCH-10 | Tasks shall be added by hand on a page. A service that was done but whose visit is not recorded shall be pointed out and can be made a task, which ends when the visit is recorded. | M | M4 | UN-01, UN-07 |
| SCH-11 | The programme shall be described in the hub: instruments, tests with their cadence, form, and analysis, photo points, references, and the weekly minutes, each with its history. A new data folder shall need no workbook and name no instrument, person, or date; schedule dates shall follow from the first Monday chosen, and the most minutes of a week, the time of each test, and the instruments to test can be set for each new schedule. The IBIF programme shall be an example that can be chosen, and used for a schedule imported from its workbook. | M | M4 | UN-01, UN-08, UN-16 |
| SCH-08 | The system shall report cadence coverage per asset and test: last done, next due, and gaps longer than the required interval. | S | M3 | UN-01, UN-14 |
| SCH-09 | When a service visit date changes, the system shall propose moving the linked before and after checks with it. | S | M3 | UN-07, UN-01 |

### 3.3 Data collection (COL)

| ID | Requirement | Pri | MS | Needs |
|---|---|---|---|---|
| COL-01 | The system shall provide a form only for tasks with readings (monthly power and grid, live-cell and cooling, CO₂, laser before and after service), with only the fields that task needs. | M | M1 | UN-02 |
| COL-02 | Forms shall take asset and task from the schedule, fill in the laser lines used last time, and take the reference or meter of each reading from the forms file, so that none of these is typed. | M | M1 | UN-02 |
| COL-03 | Forms shall check units, plausible ranges, and required fields on entry, and accept an out-of-range value only with a comment. | M | M1 | UN-02, UN-05 |
| COL-04 | The system shall accept photos from files and a shared photo inbox folder (photos e-mailed from a phone and saved there), store them with SHA-256, and show the reference photo beside the new one. | M | M1 | UN-02, UN-09 |
| COL-05 | The system shall record microscope files on shared storage by path, size, SHA-256, and the name they had before, without uploading or copying them. | M | M1 | UN-09, UN-02 |
| COL-06 | The system shall accept actual minutes per task as an optional entry. | M | M1 | UN-01, UN-14 |
| COL-07 | A finished task can be repeated with a reason. The repeat shall have its own ID made from the original's (`Q01-08R1`), so that its files and readings are its own; the original shall stay unchanged. | M | M1 | UN-10, UN-06 |
| COL-08 | The CO₂ form shall record setpoint, readback, independent reference value, reference ID and calibration due, temperature, and compute the as-found error in percentage points. | M | M1 | UN-02, UN-08 |
| COL-09 | A started form shall be kept as a draft on that computer through a page reload, a lost network drive, or a closed program. | M | M1 | UN-02, UN-17 |
| COL-10 | Photos shall be accepted under **any file name**, including repeated names such as `image0.jpg`, in PNG, TIFF, and JPEG; the received file shall be stored unchanged and shown by task, asset, and item, with its received name kept. | M | M1 | UN-02, UN-09 |
| COL-11 | For each photo in the inbox the system shall **suggest** the asset, item, and task, with the reason, from the text on an objective's barrel, words in the file name, and the time taken. A photo of a top face shall be matched to the barrel photo taken just after it. | M | M1 | UN-02 |
| COL-12 | A photo shall be filed only after a person confirms or corrects the suggestion; several photos can be confirmed on one page. Photos without a confident suggestion shall be listed as unidentified, never guessed. | M | M1 | UN-02, UN-09 |
| COL-13 | Text in photos shall be read by a ready-made model that comes with the program. Reading, and any later comparison or training, shall run offline on the facility's computers, and photos shall never be sent elsewhere. | M | M1 | UN-02 |
| COL-14 | The system shall warn when a photo is a duplicate of one already filed, has no time taken, or appears reduced in size, and shall leave any location stored in a photo out of pages, reports, and exports. | S | M1 | UN-02, UN-09 |
| COL-15 | The objectives of each microscope shall be listed from a photo of the barrel and one of the top face: the system reads magnification, NA, and immersion, a person checks them, and both photos become the reference. | M | M1 | UN-02, UN-08 |
| COL-16 | Image files shall be named `Task-Test-Asset-YYYYMMDD-NN-note`. From a name that starts with the task ID, the system shall propose the full name, taking test and asset from the schedule, and shall point out dates that are missing, impossible, or have day and month swapped. | M | M1 | UN-02, UN-09 |
| COL-17 | Image files shall be renamed and moved to one folder per visit only after a person has seen the new names. The content shall not change, no file shall be overwritten, and either all chosen files are filed or none. | M | M1 | UN-09, UN-11 |

### 3.4 Analysis and widget integration (ANA)

| ID | Requirement | Pri | MS | Needs |
|---|---|---|---|---|
| ANA-01 | The system shall read PSFWidget and MicrotubuleWidget results **read-only** from the verified database backups that each analysis workstation writes to shared storage, checking their recorded SHA-256. | M | M2 | UN-03, UN-11 |
| ANA-02 | Imported results shall keep the widget's session UUID, file hash, software version, profile hash, settings, accepted and rejected counts, status, and warnings; importing the same backup again shall add nothing. | M | M2 | UN-03, UN-09 |
| ANA-03 | The system shall never change a widget value; hub values shall be equal to the widget's stored values, with units shown. | M | M2 | UN-03, UN-05 |
| ANA-04 | The system shall propose the task each imported session belongs to (asset, date, test) and let the operator confirm or change it; unmatched sessions shall be listed. | M | M2 | UN-03, UN-01 |
| ANA-05 | The system shall start PSFWidget or MicrotubuleWidget on the analysis workstation as a background job, through the widget's command line and its automation configuration, so that it works on all new filed images, and show whether it runs, its log, and how it ended. | S | M3 | UN-03, UN-18 |
| ANA-06 | The system shall index the sensitivity check (median integrated bead intensity, CV, background) from PSFWidget sessions and shall not trend together results that differ in objective, channel, acquisition settings, bead lot, or metric type. | M | M2 | UN-04, UN-05 |
| ANA-07 | The system shall show paired SR and non-SR results with their ratios, each labelled with its definition and direction (workbook: SR / non-SR; MicrotubuleWidget improvement factor: confocal / SR). | M | M2 | UN-04, UN-05 |
| ANA-08 | Every metric shall have a versioned definition (name, unit, formula, source tool, caveats); a changed definition shall start a new series. | M | M2 | UN-05, UN-09 |
| ANA-09 | The system shall compute derived values of hub-recorded measurements (power relative to baseline, grid scale error by axis, CO₂ error) from the stored readings, and store the formula version. | M | M3 | UN-04 |
| ANA-10 | The system shall show when each analysis workstation last delivered results, the widgets' `STATUS.json` state, and flag one that is late. | S | M2 | UN-03, UN-16 |
| ANA-11 | The system shall link to the widget report (HTML or PDF) of each session, and show the hash check of a signed report. | S | M2 | UN-09, UN-14 |
| ANA-12 | The system shall read PowerWidget results in the same way as those of the other widgets. Power readings can still be entered by hand, and both kinds shall be told apart. | S | M4 | UN-03, UN-04 |
| ANA-13 | The system shall list the filed bead and BPAE images that have no result yet, with their folder and the day they were filed, until their task has one. | M | M3 | UN-18, UN-03 |

### 3.5 Baselines and control (CTL)

| ID | Requirement | Pri | MS | Needs |
|---|---|---|---|---|
| CTL-01 | The system shall show a Levey-Jennings chart per metric and configuration (asset, objective, mode, channel, preset, reference lot), with mean, ±1/2/3 SD, approved specification limits, and events. | M | M3 | UN-04 |
| CTL-02 | The system shall judge every series by PSFWidget's Westgard rules, carried over from its code at a recorded commit and tested to give the same baseline and the same answers. | M | M3 | UN-04, UN-05 |
| CTL-03 | The system shall create a baseline from selected independent sessions (20 by default), record exclusions with reasons, and keep it **Provisional** until a named approver freezes it. | M | M3 | UN-05 |
| CTL-04 | Statistical limits and specification limits shall be separate; specification limits shall be entered and changed by users on a page, for any reading or result, and count once an approver has signed them. Each needs a source and an effective date. Every setting and change shall stay on record with person, time, old and new value, and reason. None shall ship by default. | M | M3 | UN-05 |
| CTL-05 | Re-baselining shall need a documented reason and a bridging record, and shall keep the earlier baseline. | M | M3 | UN-05, UN-10 |
| CTL-06 | Every result shall carry one assessment: Baseline, Pass, Warning, Fail, Invalid, or Pending. Missing, insufficient, or unapproved-limit data shall be Baseline, Invalid, or Pending, never Pass or Fail. | M | M3 | UN-05, UN-13 |
| CTL-07 | Results of a method that is not yet qualified shall be labelled "not for release decisions" wherever they appear. | M | M3 | UN-05, UN-15 |

### 3.6 Review, deviations, and release (DEV)

| ID | Requirement | Pri | MS | Needs |
|---|---|---|---|---|
| DEV-01 | The system shall keep a deviation register with the fields of the workbook sheet, linked to the task, results, and asset or mode concerned. The outcome Problem shall open an entry by itself; only what was done is needed to close it. | M | M1 | UN-06 |
| DEV-02 | A Warning or Fail shall create an entry in the review queue; the reviewer shall close it with a reason or open a deviation from it. | M | M3 | UN-06, UN-04 |
| DEV-03 | A deviation shall follow defined states (Open, Hold, Restricted, Monitoring, Released, Closed) with permitted transitions only. | M | M3 | UN-06 |
| DEV-04 | Release from Hold or Restricted shall need linked repeat evidence, the requalification criterion, and the signature of a listed approver (manager or director); the system shall never release on its own. | M | M3 | UN-06, UN-10 |
| DEV-05 | A hold or restriction shall apply to an asset or to a single mode, and shall show at once on the status board. | M | M3 | UN-13, UN-06 |
| DEV-06 | The weekly review shall list new results, alerts, overdue tasks, open deviations, and missing links on one page, and record that the review was done. | M | M3 | UN-04, UN-06 |
| DEV-07 | The status board shall show each instrument and mode as fit for use, restricted, on hold, or check due, with date and reason, and shall be exportable as a dated page for microscope users, who do not have the hub. | M | M3 | UN-13 |

### 3.7 Service and maintenance (SVC)

| ID | Requirement | Pri | MS | Needs |
|---|---|---|---|---|
| SVC-01 | The system shall keep the manufacturer maintenance register (last visit and its confidence, next due, coverage, booking status, contract) and show overdue and unconfirmed items. | M | M1 | UN-07 |
| SVC-02 | The next due date shall be computed from the actual visit date and the asset's interval; inferred dates shall be shown as inferred. | M | M1 | UN-07 |
| SVC-03 | A visit shall link before-service evidence, engineer report, changes and parts, after-service evidence, and the release decision; missing parts shall be listed. | M | M3 | UN-07, UN-06 |
| SVC-04 | The system shall show before and after results side by side per configuration against the last approved baseline. | M | M3 | UN-07, UN-04 |
| SVC-05 | A completed visit shall add an event to the affected charts and require an assessment of bridging or requalification; it shall not reset baselines or release the asset. | M | M3 | UN-07, UN-05 |
| SVC-06 | Repair visits that were not planned shall be recorded for any registered instrument, with the vendor, the reason, and the problem they were for, without changing when maintenance is next due. All visits, maintenance and repairs, shall be listed together. | M | M6 | UN-07 |

### 3.8 Validation tracking (STU)

| ID | Requirement | Pri | MS | Needs |
|---|---|---|---|---|
| STU-01 | The system shall track validation studies of the three widgets and the hub (protocol version, status, owner, evidence, approval), with IDs qualified by tool because all three widgets use VAL-01 onward. | M | M3 | UN-15 |
| STU-02 | The system shall hold the qualification status per method, configuration, and software version, set by signed approval only; it drives CTL-07. | M | M3 | UN-15, UN-05 |
| STU-03 | A change of widget version, profile, or reference lot shall flag the affected qualifications for assessment. | S | M3 | UN-15, UN-09 |

### 3.9 Records, storage, and security (REC)

| ID | Requirement | Pri | MS | Needs |
|---|---|---|---|---|
| REC-01 | Records shall be append-only, enforced in the database; a correction shall add a revision with a reason, and the history shall be viewable. | M | M1 | UN-10 |
| REC-02 | Every record, revision, and signature shall carry the person's name from the people list, the operating-system account, the computer, and a UTC time stamp. | M | M1 | UN-10, UN-17 |
| REC-03 | A signature shall state its meaning, be tied to the record's content hash, need the approver's own Windows account and passphrase, and become visibly invalid if the record is revised. | M | M3 | UN-10, UN-06 |
| REC-04 | An audit trail of all changes, lock events, exports, and configuration changes shall be viewable and exportable for a period. | M | M1 | UN-10, UN-14 |
| REC-05 | From any result, the system shall show the chain task → raw file → analysis → review → deviation → release, and list broken links. | M | M3 | UN-09 |
| REC-06 | The system shall search and filter records by asset, date, test, lot, person, status, and ID. | M | M2 | UN-09 |
| REC-07 | Evidence files shall be stored once in the shared data folder under names derived from their hash, and never changed after they are written. | M | M1 | UN-11, UN-17 |
| REC-08 | The system shall take a verified snapshot of the database and configuration, and update a second copy of the evidence, at the day's first edit, before every upgrade, and on demand; snapshots shall go to a different drive, follow a retention setting, and show the age of the last good one. | M | M1 | UN-11 |
| REC-09 | The system shall re-hash stored evidence and registered raw files on demand, report missing or changed ones, and remind when the last check is older than 30 days. | S | M4 | UN-11, UN-09 |
| REC-10 | Schema upgrades shall be versioned, back up first, and refuse to open a database newer than the software. | M | M1 | UN-11, UN-16 |
| REC-11 | The system shall keep a people list that links each Windows account to a person and to the roles Operator, Reviewer, and Approver; only listed approvers shall sign limits, baselines, qualification, and release. The check shall be made in the services, not only on the page. | M | M3 | UN-16, UN-10 |
| REC-12 | When an approver would sign a record they made themselves, the system shall offer it to the other approver first; if signed anyway, it shall be marked as self-approved and listed in the monthly report. | S | M3 | UN-10 |

### 3.10 Shared use and conflict management (SHR)

Modelled on `rrdb` (requirements SU-1 to SU-22 there), including its times.

| ID | Requirement | Pri | MS | Needs |
|---|---|---|---|---|
| SHR-01 | The hub shall run on each user's computer, reachable only from that computer (127.0.0.1), and share one data folder whose location is set once for all. | M | M1 | UN-17, UN-16 |
| SHR-02 | Everyone may view at the same time. One session at a time shall hold the **edit lock**; for the others, controls that change something shall be disabled and name the holder. | M | M1 | UN-17 |
| SHR-03 | The lock shall be refreshed while held, released on Done editing, on exit, or after 30 minutes idle (with a warning), and offered for takeover when silent for 10 minutes. Ages shall use the file server's clock, and every lock event shall be recorded. | M | M1 | UN-17, UN-10 |
| SHR-04 | Immediately before publishing a change the system shall check that the session still holds the lock and that the shared database is the version the change was based on; otherwise it shall publish nothing, say why, and keep the entry as a draft. | M | M1 | UN-17, UN-10 |
| SHR-05 | The database shall never be opened on the network drive. Reading shall use a local copy; a change shall be made in a local copy, checked, and published by replacing the shared file in one step, so that an interruption leaves the old or the new version, never a partial one. | M | M1 | UN-17, UN-11 |
| SHR-06 | A record form can be filled in without the lock. Submitting it shall take the lock only for the save; if someone else is editing, the draft shall wait and be offered again. | M | M1 | UN-17, UN-02 |
| SHR-07 | The system shall show who else has the hub open and when someone else changed the data, with a Refresh button; one page shall never mix two versions. | M | M1 | UN-17 |
| SHR-08 | Upgrade, restore, and migration shall need a **maintenance lock**, granted only when nobody else has the hub open; an older program shall refuse a newer data folder. | M | M1 | UN-17, UN-11 |
| SHR-09 | The hub shall be available as a Windows download that needs no Python installation. | S | M4 | UN-16 |
| SHR-10 | The data folder and the snapshot folder shall be set **at runtime** in a protected Settings page. Before a change the system shall check that the folder is reachable and writable, warn if snapshots are on the same drive as the data, offer to copy the data, need the maintenance lock, and record the change. | M | M1 | UN-16, UN-11, UN-17 |

### 3.11 Migration, reporting, and export (REP)

| ID | Requirement | Pri | MS | Needs |
|---|---|---|---|---|
| REP-01 | The system shall import every sheet of workbook v0.3 with a dry run, a report of accepted, changed, and refused rows, and a reconciliation of counts per sheet; importing again shall not duplicate rows. | M | M1 | UN-12 |
| REP-02 | The system shall export all records to an XLSX file in the workbook's sheet and column layout. | M | M1 | UN-12, UN-14 |
| REP-03 | The system shall compare two workbooks, or a workbook with the hub, and list differences by task ID. | M | M4 | UN-12 |
| REP-04 | The system shall produce a weekly summary, a monthly programme report, an instrument history, and a service visit report as HTML and PDF, with provenance and status. | M | M4 | UN-14 |
| REP-05 | Any table shall be exportable as CSV, and charts as PNG with their configuration and limits stated. | S | M4 | UN-14 |
| REP-06 | An issued report shall never be overwritten; a re-issue shall get a new revision that names the one it replaces. | M | M4 | UN-10, UN-14 |
| REP-07 | The monthly report shall compare planned with actual minutes by test type, to correct the time estimates. | S | M4 | UN-14, UN-01 |

### 3.12 Non-functional requirements (NFR)

Numbers marked † are proposals to be approved at M0.

| ID | Requirement | Pri | MS | Needs |
|---|---|---|---|---|
| NFR-01 | **Entry time:** a trained operator shall record a routine inspection in 2 minutes or less† (median), with the photo already in the inbox. | M | M4 | UN-02 |
| NFR-02 | **Photo identification:** on photos of listed objectives whose barrel text is legible, the first suggestion shall be right for at least 95%†; a suggestion shown as confident shall be wrong for at most 1%†. | S | M4 | UN-02 |
| NFR-03 | **Response:** with 5 years of data on the network drive, pages shall load in 3 seconds or less† and a save shall finish in 5 seconds or less† (95th percentile), with 5 sessions open†. | S | M4 | UN-02, UN-17 |
| NFR-04 | **No lost records:** no combination of simultaneous use, lost connection, or closed program shall lose or alter a record that was shown as saved. | M | M1 | UN-17, UN-11 |
| NFR-05 | **Isolation:** analysis and import jobs shall run in a separate process on the user's computer, so that a page reload or a failed job does not affect the hub or other computers. | M | M2 | UN-16 |
| NFR-06 | **Failure handling:** a corrupt backup, unreachable share, or failed analysis shall be reported with its cause, shall not stop other jobs, and shall never appear as a pass. | M | M2 | UN-05, UN-16 |
| NFR-07 | **Recovery:** after loss of the data folder, records shall be restorable to the last snapshot (at most one day of editing lost†) within one working day†. | M | M4 | UN-11 |
| NFR-08 | **Configuration:** assets, cadences, forms, metrics, and the people list shall be data or versioned files, changeable without code changes; the version in force shall be recorded with each result. | M | M1 | UN-16, UN-09 |
| NFR-09 | **Compatibility:** the hub shall declare the supported PSFWidget, MicrotubuleWidget, and PowerWidget versions and database schema versions, and refuse others with a clear message. | M | M2 | UN-03, UN-16 |
| NFR-10 | **Installation check:** a `selftest` command shall exercise database, widgets, snapshots, and the shared drive's locking and renaming, and write an IQ/OQ record. | M | M4 | UN-15, UN-16 |
| NFR-11 | **Maintainability:** business rules shall be in a package with no Streamlit import, typed, with at least 85% line coverage. | S | M1 | UN-16 |
| NFR-12 | **Licensing:** dependencies shall be compatible with the MIT licence of this repository. | M | M0 | UN-16 |
| NFR-13 | **Accessibility:** status shall never be shown by colour alone. | S | M3 | UN-13 |
| NFR-14 | **Free microscopes:** the microscopes' computers shall only have to take and save images. An analysis shall start only on a computer that was set up as an analysis workstation, and the hub shall need no installation on a microscope's computer. | M | M3 | UN-18, UN-16 |

---

## 4. Architecture

### 4.1 Overview

```
 MICROSCOPE COMPUTERS                           NETWORK DRIVE
 ┌────────────────────────────┐                 ┌──────────────────────────────────────┐
 │ take and save images;      │ ───images─────► │ IMAGE FOLDER                         │
 │ no hub, no widget runs     │                 │   new files, then 980/, SP8/, …      │
 └────────────────────────────┘                 │                                      │
 ANALYSIS WORKSTATION                           │                                      │
 ┌────────────────────────────┐ ◄──filed images │                                      │
 │ widgets, each with a local │                 │ RESULTS                              │
 │ database (SQLite); hub     │ ──backups,────► │   widget backups (.sha256), reports  │
 │ with "Analyse new images"  │   reports       │                                      │
 └────────────────────────────┘                 │ HUB DATA FOLDER                      │
 STAFF COMPUTERS (any number)                   │   hub database (published file)      │
 ┌────────────────────────────┐   copy, read    │   inbox/     photos from e-mail      │
 │ hub: Streamlit, 127.0.0.1  │ ◄────────────── │   evidence/  photos, by hash         │
 │   local copy of database   │                 │   config/    cadences, people, forms │
 │   drafts                   │ ──────────────► │   sessions, edit lock, history       │
 │                            │   publish, only └──────────────────────────────────────┘
 └────────────────────────────┘   with the lock       │ snapshots
                                                      ▼
                                                 A DIFFERENT DRIVE
```

**From the microscope to the result.** Analysis never takes time at a
microscope:

| Step | Where | What happens | Who |
|---|---|---|---|
| 1 Take | Microscope | Save the image in the image folder, with a name that starts with the task ID. Leave. | Operator |
| 2 File | Any staff computer | **Image files** proposes the full name, files the image, and finishes the task. It now waits for analysis (ANA-13). | Operator |
| 3 Analyse | Analysis workstation | **Results** > **Analyse new images**, or the widget's own schedule. The widgets watch only the folders of filed images. | Operator, or nobody |
| 4 Confirm | Any staff computer | **Results** shows the new values with their task, found by the image's hash. | Operator |
| 5 Review | Any staff computer | **Review** lists what needs a decision. | Reviewer |

If the image folder cannot be reached from a microscope, the image is copied
there after the session; step 2 does not change. The widgets watch the filed
folders and not the top of the image folder, because a file there still
changes its name. Which widgets a computer runs is kept on that computer, so
no other one offers to start them.

**How a change is saved.** The shared folder holds numbered versions of the
database. (1) Take the edit lock, or already hold it. (2) Copy the newest
version, say 123, to this computer if it is not there yet. (3) Apply the change
to a working copy and check it completely. (4) Copy it to the network drive
under a temporary name, and check that the lock is still held. (5) Give it the
number 124, which the file server allows only once. If any step fails, version
123 stays in force and the entry stays as a draft.

The lock prevents conflicts in normal use. Step 5 does not depend on it: if a
computer sleeps, loses the drive, and returns after a takeover, number 124 is
already taken and its save is refused. The last 20 versions are kept.

Every revision holds a hash that includes the one before it. Each new version
is checked when it is copied, so a row changed with another program is found.

The widgets require a **local** database and allow only reports, status files,
and backups on network folders. The hub reads those backups and does not open
live widget databases.

**How a photo gets in.** The operator e-mails the photo from the phone and
saves the attachment to the inbox folder, under any name. The hub then looks,
in this order, for:

1. **The text on an objective's barrel**, such as `63x/1.40 Oil`. The same
   objective can be on two microscopes, so the person chooses the microscope,
   or its name is in the file name.
2. **Words in the file name**, such as `980`, `sp8 desiccant`, or a task ID,
   from an editable list of synonyms.
3. **The time taken**, compared with due tasks. Several tasks can be due at
   once, so it only supports a suggestion.

A top face carries no text. It is therefore photographed **first**, and the
barrel straight after it; the hub pairs the two by time. If one is missing
from a series, nothing in that series is paired. A person confirms every
suggestion (COL-12) and sees the earlier photo of the same side beside it.

**No labels and no training.** The list of objectives is made from the first
pair of photos of each one, on the Objectives page. The reader is a ready-made
model (RapidOCR, Apache-2.0) that comes inside its package and runs on the
user's computer. Gauges and desiccant carry no such text: their photos are
found by file name, or chosen by hand. Comparing pictures by appearance
could be added later if that proves too slow.

**Real photos stay at the facility.** Development uses generated photos only.
`ibifqa photos check` compares the suggestions with the facility's own answers
on a facility computer and prints only counts, which are enough to improve the
rules.

**How an image file gets in.** The operator saves the image in the image
folder with a name that starts with the task ID, e.g. `Q01-08 SR.czi`. The
Image files page proposes the rest and, once confirmed, moves the file:

```
980/Q01-08-PAIR-980-20261207/Q01-08-PAIR-980-20261207-01-SR.czi
```

This is the pattern the facility already uses, in one order and with one date
format. The same step can mark the task as done, so an imaging task needs no
other entry. The hash is taken before the move. If the program stops between
the move and the record, the page finds the file and offers to record it.

### 4.2 Components

| Component | Content |
|---|---|
| `ibifqa.model` | Record types, states, permitted transitions, metric definitions |
| `ibifqa.store` | SQLite schema, append-only triggers, revisions, migrations |
| `ibifqa.shared` | Data folder, sessions, edit and maintenance locks, local copies, publishing, snapshots, restore (from `rrdb`, D-09) |
| `ibifqa.services` | Schedule, collection, baselines, deviations, service, signatures; every permission check |
| `ibifqa.adapters` | PSFWidget, MicrotubuleWidget, PowerWidget (backup reader), command-line runner, workbook import and export |
| `ibifqa.photos` | Inbox, reading barrel text, name and time matching |
| `ibifqa.worker` | Local job process for imports and analyses |
| `ibifqa.reports` | What reports say, their charts, HTML and PDF, and issuing |
| `ibifqa.app` | Streamlit pages only: input, display, and calls to services |

### 4.3 Pages

| Page | Main users | Content |
|---|---|---|
| **Today** | Operator | Due and overdue tasks finished in one table, tasks that look done but are open, week budget, what was done this week |
| **Image files** | Operator | New files with proposed names; file them and finish their tasks |
| **Forms** | Operator | Readings of the few tasks that have some |
| **Photo inbox** | Operator | New photos with suggestions, confirm or correct, unidentified photos |
| **Objectives** | Operator, manager | List per microscope with reference photos; add one from its photos |
| **Results** | Operator, reviewer | Images waiting for analysis; start of an analysis, on the workstation only; new widget sessions with their proposed task; Levey-Jennings charts with baselines and service visits; widget reports; SR and non-SR pairs |
| **Review** | Reviewer | Warnings and failures to decide on, open problems, overdue tasks, missing links; one button when done |
| **Problems** | Operator, manager | Deviations: opened by the outcome Problem, state changes, repeats, release |
| **Service** | Manager | Due dates, visits, before and after comparison |
| **Status** | Everyone | Fit for use per instrument and mode, export |
| **Registers** | Manager | Instruments, references and meters, limits, qualified methods, studies; two entries for one instrument merged |
| **Schedule** | Manager | How each cadence is kept and changed; tasks added by hand; schedule continued or rebuilt |
| **Reports** | Manager, QA | Weekly, monthly, instrument, and service reports: look, issue, find earlier ones |
| **Data** | Manager, QA | Search, import, export, comparison, check of stored files, corrections, history |
| **Settings** | Administrator | Folders, people, snapshots, installation check, analysis on this computer |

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
| Revision, Signature, AuditEntry, Person | any record | (new) |

### 4.5 Technology baseline

Python 3.12 or later (required by the widgets), Streamlit 1.69 or later, Altair
for charts and vl-convert to draw them for reports without a network, ReportLab
for PDF, SQLite, openpyxl for the workbook, PyInstaller for the Windows
download, and the pytest, ruff, and mypy setup of the widgets.

SQLite is kept, rather than `rrdb`'s DuckDB, because its triggers can enforce
append-only tables; PowerWidget made the same choice.

---

## 5. Work breakdown

| ID | Work package | Main content | Milestone |
|---|---|---|---|
| WP0 | Foundation | Package layout, CI (lint, types, tests, trace check), licence, synthetic programme data, page mock-ups with the facility | M0–M1 |
| WP1 | Store and shared use | Schema, append-only triggers, revisions, audit; locks, local copies, publishing, snapshots, migrations | M1 |
| WP2 | Workbook adapter | Import with dry run and reconciliation, export, later comparison | M1, M4 |
| WP3 | Schedule, forms, and photos | Today, forms, image files, registers, budget, photo inbox | M1, M4 |
| WP4 | Widget adapters and jobs | Backup readers, ID mapping, task matching, analysis jobs, inbox | M2 |
| WP5 | Control and decisions | Charts, baselines, limits, review queue, deviations, holds, signatures | M3 |
| WP6 | Service and studies | Visits, before and after comparison, qualification status, schedule generator | M3 |
| WP7 | Reports and release | Reports, PowerWidget adapter, Windows package, self-test, evidence check, manuals | M4 |
| WP8 | Validation | Parallel run and studies HV-01 to HV-12 | M5–M6 |

---

## 6. Milestones

Windows follow the 26-week programme calendar (week 1 starts 7 December
2026). They are set by facility reviews, service visits, and the study
windows already in the schedule, and are proposals until M0 is signed.

| Milestone | Target | Content | Exit evidence |
|---|---|---|---|
| **M0 Plan baseline** | 8 Jan 2027 (week 5) | Needs, requirements, V&V plan, remaining "before M1" questions in §8, page mock-ups reviewed | Plan approved by the facility manager; trace check passes |
| **M1 Records core** | 22 Jan 2027 (week 7) | Shared folder and locking, workbook import and export, Today, forms, image files, photo inbox, objectives, registers, deviation and service registers, audit, snapshots | Live workbook reconciled (HV-01 part 1); restore into a new folder works; one real week entered as a trial |
| **M2 Widget integration** | 5 Feb 2027 (week 9) | Results inbox, both widget adapters, analysis jobs, search | Real backup from the analysis workstation imported; hub values equal widget values; a corrupt backup is refused |
| **M3 Control and decisions** | 5 Mar 2027 (week 13) | Charts, baselines, limits, weekly review, deviations, release, service visits, status board, schedule generator | Fault scenarios run from warning to signed release; February Zeiss visit entered as a worked example, if it took place |
| **M4 Ready for parallel run** | 26 Mar 2027 (week 16) | Reports, workbook comparison, Windows package, self-test, manuals | IQ/OQ record signed; HV-11 (shared use, including the lock race test from two computers on the real drive), HV-12 (photos), and HV-07 (restore) passed; HV protocols approved; no open Critical or Major anomaly |
| **M5 Parallel run** | 29 Mar to 23 Apr 2027 (weeks 17–20) | Hub and workbook side by side for 4 weeks, next to the PSFWidget parallel run already planned for these weeks | HV-03 report: every difference explained |
| **M6 Validated v1.0** | 21 May 2027 (week 24) | Remaining studies, V&V summary, release, cut-over | V&V summary signed; hub becomes the record; workbook frozen read-only |
| **M7 Next cycle** | 4 Jun 2027 (week 26) | Schedule from 7 June 2027 generated, approved, and loaded | Approved schedule in the hub (HV-10) |

**Until M6 the workbook and the existing QC stay the official record.** If a
gate slips, the programme continues in the workbook and nothing is lost,
because the hub can export to the workbook layout at any time.

M1 to M3 run on trial data in a test data folder. The real folder is created
for the parallel run.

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
| D-02 | **Read widget backups from shared storage**, not live databases. | The widgets require local databases; backups are already checksum-verified. Results are at most one backup interval old; a shorter interval is a widget setting. | Proposed |
| D-03 | **Local program, shared data folder, one editor at a time**, as in `rrdb`. | Facility decision, 2026-12-22: no server. Same model as an existing facility tool, with its locking already tested. | **Decided** (details proposed) |
| D-04 | **Rules live outside Streamlit**, and long jobs in a separate process. | Streamlit reruns a page on each interaction, so logic in pages is hard to test and long work is fragile. | Proposed |
| D-05 | **Image files are renamed and moved once, by the hub, on the same drive.** | Stacks are too large for browser upload. One folder per visit keeps them findable, and the hash and old name prove what happened. | **Decided** (2026-12-22) |
| D-06 | **Workbook compatibility is a requirement until cut-over.** | Gives a fallback, makes the parallel run affordable, and avoids lock-in. | Proposed |
| D-07 | **People decide.** The hub proposes status; holds, limits, baselines, qualification, and release need a named person. | Operating protocol §4, §6, and §9. | Proposed |
| D-08 | **Analysis jobs call the widgets' command lines** in a pinned environment. | Same code path as unattended runs; a crash stays outside the hub. | Proposed |
| D-09 | **Reuse `rrdb`'s shared-use modules and their tests** (locks, safe saving, snapshots, restore, upgrade), copied at a recorded commit; make a common package later if both keep changing. | Tested code for the riskiest part. Copying leaves `rrdb` untouched. The database handling must be adapted, because `rrdb` rebuilds its database from source files while the hub's database is the record itself. | **Decided** (facility permission 2026-12-22) |
| D-10 | **Identity from personal Windows logins:** account and computer are always recorded and linked to a person in the people list; approvers also confirm with a passphrase. Approvers are the manager and, when the manager is away or made the record, the director. | Facility decisions, 2026-12-22: no user system yet, but everyone has their own login. This guards against mistakes, not against someone who edits files in the folder (RK-14). | **Decided** (details proposed) |
| D-11 | **Forms can be filled in while someone else edits**; the lock is taken only for the save (SHR-06). | `rrdb` has one person editing for a stretch. Here two operators may be at two microscopes. | Proposed: an addition to the `rrdb` model |
| D-12 | **Photos are identified by suggestion, confirmed by a person**, from the text on the objective, all on the user's computer. | File names from phones carry no meaning, and staff should not have to rename files. A wrong silent match would damage the record more than an unfiled photo. | **Decided** (2026-12-22); replaces printed labels |
| D-13 | **Most tasks have no form.** An outcome and an optional note are enough; image files are the evidence. | The first two weeks in the workbook show it: tasks were closed with a status, a date, and a short note, and the record sheets stayed empty. | **Decided** (2026-12-22) |
| D-14 | **Microscope, workstation, and office are three places.** The microscope's computer saves the image; the analysis workstation runs the widgets; the hub runs on any staff computer. They meet only in the folders on the network drive. | Facility practice, 2026-12-22: the widgets run on a workstation so that access to the microscopes is not blocked. | **Decided** |

---

## 8. Questions for the facility

### 8.1 Answered (2026-12-22)

| Question | Answer | Effect |
|---|---|---|
| Is there a filled-in workbook? | Yes; an updated copy follows on 2026-12-23 | Becomes the reference for import and HV-01; §3 of the [source review](SOURCE_REVIEW.md) is then checked again |
| Where does the hub run? | Locally, no HTTP server, with conflict management like the reservation reporting tool | D-03, SHR requirements; no phone access |
| Who approves? | A manager; there is no user system yet | D-10, REC-03, REC-11, REC-12 |
| Licence | MIT | `LICENSE` added |
| Data and snapshot folders; can the acquisition PCs reach both? | Yes; to be configurable at runtime | SHR-10 |
| Own or shared Windows logins? | Each person has their own | D-10, REC-02, REC-03, REC-11 |
| Who approves when the manager is away? | The director | D-10, DEV-04, REC-12 |
| How do phone photos arrive? | By e-mail, then saved; names must be flexible, and automatic identification may be key | COL-04, COL-10 to COL-15, NFR-02, D-12 |
| May printed labels be used to identify photos? | No (earlier: yes). Use the writing on the objective, from a pair of photos of top face and barrel | COL-11, COL-13, COL-15, D-12 |
| Is there an updated workbook? | Yes, 2026-12-22; only the schedule changed | Import repeated; §3 of the source review |
| How much should be recorded? | Less: forms only for complex tasks, and order in the image files | SCH-03 to SCH-05, COL-01, COL-05, COL-16, COL-17, D-13 |
| Test on the real network drive | Later, when more is finished | HV-11, before the parallel run |
| How are photos sent? | At full resolution, with metadata | COL-11 can use the time taken; COL-14 stays as a check |
| Which photo formats? | PNG or TIFF exports, not HEIC | COL-10 |
| Where may training on photos happen? | Offline at the facility; no real photos are uploaded to development | COL-13, D-12 |
| May `rrdb`'s shared-use code be reused under MIT? | Yes | D-09 |
| Where do the widgets run (question 6)? | On a workstation away from the microscopes, so that access is not blocked | D-14, UN-18, ANA-05, ANA-13, NFR-14 |
| Can the workstation read the image folder on the network drive, and write backups there (question 6)? | Yes | ANA-05, ANA-13; how images get from each microscope to the drive is still open |
| Which limits exist (question 11)? | They are entered in the hub by its users, with a record of when they are set and changed | CTL-04 |
| How is the SP8 service of 2026-12-17 recorded? | As a task for now; all tasks and the schedule may have to be rebuilt | SCH-07, SCH-10 |
| SNR and SBR of BPAE (question 10) | MicrotubuleWidget's definitions | ANA-08, [source review](SOURCE_REVIEW.md) F-05 |
| For whom is the hub (2026-12-23)? | For the QA programme of any microscopy facility. Dates, users, and resources are set at runtime, with the protocol and workbook as reference | SCH-11 |

### 8.2 Open

Question numbers are kept when others are answered.

**Before M1**

14. **Photo check:** run `ibifqa photos check` on 20 to 50 inspection photos at
    the facility and send only the printed counts. It shows whether exported
    PNG and TIFF files keep the time taken.

15. **Objective photos:** for each objective, one photo of the top face and one
    of the barrel with its writing. Add them on the Objectives page at the
    facility; this makes the list.
16. **Forms:** are the readings in `forms.yaml` the right ones, and what is the
    unit of the Mai Tai's green power (30.1 on 2026-12-21)?

**Before M2**

6. **Images to the drive:** how do images get from each microscope to the
   network drive now: saved there directly, or copied?
7. **Exact IDs:** the hub asks once which instrument each widget ID is, so no
   list is needed. Is the Axioplan the same instrument as the Zeiss THC widefield? On
   which microscope is the Mai Tai?
8. **File formats** from the ImageXpress, Olympus TIRF, and widefield systems:
   the widgets read ND2, LIF, CZI, and TIFF only.

**Before M3**

9. **Staff time:** how many hours outside the weekly 240 minutes are
   available for review and validation (§6.1)?
12. **Retention:** how long are records and raw images kept, and by whose
    policy?

---

## 9. Risks

Each risk is controlled by requirements that are verified like any other. L
and I are likelihood and impact (H, M, L).

| ID | Risk | L | I | Controls |
|---|---|---|---|---|
| RK-01 | A wrong or unqualified result is taken as a pass, and a faulty instrument stays in use | M | H | ANA-03, CTL-06, CTL-07, STU-02, NFR-06 |
| RK-02 | Results or photos are filed under the wrong instrument, objective, or task | M | H | AST-02, ANA-04, COL-02, COL-11, COL-12, COL-16, REC-05 |
| RK-03 | Unlike results are trended together (lot, preset, metric definition), hiding or faking drift | M | H | ANA-06, ANA-07, ANA-08, CTL-01 |
| RK-04 | Drift is hidden by re-baselining or by discarding failed results | L | H | CTL-05, COL-07, REC-01, SVC-05 |
| RK-05 | Records are lost or corrupted, for example by a dropped network drive | M | H | SHR-05, REC-07, REC-08, REC-09, REC-10, NFR-04, NFR-07 |
| RK-06 | Rows are lost or changed when the workbook is imported | M | H | REP-01, REP-02, REP-03 |
| RK-07 | Entry takes longer than in the workbook, or the hub is locked when needed, so staff stop using it | M | H | COL-01, COL-02, SHR-03, SHR-06, NFR-01, SCH-06 |
| RK-08 | A widget update changes metrics or its database schema | H | M | NFR-09, ANA-08, STU-03 |
| RK-09 | The analysis workstation stops delivering results unnoticed | M | M | ANA-10, NFR-06 |
| RK-10 | Someone other than an approver approves or releases by mistake | L | H | REC-03, REC-11, DEV-04, REC-12 |
| RK-11 | An instrument is released after service without evidence | M | H | SVC-03, SVC-05, DEV-04 |
| RK-12 | An expired calibration or reference makes measurements worthless | M | M | AST-04, AST-05 |
| RK-13 | Two people change records at once, and one change is lost or overwrites the other | M | H | SHR-02, SHR-03, SHR-04, SHR-05, SHR-08, NFR-04 |
| RK-14 | Without a user system, a record is made in someone else's open Windows session, or someone with folder access changes files directly | L | M | REC-01, REC-02, REC-03, REC-04, REC-09 |
| RK-15 | An image file is lost, overwritten, or cut off while it is renamed and moved | L | H | COL-05, COL-17 |
| RK-16 | With less to record, a check is marked as done that was not done, or its problem is not noticed | M | M | SCH-03, SCH-04, COL-16 |
| RK-17 | Analysis occupies a microscope's computer, or an image never reaches the workstation and its analysis is missed | M | M | NFR-14, ANA-13, ANA-10, COL-05 |

RK-14 is reduced, not removed: personal Windows logins identify who was signed
in to the computer, but the folder's own permissions are the real protection. If records must meet the full identity
expectations of GLP for computerised systems, a user system is needed first.
The V&V summary shall state this limit.

Project risks:

| Risk | Response |
|---|---|
| No widget has been released or validated; MicrotubuleWidget pins PSFWidget to one commit; PowerWidget's database is not merged yet | The hub pins exact commits, moves to releases when they exist, and labels unqualified results (CTL-07); power can still be entered by hand (ANA-12) |
| Exporting to PNG or TIFF drops the time taken, or a photo arrives reduced | COL-14 warns; the barrel text still identifies the photo, but a top face cannot be paired; checked at the facility in M1 (question 14) |
| The network drive does not lock or rename files reliably | The self-test and the two-computer race test run on the real drive in M1, before records depend on it |
| Facility time is taken by service visits and widget validation | Milestones have no penalty for slipping; the workbook remains valid until M6 |
| Scope grows towards a general laboratory system | §1.2; changes go through the requirements table |
