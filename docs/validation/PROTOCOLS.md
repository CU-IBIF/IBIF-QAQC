# Validation protocols HV-01 to HV-12

**Status:** draft for approval. A study starts only after its protocol is
approved. Methods and acceptance come from the [V&V plan](../VV_PLAN.md#4-validation-studies);
this page says how to do each study and what to write down.

**For every study** note: hub version (Settings), computers, names, dates, any
departure from the protocol, and the outcome. Write the result into a copy of
[REPORT_TEMPLATE.md](REPORT_TEMPLATE.md), named `HV-xx_YYYY-MM-DD.md`. Raw
evidence stays on the network drive; the report names each file with its
SHA-256. Real data and photos do not go into this repository. Anything that
does not go as described is a [GitHub issue](../VV_PLAN.md#6-anomalies) labelled
`anomaly`.

| Milestone | Studies |
|---|---|
| M4 | HV-02, HV-07, HV-11, HV-12 |
| M5 | HV-03 |
| M6 | HV-01 (final import), HV-04, HV-05, HV-06, HV-08, HV-09 |
| M7 | HV-10 |

---

## HV-01 Workbook migration

1. Copy the live workbook. Import the copy into a new data folder. Keep the counts
   shown before the import.
2. For each sheet: rows = new + refused. Explain every refused row.
3. **Data** > **Compare** the copy with the hub. Expected: no differences.
4. **Data** > **Export**, then compare the export with the copy. Expected: none.
5. A second person picks 30 rows in the workbook at random, at least 15 from
   Schedule, and compares each with the hub.

*Pass:* 100% of rows accounted for, no wrong value in the 30, no difference in 3
and 4.

## HV-02 Analysis fidelity

1. File at least 30 images through the hub, from at least 2 instruments, for both
   widgets. For each, note when it was taken, filed, and analysed.
2. Analyse them on the workstation and file the results in the hub.
3. Export the same sessions from each widget as CSV.
4. Compare every stored value, and the instrument, objective, and task.
5. Check that **Results** lists no image as still waiting, and that no microscope
   computer ran an analysis.

*Pass:* all values equal; every session in the right place; nothing left out
without a notice.

## HV-03 Parallel run (weeks 17–20: 29 March to 23 April 2027)

Each record is entered **once**. See [PARALLEL_RUN.md](PARALLEL_RUN.md).

*Pass:* no lost record; every difference explained; every event the existing QC
found is also in the hub; no missed analysis without a notice; 30 random records
agree with their source.

## HV-04 Fault scenarios

On a copy of the data folder (restore a snapshot into a test folder). Write down
the assessment and state **before** each case, then do it.

| Case | Do | Expected |
|---|---|---|
| 1 Drift | 10 readings, each a little further from the baseline mean, same side | Warning, no later than the 10th |
| 2 Outlier | One value beyond 3 SD | Warning |
| 3 Outside a signed limit | One value above it | Fail |
| 4 Limit not signed | Enter a limit without signature, then a value outside it | No Fail |
| 5 Changed limit | Change a limit from tomorrow | Older results keep their assessment; the change is listed |
| 6 Expired meter | Set the meter's due date to yesterday, enter a reading | Pending |
| 7 New bead lot | File a result with another lot | New chart; method "Not for release decisions" |
| 8 Saturated or too few beads | Analyse such an image | Excluded or refused by the widget; not Pass in the hub |
| 9 Wrong instrument | File a result of one microscope under a task of another | Refused |
| 10 Release without evidence | Put an instrument on hold; release without repeat or criterion | Refused, says what is missing |
| 11 Release by an operator | Same, complete, signed by someone who is not an approver | Refused |
| 12 Done without evidence | Mark a FAST task done without image and note | Refused |

*Pass:* each case ends as expected; no faulty case is shown as Pass; no
unauthorised release.

## HV-05 Service visit

1. Enter the date of a real visit, with its checks before and after. If none takes
   place, use the SP8 visit of 2026-12-17.
2. Follow the visit on **Service** to the release. Before each step, note what the
   page says is missing.
3. Issue the service visit report.

*Pass:* all evidence is linked; what is missing is listed; baseline and status
change only by a person's decision.

## HV-06 Usability

3 to 5 people: manager, operator, volunteer. Give them the
[user manual](../USER_MANUAL.md) 10 minutes before, and a test data folder. Do
not help; note where help was needed. Time tasks 1 and 2 with a watch.

1. A photo of an objective has been e-mailed and is in the inbox. File it and
   finish its task. (5 different photos each)
2. Finish an FAC gauge check, with everything fine.
3. File three images saved with short names.
4. Enter a power reading for four laser lines.
5. Report a problem with one microscope.
6. Find all results of one microscope from last month.
7. Say from the status board which microscopes can be used, and why one cannot.
   (Print one copy in grey.)
8. Manager only: change a limit; decide on a warning; issue the weekly report.

Then the ten questions of the System Usability Scale.

*Pass:* at least 90% of tasks done without help; median of task 1 at most 2
minutes; SUS at least 70; everyone right in task 7.

## HV-07 Backup and recovery

Someone who did not develop the hub, with only [INSTALL.md](../INSTALL.md) §6.

1. Note the version and number of records (Settings), the newest entry (Data >
   History), and the time of the newest snapshot.
2. Pretend that the data folder is lost: **rename** it, do not delete it.
3. Restore from the snapshot drive into a new folder. Note start and end.
4. Compare the number of records with the snapshot's manifest. Run **Data** >
   **Check files**.
5. List what was entered after the snapshot and is now missing.
6. Rename the original folder back.

*Pass:* counts and hashes equal those of the snapshot; at most one day of editing
lost; done within one working day.

## HV-08 Records and approval

A reviewer from outside the project.

1. Draw 10 results with **Draw a sample to check against the sources**. Follow each
   under **Data** > **Search** from task to raw file and reviewer.
2. Read the history of one month (Data > History). Look for changes without a
   reason.
3. Try to sign a limit: as someone who is not an approver; as an approver with a
   wrong passphrase; with an approver's passphrase from another Windows account.
4. Read the known limits of identity in [STATUS.md](../STATUS.md) and accept them
   in writing, or not.

*Pass:* all 10 chains complete, or their gap already listed by the hub; every
attempt in 3 refused; 4 accepted.

## HV-09 Report fitness

The manager and one reader from outside read a weekly, a monthly, an instrument,
and a service report, without the hub. Each answers: Which instruments cannot be
used, and why? Which results failed, and against which limit? Which methods are
not qualified? Which report is the newest revision? What is missing?

*Pass:* all answers right; both sign.

## HV-10 Next cycle

1. **Schedule** > **Continue or rebuild the schedule** from 7 June 2027, 26 weeks.
2. Compare with the QA matrix: every test at least as often as required.
3. List weeks above the cap and tests that are missing, with a reason for each.
4. Add service visits and validation by hand. An approver signs.

*Pass:* every cadence met or the exception explained; every week within the cap.

## HV-11 Shared use

Two people, A and B, two computers, the real network drive, a test data folder.

| Step | Do | Expected |
|---|---|---|
| 1 | Both open the hub | Each sees the other in the sidebar |
| 2 | A: **Start editing**. B: try to finish a task | B's buttons are disabled and name A; B can look at everything |
| 3 | A changes a task; B waits a minute | B is told that something changed; after **Refresh** B sees it |
| 4 | Both open the same form without editing on; A saves, then B saves other values | B is told that it was changed; nothing of A's is lost |
| 5 | A stays idle for 30 minutes while editing | A is warned, then editing ends; B can start |
| 6 | A: **Start editing**, then end the hub in the Task Manager. B waits 10 minutes | B is offered to take over; the history shows it |
| 7 | A unplugs the network and saves; plugs in again | "Not saved"; nothing half saved; the draft is still there |
| 8 | B starts a newer version while A is open (only if there is one) | Nothing is upgraded while A is open; afterwards a copy is kept |
| 9 | `ibifqa race NEW_FOLDER --computers 2 --saves 50` on both, three times with a new folder each | Each says 100 saves, all there once |
| 10 | `tools/load_test.py` on the drive, or note times with a watch | Pages within 3 s, saves within 5 s, in 95 of 100 cases |

*Pass:* every step ends as described; every record shown as saved is there, once.

## HV-12 Photo identification

1. Collect at least 100 photos of routine work, about half of them objectives. Keep
   them at the facility.
2. Before using the hub, one person writes `answers.csv` (`file,point`), and marks
   for each objective whether its writing can be read by eye.
3. For each microscope: `ibifqa photos check FOLDER answers.csv --details`, with
   `--data DATA_FOLDER`.
4. Keep the printed counts. Look at every wrong suggestion.
5. File 10 of the photos in the inbox and check that none is filed without a click.

*Pass:* legible barrel of a listed objective: first suggestion right in at least
95%. Suggestions shown as confident: wrong in at most 1%.
