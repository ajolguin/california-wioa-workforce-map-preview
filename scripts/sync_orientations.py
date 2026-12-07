"""Refresh approved public orientation calendars in the directory snapshot."""
import argparse
import json
import re
from datetime import date, datetime, timedelta
from html import unescape
from pathlib import Path
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo

PACIFIC = ZoneInfo("America/Los_Angeles")
AV_HOST = "avworklocal.com"
SONOMA_HOST = "joblink.sonomacounty.gov"
# The organizer's repeating AV listing explicitly excludes holidays. Dates
# below also appear as closures on the county workforce calendar.
AV_CLOSURES = {date(2027, 1, 18), date(2027, 2, 15)}


def fetch(url):
    with urlopen(Request(url, headers={"User-Agent": "Pathways Workforce Directory calendar sync"}), timeout=25) as response:
        if urlsplit(response.url).hostname != urlsplit(url).hostname:
            raise ValueError("Calendar redirected to another host")
        body = response.read(5_000_001)
        if len(body) > 5_000_000:
            raise ValueError("Calendar response exceeds size limit")
        return body.decode("utf-8")


def local_datetime(value):
    parsed = datetime.fromisoformat(value)
    return parsed.astimezone(PACIFIC) if parsed.tzinfo else parsed.replace(tzinfo=PACIFIC)


def clock(value):
    hour = value.hour % 12 or 12
    minutes = f":{value.minute:02d}" if value.minute else ""
    return f"{hour}{minutes} {'a.m.' if value.hour < 12 else 'p.m.'}"


def event(event_id, title, center, county, url, start, end, address, city, zip_code, when=None):
    if not all(isinstance(value, str) and value.strip() for value in (title, address, city, zip_code)):
        raise ValueError("Missing event title or venue address")
    if not re.fullmatch(r"9\d{4}", zip_code) or end < start or end.date() != start.date():
        raise ValueError("Unexpected ZIP code or event times")
    timing = clock(start) if start == end else f"{clock(start)}–{clock(end)}"
    return dict(id=event_id, name=title, type="Orientation", venue=center, county=f"{county} County",
                sourceUrl=url, when=when or f"{timing} PT", date=start.date().isoformat(),
                endsAt=end.isoformat(), delivery="In person", address=address, city=city, zip=zip_code)


def antelope(today):
    params = urlencode(dict(start_date=today, end_date=today + timedelta(days=89), per_page=50))
    payload = json.loads(fetch(f"https://{AV_HOST}/wp-json/tribe/events/v1/events?{params}"))
    entries = payload["events"]
    if not entries or len(entries) != payload["total"]:
        raise ValueError("Empty or incomplete Antelope Valley calendar")
    for item in entries:
        title = unescape(item["title"])
        if title.strip().casefold() != "wioa orientation":
            continue
        url = item["url"]
        if urlsplit(url).scheme != "https" or urlsplit(url).hostname != AV_HOST:
            raise ValueError("Unexpected Antelope Valley event URL")
        start, end = map(local_datetime, (item["start_date"], item["end_date"]))
        if start.date() in AV_CLOSURES:
            continue
        if item["timezone"] != "America/Los_Angeles" or item["all_day"]:
            raise ValueError("Unexpected Antelope Valley time format")
        venue = item["venue"]
        # The feed stores the two separate times as a start and end.
        # Require the organizer's visible schedule to confirm both.
        description = unescape(re.sub("<[^>]+>", " ", item["description"]))
        if not re.search(r"9:00\s*a\.m\.\s*&\s*2:00\s*p\.m\.", description, re.I):
            raise ValueError("Antelope Valley session schedule needs review")
        yield event(f"antelope-{start.date()}", title, "Antelope Valley AJCC", "Los Angeles",
                    url, start, end, venue["address"], venue["city"], venue["zip"], "9 a.m. and 2 p.m. PT")


def sonoma(today):
    month = today.replace(day=1)
    for _ in range(3):
        url = f"https://{SONOMA_HOST}/events/month/{month:%Y-%m}/?shortcode=4aef12e3"
        page = fetch(url)
        blocks = re.findall(r'<script[^>]*type="application/ld\+json"[^>]*>(.*?)</script>', page, re.S)
        if not blocks:
            raise ValueError(f"No structured calendar found for {month:%B}")
        for block in blocks:
            payload = json.loads(block)
            for item in payload if isinstance(payload, list) else [payload]:
                if item.get("@type") != "Event":
                    continue
                url = item.get("url", "")
                parsed_url = urlsplit(url)
                match = re.fullmatch(r"/event/(job-link-orientation-3-2|orientacion-de-job-link-2-2)/(\d{4}-\d{2}-\d{2})/?", parsed_url.path)
                if parsed_url.scheme != "https" or parsed_url.hostname != SONOMA_HOST or not match:
                    continue
                if not item["eventStatus"].endswith("/EventScheduled"):
                    continue
                start, end = map(local_datetime, (item["startDate"], item["endDate"]))
                if start.date() < today or start.date().month != month.month:
                    continue
                address = item["location"]["address"]
                if address["addressRegion"] != "CA":
                    raise ValueError("Unexpected Sonoma venue state")
                yield event(f"{match[1]}-{start.date()}", unescape(item["name"]), "Sonoma County Job Link",
                            "Sonoma", url, start, end, address["streetAddress"], address["addressLocality"],
                            address["postalCode"])
        month = (month + timedelta(days=32)).replace(day=1)


def refresh(snapshot, today):
    rows = snapshot["orientations"]
    failures = []
    for name, provider, prefixes in (
        ("Antelope Valley", antelope, ("antelope-",)),
        ("Sonoma County", sonoma, ("job-link-orientation-3-2-", "orientacion-de-job-link-2-2-")),
    ):
        try:
            updated = {row["id"]: row for row in provider(today)}
            if not updated:
                raise ValueError("No matching upcoming sessions; existing rows retained")
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
            failures.append(name)
            print(f"::warning::{name} sync failed: {error}")
            continue
        previous = {row["id"]: row for row in rows}
        for row in updated.values():
            old = previous.get(row["id"], {})
            if all(row[key] == old.get(key) for key in ("address", "city", "zip")):
                row.update({key: old[key] for key in ("lat", "lng") if key in old})
        rows = [row for row in rows if not row["id"].startswith(prefixes)] + list(updated.values())
        print(f"{name}: {len(updated)} upcoming listings")
    snapshot["orientations"] = sorted(rows, key=lambda row: (row.get("date") or "9999", row["id"]))
    return failures


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--file", type=Path, default=Path("directory-data.json"))
    parser.add_argument("--today", type=date.fromisoformat, default=datetime.now(PACIFIC).date())
    args = parser.parse_args()
    snapshot = json.loads(args.file.read_text(encoding="utf-8"))
    failures = refresh(snapshot, args.today)
    output = args.file.with_suffix(".tmp")
    output.write_text(json.dumps(snapshot, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    output.replace(args.file)
    if len(failures) == 2:
        raise SystemExit("All orientation sources failed; the previous listings were retained")


if __name__ == "__main__":
    main()
