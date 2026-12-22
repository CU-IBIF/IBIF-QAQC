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

> **Status:** milestone M1 is in progress, for trying out only. Nothing is
> validated. The workbook and the existing QC remain the official record until
> the hub is validated (M6). See [what M1 still needs](docs/STATUS.md).

| Document | Content |
|---|---|
| [Project plan](docs/PLAN.md) | Scope, user needs, requirements, architecture, milestones, risks, open questions |
| [Status](docs/STATUS.md) | What works, what is missing, and what was tested |
| [V&V plan](docs/VV_PLAN.md) | Verification matrix, validation studies, acceptance criteria |
| [Source review](docs/SOURCE_REVIEW.md) | Inputs, their coverage, and findings |
| [Trace matrices](docs/TRACE_MATRICES.md), [CSV](docs/traceability.csv) | Generated |

## Trying the hub

```
python -m pip install -e .
ibifqa app
```

It opens in the browser, from this computer only, and sends nothing elsewhere.
Use an empty test folder at first:

1. Enter the folder and press **Create a new one**, then give your name.
2. On **Data**, import a copy of the workbook. You see a check of every sheet
   before anything is saved.
3. **Today** lists what is due. **Record** is the form for a task. **Photo
   inbox** suggests what each photo shows, for you to confirm.
4. On **Settings**, choose a snapshot folder on a different drive.

Others use the same folder with **Use this data folder**. One person can change
things at a time; everyone can look. To rebuild a lost data folder:
`ibifqa restore SNAPSHOT NEW_EMPTY_FOLDER`.

What each kind of task asks for is in
[forms.yaml](src/ibifqa/config/forms.yaml). To change it or the inspection
points without changing the program, put a copy in the data folder's `config`
folder.

## Photos from the command line

```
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
