# Master workbook: the Pathways Map menu

The Apps Script in this folder connects the master workbook to the public map in both directions.

- **Staff → map.** The **Pathways Map → Update the map…** sidebar lets staff fix, hide or add a listing, or add or hide an orientation, without touching raw data. Each change is checked as it is entered (Google locates the address and confirms it's in California, links must be full web addresses, ZIP codes must be Californian) and saved as one row in **Map Changes**. The map reads those rows on every update and reports back.
- **Map → staff.** Every hour the script copies what the map publishes into read-only tabs.

| Tab | What it is |
| --- | --- |
| How to Update the Map | Plain-language instructions for staff |
| Map Changes | Every staff change, newest at the bottom, with its status: **✓ On the map**, **⏳ Waiting for the next map update**, or **⚠ Needs a fix** with the reason |
| On the Map | Every listing students can find right now, with program type, live-in status, address, phone and links |
| Live Orientations | Upcoming orientations and info sessions for staff (the public map does not show them), and whether each came from an organizer's calendar or from staff |
| Needs Attention | Broken links, live-in corrections, changes that need a fix and failing sources, each with what the map already did and what to do |
| Sync Status | Every source behind the map and whether it is working |

Setup hides the older hand-maintained tabs (Centers, Programs, Orientations, the per-provider tabs, Import Queue and so on). Nothing is deleted; **View → Hidden sheets** shows them again.

## Install or update (one time, about 10 minutes)

1. Open the workbook, then **Extensions → Apps Script**.
2. Replace the contents of `Code.gs` with `MapSync.gs`.
3. Click **+ → HTML**, name the file `Sidebar` and paste `Sidebar.html` into it.
4. In **Project Settings**, tick *Show "appsscript.json" manifest file*, then replace `appsscript.json` with the one in this folder. Save.
5. **Deploy → New deployment →** gear icon **→ Web app**. Description: *Map feed*. Execute as: **Me**. Who has access: **Anyone**. Click **Deploy** and approve the permissions. This lets the map read the Map Changes tab. The address only returns the change rows, never the rest of the workbook.
6. Reload the workbook. Choose **Pathways Map → Setup → 1. Set up the workbook** and approve the permissions prompt.
7. Choose **Pathways Map → Setup → 2. Connect to GitHub for instant updates** Paste the **Web app URL** from **Deploy → Manage deployments** (it ends in `/exec`), then a GitHub token (see below). The script checks that the address returns the Map Changes feed before saving it, sends it to the map and turns on instant updates. Run this step again any time to change the address; leave the token blank to keep the one already saved.

When you change `MapSync.gs` later, use **Deploy → Manage deployments → Edit → Version: New version** so the web app keeps the same address.

### GitHub token

On GitHub: **Settings → Developer settings → Fine-grained tokens → Generate new token**. Resource owner: the account that owns the map repository. Repository access: **Only select repositories** → the map repository. Permissions: **Actions: Read and write** (nothing else). Set an expiration a year out and add a calendar reminder to renew it.

Without a token the workbook still works: staff changes reach the map at the next scheduled update (within about 4 hours), and you send the feed address from step 5 to the developer once so it can be added to `sources/staff-changes.json`.

## How updates flow

- The map updates five times a day (about 5 and 9 a.m., 1, 5 and 9 p.m. Pacific).
- With a token, each staff change starts a quick update about a minute later, and the workbook refreshes its tabs about 6 minutes after that. The hourly refresh also starts a full map update if GitHub's schedule has fallen more than 4½ hours behind.
- To undo a change, click its row in **Map Changes** and choose **Pathways Map → Undo the selected change**. The map returns to the original data at the next update.

Run history and errors are under **Executions** in the Apps Script editor.
