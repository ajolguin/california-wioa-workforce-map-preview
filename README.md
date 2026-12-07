# California Workforce Connections

A static map of California's WIOA workforce system for Pathways Academy Charter School: 182 American Job Centers of California (AJCCs) and affiliates, selected youth and training programs, and an **Orientations & Info Sessions** view. The view lists upcoming sessions synced daily from organizer calendars, alongside listings entered by Pathways staff.

The site is plain HTML and JavaScript with no build step. GitHub Pages serves it from the `deploy` job in `.github/workflows/pages.yml`.

| File | Purpose |
| --- | --- |
| `index.html` | Page layout and styles |
| `workforce-directory.js` | Built-in center list, county shapes and the map |
| `orientation-events.js` | The Orientations & Info Sessions view |
| `directory-data.json` | Published snapshot: programs and orientation listings (null sections fall back to the built-in data) |
| `orientation-sync-status.json` | Health of each orientation source, written by the daily sync |
| `sources/orientation-sources.json` | Registry of organizer calendars and watched pages |
| `scripts/sync_orientations.py` | Daily orientation sync (`scripts/orientations/` holds the adapters and pipeline) |
| `scripts/discover_orientation_sources.py` | Probes every center website for calendars and orientation mentions |
| `scripts/export_directory.py` | Publishes approved rows from the master workbook's CSV exports |
| `google-sheets/` | Apps Script that copies the published listings and sync health into the master workbook |

## Run it locally

```sh
python3 -m http.server 8431
```

Then open <http://localhost:8431/> (or <http://localhost:8431/#orientations> for the Events view). The page needs to be served over HTTP so it can load `directory-data.json`.

## Orientation sync

```sh
python3 -m pip install -r requirements.txt
python3 scripts/sync_orientations.py --dry-run     # fetch every source and print the report; writes nothing
python3 scripts/sync_orientations.py               # update directory-data.json and orientation-sync-status.json
python3 scripts/sync_orientations.py --check       # exit 1 when a person needs to act
```

Each source in `sources/orientation-sources.json` is an organizer's own public calendar. The sync fails closed: a source that can't be verified keeps its last good listings for three days and is then removed. Watched pages raise an alert when their orientation text changes. [DIRECTORY-DATA.md](DIRECTORY-DATA.md#orientation-sync) explains the rules, how to add a source and how to accept a reviewed page change.

**Reading the status.** `orientation-sync-status.json` has `lastRunAt`, a `summary`, and one entry per source with `status` (`ok`, `failed`, `stale`, `needs-confirmation`, `needs-review` or `paused`), `lastSuccessAt`, `consecutiveFailures`, `upcoming`, `lastError` and `warnings`. Each workflow run also prints this as a table on the run page. When something needs a person, the health job opens a GitHub issue titled **Orientation sync needs attention** and closes it once the sync is healthy again.

**Finding new sources.** The weekly *Discover orientation sources* workflow, or

```sh
python3 scripts/discover_orientation_sources.py --output discovery
```

probes all center websites and writes `discovery/discovery.md`. Orientation-titled events in a structured feed that no source covers are saved to `sources/orientation-candidates.json`, and the daily status lists them. Current coverage, and what would raise it, is in [docs/orientation-discovery.md](docs/orientation-discovery.md).

## Tests

```sh
python3 -m unittest
```

## Publishing reviewed directory data

Center and program updates come from the master workbook through `scripts/export_directory.py`. See [DIRECTORY-DATA.md](DIRECTORY-DATA.md).
