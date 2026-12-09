"""Check every listing against the web: broken links, and live-in status against official provider pages.

  python3 scripts/check_listings.py          # at most once every 20 hours
  python3 scripts/check_listings.py --force  # check now

Writes listing-health.json, which scripts/publish_map.py reads:
  links   one entry per URL. "broken" (404, 410 or a domain that no longer exists) counts consecutive
          failures; publish_map.py withdraws a link after two. Blocked or slow sites are "unverified",
          which never counts against a listing.
  liveIn  one entry per Conservation Corps or Job Corps listing. "confirmed" matches the official page,
          "contradicted" carries the official value, "closed" means the official page says the campus is
          not enrolling. A check that cannot reach the official page keeps the previous result.
"""
import argparse
import html
import json
import re
import socket
import ssl
import sys
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from http.client import HTTPException
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

sys.path.insert(0, str(Path(__file__).resolve().parent))

from orientations.centers import load_centers  # noqa: E402
from orientations.http import USER_AGENT, FetchError, fetch, site  # noqa: E402
from sync_orientations import write_json  # noqa: E402

CCC_LOCATIONS = "https://ccc.ca.gov/locations/"
CCC_CARD = re.compile(r'<div class="grid-col dmach-grid-item([^"]*)"[^>]*>.*?data-link-url="'
                      r'https://ccc\.ca\.gov/locations/([a-z0-9-]+)/"', re.S)
CCC_CLOSED = re.compile(r"Status\s+Under Construction|no Corpsmembers are (?:currently )?assigned", re.I)
JOB_CORPS_HOUSING = re.compile(r"\bHousing\b.{0,80}\bdorms?\b", re.I | re.S)
MIN_CCC_LOCATIONS = 15
BROKEN_CODES = {404, 410}
DEAD_REDIRECT = re.compile(r"/wp-signup\.php|[?&]new=|/cgi-sys/suspendedpage|domain(?:s)?-?for-?sale", re.I)
RECHECK_AFTER = timedelta(hours=20)


def text_of(page):
    page = re.sub(r"<script.*?</script>|<style.*?</style>", " ", page, flags=re.S | re.I)
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", page)))


def probe(url):
    """Classify one link: ok, broken (gone for good) or unverified (could not tell)."""
    if re.search(r"\s", url) or not urlsplit(url).hostname or "." not in urlsplit(url).hostname:
        return {"state": "broken", "code": "not a valid web address"}
    try:
        request = Request(url, headers={"User-Agent": USER_AGENT, "Accept": "text/html,*/*"})
        with urlopen(request, timeout=20) as response:
            response.read(2048)
            final = response.url
            if DEAD_REDIRECT.search(final):
                return {"state": "broken", "code": "redirects to an empty placeholder site", "movedTo": final}
            moved = site(urlsplit(final).hostname) != site(urlsplit(url).hostname)
            return {"state": "ok", "code": response.status, **({"movedTo": final} if moved else {})}
    except HTTPError as error:
        return {"state": "broken" if error.code in BROKEN_CODES else "unverified", "code": error.code}
    except URLError as error:
        if isinstance(error.reason, socket.gaierror) and error.reason.errno in (socket.EAI_NONAME, getattr(socket, "EAI_NODATA", -5)):
            return {"state": "broken", "code": "no such domain"}
        return {"state": "unverified", "code": str(error.reason)[:80]}
    except (TimeoutError, ConnectionError, HTTPException, ssl.SSLError, ValueError) as error:
        return {"state": "unverified", "code": type(error).__name__}


def check_links(urls, previous, now, probe=probe):
    """Probe hosts in parallel but one request at a time per host."""
    by_host = defaultdict(list)
    for url in sorted(urls):
        by_host[site(urlsplit(url).hostname)].append(url)

    def run(group):
        return [(url, probe(url)) for url in group]

    results = {}
    with ThreadPoolExecutor(max_workers=8) as pool:
        for batch in pool.map(run, by_host.values()):
            results.update(batch)
    stamp = now.isoformat(timespec="seconds")
    links = {}
    for url, result in results.items():
        old = previous.get(url, {})
        entry = dict(result, checkedAt=stamp)
        if result["state"] == "broken":
            # Failures count once per day, so a site that is down for an afternoon is never withdrawn.
            recent = old.get("failures") and old.get("countedAt") and \
                now - datetime.fromisoformat(old["countedAt"]) < RECHECK_AFTER
            entry.update(failures=old["failures"] if recent else old.get("failures", 0) + 1,
                         countedAt=old["countedAt"] if recent else stamp, since=old.get("since") or stamp)
        elif result["state"] == "unverified":
            entry.update(failures=old.get("failures", 0), lastOkAt=old.get("lastOkAt"))
            if old.get("since"):
                entry["since"] = old["since"]
        else:
            entry.update(failures=0, lastOkAt=stamp)
        links[url] = {k: v for k, v in entry.items() if v is not None}
    return links


def listing_urls(listings):
    return {r[f] for r in listings for f in ("website", "referral", "sourceUrl")
            if isinstance(r.get(f), str) and r[f].startswith(("http://", "https://"))}


def ccc_slug(record):
    match = re.search(r"ccc\.ca\.gov/locations/([A-Za-z0-9-]+)/?", record.get("sourceUrl") or "")
    return match[1].lower() if match else None


def check_ccc(programs, previous, now, get=fetch):
    """Compare each CCC listing with the residential filter on the official locations page."""
    stamp = now.isoformat(timespec="seconds")
    ccc = [p for p in programs if p.get("pathway") == "california-conservation-corps" and ccc_slug(p)]
    results, extra = {}, []
    try:
        _, page = get(CCC_LOCATIONS, cache=False)
        official = {slug: "Residential" if " locations_category-on " in f" {classes} " else
                    "Non-residential" if " locations_category-off " in f" {classes} " else None
                    for classes, slug in CCC_CARD.findall(page)}
        if len(official) < MIN_CCC_LOCATIONS:
            raise FetchError(f"the locations page listed only {len(official)} centers; its layout may have changed")
    except FetchError as error:
        for p in ccc:
            results[p["id"]] = dict(previous.get(p["id"]) or {"state": "unverified", "name": p["name"]},
                                    lastError=str(error), lastAttemptAt=stamp)
        return results, extra
    listed = {ccc_slug(p) for p in ccc}
    extra = [{"slug": slug, "url": f"{CCC_LOCATIONS}{slug}/", "official": value}
             for slug, value in sorted(official.items()) if slug not in listed]
    for p in ccc:
        slug, entry = ccc_slug(p), {"name": p["name"], "source": CCC_LOCATIONS, "checkedAt": stamp}
        if slug not in official:
            misses = (previous.get(p["id"]) or {}).get("misses", 0) + 1
            entry.update(misses=misses, note="No longer on the official CCC locations page",
                         state="closed" if misses >= 2 else (previous.get(p["id"]) or {}).get("state", "unverified"))
            results[p["id"]] = entry
            continue
        if official[slug]:
            entry["official"] = official[slug]
            entry["state"] = "confirmed" if p.get("residential") == official[slug] else "contradicted"
        else:
            entry.update(state="unverified", note="The official locations page does not say whether it has housing")
        if official[slug] != "Non-residential" or (previous.get(p["id"]) or {}).get("state") == "closed":
            try:
                _, detail = get(f"{CCC_LOCATIONS}{slug}/", cache=False)
                if CCC_CLOSED.search(text_of(detail)):
                    entry.update(state="closed", note="The official page says no Corpsmembers are assigned "
                                                      "there yet (under construction)", source=f"{CCC_LOCATIONS}{slug}/")
            except FetchError as error:
                old = previous.get(p["id"]) or {}
                if old.get("state") == "closed":
                    entry.update(state="closed", note=old.get("note"), lastError=str(error))
        results[p["id"]] = entry
    return results, extra


def check_job_corps(programs, previous, now, get=fetch):
    """Each California Job Corps campus page must still describe on-campus housing."""
    stamp = now.isoformat(timespec="seconds")
    results = {}
    for p in programs:
        if p.get("pathway") != "job-corps":
            continue
        host = urlsplit(p.get("sourceUrl") or "").hostname or ""
        if not host.endswith(".jobcorps.gov"):
            continue
        url = f"https://{host}/campus-life"
        entry = {"name": p["name"], "source": url, "checkedAt": stamp}
        try:
            _, page = get(url, cache=False)
        except FetchError as error:
            results[p["id"]] = dict(previous.get(p["id"]) or {"state": "unverified", "name": p["name"]},
                                    lastError=str(error), lastAttemptAt=stamp)
            continue
        housing = bool(JOB_CORPS_HOUSING.search(text_of(page)))
        entry["official"] = "Residential" if housing else "Not confirmed"
        entry["state"] = "confirmed" if p.get("residential") == entry["official"] else "contradicted"
        if not housing:
            entry["note"] = "The campus page no longer describes on-campus housing"
        results[p["id"]] = entry
    return results


def run(root, now=None, force=False, probe_link=probe, get=fetch):
    now = now or datetime.now(timezone.utc)
    path = root / "listing-health.json"
    previous = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    last = previous.get("checkedAt")
    if not force and last and now - datetime.fromisoformat(last) < RECHECK_AFTER:
        return None
    snapshot = json.loads((root / "directory-data.json").read_text(encoding="utf-8"))
    programs = snapshot.get("programs") or []
    listings = load_centers(root) + programs
    links = check_links(listing_urls(listings), previous.get("links") or {}, now, probe=probe_link)
    live_in = previous.get("liveIn") or {}
    ccc, extra = check_ccc(programs, live_in, now, get=get)
    live_in = {**ccc, **check_job_corps(programs, live_in, now, get=get)}
    health = {"checkedAt": now.isoformat(timespec="seconds"), "links": links, "liveIn": live_in,
              "officialNotListed": extra}
    write_json(path, health)
    return health


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args(argv)
    health = run(args.root, force=args.force)
    if health is None:
        print("Listings were checked less than 20 hours ago; skipping (use --force to check now).")
        return 0
    links = health["links"].values()
    states = {s: sum(link["state"] == s for link in links) for s in ("ok", "broken", "unverified")}
    print(f"Links: {states['ok']} ok, {states['broken']} broken, {states['unverified']} could not be checked.")
    for key, entry in health["liveIn"].items():
        if entry.get("state") != "confirmed":
            print(f"Live-in {entry['state']}: {entry.get('name', key)} {entry.get('note') or entry.get('official') or ''}")
    for item in health["officialNotListed"]:
        print(f"On the official CCC page but not on the map: {item['url']} ({item['official']})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
