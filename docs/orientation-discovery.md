# Orientation source discovery and coverage

Checked on 2026-12-07 by `scripts/discover_orientation_sources.py`, which probes every center website on the map for The Events Calendar's API, iCal feeds and schema.org event data, then follows event and calendar links. The weekly *Discover orientation sources* workflow repeats this and uploads the full report as an artifact. This page is the reviewed summary, with a next action for each site.

## Where coverage stands

The map lists 182 centers. 174 have a website, which come down to 84 distinct sites. 8 centers have no website.

| Coverage | Centers | How it works |
| --- | --- | --- |
| Synced from an organizer calendar | 12 | Listings come from the organizer's own calendar, are re-checked daily, and are removed if the calendar can't be verified for 3 days. |
| Staff listing whose page is watched | 10 | Staff enter the schedule. The sync alerts when orientation text on the page changes. |
| No machine-readable schedule yet | 160 | See the next actions below. |

The synced calendars also publish one session outside a map center (Rubicon's session at Martinez Adult Education).

Scraping cannot cover every center. Many centers publish no schedule at all, some sites block automated requests, and some publish their schedule only as images or prose. The only reliable way to reach full coverage is for each board to publish orientations in a calendar feed. Most of these sites already run one.

### What would add the most coverage

1. **Ask boards that already run a calendar to post orientations in it.** 17 sites (34 centers) have The Events Calendar or a similar feed with no orientation events. When orientations are added there, each one becomes a registry entry with no new code. The same goes for goldensierra.com and work2future.org, whose feeds list other information sessions.
2. **Ask blocked sites for a feed or a partnership.** 8 sites covering 33 centers return HTTP 403 to automated requests, most likely bot protection (for example ajcc.lacounty.gov with 12 centers, Kern with 10, Riverside with 6). The sync does not try to get around this. A public iCal URL, an allow-listed feed, or a shared calendar would work.
3. **Fix stale center website URLs** in the center snapshot: ewdd.lacity.gov, longbeach.gov, seta.net, sacramentoworks.org, monocounty.ca.gov, gohumco.com (404s or redirects to unrelated pages), worknetmerced.com → prosperoworkforce.com, workforce.ocgov.com → workforce.oc.gov, santa-ana.org → santa-ana.gov, joblinksonoma.org → joblink.sonomacounty.gov, and the 4 EDD websites saved without `https://`.
4. **Staff entry plus a watch** for centers whose schedule is only in page text (17 sites). Add the staff listing, then add a `watch` source so a change on the page raises an alert.

### Decisions for staff

- **The Unity Council (Oakland).** Its website says Spanish orientations on Mondays and English on Wednesdays at 2 p.m. The East Bay Works calendar shows Spanish on Mondays *and Fridays*. Not published until the Unity Council confirms.
- **Candidates excluded on purpose** (recorded under `reviewedCandidates` in the registry): East Bay Works' HERO grant and Opportunity Junction sessions (grant or third-party programs), work2future's layoff sessions (rapid response), Golden Sierra's dual enrollment sessions (not WIOA). Still open: East Bay Works' "No Cost Job Training Programs and Career Services" and Workforce Alliance of the North Bay's Job Corps information session.

## Accuracy problems found in the sources

- **East Bay Works (Modern Events Calendar).** The calendar's structured data shifts most times by the UTC offset (a 10 a.m. session appears as 2 a.m.), but not all of them. The per-event iCal export has the right start time, but sometimes ends a series on the series' last date and gives boilerplate locations. The `mec` adapter takes dates from the iCal recurrence and requires the same time of day in the iCal export, on the event page and on the calendar tile, or the source fails.
- **Coalition for Responsible Community Development.** The Events Calendar API returns each occurrence about 82 times (656 rows for 8 sessions in four weeks). Duplicates are removed, and the horizon is kept short so the API is not asked for too many pages.
- **Foothill Workforce Development Board.** The feed's venue has no ZIP code. The address is set in the registry and must still appear on the board's homepage on every run.
- **Rubicon at Martinez.** The iCal export and event page say Dec 8–9 for a 1–2 p.m. session, while the calendar shows Dec 8 only. Only Dec 8 is published.
- **Antelope Valley.** One feed event (9 a.m.–2 p.m.) stands for two sessions. The listing says "9 a.m. and 2 p.m." and the run fails if the description stops saying so.
- **The staff row for Vernon-Central** pointed to a misspelled domain (coalitioncrd.org). It is now replaced by the organizer's calendar.

## All center websites

Coverage is *synced* when at least one center on the site is fed by a registry calendar, and *watched* when only a watched page backs its listing.

| Website | Centers | Tier | Coverage | Next action |
| --- | --- | --- | --- | --- |
| coalitionrcd.org | Vernon-Central/LATTC WorkSource Center | Feed with orientations | synced | Synced (`crcd-vernon-central`) |
| eastbayworks.com | East Oakland Neighborhood Career Center +2 | Feed with orientations | synced | Synced: Concord, Oakland virtual, Martinez (`mec`). Unity Council sessions need a staff decision (conflict); East Oakland has no listed session |
| fwdbworks.org | Foothill Employment and Training Connection | Feed with orientations | synced | Synced (`fwdb-pasadena`) |
| goldensierra.com | America’s Job Center of California Roseville | Feed with orientations | — | Only "Dual Enrollment Info Session" (not WIOA); ask for orientations in its Events Calendar |
| joblinksonoma.org | North Bay Workforce Services +1 | Feed with orientations | synced | Synced (`sonoma-job-link`); fix the stale website URL → joblink.sonomacounty.gov |
| ocworkforcesolutions.com | Orange County Workforce Solutions Center Joint F +2 | Feed with orientations | synced | Synced (`oc-workforce-solutions`) |
| santa-ana.org | Santa Ana WORK Center | Feed with orientations | synced | Synced (`santa-ana-work-center`); fix the stale website URL → santa-ana.gov |
| work2future.org | work2future Gilroy Job Center +1 | Feed with orientations | — | Only rapid-response "Layoff Assistance" sessions; ask for orientations in its calendar |
| employmentconnect.org | EDD State of California - Redding +4 | Feed, no orientations | — | Has a calendar feed without orientations: ask the center to post orientations there (then it is config only) |
| fresnoeoc.org | Reverend Swillis Neighborhood Youth Center (NYC) | Feed, no orientations | — | Has a calendar feed without orientations: ask the center to post orientations there (then it is config only) |
| gsul.org | Greater Sacramento Urban League | Feed, no orientations | — | Has a calendar feed without orientations: ask the center to post orientations there (then it is config only) |
| humboldtgov.org | Humboldt Workforce Coalition | Feed, no orientations | — | Has a calendar feed without orientations: ask the center to post orientations there (then it is config only) |
| lfcd.org | Lao Family and Community Development, Inc. (WIOA | Feed, no orientations | — | Has a calendar feed without orientations: ask the center to post orientations there (then it is config only) |
| maderaworkforce.org | Madera Workforce Assistance Center | Feed, no orientations | — | Has a calendar feed without orientations: ask the center to post orientations there (then it is config only) |
| morenovalleybusiness.com | Moreno Valley Business and Employment Resource C | Feed, no orientations | — | Has a calendar feed without orientations: ask the center to post orientations there (then it is config only) |
| novaworks.org | NOVAworks | Feed, no orientations | — | Has a calendar feed without orientations: ask the center to post orientations there (then it is config only) |
| sacramentoworks.org | La Familia AJCC | Feed, no orientations | — | Fix the stale website URL (the domain now points to a seta.net sign-up page) |
| sacworks.seta.net | Florin AJCC +3 | Feed, no orientations | — | Has a calendar feed without orientations: ask the center to post orientations there (then it is config only) |
| sfgoodwill.org | Goodwill Centralized Job Center | Feed, no orientations | — | Has a calendar feed without orientations: ask the center to post orientations there (then it is config only) |
| solanoemployment.org | America’s Job Center of California - Fairfield +1 | Feed, no orientations | watched | Watched (`watch-solano-fairfield`); staff Meet & Greet listing |
| trivalleycareercenter.org | Tri-Valley Career Center | Feed, no orientations | — | Watched (`watch-tri-valley`); monthly HTML table, so staff entry, or ask that its Events Calendar include orientations |
| wlcac.org | Southeast Los Angeles Worksource Center (managed | Feed, no orientations | — | Has a calendar feed without orientations: ask the center to post orientations there (then it is config only) |
| workforce-connection.com | FRS Mendota-Workforce Connection +4 | Feed, no orientations | — | Has a calendar feed without orientations: ask the center to post orientations there (then it is config only) |
| workforce.org | East County Career Center +3 | Feed, no orientations | — | Has a calendar feed without orientations: ask the center to post orientations there (then it is config only) |
| workforce.sbcounty.gov | East Valley America’s Job Center of California- +2 | Feed, no orientations | — | Has a calendar feed without orientations: ask the center to post orientations there (then it is config only) |
| edd.ca.gov | America’s Job Center of California- Fremont +4 | Page text only | — | EDD office pages with only the statewide orientation video; add https:// to the 4 websites missing it |
| edenareaonestop.org | Eden Area AJCC | Page text only | watched | Watched (`watch-eden-area`); staff entry from the workshops page |
| egace.egusd.net | AJCC Elk Grove | Page text only | — | Watched (`watch-elk-grove`); staff entry |
| elproyecto.us | El Proyecto WorkSource-OneStop, Sun Valley | Page text only | — | Mentions orientations in page text only: staff entry + watch, or ask for a feed |
| monroviaadultschool.com | Monrovia Adult School Career Center | Page text only | — | Mentions orientations in page text only: staff entry + watch, or ask for a feed |
| montereycountyworks.com | Monterey County Satellite AJCC +2 | Page text only | watched | Watched (`watch-monterey`); on-demand orientation listed by staff |
| ohlone.edu | Ohlone Tri-Cities Career Center | Page text only | — | Mentions orientations in page text only: staff entry + watch, or ask for a feed |
| sbcjobs.org | San Benito County AJCC | Page text only | — | Mentions orientations in page text only: staff entry + watch, or ask for a feed |
| sbwib.org | Gardena South Bay One Stop Business and Career C +1 | Page text only | — | Watched (`watch-south-bay`); dates are in images, so staff entry |
| southbay1stop.org | South Bay One-Stop Business & Career Center - Ca +1 | Page text only | — | Same program as sbwib.org (watched); staff entry |
| thesmartcenter.biz | Smart Workforce Center +4 | Page text only | — | Mentions orientations in page text only: staff entry + watch, or ask for a feed |
| unitycouncil.org | The Unity Council Career & Resource Center +1 | Page text only | watched | Watched (`watch-unity-council`); schedule conflict needs staff confirmation before listing |
| wojrc.org | West Oakland Neighborhood Career Center | Page text only | synced | Watched (`watch-west-oakland`); orientations paused until Jan 13, 2027 |
| workforcealliancenorthbay.org | CareerPoint Marin +2 | Page text only | — | Mentions orientations in page text only: staff entry + watch, or ask for a feed |
| workforcescc.com | Capitola Career Center - America’s Job Center of +2 | Page text only | watched | Watched (`watch-santa-cruz`); on-demand orientation listed by staff |
| worknetmerced.com | EDD Merced WSB / Merced County Worknet +1 | Page text only | — | Fix the stale website URL → prosperoworkforce.com; ask for the "Prospero Orientation" schedule or a feed |
| yoloworks.org | YoloWorks! Career Center-West Sacramento +1 | Page text only | — | Mentions orientations in page text only: staff entry + watch, or ask for a feed |
| afwd.org | Alliance for Workforce Development Inc. - Sierra +6 | Nothing found | — | No public schedule found: ask the center for its orientation schedule or a feed |
| alameda.edu | Alameda One Stop Career Center | Nothing found | — | No public schedule found: ask the center for its orientation schedule or a feed |
| asianresources.org | Asian Resources, Inc. (ARI) AJCC | Nothing found | — | No public schedule found: ask the center for its orientation schedule or a feed |
| burbanklibrary.org | Job Connect | Nothing found | — | No public schedule found: ask the center for its orientation schedule or a feed |
| cflckids.org | Hemet Youth Opportunity Center +2 | Nothing found | — | No public schedule found: ask the center for its orientation schedule or a feed |
| ci.richmond.ca.us | RichmondWORKS | Nothing found | — | No public schedule found: ask the center for its orientation schedule or a feed |
| colusa1stop.org | Colusa County One-Stop Partnership | Nothing found | — | No public schedule found: ask the center for its orientation schedule or a feed |
| countyofsb.org | American Job Center of California- Santa Barbara +1 | Nothing found | — | No public schedule found: ask the center for its orientation schedule or a feed |
| ewdd.lacity.gov | Watts/Los Angeles Worksource Center +1 | Nothing found | — | Fix the stale website URL (redirects to cid.lacity.gov); ask LA City EWDD for a WorkSource orientation feed |
| facebook.com | Job Training Center of Tehama County | Nothing found | — | Facebook page only; ask the center for a calendar |
| gohumco.com | The Job Market | Nothing found | — | Fix the stale website URL (redirects to an unrelated humboldtgov.org page, or times out) |
| hubcities.org | Slawson AJCC +1 | Nothing found | — | No public schedule found: ask the center for its orientation schedule or a feed |
| ivworkforce.com | America’s Job Center of California Winterhaven ( +2 | Nothing found | — | No public schedule found: ask the center for its orientation schedule or a feed |
| jvs-socal.org | Veterans AJCC | Nothing found | — | No public schedule found: ask the center for its orientation schedule or a feed |
| mcscalifornia.com | Harbor Gateway WorkSource Center & AJCC +2 | Nothing found | — | No public schedule found: ask the center for its orientation schedule or a feed |
| mljt.org | Mother Lode Job Training - Amador +3 | Nothing found | — | No public schedule found: ask the center for its orientation schedule or a feed |
| nationsfinest.org | Nations Finest Office | Nothing found | — | No public schedule found: ask the center for its orientation schedule or a feed |
| pacela.org | Downtown/Pico-Union WorkSource Center, Pacific A | Nothing found | — | No public schedule found: ask the center for its orientation schedule or a feed |
| selacowdb.com | SELACO Cerritos AJCC | Nothing found | — | No public schedule found: ask the center for its orientation schedule or a feed |
| selfhelpelderly.org | Chinatown Centralized Job Center | Nothing found | — | No public schedule found: ask the center for its orientation schedule or a feed |
| sf.gov | EDD Workforce Service - San Francisco Civic Cent | Nothing found | — | No public schedule found: ask the center for its orientation schedule or a feed |
| sfhsa.org | Human Services Agency of San Francisco | Nothing found | — | No public schedule found: ask the center for its orientation schedule or a feed |
| sjcworknet.org | Lodi WorkNet Center +3 | Nothing found | — | No public schedule found: ask the center for its orientation schedule or a feed |
| slocalcareers.org | SLO Cal Career-San Luis Obispo | Nothing found | — | No public schedule found: ask the center for its orientation schedule or a feed |
| stanworkforce.com | Modesto American Job Center of California / EDD  | Nothing found | — | No public schedule found: ask the center for its orientation schedule or a feed |
| sutteronestop.com | Sutter County One Stop | Nothing found | — | No public schedule found: ask the center for its orientation schedule or a feed |
| thefccp.org | Folsom Cordova Job Center | Nothing found | — | No public schedule found: ask the center for its orientation schedule or a feed |
| verdugoworks.com | Verdugo Jobs Center | Nothing found | — | No public schedule found: ask the center for its orientation schedule or a feed |
| workforce.ocgov.com | Orange County Workforce Solutions Center | Nothing found | — | Fix the stale website URL → workforce.oc.gov |
| workforce.venturacounty.gov | America’s Job Center of California Oxnard | Nothing found | — | No public schedule found: ask the center for its orientation schedule or a feed |
| workforceventuracounty.org | America’s Job Center of California - Simi Valley | Nothing found | — | No public schedule found: ask the center for its orientation schedule or a feed |
| ajcc.lacounty.gov | Covina AJCC +11 | Unreachable | synced | Antelope Valley is synced from avworklocal.com. The county site blocks automated requests (HTTP 403): ask LA County for a feed or partnership; staff entry meanwhile |
| americasjobcenterofkern.com | America’s Job Center of California - Lamont +9 | Unreachable | — | Blocked (HTTP 403, likely bot protection): ask for an iCal/Events Calendar feed or a partnership; staff entry meanwhile |
| anaheim.net | Anaheim Workforce Connection | Unreachable | — | Blocked (HTTP 403, likely bot protection): ask for an iCal/Events Calendar feed or a partnership; staff entry meanwhile |
| ayela.org | East LA/West San Gabriel Valley AJCC | Unreachable | — | Blocked (HTTP 403, likely bot protection): ask for an iCal/Events Calendar feed or a partnership; staff entry meanwhile |
| countyofglenn.net | Glenn County Community Action Department | Unreachable | — | Blocked (HTTP 403, likely bot protection): ask for an iCal/Events Calendar feed or a partnership; staff entry meanwhile |
| employerstrainingresource.com | EPIC - Envision-Plan-Innovate-Connect | Unreachable | — | Blocked (HTTP 403, likely bot protection): ask for an iCal/Events Calendar feed or a partnership; staff entry meanwhile |
| longbeach.gov | LBWIN Adult Career Services Center +1 | Unreachable | — | Fix the stale website URL (404) |
| monocounty.ca.gov | America’s Job Center of California Mammoth Lakes | Unreachable | — | Fix the stale website URL (404) |
| onestop.yubacoe.org | Yuba County Office of Education Business Center | Unreachable | — | Blocked (HTTP 403, likely bot protection): ask for an iCal/Events Calendar feed or a partnership; staff entry meanwhile |
| rivcoworkforce.org | Indio Youth Opportunity Center +5 | Unreachable | — | Blocked (HTTP 403, likely bot protection): ask for an iCal/Events Calendar feed or a partnership; staff entry meanwhile |
| seta.net | Lemon Hill AJCC +1 | Unreachable | — | Fix the stale website URL (404) |
