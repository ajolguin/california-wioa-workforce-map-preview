# Directory publishing

## What the map publishes

The map reads `map-data.json`, which `scripts/publish_map.py` builds on every run from three layers:

1. **Reviewed base data.** `directory-data.json` (programs, and orientations kept current by the sync) and the built-in American Job Center list in `workforce-directory.js`.
2. **Accuracy checks** from `listing-health.json`, written once a day by `scripts/check_listings.py`:
   - Every website, application and source link is requested. A 404, 410, a domain that no longer exists, a malformed address or a redirect to an empty placeholder site counts as broken, once per day at most. After two daily failures the link is taken off the listing until someone fixes it. Sites that block automated requests or time out are "could not check", which never counts against a listing.
   - Live-in status is compared with the official sources: the residential filter on the [CCC locations page](https://ccc.ca.gov/locations/) and each California Job Corps campus page's housing section. When an official source disagrees, the map uses the official value. A CCC center whose page says no Corpsmembers are assigned (for example Greenwood, under construction until 2027) is hidden until its page changes. A check that cannot reach an official page keeps the previous result.
   - Programs with `"active": false` in `directory-data.json` are never published.
3. **Staff changes** from the master workbook's Map Changes tab, read through the workbook script's web app feed (`sources/staff-changes.json` holds its address and the last good copy). Each row fixes, adds or hides a listing, or adds or hides an orientation. Rows are validated again here: full https links, a California ZIP, coordinates inside California, a future date for sessions. A row that fails is skipped and its reason is shown next to it in the workbook. Hiding more than 10% of the listings at once is held back as a likely mistake. If the feed can't be read, the last good copy is used.

The results are written to `orientation-sync-status.json` (`staffChanges`, `listingChecks`, `published`), which the workbook shows in its Needs Attention and Sync Status tabs. The health job alerts on a failed feed, withdrawn links and contradicted live-in labels.

## Reviewed base data

The base data is `directory-data.json`. A null section uses the existing center or orientation snapshot. The preview syncs orientation schedules from organizer calendars daily (see Orientation sync below). Center listings use the reviewed snapshot. The private master workbook stays separate from the public repository.

## Center dates and refresh

September 2026 is the release label on CareerOneStop’s American Job Centers bulk download used for the built-in center directory. The workbook preserves this in **Source snapshot**. A newer date on CareerOneStop’s live finder can coexist with that snapshot. **Last verified** is the date staff checked the individual row. The bulk release label stays in the workbook. The exporter does not set a verification date on its own.

The Pages workflow never contacts CareerOneStop. CareerOneStop is not accepting new web API registrations, and its finder blocks automated requests, so the center list is refreshed from a monthly finder export instead. A person downloads the statewide California list from the finder in a browser and uploads it to `sources/careeronestop/`. The next map update runs `scripts/import_careeronestop.py` on it. The steps are in [sources/careeronestop/README.md](sources/careeronestop/README.md).

The import matches centers by CareerOneStop ID, then name and ZIP, then street and ZIP. It applies changed details and places moved or new centers with the U.S. Census geocoder. A center missing from the export stays on the map and is listed in **Needs Attention** for a person to confirm. An export that cannot be read, or that looks like a local search rather than the statewide list, is not imported, and the last good list stays published. Staff fixes from the workbook still apply on top. When Pathways receives an API key, the same comparison can run on a schedule from the API.

## Publish an approved workbook export

1. Review each proposed listing against its official source and clear the intended use. Add its source URL and verification date in YYYY-MM-DD format. Mark the row **Approved** only after review.
2. Download the intended master tab as CSV. Use the **Program pathway** and optional **Federal grant source URL** columns for categorized providers. The labels accepted by the exporter are Local WIOA, California Conservation Corps, Federal Job Corps, Local Conservation Corps, Federally Funded YouthBuild, and YouthBuild. Use YouthBuild when the listing has no federal award source. Keep CSVs, review notes, service credentials, and individual contacts outside the repository. The publisher allows only the fields defined in the Python exporter.
3. Run the corresponding command against the current snapshot. Use multiple flags to publish the selected sections together.

   ```sh
   python3 scripts/export_directory.py --programs /path/to/approved-workbook-tab.csv --output directory-data.json
   ```

   The other flags are `--centers` and `--orientations`. Omitted sections keep their previous data. On validation failure, the existing file remains in place. Review large removals before using `--allow-large-removals`.
4. Review the JSON diff, test the preview, and publish only that public snapshot. To roll back, restore the prior reviewed snapshot and redeploy.

## Preview listings

The 182 resource-center records remain searchable. Individual programs that have published enrollment contacts and addresses are stored as separate records. Local WIOA programs need evidence of Title I funding. Residential status comes from the cited provider. The preview publishes selected campuses and links to full provider directories. Confirm Pathways eligibility for local conservation corps and YouthBuild referrals before claiming that a particular program fulfills the graduation requirement.

## Source checks before kickoff

| Provider | Directory information | Still to verify |
| --- | --- | --- |
| [California Conservation Corps](https://ccc.ca.gov/locations/) | The statewide locator lists addresses and separates residential and non-residential locations. The Los Angeles location page also describes its training areas. | Confirm which training is offered at each location and what reuse terms apply to a scheduled data export. |
| [Job Corps](https://www.jobcorps.gov/explore/center-locations) | There is an official center locator and individual center pages, including campus life information for Long Beach. | Confirm active California sites, actual residence options per site, and whether there is an approved structured export. |
| [Local Conservation Corps](https://ccc.ca.gov/collaborate/local-corps/) | The state certification page identifies certified organizations and links to them. | Verify each provider’s sites, programs, service area, and intake directly. A certified organization may operate several locations. |
| [YouthBuild](https://youthbuild.org/contact-us/) | YouthBuild says its programs are individually operated and directs applicants to local programs. | Use the current locator and provider pages to verify local intake, eligibility, service area, and reuse rights. |

Before enabling an automated job, confirm source permissions, the Pathways-owned private service identity, publication ownership, review cadence, and the alert recipient. Fetch proposed source updates into the Import Queue. A separate approved-data export should publish the public snapshot and leave staff edits intact.


## Orientation sync

Orientation sessions are a staff resource. The public map does not show them, because organizer calendars cover only some centers; the sessions stay in `map-data.json` so the workbook's **Live Orientations** tab can list them for staff.

The scheduled Pages workflow runs five times a day at 1:23, 5:23, 13:23, 17:23 and 21:23 UTC (about 5:23 and 9:23 a.m., 1:23, 5:23 and 9:23 p.m. Pacific in winter). Each run syncs the calendars, runs the daily listing check when it is due, publishes `map-data.json` and deploys. GitHub can delay or skip scheduled runs, so the workbook script also starts a run when the last one is more than 4½ hours old (between 6 a.m. and 9 p.m. Pacific), and starts a quick staff-only run (`staff_only: true`, which skips the calendars and checks) a few minutes after each staff change. It reads the organizer calendars listed in `sources/orientation-sources.json`, updates the orientation list in `directory-data.json`, writes `orientation-sync-status.json`, commits both and deploys the site. The coverage review, with a next action for every center website, is in [docs/orientation-discovery.md](docs/orientation-discovery.md).

### Rules every source follows

- **Only the organizer's own calendar.** Each source is a public feed or page published by the organizer: The Events Calendar's REST API (`tribe`), iCal (`ics`), schema.org event data (`jsonld`), Modern Events Calendar (`mec`) or a sitemap of event pages (`sitemap`). Sites that block automated requests are not worked around.
- **Fail closed.** A source fails when its feed can't be read completely, changes shape, disagrees with itself (for example, a time that differs between the iCal export and the event page), or when most of its matching events fail validation. A failed source publishes nothing new.
- **Validation for every listing.** Each listing needs an orientation title, an upcoming scheduled date within the horizon, a start and end on the same day between 6 a.m. and 9 p.m. Pacific, and an https link on the organizer's site (otherwise the listing links to the source page). In-person listings need a street address, city and California ZIP. Online and in-person are taken from the source or the configuration, and a title that contradicts them is rejected. Holidays come from `closures` and from "closed" events in the same feed. Events that fail are skipped with a warning.
- **Sanity checks against the last good run.** No sessions, when the last good run had some, is a failure. A drop of more than 60% from at least 5 sessions keeps the previous listings until a second daily run confirms it.
- **Last good data, then removal.** A failed source keeps its listings. After `maxStaleDays` (3 by default) without a successful check, its listings are removed and the source is marked `stale`. An unverified schedule is worse than none.
- **Rechecked overrides.** Where the registry supplies something the feed lacks (an address or a ZIP), a `confirm` rule requires the organizer's page to still say it on every run. An override that disagrees with a street number or city in the feed fails validation.

### IDs and staff listings

Synced listings carry `sourceId` and an ID of the form `{sourceId}-{YYYY-MM-DD}-{HHMM}`. Staff listings have no `sourceId`, and the sync never edits them. A source's `replacesListings` names the staff listings (IDs, or prefixes ending in `*`) that its calendar takes over after its first successful run. `legacyIdPrefixes` adopts rows written by the previous sync script. When importing reviewed workbook data, keep rows that have a `sourceId`, and don't reuse those ID prefixes for staff entries.

Pages that only describe a schedule in text are configured as `watch` sources. The sync hashes the text around each orientation mention and marks the source `needs-review` when it changes. It never edits a listing from page text. After checking the page and updating the staff listing it backs (`backsListings`), accept the new text:

```sh
python3 scripts/sync_orientations.py --accept watch-unity-council
```

then commit `orientation-sync-status.json`.

### Health and alerts

`orientation-sync-status.json` is published with the site. It records the last run and, for each source, its status (`ok`, `failed`, `stale`, `needs-confirmation`, `needs-review`, `paused`), last success, consecutive failures, upcoming sessions, last error and warnings. The Events view shows how many organizer calendars are checked and when. A synced listing whose source is currently failing shows when it was last confirmed.

After each scheduled run, the health job runs `sync_orientations.py --check`. It opens or updates one GitHub issue titled **Orientation sync needs attention** when any active source has failed two runs in a row, has gone stale, has an unconfirmed drop, or has a watched page that changed. The failed job also notifies the repository owner by email. The issue is closed automatically once everything is healthy. Each run also writes a summary table to the workflow run page.

The daily commit changes at least `lastRunAt`. That keeps GitHub from disabling the scheduled workflows after 60 days without repository activity.

### Current sources

| Source | Organizer calendar | Notes |
| --- | --- | --- |
| `antelope-valley` | [Antelope Valley AJCC events API](https://avworklocal.com/wp-json/tribe/events/v1/events) | One listing per day for the 9 a.m. and 2 p.m. sessions; the description must confirm both times |
| `sonoma-job-link` | [Sonoma County Job Link calendar](https://joblink.sonomacounty.gov/workshops/) | English and Spanish orientations from the monthly calendar pages |
| `fwdb-pasadena` | [Foothill Workforce Development Board events API](https://fwdbworks.org/wp/events/) | Address and ZIP confirmed on the board's homepage |
| `crcd-vernon-central` | [CRCD events API](https://coalitionrcd.org/programs/workforce-development-for-adults/) | Feed repeats occurrences; venue and Tuesday/Thursday schedule confirmed on the program page |
| `ebw-concord-wioa`, `ebw-oakland-virtual`, `ebw-martinez-wioa` | [East Bay Works calendar](https://www.eastbayworks.com/calendar/) | Modern Events Calendar; time checked against iCal, event page and calendar |
| `oc-workforce-solutions` | [OC Workforce Solutions event pages](https://www.ocworkforcesolutions.com/events) | Online career services information sessions |
| `santa-ana-work-center` | [Santa Ana WORK Center iCal](https://santa-ana.gov/events/?filter_categories%5B%5D=WORK+Center) | Biweekly; the city posts one session at a time |

Staff listings (Monterey, Santa Cruz, Oakland in person, San Pablo, Compton YouthBuild, Solano) stay in the snapshot and are backed by watched pages. The recurring ones carry a `through` date.

### Run it locally

```sh
python3 -m pip install -r requirements.txt
python3 scripts/sync_orientations.py --dry-run                      # fetch and report, write nothing
python3 scripts/sync_orientations.py --only fwdb-pasadena            # sync one source
python3 scripts/sync_orientations.py --check                         # exit 1 when a person needs to act
python3 scripts/discover_orientation_sources.py --output discovery   # probe every center website
python3 -m unittest
```

`--today YYYY-MM-DD` runs the sync as of another Pacific date. `--file` and `--status` point it at other copies of the data.

### Add a source

1. Run discovery for the site (`--only example.org`) and read the organizer's calendar yourself. Confirm the session is an enrollment orientation or information session for WIOA or partner services, and check its venue, time and link.
2. Add an entry to `sources/orientation-sources.json`. Fields shared by all calendar sources: `id`, `organizer`, `venue` (the name shown on the card), `county`, `centerIds`, `adapter`, `url`, `page`, `delivery` (`In person`, `Online` or `from-source`), `include`/`exclude` title patterns, and `verifiedOn`. Optional fields: `urlMustMatch`, `displayTitle`, `when`, `descriptionMustMatch`, `addressOverride` with `confirm`, `expectedWeekdays` (only when the organizer publishes the weekly schedule), `closures`, `horizonDays`, `maxPages`, `minUpcoming`, `maxStaleDays`, `replacesListings`, `legacyIdPrefixes` and `notes`. Each adapter also has its own fields: `pages` and `months` for `jsonld`, `eventId` and `calendarUrl` for `mec`, `sitemapUrl` and `urlPattern` with a `(?P<date>…)` group for `sitemap`.
3. Run `python3 scripts/sync_orientations.py --only NEW-ID --dry-run`, compare every listing with the organizer's page, then run the tests and commit.
4. To stop a source, set `"status": "paused"`. Its listings are removed on the next run.
