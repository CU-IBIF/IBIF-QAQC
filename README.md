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

> **Status:** milestones M1 to M4 are built, for trying out only. Nothing is
> validated. The workbook and the existing QC remain the official record until
> the hub is validated (M6). See [what is still needed](docs/STATUS.md).

| Document | Content |
|---|---|
| [Project plan](docs/PLAN.md) | Scope, user needs, requirements, architecture, milestones, risks, open questions |
| [User manual](docs/USER_MANUAL.md) | Daily, weekly, and occasional work |
| [Installing and looking after the hub](docs/INSTALL.md) | Installation check, updates, snapshots, recovery |
| [Status](docs/STATUS.md) | What works, what is missing, and what was tested |
| [Analysis workstation](docs/WORKSTATION.md) | Setting up the widgets away from the microscopes |
| [V&V plan](docs/VV_PLAN.md) | Verification matrix, validation studies, acceptance criteria |
| [Validation protocols](docs/validation/PROTOCOLS.md), [parallel run](docs/validation/PARALLEL_RUN.md) | How each study is done; drafts for approval |
| [Source review](docs/SOURCE_REVIEW.md) | Inputs, their coverage, and findings |
| [Trace matrices](docs/TRACE_MATRICES.md), [CSV](docs/traceability.csv) | Generated |

## How the work flows

| Where | What |
|---|---|
| Microscope | Take the image and save it in the image folder, with a name that starts with the task ID. Nothing else runs there. |
| Analysis workstation | PSFWidget and MicrotubuleWidget analyse the filed images; PowerWidget reads the power files. |
| Any staff computer | The hub: file images, confirm results, review, sign. |

## Trying the hub

```
python -m pip install -e .
ibifqa app
```

It opens in the browser, from this computer only, and sends nothing elsewhere.
Use an empty test folder at first:

1. Enter the folder and press **Create a new one**, then give your name.
2. On **Setup**, add your instruments and look through the tests, then make the first
   schedule on **Schedule**. Or import a copy of the IBIF workbook on **Data**: you
   see a check of every sheet before anything is saved.
3. On **Settings**, choose the image folder and a snapshot folder on a
   different drive.
4. Also there, name the approvers. Each sets a signing passphrase from their own
   Windows account. Baselines, limits, and releases need their signature.
5. Press **Check this computer**, also on **Settings**.

Day to day:

- **Images.** Save them in the image folder with a name that starts with the
  task ID, e.g. `Q01-08 SR.czi`. **Image files** proposes the full name,
  files them, and marks their tasks as done.
- **Tasks without images.** On **Today**, choose an outcome: Done, Problem,
  Deferred, or Not applicable. A note is needed only for a problem, for
  Not applicable, or if a check has nothing else to show.
- **Widget results.** The widgets run on the analysis workstation, never at a
  microscope. **Results** shows which images still wait for analysis and, on the
  workstation, a button to start it. New values appear there from any computer,
  each with its task. Press **File**; they go into the workbook's sheets by
  themselves. [Setting up the workstation](docs/WORKSTATION.md).
- **Readings** (power, grid, CO₂, laser). Fill in the task on **Forms**.
- **Problems.** The outcome Problem opens an entry on **Problems**. Say there what
  was done, plan a repeat if needed, and close it.
- **Once a week.** **Review** lists warnings, problems, overdue tasks, and
  missing links on one page. Only warnings and failures ask for a decision.
  **Review done** also finishes the week's review task.
- **Status** shows which microscopes can be used, and saves a page for users.
- **Service.** Record a visit on **Service**. The checks around it are found by
  themselves; the page says what is missing before release.
- **Photos of objectives.** Photograph the top face first, then the barrel with
  its writing. The first pair goes on **Objectives** and lists the objective;
  later ones go through the **Photo inbox**.
- **Limits.** Enter or change them on **Registers**; every change stays on record.
- **Reports.** Weekly, monthly, instrument, and service reports as HTML and PDF.

The [user manual](docs/USER_MANUAL.md) says more.

```
image folder/
  Q01-08 SR.czi                         new, as saved at the microscope
  980/Q01-08-PAIR-980-20261207/         one folder per visit
    Q01-08-PAIR-980-20261207-01-SR.czi  task-test-asset-date-number-note
```

Others use the same folder with **Use this data folder**. One person can change
things at a time; everyone can look.

What each kind of task asks for, how often each test is done, and what photos
show are set on the **Setup** page. A new programme starts from the general files in
[config](src/ibifqa/config); [config/example](src/ibifqa/config/example) holds the IBIF
programme. A file of the same name in the data folder's `config` folder replaces
the starting one.

## Photos from the command line

```
ibifqa photos demo demo-photos          # generated photos to try
ibifqa photos scan demo-photos          # what each one probably shows
ibifqa photos check FOLDER answers.csv  # compare with your own answers
```

**Checking real photos without sharing them.** List your photos in
`answers.csv` with the columns `file,point`, using the IDs in
[inspection_points.yaml](src/ibifqa/config/example/inspection_points.yaml) and on the
Objectives page, and leaving
`point` empty when none fits. `check` runs on your computer and prints only
counts, which are safe to share. `--details` also names the files, for your own
use. Do not add real photos to this repository.

Add `--data FOLDER` after `photos`, with your data folder, to use the objectives
listed there. `check` then assumes that the right microscope was chosen, as on
the Photo inbox page.

The list of inspection points is a draft. Only drawn barrels
have been read so far, so real engravings need this check.

## Other commands

| Command | Does |
|---|---|
| `ibifqa selftest DRIVE_FOLDER --snapshots FOLDER --out FOLDER` | Checks the installation and writes a record |
| `ibifqa race NEW_FOLDER --computers 2` | Saves from several computers at once, as a test |
| `ibifqa compare WORKBOOK OTHER_OR_DATA_FOLDER --csv FILE` | Lists differences |
| `ibifqa restore SNAPSHOT NEW_EMPTY_FOLDER` | Rebuilds a lost data folder |
| `ibifqa reset-password DATA_FOLDER` | Removes a forgotten Settings password |

## Development

`python -m pip install -e ".[dev]"`, then `pytest -n auto`, `mypy`, and
`ruff check .`. After changing a need, requirement, risk, or study, run
`python tools/traceability.py`; it reports gaps and regenerates the matrices.
To save Actions minutes, pull requests are tested on Linux with Python 3.13 only,
and nothing runs after a merge. Start the CI workflow by hand to include Windows
and Python 3.12; always do so before a release. The program
without Python is built only for a release, or when the Package workflow is
started by hand; do that after a change to the packaging or the dependencies. To
build one yourself, `pip install ".[package]"`, then
`pyinstaller packaging/ibifqa.spec`. `tools/load_test.py` measures a drive with
five years of made-up data. Fonts in reports: DejaVu
([licence](src/ibifqa/fonts/LICENSE_DEJAVU.txt)).

Licensed under the [MIT License](LICENSE).
