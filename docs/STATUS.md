# Status of milestone M1

As of 2026-12-22. M1 is **not finished**: "works" means built and covered by
automated tests on made-up data, not validated.

## Works

| Part | Requirements |
|---|---|
| Append-only records with person, account, computer, and reason; history; corrections | REC-01, REC-02, REC-04 |
| Shared folder, sessions, edit and maintenance locks, takeover, refresh notice | SHR-01 to SHR-08 |
| Saving that cannot overwrite another save or leave half a file | SHR-04, SHR-05, NFR-04 |
| Evidence files by hash; snapshots, thinning, restore | REC-07, REC-08 |
| Data and snapshot folders changed while running | SHR-10 |
| Workbook import with a check first, and export with formulas | REP-01, REP-02, SCH-01 |
| Today: due, overdue, minutes against the cap, moving tasks | SCH-02, SCH-05, SCH-06 |
| Record: tables per task, drafts, plausibility, CO2 error, timer, finishing | SCH-03, SCH-04, COL-01, COL-03, COL-06, COL-08, COL-09 |
| Photo inbox: suggestions, confirmation, filing, link to the inspection, labels | COL-04, COL-10 to COL-12, COL-14, COL-15 |

## Still missing for M1

| Part | Requirements |
|---|---|
| Pages for assets, objectives, materials, and meters, with expiry warnings and merging | AST-01, AST-03 to AST-06 |
| Prefilling from the last approved setup | COL-02 |
| Linking a repeat measurement to the original | COL-07 |
| Pages for deviations and manufacturer service, with computed due dates (their rows can be imported, corrected, and exported) | DEV-01, SVC-01, SVC-02 |
| Taking a photo with the computer's camera | COL-04 |
| Upgrading an older database: a newer one is refused, but there is no older one yet | REC-10 |
| A password for Settings | SHR-10 |

## Needs the facility

- The updated workbook, to repeat the import check.
- The objectives of each microscope, before their labels can be printed.
- A test from two computers on the real network drive. Tests here use several
  processes on one computer, which does not show how that drive behaves.
- A look at the pages, and at the draft lists in `src/ibifqa/config`.

## Known limits

- The Windows account identifies who is signed in, not who is typing (RK-14).
- The network drive must be able to refuse a file name that exists. Windows
  shares do; the hub reports an error where a drive cannot.
- An exported workbook shows its calculated cells after it is opened and
  calculated in Excel.
