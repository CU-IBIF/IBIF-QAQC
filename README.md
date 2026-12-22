# IBIF-QAQC

Tool and documentation for the IBIF / AVT microscope quality assurance and
quality control (QA/QC) programme.

The planned tool, the **IBIF QA Hub**, is a Streamlit application that
organises the collection, analysis, and storage of QA/QC data. It brings
together the operating protocol, the six-month workbook,
[PSFWidget](https://github.com/CU-IBIF/PSFWidget) (beads),
[MicrotubuleWidget](https://github.com/CU-IBIF/MicrotubuleWidget) (BPAE cells), and
[PowerWidget](https://github.com/CU-IBIF/PowerWidget) (laser power). It runs on
each person's computer and shares one data folder on the network drive, with one
person editing at a time.

> **Status:** planning. There is no application code yet. The workbook and the
> existing QC remain the official record until the hub is validated (M6).

| Document | Content |
|---|---|
| [Project plan](docs/PLAN.md) | Scope, user needs, requirements, architecture, milestones, risks, open questions |
| [V&V plan](docs/VV_PLAN.md) | Verification matrix, validation studies, acceptance criteria |
| [Source review](docs/SOURCE_REVIEW.md) | Inputs, their coverage, and findings |
| [Trace matrices](docs/TRACE_MATRICES.md), [CSV](docs/traceability.csv) | Generated |

After changing a need, requirement, risk, or study, run
`python tools/traceability.py`; it reports gaps and regenerates the matrices.

Licensed under the [MIT License](LICENSE).
