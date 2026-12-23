# IBIF QA Hub: Verification & Validation (V&V) Plan

**Status:** Draft v0.3, for facility review (v0.3: photo identification, director as approver)
**Date:** 2026-12-22
**Companion documents:** [Project Plan](PLAN.md) · [Source review](SOURCE_REVIEW.md) · [Trace matrices](TRACE_MATRICES.md)

---

## 1. Purpose and approach

- **Verification:** the hub meets each requirement in [PLAN §3](PLAN.md#3-requirements).
- **Validation:** with it, facility staff can run the QA/QC programme, and
  its records support decisions.

The plan follows the V-model and record rules of PSFWidget and
MicrotubuleWidget (OECD GLP Advisory Document No. 17, scaled to a facility
tool), so that reviewers meet one approach in all of them.

```
 User needs (PLAN §2) ───────────────► Validation studies HV-01 … HV-12 (facility staff)
   Requirements (PLAN §3) ─────────► System tests (packaged program, shared drive)
     Architecture (PLAN §4) ─────► Integration tests (store, adapters, worker, pages)
       Rules and formulas ──────► Unit tests
```

**What is not validated here.** The accuracy of PSF and microtubule metrics
belongs to the widgets' own studies (PSFWidget VAL-01 to VAL-07,
MicrotubuleWidget VAL-01 to VAL-09, PowerWidget VAL-01 to VAL-08). The hub is validated for carrying those
values unchanged and for showing whether their method is qualified. A
validated hub does not make an unqualified method fit for release decisions.
Proof of identity is not validated either: the hub relies on Windows logins
([PLAN](PLAN.md#9-risks) RK-14).

**Effort follows risk.** Requirements that control a high-impact risk
([PLAN §9](PLAN.md#9-risks)) need a test that includes the failure case (for
example, that a forbidden release *is refused*), and each such risk has at
least one control that is also covered in a validation study. Other
requirements need one suitable test, demonstration, or review.

---

## 2. Verification levels

Method codes: **U** unit, **I** integration, **S** system, **V** validation,
**R** review or inspection.

| Level | How | When | Pass |
|---|---|---|---|
| Unit | pytest on `ibifqa` rules: cadence, budgets, transitions, limits, formulas, workbook row parsing | Every commit | All pass; at least 85% line coverage |
| Integration | Real SQLite files; widget databases **made by running the pinned widgets** on their synthetic data; workbook v0.3 structure; Streamlit's `AppTest` for each page | Every pull request | All pass |
| System | Packaged program on the real network drive, two computers, browser tests, job process, load, fault injection (drive disconnected, program killed while saving) | Each milestone and release | Scripts complete; no open Critical or Major anomaly |
| Review | Trace check, licence check, schema and role matrix inspection | Each milestone | Signed checklist |

Tests carry their requirement ID (`@pytest.mark.req("REC-01")`), as in the
widgets, so a coverage-by-requirement report comes from the test run.

### 2.1 Test data

| Dataset | Content | Storage |
|---|---|---|
| **SYN-WB** | Generated workbooks in the v0.3 layout: valid, plus text dates, unknown codes, duplicate IDs, missing columns, changed formulas | Generated in tests |
| **SYN-DB** | PSFWidget, MicrotubuleWidget, and PowerWidget databases and backups from their synthetic generators, including a truncated file, a wrong checksum, a newer schema, and a duplicate | Generated in tests with the pinned versions |
| **SYN-5Y** | Five years of tasks, results, and evidence records for load tests | Generated |
| **SYN-FAULT** | Result series with injected shift, drift, missing data, expired meter, and changed lot | Generated |
| **REF-WB** | The facility's live workbook | Shared storage, SHA-256 in the test record |
| **REF-DB** | Real backups from the analysis workstation, at least 30 sessions | Shared storage, SHA-256 in the test record |
| **REF-PH** | Real inspection photos as received by e-mail, with the correct asset and item listed by staff; at least 100 for HV-12, not used for tuning. They stay at the facility: only counts are reported to development | Shared storage, SHA-256 in the test record |

---

## 3. Verification matrix

One row per requirement or group. `tools/traceability.py` joins it with the
requirements into [traceability.csv](traceability.csv). Where a row cites an HV
study, that part is completed at the study's milestone (§4), which can be
later than the requirement's own.

| Requirement | Methods | Activities |
|---|---|---|
| AST-01, AST-03 | U, I | Register create, revise, and list; workbook assets, Mai Tai, and FAC load |
| AST-02 | U, I | Mapped, unmapped, and ambiguous widget IDs; unmapped result is refused |
| AST-04, AST-05 | U, I, V | Expiry boundary dates; expired, pending, and retired item marks the record; HV-04 |
| AST-06 | I | Merge two assets with histories; both remain traceable |
| AST-07 | U | 30- and 31-day boundary; status stays "check due" until the check is recorded |
| SCH-01 | I, V | SYN-WB import; 337 tasks with unchanged IDs; HV-01 |
| SCH-02 | U, I, V | Due and overdue lists around midnight, week ends, and time zone; HV-06 |
| SCH-03, SCH-04 | U, I | Done refused without evidence or note where evidence is asked for; Problem and Not applicable refused without a note; several tasks saved together or not at all |
| SCH-05 | U, I | Reschedule keeps ID and original date; reason required to move or cancel |
| SCH-06 | U | Weekly sums equal the workbook's for all 26 weeks (total 5,902 minutes); warning at 241 |
| SCH-07 | U, V | Generated 26 weeks satisfy every cadence rule and the cap; a rebuild replaces only open generated tasks; HV-10 |
| SCH-08 | U | Coverage on series with known gaps |
| SCH-10 | U, I | Added task gets a free ID and its week; reminder asked once and ended by the visit |
| SCH-11 | U, I | An invented facility goes from an empty folder to an approved schedule; wrong tests refused; an imported schedule keeps the example unchanged |
| SCH-09 | U | Moving a visit proposes the linked checks; nothing moves without confirmation |
| COL-01, COL-02, COL-08 | I, S, V | Each form submits its readings and finishes the task; laser lines of last time; CO₂ error against hand calculation; HV-06 |
| COL-03 | U, I | Wrong unit, out of range, and empty fields |
| COL-04 | I, S | Photo from file and inbox; stored hash equals source; reference shown |
| COL-10, COL-14 | U, I | Repeated and unusual names, three formats, stored bytes unchanged; duplicate, missing time, reduced photo; location absent from pages and exports |
| COL-11, COL-12 | U, I, V | Generated barrels turned, tilted, blurred, or dark; same objective on two microscopes; conflicting name and text; incomplete series of top and barrel; nothing filed without confirmation; HV-12 |
| COL-13 | I, V | Reading with the network blocked; no network code in the package; HV-12 |
| COL-15 | I, S | Objective listed from generated photos; second identical one; removed one; wrong values refused |
| COL-05 | I | Size, hash, and old name recorded; content unchanged after filing |
| COL-16 | U, I | The facility's own file names of December 2026; missing, impossible, and swapped dates; unknown task |
| COL-17 | I, V | Name already taken, file still being written, file in use, failure half-way, interruption before the record; HV-01 |
| COL-06 | U, I | Entry with and without minutes; weekly sums |
| COL-07 | I | Repeat links to the original; original remains in the lists |
| COL-09 | I, S | Reload, disconnected drive, and closed program in the middle of a form |
| ANA-01, ANA-02 | I, V | SYN-DB import, repeat import, wrong checksum, source file unchanged after reading; HV-02 |
| ANA-03 | I, V | Every imported value equals the database value exactly; HV-02 |
| ANA-04 | U, I | Match proposals for clear, ambiguous, and unmatched sessions |
| ANA-05 | I, S | Job runs the widget's command line without holding up the page; success, alert, already running, failure, and a run that vanished are told apart; real widgets on simulated images |
| ANA-06 | U, I, V | Each differing setting starts a separate series; HV-04 |
| ANA-07, ANA-08 | U, I, R | Ratio direction against hand calculation; labels on page and export; definition review by the facility |
| ANA-09 | U | Formula tables against hand calculation |
| ANA-10, ANA-11 | I | Late PC, missing STATUS file; signed, changed, and unsigned report |
| ANA-13 | U, I, V | Filed image waits; it leaves the list with a result of the same hash or task; other files and tests are not listed; HV-02 |
| ANA-12 | I | PowerWidget backup from its synthetic data, equal to the stored values; unmapped laser refused; session computed again; manual and imported values distinguishable |
| CTL-01 | I, R | Chart data against the source series; visual review |
| CTL-02 | U, I | Same series through PSFWidget and the hub gives the same mean, SD, and rule flags |
| CTL-03, CTL-04, CTL-05 | U, I, V | 19 and 20 sessions; exclusions; approval needed; old baseline kept; HV-04 |
| CTL-06 | U, V | Decision table for all assessments, including missing and unapproved limits; HV-04 |
| CTL-07 | I, S | Label on every page, export, and report of an unqualified method |
| DEV-01, DEV-02 | I, V | Register fields against the workbook; warning reaches the queue; HV-04 |
| DEV-03 | U | Every permitted and every forbidden transition |
| DEV-04 | U, I, V | Release refused without evidence, criterion, signature, or role; HV-04 |
| DEV-05, DEV-07 | I, S, V | Hold on asset and on mode shows on the board and in its export; HV-06 |
| DEV-06 | I, V | Weekly page against a prepared week; HV-03 |
| SVC-01, SVC-02 | U, I | Register load; due date from actual date; inferred dates marked |
| SVC-06 | U, I | A repair is recorded and listed, the next maintenance date and register stay, and a missed maintenance visit is still pointed out |
| SVC-03, SVC-04, SVC-05 | I, V | Visit with and without each evidence item; no reset or release; HV-05 |
| STU-01, STU-02, STU-03 | U, I, R | Qualified IDs; status only by signature; version change raises a flag |
| REC-01 | U, I, V | UPDATE and DELETE refused in every record table; revision history; HV-08 |
| REC-02 | I | Name, account, computer, and UTC on every record type, including jobs |
| REC-03 | I, V | Signature bound to content; invalid after revision; wrong or missing passphrase refused; HV-08 |
| REC-04 | I, V | Audit completeness for a scripted session; period export; HV-08 |
| REC-05, REC-06 | I, V | Full chain and broken chain; search on each field; HV-08 |
| REC-07 | I | Naming by hash; same file twice; an existing evidence file is never overwritten |
| REC-08, REC-10 | I, S, V | Snapshot when due, damaged snapshot, same-drive warning, retention, migration, newer schema refused; HV-07 |
| REC-09 | I | Deleted and altered file reported |
| REC-11 | U, I, V | Role × action matrix called directly on the services, without the page; HV-08 |
| REC-12 | U, I | Self-approval marked and reported |
| SHR-01 | I, S | Listens on 127.0.0.1 only, checked from a second computer; folder found from each start location |
| SHR-02, SHR-03 | U, I, S, V | Every changing control disabled without the lock; idle, takeover, and history with a simulated clock; two-computer race with exactly one winner per round; HV-11 |
| SHR-04, SHR-05 | U, I, S, V | Lock lost before publishing, base version moved, program killed and drive lost at each step of a save; result is always the old or the new version; HV-11 |
| SHR-06 | I, V | Submit while another session edits: draft waits, then saves once; HV-11 |
| SHR-07 | I, V | Change by another session announced; one version per page; HV-11 |
| SHR-08 | I, S, V | Refused while another session is open; old program refused; HV-11 |
| SHR-09 | S | Smoke test of the package on a Windows computer without Python |
| SHR-10 | I, S | Unreachable, read-only, same-drive, and non-empty folder; change with and without copying; refused while others have the hub open |
| REP-01, REP-02 | I, V | SYN-WB dry run, refusal reasons, repeat import; import → export → import gives no differences; HV-01 |
| REP-03 | U, I, V | Known differences all found; HV-03 |
| REP-04, REP-05, REP-06, REP-07 | I, R, V | Required sections, provenance, revision; figures against the source data; HV-09 |
| NFR-01 | S, V | Timed tasks; HV-06 |
| NFR-02 | V | HV-12 |
| NFR-03 | S | SYN-5Y on the network drive with 5 open sessions; page and save times |
| NFR-04 | I, S, V | Randomised sequences of saves, takeovers, and failures from several sessions; every confirmed record present afterwards; HV-11 |
| NFR-05, NFR-06 | I, S | Killed job, unreachable drive, corrupt file; pages stay available |
| NFR-07 | S, V | Restore into a new folder; HV-07 |
| NFR-08 | I, R | Change a cadence and a form field without code; version recorded |
| NFR-09 | I | Supported, older, and newer widget versions and schemas |
| NFR-10 | S, R | Self-test on each computer and on the shared drive; IQ/OQ record reviewed |
| NFR-11, NFR-12 | R | Coverage and import check in CI; licence audit |
| NFR-14 | I, S, V | No start offered on a computer that is not set up; a microscope's computer needs only the network folder; HV-02 |
| NFR-13 | R, S | Page review in greyscale; text label beside every status colour |

---

## 4. Validation studies

Done by facility staff on the packaged hub. Each needs a protocol approved
**before** it starts. Acceptance numbers are proposals to be approved with M0.

| ID | Study | Method | Acceptance | Needs | Milestone |
|---|---|---|---|---|---|
| HV-01 | Workbook migration | Import the live workbook; reconcile counts per sheet; a second person checks 30 random rows against the source; export and compare | 100% of rows accounted for (accepted, or refused with a reason); no wrong value in the sample; no difference after the round trip | UN-01, UN-12 | M1, repeated at M6 |
| HV-02 | Analysis fidelity | Import at least 30 real widget sessions from at least 2 instruments and both widgets; compare every stored metric with the widget's own CSV export. Images are taken at the microscopes and analysed only on the workstation; note when each was taken, filed, and analysed | All values equal; every session on the right asset, objective, and task; no analysis on a microscope's computer; no image left out unnoticed | UN-03, UN-09, UN-18 | M4 |
| HV-03 | Parallel run | Four weeks (17–20) next to the workbook. Weeks 17–18: entry in the workbook, imported weekly. Weeks 19–20: entry in the hub, workbook exported. A reviewer checks 30 random records against their photo, meter reading, or widget report | No lost record; every difference explained; every event found by the existing QC is also in the hub; no missed job without an alert | UN-01, UN-04, UN-12, UN-14 | M5 |
| HV-04 | Fault scenarios | At least 10 scripted cases on a test copy: drift, single outlier, saturated or insufficient data, expired meter, changed bead lot, unapproved limit, wrong instrument, attempted release without evidence | Each case ends in the predefined assessment and state; no faulty case shown as Pass; no unauthorised release | UN-04, UN-05, UN-06, UN-08 | M6 |
| HV-05 | Service visit | One real visit from planning to release, or a past visit re-entered if none takes place | All evidence linked; missing items listed; baseline and status unchanged until a person decides | UN-06, UN-07 | M6 |
| HV-06 | Usability | 3–5 users (manager, operator, volunteer) do scripted tasks, including one inspection with a photo e-mailed from a phone; timed; SUS questionnaire | At least 90% completed without help; median routine inspection 2 minutes or less; SUS at least 70; everyone reads the status board correctly | UN-01, UN-02, UN-13 | M6 |
| HV-07 | Backup and recovery | Someone other than the developer follows the manual to restore the hub into a new folder from the snapshot drive alone | Record counts and hashes equal those of the snapshot; at most one day of editing lost; done within one working day | UN-11, UN-16 | M4 |
| HV-08 | Records and approval | A reviewer outside the project follows 10 random results to raw file and reviewer, reviews one month of audit trail, and tries to approve as a non-approver, and with the passphrase from another Windows account | All 10 chains complete or the gap already listed by the hub; no approval without the approver's own account and passphrase; limits of identity understood and accepted in writing | UN-09, UN-10, UN-16 | M6 |
| HV-09 | Report fitness | Manager and one outside reader review a weekly, monthly, history, and service report | Understood without the tool; status, limits, and unqualified methods clear; signed | UN-14, UN-15 | M6 |
| HV-10 | Next cycle | Generate the schedule from 7 June 2027 and review it against the QA matrix | Every cadence met or the exception explained; every week within the cap | UN-01, UN-08 | M7 |
| HV-11 | Shared use | Two people on two computers and the real network drive run scenarios adapted from `rrdb`'s SUAT-1 to SUAT-7 and SUAT-12: view while the other edits, submit during an edit, idle release, takeover after a crash, drive unplugged during a save, upgrade while open, lock race | Every scenario ends as specified; exactly one winner per race round; every record shown as saved is present, and none twice | UN-17 | M4 |
| HV-12 | Photo identification | At least 100 photos from routine work (REF-PH), about half of objectives, go through the inbox; suggestions compared with the staff's list, separately for barrel text and for name and time | Legible barrel of a listed objective: first suggestion right for at least 95%. Any suggestion shown as confident: wrong for at most 1%. No photo filed without confirmation | UN-02, UN-09 | M4 |

---

## 5. V&V by milestone

| Milestone | Activities | Gate |
|---|---|---|
| M0 | Requirements review; trace check; page mock-ups with two operators | Plan approved |
| M1 | Verification of all M1 requirements; HV-01 on the live workbook; first lock race on the real drive | All M1 Musts pass; workbook reconciled |
| M2 | Verification of M2; first real backup | All M2 Musts pass; values equal |
| M3 | Verification of M3; release and signature failure cases | All M3 Musts pass |
| M4 | Packaged-program tests, IQ/OQ, HV-02, HV-07, HV-11, HV-12; HV protocols approved | No open Critical or Major anomaly |
| M5 | HV-03, reviewed each week | Differences explained |
| M6 | HV-01 repeated for the final import, HV-04, HV-05, HV-06, HV-08, HV-09; V&V summary | All Musts verified; release signed |
| M7 | HV-10 | Schedule approved |

A milestone's earlier tests run again at every later one.

---

## 6. Anomalies

Logged as GitHub issues labelled `anomaly`, with the widgets' severities:

- **Critical:** wrong value or status, data loss, unauthorised release, or a
  silent failure.
- **Major:** a requirement is not met, with a workaround.
- **Minor:** cosmetic or convenience.

No release with an open Critical anomaly. An open Major anomaly needs risk
acceptance signed by the facility manager. Each fix brings a regression test.

---

## 7. Change control after v1.0

| Change | Needed before use |
|---|---|
| Hub code | Pull request, full automated tests, tests of affected risk controls |
| Database schema | As above, plus a migration test on a copy of the live database |
| Widget version | Adapter tests with the new version; HV-02 comparison on a stored set; assessment of baselines and qualifications (STU-03) |
| Limits, baselines, qualification | Signature in the hub; no code change |
| Cadence, forms, metric definitions | Reviewed configuration version |
| Requirements | Pull request that changes PLAN, this plan, and the matrices together |

---

## 8. Records

| Record | Location | Signed by |
|---|---|---|
| Plan, V&V plan, trace matrices | This repository, per release | Facility manager |
| Automated test and requirement coverage reports | CI, attached to each release | – |
| HV protocols and reports | [`docs/validation/`](validation/PROTOCOLS.md) (raw evidence on shared storage, with hashes) | Facility manager |
| IQ/OQ record | From `selftest`, per computer and shared drive | Facility manager |
| V&V summary and release decision | `docs/validation/`, per release | Facility manager |

PSFWidget's templates for protocols, test records, the anomaly log, and the
V&V summary are used for the hub.
