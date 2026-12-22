# Status of milestone M1

As of 2026-12-22. "Works" means built and covered by automated tests on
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

Everything planned for M1 is built. Its exit evidence is still open: a
reconciliation of the live workbook, a restore, and one real week as a trial.

## Needs the facility

- A photo of the top face and one of the barrel of each objective, added on the
  Objectives page. This also shows how well real engravings are read: so far
  only drawn ones were tested.
- A look at `src/ibifqa/config/forms.yaml`: which tasks need readings, and which.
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
- A problem on Hold or Restricted cannot be ended yet: that needs an approver's
  signature, which comes with M3.
- What only the hub knows (primary objective, merged entries, service interval,
  agreed date) is not in the exported workbook.
- The Settings password prevents mistakes, not intent: whoever can write to the
  data folder can get around it.
