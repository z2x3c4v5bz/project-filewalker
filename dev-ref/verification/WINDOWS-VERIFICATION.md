# Windows verification kit

Purpose: answer the assumptions (A-xx) and open issues (OI-xx) of CAD Appendix I that can only be checked on a real Windows PC. FileWalker itself is not written yet; this kit uses one stand-alone script, `windows_probe.py`, and a few manual steps.

Nothing in this kit has been run on Windows by its author. Every result is new data. If a result contradicts the CAD, the result wins and the CAD is corrected.

## Rules

- The script uses only the Python standard library, makes no network access, and writes only to `probe-output/` next to it. That folder is ignored by Git (CAD L.7) because reports may be sensitive.
- It never reads file content unless you run `--hash-bench`, and then it skips cloud-only files.
- Reports contain counts and timings, not file or folder names. Your home folder shows as `~`. Read a report before you share it.
- Use test data or a folder you can afford to touch for steps 9 to 11. Never run the manual steps on data you cannot replace.

## How to run

1. Copy `windows_probe.py` to a folder on the PC you test, for example `C:\Users\<you>\Documents\fw-probe\`. On a company PC, copy it the way a colleague would receive FileWalker, because how it arrives is part of OI-03.
2. Open **Command Prompt** or **Windows Terminal** in that folder.
3. Run the commands below. Each run writes `probe-output\probe-<date>-<time>.json`.
4. Send the report text and your notes (what you saw, any message in full) back to the maintainer, who updates Appendix I and the PV table.

## Steps

| # | Answers | What to do | Record |
| :--: | :--- | :--- | :--- |
| 1 | A-01, A-02, A-07, A-10, OI-02 | `python windows_probe.py` (also try `py windows_probe.py`). Run it on every machine of the CAD §6.4 matrix, and as a standard user. | The report. If anything blocks the run, the exact message. In the report: `elevated_IsUserAnAdmin` must be `false`; check Python version, `tkinter`, `sqlite3`, `AppsUseLightTheme`, `ui_language_langid`. |
| 2 | A-06, OI-06 | Read the `long_paths` section of the step 1 report. Do this on at least one PC where `LongPathsEnabled` is 0 (done on a company PC where it is 1: everything worked). | For each length and for plain and prefixed paths: which of create, open_and_hash, rename, move_shutil, delete succeeded, and the `winerror` of each failure. Also `LongPathsEnabled`. |
| 3 | A-03, A-05, OI-05 | In a OneDrive folder, make three small test folders: one with files set to **Free up space** (online-only), one **Always keep on this device**, one with files that are simply downloaded. Run `python windows_probe.py --onedrive "<folder>" --skip-long-paths` for each. | `attribute_combinations` and `cloud_only_files_by_mask` of each. Do online-only files show `RECALL_ON_DATA_ACCESS`, `RECALL_ON_OPEN` or `OFFLINE`? |
| 4 | A-04, TC-NFR03-01 | Before step 3, note in Explorer the **Status** column of the online-only files (cloud icon). Run step 3 twice. Look at Explorer and at the OneDrive tray icon (**Sync activity**) afterwards. | Is every online-only file still online-only? Any download activity? `pass_2_attribute_combinations_identical`. |
| 5 | A-05 | In Explorer open **Properties** of the same test folders. Compare **Size** and **Size on disk** with `logical_size_all_bytes` and `logical_size_cloud_only_bytes`. | The four numbers for each folder. |
| 6 | OI-07 | `python windows_probe.py --hash-bench "<folder of local files>" --max-mb 500 --skip-long-paths`, on an SSD and, if you have one, an HDD. | `runs`. Compare run 1 with the last run (also 1 worker): the difference is the file cache. |
| 7 | A-09, OI-08 | `python windows_probe.py --treeview --skip-long-paths`. Scroll the list, sort is already timed, then close the window. | `insert_seconds`, `sort_seconds`, and whether scrolling felt smooth, in your words. |
| 8 | OI-09 | For each of 100%, 125%, 150% and 200%: set the scale in **Settings > System > Display > Scale**, sign out and in if the app does not follow, then `python windows_probe.py --dpi --skip-long-paths`. | `tk_pixels_per_inch`, `GetDpiForSystem`, and by eye: blurry, too small, cut off, or fine. |
| 9 | A-11 | In a OneDrive folder create a throwaway text file, wait until it syncs, delete it with `python -c "import os; os.remove(r'<path>')"`, wait, then look in the OneDrive web **Recycle bin**. Ask IT how long the tenant keeps deleted items. | Did the deletion reach the cloud? Is the file in the web Recycle bin? Retention period from IT. |
| 10 | OI-04 | In **Command Prompt**: `mkdir C:\fw-ro-test`, then `icacls C:\fw-ro-test /deny "%USERNAME%:(OI)(CI)W"`, then `python -c "open(r'C:\fw-ro-test\x.txt','w')"`. Undo: `icacls C:\fw-ro-test /remove:d "%USERNAME%"`, then `rmdir C:\fw-ro-test`. These commands are the author's best knowledge and untested. | The exception name and `winerror` shown. FileWalker's exit 5 must handle exactly this error. TC-02-02 on the real program comes later. |
| 11 | OI-13 | With `windows_probe.py`: run it by `python`, by `py`, by double-click in Explorer, and by `pythonw windows_probe.py` (no console; the report is the only output). Also try a `.cmd` file next to it containing `@pythonw "%~dp0windows_probe.py"` (double-click it), and a shortcut whose target is `pythonw.exe` followed by the script path. Done on a company PC: `python`, `py` and `pythonw` work; double-clicking the `.py` opens an editor. | Which of the four work for a standard user on a company PC, and any message. |
| 12 | OI-03, A-02 | Get the script the three ways of OI-03: (a) download a zip from GitHub in a browser and extract it with **Extract All...**, (b) clone or copy it locally, (c) receive it through an internal route such as a shared drive. Run it each time. In **Command Prompt** use `dir /r` to see whether a `Zone.Identifier` stream exists; in the file's **Properties** note whether an **Unblock** check box appears. | Every SmartScreen, Smart App Control, AppLocker or Defender message, in full, with the step that caused it. Whether Python ran the file in each case. |
| 13 | OI-01 | Only if you still have the blocked exe from V00: **Event Viewer > Applications and Services Logs > Microsoft > Windows > CodeIntegrity > Operational**, and **AppLocker**. | The event ID and text for the block. Informational only. |

## What this kit cannot answer

- Anything about FileWalker's own behavior: exit codes, theme and language switching in the real UI, the real scan and hash phases. They are verified with the real program (CAD §6.4).
- Whether the policy of one company changes after today. A result is a statement about one machine on one day.
- Step 7 and 8 judgments are human; the numbers support them but do not replace them.
