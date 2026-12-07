# Directory publishing

The working preview reads `directory-data.json`. A null section uses the existing center or orientation snapshot. The preview refreshes selected orientation calendars daily. Center listings use the reviewed snapshot. The private master workbook stays separate from the public repository.

## Center dates and refresh

September 2026 is the release label on CareerOneStop’s American Job Centers bulk download used for the built-in center directory. The workbook preserves this in **Source snapshot**. A newer date on CareerOneStop’s live finder can coexist with that snapshot. **Last verified** is the date staff checked the individual row. The bulk release label stays in the workbook. The exporter does not set a verification date on its own.

The Pages workflow packages the checked-in center snapshot. It does not contact CareerOneStop, and the CSV exporter only publishes approved workbook data. Live refresh requires a supported source with authorized access. Once that is available, compare on a schedule by stable center ID, retain the last good data on fetch or validation errors, and surface the last successful check. Keep upstream updates subject to review before publication when they conflict with staff edits.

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


## Orientation refresh on the preview

The scheduled Pages workflow checks the next three calendar months daily at 16:23 UTC. It commits successful orientation updates to the preview repository and deploys the resulting snapshot. A failed source retains its previous entries and reports a warning. Dated entries and time-limited manual listings expire in the browser. If both sources fail, the workflow fails and the deployed snapshot stays live.

| Organizer | Official source | Coverage |
| --- | --- | --- |
| Antelope Valley AJCC | [Public event API](https://avworklocal.com/wp-json/tribe/events/v1/events) | Dated WIOA orientations, excluding known holidays |
| Sonoma County Job Link | [Workshops calendar](https://joblink.sonomacounty.gov/workshops/) | Dated English and Spanish orientations |
| Monterey County Works | [Virtual WIOA orientation](https://montereycountyworks.com/job-seekers/wioa-online-orientation/) | Reviewed self-paced orientation |
| Other currently listed organizers | Organizer links in the directory snapshot | Reviewed listings, separate from automated calendars |

The script owns the IDs beginning with `antelope-`, `job-link-orientation-3-2-`, or `orientacion-de-job-link-2-2-`. Preserve those rows when importing reviewed workbook data, and use distinct IDs for staff entries. Review organizer announcements before extending undated listings. A public calendar may list workshops and job fairs without any public enrollment orientations. Confirm the eligible program, venue, local time and organizer link before adding a new source.
