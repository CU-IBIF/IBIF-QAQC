# Installing and looking after the hub

For the person who looks after the hub. Daily use is in the
[user manual](USER_MANUAL.md); the analysis workstation has
[its own page](WORKSTATION.md).

## 1. Folders

| Folder | Where | Holds |
|---|---|---|
| Data folder | Network drive; everyone who uses the hub can read and write | Records, photos, reports |
| Snapshot folder | A **different** drive; the same people can write | Copies of the data folder |
| Image folder | Network drive; microscopes and workstation can write | Microscope images, filed by the hub |
| Result folder | Network drive; the workstation can write | Backups of the widgets |

Only the first is needed to start. All can be changed later on **Settings**.
Make them empty. Nobody should change files in the data folder by hand.

## 2. Installing on a computer

**With Python 3.12 or later**, as for the widgets. `python -m pip install .` in a copy of this
repository, then `ibifqa app`.

**Without Python (Windows).** Made only for releases. Take
`ibifqa-Windows.zip` from the
[releases](https://github.com/CU-IBIF/IBIF-QAQC/releases), unpack it to the
computer's own disk, e.g. `C:\Apps\ibifqa`, and start
`ibifqa.exe`. Its window stays open while the hub runs; closing it ends the hub.
Windows may warn that the publisher is unknown, because the program is not
signed.

The hub opens in the browser at 127.0.0.1. Nothing outside this computer can
reach it, and it sends nothing out.

**Making a release** (developer). Start the CI workflow by hand (Actions > CI >
Run workflow); it tests on Windows, which pull requests do not. When it has passed,
push a version tag such as `v0.1.0`. GitHub
builds the download, tries it, and puts it in a draft release, which a person
publishes.

## 3. Checking the installation (IQ/OQ)

On every computer, and again after every update:

1. **Settings** > **Check this computer**. It tries the program, both drives,
   saving from three programs at once, snapshot and restore, the widgets'
   results, and a report. It works in folders of its own and removes them.
2. An approver looks at the result and signs it there with **Accept this
   installation**. The record is also under **Reports** > **Issued**.

Before the hub is set up, the same check runs from the command line and writes
the record as a file:

```
ibifqa selftest DATA_DRIVE_FOLDER --snapshots SNAPSHOT_FOLDER --out FOLDER
```

In the packaged program, write `ibifqa.exe` for `ibifqa`.

| If this fails | Then |
|---|---|
| The drive refuses a name that exists | Do not use this drive: two people could overwrite each other |
| Clock agrees with the drive | Set the computer's clock |
| Snapshot and restore | Check that the snapshot folder can be written |
| Widget … | Check the program's path under **Analysis on this computer** |

**Two computers at once.** Make a new, empty folder on the network drive. Start
this on both within half an hour:

```
ibifqa race THAT_FOLDER --computers 2 --saves 50
```

Both must say `100 saves from 2 programs, all there once`. Delete the folder
afterwards.

## 4. First setup

1. Enter the data folder and press **Create a new one**.
2. **Settings**: name the approvers. Each sets a signing passphrase from their own
   Windows account. Then set the image, snapshot, and result folders.
3. **Data** > **Import**: import the workbook.
4. **Registers** > **Limits**: enter the limits that exist, with their source.

## 5. Updating

1. Take a snapshot (**Settings**), and ask everyone to close the hub.
2. Install the new version next to the old one and start it. If the records need an
   upgrade, it says so and keeps a copy of the old ones.
3. Check the installation again and have it accepted.

An older hub refuses records of a newer one, so update all computers on one day.

## 6. Snapshots and recovery

A snapshot is taken before the first change of each day, checked, and kept: the
last 30, then one for each month. Photos and reports are kept once beside them.

**To restore**, for example after the data folder was lost:

1. Find the newest folder in the snapshot folder under `ibifqa-…`, named by
   date and time in UTC.
2. Make a new, empty folder on the network drive.
3. Run `ibifqa restore SNAPSHOT NEW_EMPTY_FOLDER`. Every file is checked
   against its hash. Nothing is ever restored over existing data.
4. Start the hub on each computer and choose the new folder with **Use this data
   folder**.
5. Enter again what was done since the snapshot. Everyone's own computer may
   still have drafts.
6. **Data** > **Check files** shows whether photos, reports, and images are all
   there.

Microscope images are **not** in the snapshots; they need the drive's own
backup. The databases of the widgets are backed up by the widgets.

**Every month**, or when the hub reminds you: **Data** > **Check files**. It reads
every file again and says what is missing or changed.

## 7. Small things

| Problem | Remedy |
|---|---|
| Someone left with editing on | It ends after 30 minutes without use. If their computer crashed, **Take over editing** appears after 10 |
| Settings password forgotten | `ibifqa reset-password DATA_FOLDER` |
| Signing passphrase forgotten | Another approver: **Settings** > **Change a role** > **Reset their passphrase** |
| The data folder must move | **Settings** > **Move the data to another folder** |
| Other forms, inspection points, metrics, or default cadence | Copy the file from [config](../src/ibifqa/config) into the data folder's `config` folder and change it there |
| How fast is it on our drive? | `python tools/load_test.py make NEW_FOLDER`, then `run NEW_FOLDER` (needs Python) |
