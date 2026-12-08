# Master workbook sync

`MapSync.gs` keeps the master directory workbook up to date with what the map publishes. It runs inside the workbook as a bound Apps Script, reads the public `directory-data.json` and `orientation-sync-status.json` from the deployed site, and writes:

| Tab | Contents |
| --- | --- |
| Live Orientations | Every orientation currently on the map, with its origin (organizer calendar or staff listing). Rewritten on each run. |
| Sync Status | Every data source behind the map: the daily sync itself, this workbook mirror, CareerOneStop centers, workbook program and staff listings, each organizer calendar and each watched page. Shows how it updates, whether it is working, when it last updated (Pacific time), record counts and any problem. Rewritten on each run. |
| Import Queue | One new row per source problem or newly discovered orientation. Existing rows are never edited or duplicated. |

It never edits staff tabs (Centers, Programs, Orientations, …). If the site can't be reached, the workbook is left unchanged.

## Install (one time)

1. Open the workbook, then **Extensions → Apps Script**.
2. Replace the contents of `Code.gs` with `MapSync.gs`. In **Project Settings**, tick *Show "appsscript.json" manifest file* and replace it with `appsscript.json` from this folder.
3. Save, reload the workbook, and choose **Map sync → Turn on daily sync**. Approve the permissions prompt (this workbook only, plus reading the public site).
4. Choose **Map sync → Sync now** to fill the tabs immediately.

The daily run happens around 10 a.m. Pacific, after the site's morning refresh. Run history and errors are under **Executions** in the Apps Script editor.
