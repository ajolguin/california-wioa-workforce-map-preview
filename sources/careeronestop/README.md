# CareerOneStop job center export

CareerOneStop is not accepting new web API registrations, and its finder blocks automated requests. Until Pathways has an API key, the California job center list is refreshed by hand once a month:

1. Open the [American Job Center Finder for California](https://www.careeronestop.org/LocalHelp/AmericanJobCenters/find-american-job-centers.aspx?location=California&radius=0&pagesize=500). The page should list every California center (about 180).
2. At the bottom of the list choose **Download**, then **The first 500 centers**, **Excel**, and **Download file**.
3. On GitHub, open this folder, choose **Add file → Upload files**, drop in the downloaded file, and commit to `main`. Delete the previous export in the same commit, or in a second one, so only one export is in the folder.

The upload starts a map update. `scripts/import_careeronestop.py` compares the export with the map:

- Changed names, addresses, phone numbers, emails, websites and hours are applied. A center whose address changed gets a new map pin from the U.S. Census geocoder.
- New centers are added and listed in the workbook's **Needs Attention** tab so someone can check them.
- Centers no longer in the export stay on the map and are listed in **Needs Attention**. Hide one with **Pathways Map → Update the map → Hide a listing** once you confirm it closed.
- An export that cannot be read, or that has far fewer centers than the map (a local search instead of the statewide list), is not imported. The map keeps its current centers and the problem appears in **Needs Attention**.

`last-import.json` records what the last import changed. Staff fixes made in the workbook still apply on top of the imported list.
