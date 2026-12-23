# User manual

Start the hub with `ibifqa.exe` or `ibifqa app`. The first time, choose the
data folder and give your name. The hub knows you by your Windows account, so
work in your own.

One person changes things at a time; everyone can look. A single save needs
nothing special. **Start editing** keeps others from changing anything while you
work.

> Until the hub is validated, the workbook and the existing QC are the official
> record.

## Every day

**Take images.** At the microscope, save each image in the image folder with a
name that starts with the task ID: `Q01-08 SR.czi`.

**Image files.** The hub proposes a full name for each new image. Correct what is
wrong and press the button: images are renamed, sorted, and their tasks done.

**Today.** For everything else, choose an outcome for each task:

| Outcome | Note |
|---|---|
| Done | Only if there is no image, photo, or reading |
| Problem | What the problem is; this opens an entry on **Problems** |
| Deferred | If you like |
| Not applicable | Why |

**Forms.** Only for tasks with readings: power, grid, CO₂, temperature, laser.

**Photo inbox.** Save photos from your e-mail to the inbox folder, or add them on
the page. Confirm what each one shows. Take the top face of an objective first,
then the barrel with its writing.

**Results.** After the workstation has analysed the images, new results appear
here with their task. Look through them and press **File**.

Laser power measured with PowerWidget arrives the same way. The first time, the
page asks which instrument and which laser lines its names stand for. Its values
are marked "PowerWidget" in the Measurements sheet and have their own chart;
what was typed on **Forms** stays apart as "Readings". Once a task has its power
from PowerWidget, its form no longer asks for it.

## Every week: Review

One page lists what needs a decision: warnings, failures, open problems,
overdue tasks, missing links. For each warning or failure choose **Accept** with
a reason, or **Open a problem**. **Review done** finishes the week's review task.

| Assessment | Means |
|---|---|
| Pass | Within its baseline and limit |
| Baseline | Nothing approved to judge it by, or part of the baseline |
| Warning | Unusual against its baseline |
| Fail | Outside an approved limit |
| Pending | Something is missing, such as a valid reference |
| Invalid | Excluded in the widget, with a reason |

"Not for release decisions" means that the method is not qualified yet.

## Now and then

**Setup.** What the QA programme of your facility consists of. A new data folder
names no instruments; it starts with a few usual tests.

- **Instruments**: each with a short ID and a tier, A (used most) to D.
- **Tests**: how many weeks between two tests for each tier, minutes, weekdays, what
  is read or looked at, and which widget analyses the images. Add your own, or
  delete a row to stop one.
- **Photo points**: what inspection photos show, besides objectives.
- **Weekly minutes and start**: the staff time of a week, and whether tests start
  from a general programme or from the IBIF example. A schedule imported
  from the IBIF workbook uses the example by itself.

People and approvers are on **Settings**; references and meters, with what each is
**Used for**, on **Registers**. Then make the schedule on **Schedule** from any Monday.
Every change asks for a reason and stays on record.

**Problems.** Say what was done, plan a repeat if needed, and close it. An
instrument on hold is released only by an approver.

**Service.** Record a visit when it has taken place. The hub finds the checks
around it and says what is missing for the release. If a service task is done but
no visit is recorded, **Today** says so and can add a task for it. A repair that was
not planned goes under **Record a repair visit**, with the vendor, the reason, and the
problem it was for. It does not change when maintenance is next due. The instrument
shows as not released until a check after the repair and an approver's signature.
**All visits** lists maintenance and repairs together.

**Limits** (**Registers**). Anyone can enter one for power, CO₂, grid,
temperature, or a result: at least, at most, or both, in its own unit or in
percent of the baseline. Give the source, and the day it starts.

- An approver types the passphrase in the same step, and the limit is in force.
- What others enter waits for an approver's signature.
- To change a limit, choose the same value and instrument, change the numbers, and
  say why. To end it, empty both numbers.
- **Every change** lists who set what, when, the value before, and why. An old limit
  still judges the results taken while it was in force.
- A limit for one instrument or laser line goes before one for all.

**Baselines** (**Results** > **Trends**). Proposed from 20 results and signed by an
approver. A new one never changes the old one.

**Schedule.**

- **Add a task** for anything that is not planned.
- **Time and frequency of each test**: weeks and minutes for each instrument and
  test. Add or delete rows.
- **Continue or rebuild the schedule**: continue after the last task, or replace
  the open tasks from a Monday on. You see the new schedule first. What is done,
  repeats, service, validation, and tasks you added stay. Replaced tasks are marked as
  cancelled, never deleted. An approver signs.
- **Most minutes in a week** and **Leave out**: change them while you look at the new
  schedule, until it fits your staff time. Both are kept when an approver signs. An
  instrument left out gets no tests until a schedule includes it again.
- **Even out the weeks**: if weeks are above the cap because many tests are due at
  once, the first of each may come late, once and by less than one interval.

**Reports.** Choose one and press **Show**. **Issue** stores it as HTML and PDF
for good. Issuing it again makes a new revision that names the one it replaces.

| Report | Shows |
|---|---|
| Weekly summary | State of the instruments, warnings, problems, finished and late tasks, next week |
| Monthly programme report | Also planned and actual minutes by test, gaps in the cadence, service, changed limits, approvals |
| Instrument history | Charts, problems, visits, checks, and all values over a period |
| Service visit report | The visit, checks and results before and after, release |

**Getting data out.** Every table has a download button for CSV in its corner.
**Trends** has **Chart as PNG**; the picture says what it shows. **Data** >
**Export** makes the whole workbook.

**Comparing.** **Data** > **Compare** shows what differs between a workbook and the
hub, or between two workbooks, by task ID.

## If something goes wrong

- **Not saved**: the message says why. Nothing was changed. If someone else changed
  the same thing, look again and repeat.
- **The data folder cannot be reached**: check the network drive. What you typed on
  **Forms** stays on your computer as a draft.
- **A wrong entry**: **Data** > **Correct a record**. The old value stays in the
  history.
