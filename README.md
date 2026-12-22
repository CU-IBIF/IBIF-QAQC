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

> **Status:** planning, with the first part of M1 (photo inbox) in progress.
> Nothing is validated. The workbook and the existing QC remain the official
> record until the hub is validated (M6).

| Document | Content |
|---|---|
| [Project plan](docs/PLAN.md) | Scope, user needs, requirements, architecture, milestones, risks, open questions |
| [V&V plan](docs/VV_PLAN.md) | Verification matrix, validation studies, acceptance criteria |
| [Source review](docs/SOURCE_REVIEW.md) | Inputs, their coverage, and findings |
| [Trace matrices](docs/TRACE_MATRICES.md), [CSV](docs/traceability.csv) | Generated |

## Photo inbox (in progress)

Suggests what each inspection photo shows, from a printed label, the file name,
and the time taken. It reads PNG, TIFF, and JPEG, works offline, and never
changes or files a photo. There is no Streamlit page yet, only commands.

```
python -m pip install -e .
ibifqa photos demo demo-photos          # generated photos to try
ibifqa photos scan demo-photos          # what each one probably shows
ibifqa photos labels --out labels.pdf   # labels to print at 100%
ibifqa photos check FOLDER answers.csv  # compare with your own answers
```

**Checking real photos without sharing them.** List your photos in
`answers.csv` with the columns `file,point`, using the IDs in
[inspection_points.yaml](src/ibifqa/config/inspection_points.yaml) and leaving
`point` empty when none fits. `check` runs on your computer and prints only
counts, which are safe to share. `--details` also names the files, for your own
use. Do not add real photos to this repository.

Each objective gets its own label. The objectives are not listed yet, so their
labels cannot be printed; add them under `objectives` in the same file.

The list of inspection points is a draft. Results on generated photos say
nothing about recognising real objects by their appearance.

## Development

`python -m pip install -e ".[dev]"`, then `pytest -n auto`, `mypy`, and
`ruff check .`. After changing a need, requirement, risk, or study, run
`python tools/traceability.py`; it reports gaps and regenerates the matrices.

Licensed under the [MIT License](LICENSE).
