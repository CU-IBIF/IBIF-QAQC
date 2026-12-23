# Parallel run (HV-03, milestone M5)

**Status:** draft for approval. 29 March to 23 April 2027, weeks 17 to 20.

The aim is to show that hub and workbook say the same, without typing anything
twice. The workbook stays the official record throughout.

## Before it starts

- [ ] M4 is accepted: IQ/OQ signed on every computer; HV-02, HV-07, HV-11, and HV-12
      passed; no open Critical or Major anomaly.
- [ ] The real data folder exists; its snapshots go to another drive.
- [ ] Approvers are named and have a passphrase.
- [ ] The live workbook is imported, and **Compare** shows no differences.
- [ ] The limits that exist are entered and signed.
- [ ] The workstation delivers both widgets' backups.
- [ ] A reviewer is named who does not enter records.
- [ ] Everyone knows where to type in which week (below).

## Week by week

| Week | From | Type into | Other side |
|---|---|---|---|
| 17 | 29 March | Workbook | Friday: import the workbook into the hub |
| 18 | 5 April | Workbook | Friday: import |
| 19 | 12 April | Hub | Friday: export the workbook from the hub |
| 20 | 19 April | Hub | Friday: export |

Before week 19, import once more, then lock the workbook against typing. Images
are filed and analysed through the hub in all four weeks. The existing QC goes
on unchanged.

If the hub cannot be used for more than a day in weeks 19 and 20, go back to the
workbook, note the day and the reason, and import it later.

## Every Friday (about 20 minutes)

1. Import (weeks 17, 18) or export (weeks 19, 20).
2. **Data** > **Compare**: workbook against the hub. Save the CSV.
3. Explain every line in its column **Explanation**. Expected explanations: the hub
   filled in a value it works out, or a widget result came in through the hub. A
   value typed by a person that differs is an anomaly.
4. List what the existing QC found this week. Find each in the hub: **Review**,
   **Problems**, or a chart. One that is missing is an anomaly.
5. **Results**: is an image still waiting for analysis without a reason?
6. Issue the weekly summary.
7. Fill in one line of the log.

| Week | Differences | Explained | Events of existing QC | Also in the hub | Images late | Records lost | Hub not usable (h) | Issues |
|---|---|---|---|---|---|---|---|---|
| 17 | | | | | | | | |
| 18 | | | | | | | | |
| 19 | | | | | | | | |
| 20 | | | | | | | | |

## At the end

1. The reviewer opens **Data** > **Compare** > **Draw a sample**: 29 March to 23
   April, 30 records. The number of the draw is fixed by the records, so nobody can
   draw again until it looks good. Write the number down.
2. Compare each record with its photo, meter reading, or widget report, and fill in
   **Agrees** and **Remark** in the CSV.
3. Run **Data** > **Check files**.
4. Issue the monthly programme report for April.
5. Write the report from [REPORT_TEMPLATE.md](REPORT_TEMPLATE.md): the log, the four
   CSVs, the sample, and all issues.

## Passed if

- [ ] no record was lost;
- [ ] every difference is explained;
- [ ] every event the existing QC found is also in the hub;
- [ ] no analysis was missed without a notice;
- [ ] all 30 records agree with their source;
- [ ] no Critical or Major anomaly is open.

Otherwise the manager decides whether to fix and repeat weeks 19 and 20, or to
stop. The workbook remains the record either way.
