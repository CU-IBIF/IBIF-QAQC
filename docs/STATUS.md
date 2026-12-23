# Status of milestones M1 to M5

As of 2026-12-23. "Works" means built and covered by automated tests on
made-up data, not validated.

## Works

| Part | Requirements |
|---|---|
| Append-only records with person, account, computer, and reason; history; corrections | REC-01, REC-02, REC-04 |
| Shared folder, sessions, edit and maintenance locks, takeover, refresh notice | SHR-01 to SHR-08 |
| Saving that cannot overwrite another save or leave half a file | SHR-04, SHR-05, NFR-04 |
| Evidence files by hash; snapshots, thinning, restore | REC-07, REC-08 |
| Data and snapshot folders changed while running | SHR-10 |
| Workbook import with a check first, and export with formulas | REP-01, REP-02, SCH-01 |
| Today: due and overdue tasks finished in one table, tasks that look done but are open, minutes against the cap, moving tasks | SCH-02 to SCH-06, COL-06 |
| Forms only for tasks with readings; drafts, plausibility, CO₂ error, laser lines of last time | COL-01, COL-03, COL-08, COL-09 |
| Image files: names proposed, filed by visit, hash and old name recorded, tasks marked as done | COL-05, COL-16, COL-17 |
| Objectives listed from photos of barrel and top face, read offline | COL-13, COL-15 |
| Photo inbox: suggestions, pairs of top face and barrel, confirmation, filing | COL-04, COL-10 to COL-12, COL-14 |
| Registers of instruments and of references and meters, changed in one table; two entries merged | AST-01, AST-03, AST-06 |
| Each reading linked to its reference or meter without typing, and marked if that is expired or pending | AST-04, AST-05, COL-02 |
| Problems: opened by the outcome, closed with what was done; repeats under their own ID | DEV-01, COL-07 |
| Service: next due from the last visit, or marked as worked out from a reported month | SVC-01, SVC-02 |
| Records of an older hub upgraded after a copy is kept; a newer hub's records refused | REC-10 |
| A password for Settings | SHR-10 |
| Widget backups checked and read in a process of their own; values unchanged; other versions refused with a reason | ANA-01 to ANA-03, NFR-05, NFR-06, NFR-09 |
| Results matched to their task by the image itself, its name, or its date, and confirmed in one table; the PSF index, Intensity, and BPAE pairs sheets are then filled | ANA-04, AST-02, REP-02 |
| History only of comparable results; both SR ratios with their direction | ANA-06 to ANA-08 |
| Laser power read from PowerWidget's backups; its instruments and lasers assigned once on the Results page; sessions that were computed again taken over; the Measurements sheet filled, with values typed by hand charted apart as "Readings" | ANA-12, AST-02 |
| Computers that stopped delivering; widget reports and their signatures | ANA-10, ANA-11 |
| Search by any words | REC-06 |
| Workflow with a separate analysis workstation: images waiting for analysis, start of the widgets there only, in a process of their own | ANA-05, ANA-13, NFR-14 |
| Roles, signing passphrases, and signatures that a later change makes invalid | REC-03, REC-11, REC-12 |
| Levey-Jennings charts with baselines, limits, and service visits | CTL-01 |
| Baselines from 20 results, provisional until signed; a new one never changes the old one; limits only with a source and a signature | CTL-03 to CTL-05 |
| One assessment for each result, by PSFWidget's rules; values relative to the baseline | CTL-02, CTL-06, ANA-09 |
| Methods qualified by signature until version, profile, or lot changes; otherwise "Not for release decisions" | CTL-07, STU-02, STU-03 |
| Weekly review on one page; failures shown on the status board until someone decides | DEV-02, DEV-06 |
| Problems: allowed changes of state only; release and easing by signature, with a repeat and a criterion; hold on one mode | DEV-03 to DEV-05 |
| Status board, and a dated page for microscope users | DEV-07, AST-07, NFR-13 |
| From a task to its files, results, decisions, problems, and release, with the gaps | REC-05 |
| Service visits: checks before and after found by themselves, results side by side, signed release; the checks move with a new date | SVC-03 to SVC-05, SCH-09 |
| Repair visits with vendor, reason, and problem; one list of all visits | SVC-06 |
| Cadence coverage and changes; the schedule continued, or rebuilt around what is done | SCH-07, SCH-08 |
| Setup of any facility without a workbook: instruments, tests, photo points, references, weekly minutes; dates follow from the first Monday chosen | SCH-11 |
| Tasks added by hand; a done service without a recorded visit is pointed out and can become a task | SCH-10 |
| Limits entered and changed by users, in force once signed, with every change listed | CTL-04 |
| Register of studies | STU-01 |
| Weekly, monthly, instrument, and service visit reports as HTML and PDF; issued ones never change | REP-04, REP-06, REP-07, REC-12 |
| Tables as CSV; charts as PNG that say what they show | REP-05 |
| Comparison of two workbooks, or of one with the hub; a random sample for a reviewer | REP-03 |
| Photos, reports, and images read again and compared with their hash; reminder after 30 days | REC-09 |
| Installation check on a page or from the command line, accepted by signature; a race between computers | NFR-10 |
| Package without Python, built and tried for a release, or when started by hand | SHR-09 |
| Response with five years of data and five sessions (below) | NFR-03 |

Supported widget databases: PSFWidget version 2, MicrotubuleWidget version 1,
and PowerWidget version 1. The tests read backups that the widgets wrote
themselves, from simulated images, simulated power files, or made-up values
(`tools/widget_samples.py`).

PowerWidget's database is that of commit `57ff352` in its
[pull request 5](https://github.com/CU-IBIF/PowerWidget/pull/5), which was not
merged on 2026-12-23. If the database version changes before the merge, the hub refuses the backup with a
reason until it is adapted.

Everything planned for M1 to M4 is built.

**Response**, measured on one computer with four cores and a local disk: 15,483
entries (260 weeks), five sessions at once, 166 pages and 30 saves. 95% of pages
were ready within 2.4 s (wanted: 3 s) and 95% of saves within 2.7 s (wanted:
5 s). The network drive has not been measured; `tools/load_test.py` does it.

### What ends each milestone

| Milestone | Open evidence |
|---|---|
| M1 | Reconciliation of the live workbook, a restore, one real week as a trial |
| M2 | A real backup of each widget from the analysis workstation, checked against the widget |
| M3 | Fault scenarios with facility staff, from warning to signed release |
| M4 | Signed installation check on each computer; HV-02, HV-07, HV-11, HV-12; [protocols](validation/PROTOCOLS.md) approved |
| M5 | The [parallel run](validation/PARALLEL_RUN.md) itself, 29 March to 23 April 2027. Protocol, comparison, sample, and report template are ready |

## Needs the facility

- A photo of the top face and one of the barrel of each objective, added on the
  Objectives page. This also shows how well real engravings are read: so far
  only drawn ones were tested.
- A look at **Setup** > **Tests**: which tests need readings, and which.
- The analysis workstation set up as in [WORKSTATION.md](WORKSTATION.md), and how
  images get from each microscope to the network drive (plan question 6).
- The names of the approvers, on the Settings page.
- The limits that exist today, entered on **Registers** > **Limits** with their
  source. Until one is signed, no result fails.
- A decision whether to rebuild the schedule, and from which Monday.
- Approval of the [validation protocols](validation/PROTOCOLS.md).
- Later, before the parallel run: a test from two computers on the real network
  drive. Tests here use several processes on one computer, which does not show
  how that drive behaves.

## Known limits

- The Windows account identifies who is signed in, not who is typing (RK-14).
- The network drive must be able to refuse a file name that exists. Windows
  shares do; the hub reports an error where a drive cannot.
- An exported workbook shows its calculated cells after it is opened and
  calculated in Excel.
- Filing reads each image file once to take its hash. For large files on a
  network drive this can take minutes.
- A widget report made before an image was filed names the old file. The hub
  keeps the old name and the hash, which stays the same.
- Gauges and desiccant have no text to identify them. Their photos need a word
  in the file name, or are chosen by hand.
- Results of an image without a task ID in its name are matched by date only and
  have to be ticked by hand.
- MicrotubuleWidget does not record exposure or laser power, so its signal level
  is kept but not shown over time.
- PowerWidget does not store whether a power passed. The hub works out only the
  comparison with the specified minimum; the control rules are the hub's own.
- PowerWidget's events, such as a laser replacement, are not read. A new baseline
  is set in the hub.
- As long as no set point is recorded for a laser, its chart says "do not compare".
- The button **Analyse new images** does not start PowerWidget; its own schedule
  does.
- Without a baseline and a limit every result stays Baseline or Pending. A
  baseline takes at least 5 comparable results; 20 are wanted.
- The hub cannot tell a microscope's computer from another one. It starts an
  analysis only where someone entered a widget under Settings, so leave that
  empty at the microscopes.
- The widgets analyse every image in the folders they watch. An image that is
  filed under a wrong task is analysed with the wrong profile at worst; the
  result still shows the image's name for checking.
- A new schedule has no service visits and no validation work; their dates are
  added by hand.
- No release has been made yet, so there is no download. The workflow that makes
  one runs only on a version tag and has not run.
- The Windows package is not signed, so Windows may warn about it.
- The self-test cannot show how two computers share a drive; `ibifqa race` does.
- Microscope images are checked but not copied into snapshots.
- Three test codes have a fixed meaning: REVIEW is finished by the weekly review, and
  MFG, PRE, and POST belong to service visits. A form for one test on one
  instrument, and plausible ranges of units, are still set in a file
  (`config/forms.yaml` in the data folder).
- What only the hub knows (tests, photo points, primary objective, merged entries, service interval,
  agreed date) is not in the exported workbook.
- The Settings password prevents mistakes, not intent: whoever can write to the
  data folder can get around it.
