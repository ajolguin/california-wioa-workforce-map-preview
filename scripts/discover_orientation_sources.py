"""Probe every center website for machine-readable orientation calendars.

Writes a JSON report and a Markdown summary that rank each site by how it can be
synced: a structured feed (The Events Calendar API, iCalendar, schema.org JSON-LD),
an HTML-only mention that needs a custom adapter or staff entry, or nothing found.
Orientation-titled events in structured feeds that no registry source covers are
listed as candidates. Discovery never publishes listings.

  python3 scripts/discover_orientation_sources.py --output discovery
  python3 scripts/discover_orientation_sources.py --only eastbayworks.com
  python3 scripts/discover_orientation_sources.py --candidates sources/orientation-candidates.json
"""
import argparse
import json
import re
import sys
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from html import unescape
from pathlib import Path
from urllib.parse import urlencode, urljoin, urlsplit
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parent))

from orientations.adapters import NOT_AN_EVENT, ORIENTATION_PATTERN, ics_events, is_orientation, jsonld_events, \
    page_text  # noqa: E402
from orientations.centers import load_centers  # noqa: E402
from orientations.http import FetchError, fetch, site  # noqa: E402
from orientations.registry import load_registry  # noqa: E402

PACIFIC = ZoneInfo("America/Los_Angeles")
EVENT_LINK = re.compile(r"event|calendar|orientation|orientaci|workshop|info(?:rmation)?[-_ ]?session|wioa|webinar",
                        re.I)
HREF = re.compile(r"""<a\b[^>]*?href\s*=\s*["']([^"'#]+)["'][^>]*>(.*?)</a>""", re.I | re.S)
GCAL = re.compile(r"calendar\.google\.com/calendar/(?:u/\d/)?(?:embed|ical)[^\"'\s<>]*?src=([^&\"'\s<>]+)", re.I)
ICS_LINK = re.compile(r"""["']((?:https?:|webcal:)?[^"'\s<>]*(?:\.ics\b|[?&]ical=1|/ical/|iCalendar\.aspx)[^"'\s<>]*)["']""",
                      re.I)
EVENTBRITE = re.compile(r"https?://(?:www\.)?eventbrite\.com/(?:o|e)/[\w-]+", re.I)
PLATFORMS = {
    "the-events-calendar": re.compile(r"tribe-events|/wp-json/tribe/", re.I),
    "wordpress": re.compile(r"/wp-content/|/wp-json/", re.I),
    "modern-events-calendar": re.compile(r"\bmec-(?:wrap|event)", re.I),
    "eventon": re.compile(r"\beventon\b|evo_event", re.I),
    "events-manager": re.compile(r"\bem-(?:calendar|events-list)", re.I),
    "simple-calendar": re.compile(r"\bsimcal-", re.I),
    "civicplus": re.compile(r"civicplus|/Calendar\.aspx", re.I),
    "granicus": re.compile(r"granicus", re.I),
    "squarespace": re.compile(r"static1\.squarespace\.com", re.I),
    "wix": re.compile(r"wixstatic\.com|wix\.com", re.I),
    "drupal": re.compile(r"Drupal\.settings|/sites/default/files/", re.I),
    "localist": re.compile(r"localist", re.I),
    "trumba": re.compile(r"trumba", re.I),
    "timely": re.compile(r"time\.ly|timely-", re.I),
    "outlook-calendar": re.compile(r"outlook\.office365\.com/owa/calendar", re.I),
    "zoom-registration": re.compile(r"zoom\.us/(?:meeting|webinar)/register", re.I),
}
BOT_WALL = re.compile(r"Just a moment|cf-chl|Attention Required|cf-browser-verification", re.I)


def normalize_website(url):
    url = (url or "").strip()
    if url and not re.match(r"[a-z][a-z0-9+.-]*://", url, re.I):
        url = "https://" + url.lstrip("/")
    return url


def snippets(text, limit=3):
    found = []
    cleaned = NOT_AN_EVENT.sub(" ", text)
    for match in ORIENTATION_PATTERN.finditer(cleaned):
        found.append(cleaned[max(0, match.start() - 80):match.end() + 120])
        if len(found) == limit:
            break
    return found


def probe_tribe(base, today):
    params = urlencode(dict(start_date=today, end_date=today.replace(year=today.year + 1), per_page=50))
    try:
        _, body = fetch(f"{base}/wp-json/tribe/events/v1/events?{params}", retries=1, accept="application/json")
        payload = json.loads(body)
    except (FetchError, ValueError):
        return None
    if not isinstance(payload, dict):
        return None
    events = payload.get("events", [])
    found = {}
    for item in events:
        title = unescape(item.get("title", ""))
        if is_orientation(title):
            found.setdefault(title, item.get("url", ""))
    return {"endpoint": f"{base}/wp-json/tribe/events/v1/events", "upcoming": payload.get("total", len(events)),
            "orientationTitles": sorted(found), "orientationUrls": found}


def probe_ics(url, today):
    try:
        _, body = fetch(url.replace("webcal:", "https:", 1), retries=1, allow_offsite_redirect=True)
        events = list(ics_events(body, today, today.replace(year=today.year + 1)))
    except (FetchError, ValueError) as error:
        return {"url": url, "error": str(error)}
    return {"url": url, "upcoming": len(events),
            "orientationTitles": sorted({e["title"] for e in events if is_orientation(e["title"])})}


def probe_site(host, homepage, today):
    report = {"site": host, "homepage": homepage, "platforms": [], "pages": [], "tribe": None, "ics": [],
              "jsonld": [], "googleCalendars": [], "eventbrite": [], "mentions": []}
    try:
        final_url, html = fetch(homepage, retries=1, allow_offsite_redirect=True)
    except FetchError as error:
        report["error"] = str(error)
        report.update(blocked="HTTP 403" in str(error), tier="unreachable")
        return report
    if site(urlsplit(final_url).hostname) != host or urlsplit(final_url).path.rstrip("/") != urlsplit(
            homepage).path.rstrip("/"):
        report["redirectedTo"] = final_url
    if BOT_WALL.search(html[:20000]) and len(page_text(html)) < 600:
        report.update(error=f"{homepage} returned a bot-protection challenge", blocked=True, tier="unreachable")
        return report
    final_host = site(urlsplit(final_url).hostname)
    report["probedSite"] = final_host
    base = f"{urlsplit(final_url).scheme}://{urlsplit(final_url).netloc}"
    candidates = []
    for href, label in HREF.findall(html):
        link = urljoin(final_url, unescape(href.strip()))
        if (urlsplit(link).scheme in {"http", "https"} and site(urlsplit(link).hostname) == final_host
                and EVENT_LINK.search(href + " " + page_text(label)) and link not in candidates and link != final_url):
            candidates.append(link)
    pages = [(final_url, html)]
    for link in candidates[:8]:
        try:
            pages.append(fetch(link, retries=0))
        except FetchError:
            continue
    platforms, ics_urls, gcal_ids = set(), set(), set()
    for url, page in pages:
        report["pages"].append(url)
        platforms.update(name for name, pattern in PLATFORMS.items() if pattern.search(page))
        for raw in ICS_LINK.findall(page):
            if "\\" not in raw:
                ics_urls.add(urljoin(url, unescape(raw)))
        gcal_ids.update(unescape(value) for value in GCAL.findall(page))
        report["eventbrite"].extend(sorted(set(EVENTBRITE.findall(page)) - set(report["eventbrite"])))
        for item in jsonld_events(page, url):
            if is_orientation(item["title"]):
                report["jsonld"].append({"page": url, "title": item["title"], "url": item["url"],
                                         "start": item["start"].isoformat()})
        for snippet in snippets(page_text(page)):
            report["mentions"].append({"page": url, "text": snippet})
    report["platforms"] = sorted(platforms)
    if "the-events-calendar" in platforms or "wordpress" in platforms:
        report["tribe"] = probe_tribe(base, today)
    for calendar_id in sorted(gcal_ids):
        report["googleCalendars"].append(calendar_id)
        ics_urls.add(f"https://calendar.google.com/calendar/ical/{calendar_id}/public/basic.ics")
    report["ics"] = [probe_ics(url, today) for url in sorted(ics_urls)[:6]]
    report["tier"] = tier(report)
    return report


def tier(report):
    if report.get("error"):
        return "unreachable"
    structured = ((report["tribe"] or {}).get("orientationTitles") or report["jsonld"]
                  or any(item.get("orientationTitles") for item in report["ics"]))
    if structured:
        return "feed-with-orientations"
    if report["tribe"] or any(item.get("upcoming") for item in report["ics"]):
        return "feed-without-orientations"
    if report["mentions"] or report["eventbrite"]:
        return "html-mention"
    return "nothing-found"


def structured_titles(report):
    titles = {}
    for title, url in ((report.get("tribe") or {}).get("orientationUrls") or {}).items():
        titles.setdefault(title, url)
    for item in report.get("ics", []):
        for title in item.get("orientationTitles", []):
            titles.setdefault(title, item["url"])
    for item in report.get("jsonld", []):
        titles.setdefault(item["title"], item.get("url") or item["page"])
    return titles


def covered(source, report_hosts, title, url):
    if source["adapter"] == "watch":
        return False
    hosts = {site(urlsplit(source.get(k, "")).hostname) for k in ("url", "page", "calendarUrl", "sitemapUrl")}
    hosts |= {site(urlsplit(p.replace("{month", "")).hostname) for p in source.get("pages", [])}
    if not hosts & report_hosts:
        return False
    if source["adapter"] == "mec":
        return url.rstrip("/").endswith(urlsplit(source["url"]).path.rstrip("/"))
    include = source.get("include")
    return bool(re.search(include, title, re.I)) if include else is_orientation(title)


def find_candidates(reports, sources, reviewed):
    known = {(r["site"], r["title"].casefold()) for r in reviewed}
    found = []
    for report in reports:
        hosts = {report["site"], report.get("probedSite", report["site"])}
        for title, url in sorted(structured_titles(report).items()):
            if any((host, title.casefold()) in known for host in hosts):
                continue
            if any(covered(s, hosts, title, url) for s in sources):
                continue
            found.append({"id": f"{report['site']}:{re.sub(r'[^a-z0-9]+', '-', title.lower()).strip('-')}"[:96],
                          "site": report["site"], "title": title, "url": url,
                          "centerIds": report.get("centerIds", []),
                          "note": "Orientation-titled event in a structured feed; not covered by the registry"})
    return found


TIER_LABELS = {
    "feed-with-orientations": "Structured feed lists orientations (ready to configure)",
    "feed-without-orientations": "Structured feed found, but no orientation titles in the next year",
    "html-mention": "Orientation mentioned only in page text (custom adapter or staff entry)",
    "nothing-found": "No events or orientation mention found",
    "unreachable": "Site could not be fetched",
}


def markdown(reports, sites, candidates, today):
    lines = [f"# Orientation source discovery — {today.isoformat()}", "",
             f"Probed {len(reports)} center websites covering {sum(len(v) for v in sites.values())} centers.", ""]
    if candidates:
        lines += [f"## New candidates not in the registry ({len(candidates)})", ""]
        lines += [f"- **{c['site']}**: {c['title']} — {c['url']}" for c in candidates] + [""]
    for key, label in TIER_LABELS.items():
        group = [r for r in reports if r.get("tier", "unreachable") == key]
        lines += [f"## {label} ({len(group)})", ""]
        for r in group:
            detail = []
            if r["tribe"] and r["tribe"]["orientationTitles"]:
                detail.append("Events Calendar API: " + "; ".join(r["tribe"]["orientationTitles"][:4]))
            for item in r["ics"]:
                if item.get("orientationTitles"):
                    detail.append(f"iCal {item['url']}: " + "; ".join(item["orientationTitles"][:4]))
            if r["jsonld"]:
                detail.append("JSON-LD: " + "; ".join(sorted({e["title"] for e in r["jsonld"]})[:4]))
            if r["eventbrite"]:
                detail.append("Eventbrite: " + ", ".join(r["eventbrite"][:2]))
            if not detail and r["mentions"]:
                detail.append(f"Page text ({r['mentions'][0]['page']}): “{r['mentions'][0]['text'][:160]}”")
            if r.get("redirectedTo"):
                detail.append(f"Center website redirects to {r['redirectedTo']}")
            if r.get("error"):
                detail.append(r["error"] + (" (likely bot protection; needs a feed, partnership or staff entry)"
                                            if r.get("blocked") else ""))
            platforms = ", ".join(r["platforms"]) or "unknown platform"
            lines.append(f"- **{r['site']}** ({len(sites[r['site']])} centers; {platforms})"
                         + "".join(f"\n  - {d}" for d in detail))
        lines.append("")
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--output", type=Path, default=Path("discovery"))
    parser.add_argument("--only", help="Probe a single site, such as eastbayworks.com")
    parser.add_argument("--candidates", type=Path, help="also write uncovered candidates to this JSON file")
    args = parser.parse_args()
    today = datetime.now(PACIFIC).date()
    sources, reviewed = load_registry()
    sites = defaultdict(list)
    homepages = {}
    for center in load_centers():
        website = normalize_website(center.get("website"))
        if not website:
            continue
        host = site(urlsplit(website).hostname)
        sites[host].append(center["id"])
        homepages.setdefault(host, website)
    targets = [h for h in sorted(sites) if not args.only or h == args.only]
    with ThreadPoolExecutor(max_workers=8) as pool:
        reports = list(pool.map(lambda host: probe_site(host, homepages[host], today), targets))
    for report in reports:
        report["centerIds"] = sites[report["site"]]
    candidates = find_candidates(reports, sources, reviewed)
    args.output.mkdir(parents=True, exist_ok=True)
    (args.output / "discovery.json").write_text(json.dumps(reports, indent=2, ensure_ascii=False) + "\n",
                                                encoding="utf-8")
    (args.output / "discovery.md").write_text(markdown(reports, sites, candidates, today), encoding="utf-8")
    if args.candidates and not args.only:
        args.candidates.write_text(json.dumps({"checkedOn": today.isoformat(), "candidates": candidates},
                                              indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    counts = defaultdict(int)
    for report in reports:
        counts[report.get("tier", "unreachable")] += 1
    print(json.dumps({"tiers": counts, "candidates": len(candidates)}))
    for candidate in candidates:
        print(f"::notice::New orientation candidate on {candidate['site']}: {candidate['title']}")


if __name__ == "__main__":
    main()
