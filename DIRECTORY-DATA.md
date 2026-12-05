# Directory publishing

The working preview reads `directory-data.json`. A null section uses the existing center or orientation snapshot. The preview contains two fictional youth program examples in a separate sample section. They appear only under the Sample programs filter and are excluded from approved CSV exports. The preview has no live importer. The private master workbook stays separate from the public repository.

## Publish an approved workbook export

1. Review each proposed listing against its official source and clear the intended use. Add its source URL and verification date in YYYY-MM-DD format. Mark the row **Approved** only after review.
2. For a designated program, use the **Program pathway** column with one of the five names in the preview’s program filter. Add a **Federal grant source URL** for federally funded YouthBuild. Download the intended master tab as CSV. Keep CSVs, review notes, service credentials, and individual contacts outside the repository. The publisher allows only the fields defined in the Python exporter.
3. Run the corresponding command against the current snapshot. Use multiple flags to publish the selected sections together.

   ```sh
   python3 scripts/export_directory.py --programs /path/to/approved-workbook-tab.csv --output directory-data.json
   ```

   The other flags are `--centers` and `--orientations`. Omitted sections keep their previous data. On validation failure, the existing file remains in place. Review large removals before using `--allow-large-removals`.
4. Review the JSON diff, test the preview, and publish only that public snapshot. To roll back, restore the prior reviewed snapshot and redeploy.

## Program coverage

The preview includes a manually checked set of program locations. Each program links to its source and application steps. Titles, addresses, and public intake information come from provider or agency pages. Map coordinates for the new records come from the U.S. Census Geocoder. Existing American Job Center records are shown as WIOA referral centers. Verify Title I funding and an enrollment path before publishing a Local WIOA program. Verify current federal funding and application steps before publishing a YouthBuild program.

Before enabling an automated job, confirm source permissions, the Pathways-owned private service identity, publication ownership, review cadence, and the alert recipient. Fetch proposed source updates into the Import Queue. A separate approved-data export should publish the public snapshot and leave staff edits intact.
