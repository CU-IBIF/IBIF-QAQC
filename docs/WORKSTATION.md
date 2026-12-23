# Setting up the analysis workstation

The widgets run on one workstation away from the
microscopes. The microscopes' computers only take images and save them on the
network drive, so analysis never keeps anyone from an instrument.

```
microscope ──► image folder ──► filed by the hub ──► widgets on the workstation
                                                           │
                 any computer: Results, Review ◄── backups and reports
```

## At the microscopes

Nothing to install. Save each image in the image folder with a name that starts
with the task ID, e.g. `Q01-08 SR.czi`. If the folder cannot be reached, copy the
images there after the session.

## On the workstation

1. Install the hub and both widgets, in separate Python environments.
2. Write one automation configuration for each widget, as below. The databases
   stay on the workstation's own disk; backups and reports go to the network.
3. Test each with `psfwidget check-config beads.toml` and
   `mtwidget check-config bpae.toml`.
4. In the hub, open **Settings** > **Analysis on this computer** and enter the
   path of each program and of its configuration. This is remembered on the
   workstation only.
5. Also on **Settings**, enter the folder with the backups. This holds for
   everyone.

**Results** then has the button **Analyse new images** on the workstation. The
run goes on if the hub is closed. The widgets can also run by themselves, for
example at night, with Windows Task Scheduler and the same configuration.

### Beads

```toml
[database]
path = "C:/QA/beads.sqlite"

[output]
root = "//server/qa/reports/beads"

[[watch]]                                   # one for each instrument
folder = "//server/qa/images/980"           # filed images, not the top folder
profile = "profiles/lsm980.toml"
patterns = ["*-PSF-*.czi", "*-FAST-*.czi"]

[backup]
folder = "//server/qa/backups/beads"
schedule = "daily 02:00"
```

### BPAE cells

```toml
[database]
path = "C:/QA/bpae.sqlite"

[output]
root = "//server/qa/reports/bpae"

[[watch]]
folder = "//server/qa/images/980"
profile = "profiles/lsm980-mt.toml"
patterns = ["*-PAIR-*.czi"]

[backup]
folder = "//server/qa/backups/bpae"
schedule = "daily 02:30"
```

### Laser power

PowerWidget reads the files of the power meter. In its `config/settings.yaml`:

```yaml
database: C:/QA/powerwidget.sqlite
output_root: //server/qa/reports/power
backup_dir: //server/qa/backups/power
```

Its `config/automation.yaml` names the folders it watches and when it makes the
backup. Let Windows Task Scheduler call `powerwidget run --config C:/QA/config`
every few minutes. The hub does not start it, so leave it out of **Analysis on this
computer**; enter its backup and report folders on **Settings** like the others.

The meter's program names its files itself. Save them in a folder that starts
with the task ID, e.g. `Q05-07 power`, and the hub finds the task.

### Folders

**Watch the instrument's folder, not the top of the image folder.** A new file at
the top is still being saved or about to get its full name. Once filed, its name
and place do not change, and the name carries the test, so each widget finds
only its own images.

## Is anything left behind?

**Results** lists filed bead and BPAE images without a result under **Waiting for
analysis**, and says so when the workstation stops delivering.
