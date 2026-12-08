"""Turn each supported calendar format into raw events with one shared shape.

A raw event is a dict with: uid, title, start and end (timezone-aware datetimes
in Pacific time), allDay, url, description, status ("scheduled", "cancelled",
"postponed"), online (True, False, or None when unknown) and location, which
holds whatever venue fields the source published (name, address, city, state, zip).

Every adapter is called as adapter(source, today, horizon, warn) and yields raw
events. It raises SourceFormatError (or FetchError) when the source cannot be
read completely; the pipeline then keeps the last good listings.
"""
import hashlib
import json
import re
from datetime import date, datetime, time, timedelta
from html import unescape
from urllib.parse import urlencode, urlsplit
from zoneinfo import ZoneInfo

from .http import fetch, same_site

PACIFIC = ZoneInfo("America/Los_Angeles")
ORIENTATION_PATTERN = re.compile(
    r"\borientation|\borientac[ií][oó]n|\binfo(?:rmation(?:al)?)?\s+session|\bsesi[oó]n(?:es)?\s+informativa"
    r"|\binformational\s+meeting|\bmeet\s*(?:&|and)\s*greet", re.I)
# Phrases that contain an orientation keyword without describing an event.
NOT_AN_EVENT = re.compile(
    r"sexual\s+orientation|orientation\s*:\s*(?:landscape|portrait)|exif[-_]orientation|\(orientation"
    r"|orientation\s*&\s*placement|screen-orientation|device-orientation", re.I)
JSONLD = re.compile(r"<script[^>]*type\s*=\s*[\"']application/ld\+json[\"'][^>]*>(.*?)</script>", re.I | re.S)
SCRIPTS = re.compile(r"<(script|style|noscript|template|svg)\b.*?</\1\s*>", re.I | re.S)
CHROME = re.compile(r"<(nav|header|footer)\b.*?</\1\s*>", re.I | re.S)
# Some site builders emit comment fragments that vary between requests.
COMMENTS = re.compile(r"<!--.*?-->", re.S)


class SourceFormatError(ValueError):
    """The source responded, but not in the shape this adapter was configured for."""


def plain(html):
    return re.sub(r"\s+", " ", unescape(re.sub(r"<[^>]+>", " ", str(html or "")))).strip()


def page_text(html):
    """Visible text of an HTML page, without scripts, styles and markup."""
    text = plain(SCRIPTS.sub(" ", COMMENTS.sub(" ", html or "")))
    return re.sub(r"\s*(?:<!--|-->)\s*", " ", text).strip()


def to_pacific(value):
    if isinstance(value, datetime):
        return value.astimezone(PACIFIC) if value.tzinfo else value.replace(tzinfo=PACIFIC)
    if isinstance(value, date):
        return datetime.combine(value, time(), PACIFIC)
    parsed = datetime.fromisoformat(str(value).strip().replace("Z", "+00:00"))
    return to_pacific(parsed)


def status_of(value):
    value = str(value or "").lower()
    if "cancel" in value:
        return "cancelled"
    if "postpone" in value or "reschedul" in value:
        return "postponed"
    return "scheduled"


def is_orientation(text):
    return bool(ORIENTATION_PATTERN.search(NOT_AN_EVENT.sub(" ", text or "")))


# The Events Calendar (WordPress) REST API --------------------------------------------

def tribe(source, today, horizon, warn=print):
    endpoint = source["url"].rstrip("/")
    if not endpoint.endswith("/wp-json/tribe/events/v1/events"):
        raise SourceFormatError("Expected a /wp-json/tribe/events/v1/events endpoint")
    params = dict(start_date=today.isoformat(), end_date=horizon.isoformat(), per_page=50)
    params.update(source.get("params", {}))
    url = f"{endpoint}?{urlencode(params)}"
    seen, total, max_pages = [], None, source.get("maxPages", 20)
    for page in range(max_pages + 1):
        if page == max_pages:
            raise SourceFormatError(f"Events Calendar API needs more than {max_pages} pages; raise maxPages "
                                    "or shorten horizonDays")
        _, body = fetch(url, accept="application/json")
        try:
            payload = json.loads(body)
        except ValueError as error:
            raise SourceFormatError("Events Calendar API did not return JSON") from error
        if not isinstance(payload, dict) or not isinstance(payload.get("events"), list):
            raise SourceFormatError("Events Calendar API response has no event list")
        total = payload.get("total", total)
        seen.extend(payload["events"])
        url = payload.get("next_rest_url")
        if not url:
            break
        if not same_site(url, endpoint):
            raise SourceFormatError("Events Calendar pagination left the organizer's site")
    if total is not None and len(seen) != total:
        raise SourceFormatError(f"Events Calendar API returned {len(seen)} of {total} events")
    unique = {}
    for item in seen:
        key = (item.get("url"), item.get("utc_start_date") or item.get("start_date"),
               item.get("utc_end_date") or item.get("end_date"))
        unique.setdefault(key, item)
    if len(unique) < len(seen):
        warn(f"Events Calendar API repeated events: {len(seen)} entries, {len(unique)} distinct")
    for item in unique.values():
        venue = item.get("venue") or {}
        venue = venue if isinstance(venue, dict) else {}
        yield dict(
            uid=str(item.get("id")), title=plain(item.get("title")), url=item.get("url", ""),
            start=to_pacific(item["start_date"] if not item.get("utc_start_date") else
                             item["utc_start_date"].replace(" ", "T") + "+00:00"),
            end=to_pacific(item["end_date"] if not item.get("utc_end_date") else
                           item["utc_end_date"].replace(" ", "T") + "+00:00"),
            allDay=bool(item.get("all_day")), description=plain(item.get("description")),
            status=status_of(item.get("status") if item.get("status") != "publish" else ""),
            online=bool(item.get("is_virtual")) if item.get("is_virtual") is not None else None,
            location=dict(name=plain(venue.get("venue")), address=plain(venue.get("address")),
                          city=plain(venue.get("city")), state=plain(venue.get("state") or venue.get("province")),
                          zip=plain(venue.get("zip"))),
        )


# iCalendar (.ics), including Google Calendar and Outlook published calendars -----------

def parse_ics(body):
    import icalendar

    if "BEGIN:VCALENDAR" not in body[:2000]:
        raise SourceFormatError("Response is not an iCalendar feed")
    try:
        return icalendar.Calendar.from_ical(body)
    except ValueError as error:
        raise SourceFormatError("Calendar is not valid iCalendar data") from error


LOCATION_TEXT = re.compile(
    r"^(?:(?P<name>[^,\d][^,]*),\s*)?(?P<address>\d+[^,]*(?:,\s*(?:Suite|Ste\.?|Room|Rm\.?|Unit|Floor|#)[^,]*)?),"
    r"\s*(?P<city>[A-Za-z .'-]+),\s*(?P<state>CA|California)\b,?\s*(?P<zip>9\d{4})(?:-\d{4})?(?:,\s*(?:US|USA|United States))?$",
    re.I)


def location_fields(text):
    """Split 'Venue, 1 Main St., Suite 2, City, CA, 90001, United States' into address fields."""
    match = LOCATION_TEXT.match(text.strip())
    if not match:
        return dict(text=text)
    return dict(text=text, **{k: v.strip() for k, v in match.groupdict().items() if v})


def ics_events(body, start_date, end_date):
    import recurring_ical_events

    calendar = parse_ics(body)
    start = datetime.combine(start_date, time(), PACIFIC)
    end = datetime.combine(end_date + timedelta(days=1), time(), PACIFIC)
    for component in recurring_ical_events.of(calendar).between(start, end):
        if component.name != "VEVENT":
            continue
        raw_start = component.decoded("DTSTART")
        raw_end = component.decoded("DTEND") if component.get("DTEND") else (
            raw_start + component.decoded("DURATION") if component.get("DURATION") else raw_start)
        all_day = not isinstance(raw_start, datetime)
        location = plain(str(component.get("LOCATION", "")))
        start_at, end_at = to_pacific(raw_start), to_pacific(raw_end)
        if all_day and end_at > start_at:
            end_at -= timedelta(seconds=1)
        yield dict(
            uid=f"{component.get('UID', '')}@{start_at.isoformat()}", title=plain(str(component.get("SUMMARY", ""))),
            url=str(component.get("URL", "")), start=start_at, end=end_at, allDay=all_day,
            description=plain(str(component.get("DESCRIPTION", ""))), status=status_of(component.get("STATUS")),
            online=None, location=location_fields(location),
        )


def ics(source, today, horizon, warn=print):
    _, body = fetch(source["url"].replace("webcal:", "https:", 1))
    yield from ics_events(body, today, horizon)


# schema.org Event JSON-LD embedded in HTML pages --------------------------------------

def walk(node):
    if isinstance(node, list):
        for item in node:
            yield from walk(item)
    elif isinstance(node, dict):
        if "@graph" in node:
            yield from walk(node["@graph"])
        types = node.get("@type")
        types = types if isinstance(types, list) else [types]
        if any(isinstance(t, str) and t.endswith("Event") for t in types):
            yield node


def jsonld_location(node):
    places = node if isinstance(node, list) else [node]
    result, online = {}, None
    for place in places:
        if not isinstance(place, dict):
            continue
        if place.get("@type") == "VirtualLocation":
            online = True if online is None else online
            continue
        address = place.get("address") or {}
        if isinstance(address, str):
            result.setdefault("text", plain(address))
            address = {}
        result.update({k: v for k, v in dict(
            name=plain(place.get("name")), address=plain(address.get("streetAddress")),
            city=plain(address.get("addressLocality")), state=plain(address.get("addressRegion")),
            zip=plain(address.get("postalCode"))).items() if v})
        if result.get("address") or result.get("city"):
            online = False
    return result, online


def jsonld_events(html, page_url=""):
    for block in JSONLD.findall(html):
        try:
            payload = json.loads(block.strip())
        except ValueError:
            continue
        for node in walk(payload):
            if not node.get("startDate"):
                continue
            location, online = jsonld_location(node.get("location"))
            mode = str(node.get("eventAttendanceMode", ""))
            if "Online" in mode:
                online = True
            elif "Offline" in mode and online is None:
                online = False
            start_at = to_pacific(node["startDate"])
            end_at = to_pacific(node.get("endDate") or node["startDate"])
            yield dict(
                uid=str(node.get("@id") or node.get("url") or page_url), title=plain(node.get("name")),
                url=str(node.get("url") or page_url), start=start_at, end=end_at,
                allDay=len(str(node["startDate"])) == 10, description=plain(node.get("description")),
                status=status_of(node.get("eventStatus")), online=online, location=location,
            )


def months(today, count):
    month = today.replace(day=1)
    for _ in range(count):
        yield month
        month = (month + timedelta(days=32)).replace(day=1)


def jsonld(source, today, horizon, warn=print):
    pages = source.get("pages") or [source["url"]]
    found_any = False
    for template in pages:
        targets = ([template.format(month=m) for m in months(today, source.get("months", 3))]
                   if "{month" in template else [template])
        for index, url in enumerate(targets):
            _, html = fetch(url)
            if not JSONLD.search(html):
                if index == 0:
                    raise SourceFormatError(f"No structured data found on {url}")
                warn(f"No structured data on {url}")
                continue
            for item in jsonld_events(html, url):
                found_any = True
                yield item
    if not found_any:
        raise SourceFormatError("Structured data contained no events")


# Modern Events Calendar (WordPress) ---------------------------------------------------
#
# MEC's calendar JSON-LD shifts times by the UTC offset, its per-event iCal export
# sometimes ends a recurring series on DTEND, and its location field is boilerplate.
# The adapter therefore takes the time of day from the event's iCal DTSTART and requires
# it to match the time printed on the event page and on the calendar's tile view. Dates
# come from the iCal recurrence rule, checked against the dates the calendar shows.

CLOCK = re.compile(r"(\d{1,2})(?::(\d{2}))?\s*([ap])\.?\s*m\.?", re.I)
MONTHS = {m: i for i, m in enumerate(("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct",
                                      "nov", "dec"), 1)}
TILE = re.compile(r"<article\b[^>]*data-href=\"([^\"]+)\"(.*?)</article>", re.S)


def parse_clock(text):
    match = CLOCK.search(text or "")
    if not match:
        return None
    hour = int(match[1]) % 12 + (12 if match[3].lower() == "p" else 0)
    return time(hour, int(match[2] or 0))


def page_times(html):
    """Start and optional end time printed in MEC's single event time block."""
    block = re.search(r"mec-single-event-time.*?mec-events-abbr\"?>([^<]+)<", html, re.S)
    if not block:
        raise SourceFormatError("Event page does not show a session time")
    times = [parse_clock(part) for part in re.split(r"\s+[-–]\s+", plain(block[1]))]
    if not times or None in times or len(times) > 2:
        raise SourceFormatError(f"Unrecognized session time on event page: {plain(block[1])!r}")
    return times[0], times[1] if len(times) == 2 else None


def normalize_url(url):
    parts = urlsplit(url)
    return f"{(parts.hostname or '').removeprefix('www.')}{parts.path.rstrip('/')}"


def calendar_tiles(html):
    """(url, date, time, title) for each article in MEC's monthly tile view, and the month shown."""
    month_id = re.search(r"mec-month-container-selected\"[^>]*data-month-id=\"(\d{4})(\d{2})\"", html)
    if not month_id:
        raise SourceFormatError("Calendar page does not show a monthly tile view")
    year, month = int(month_id[1]), int(month_id[2])
    tiles = []
    for url, body in TILE.findall(html):
        label = re.search(r"mec-start-date-label\">\s*(\d{1,2})(?:\s*-\s*\d{1,2})?\s+([A-Za-z]{3})", body)
        if not label:
            continue
        tile_month = MONTHS.get(label[2].lower())
        if tile_month is None:
            raise SourceFormatError(f"Unrecognized month on calendar tile: {label[2]!r}")
        tile_year = year + (1 if (month, tile_month) == (12, 1) else -1 if (month, tile_month) == (1, 12) else 0)
        clock = re.search(r"mec-event-time\">(?:\s*<i[^>]*></i>)?\s*([^<]+)<", body)
        title = re.search(r"<h4[^>]*>(.*?)</h4>", body, re.S)
        tiles.append(dict(url=unescape(url), date=date(tile_year, tile_month, int(label[1])),
                          time=parse_clock(clock[1]) if clock else None, title=plain(title[1]) if title else ""))
    first = date(year, month, 1)
    last = (first + timedelta(days=32)).replace(day=1) - timedelta(days=1)
    return tiles, first, last


def mec(source, today, horizon, warn=print):
    import recurring_ical_events

    page_url = source["url"]
    origin = f"{urlsplit(page_url).scheme}://{urlsplit(page_url).netloc}"
    _, ics_body = fetch(f"{origin}/?method=ical&id={int(source['eventId'])}")
    events = [c for c in parse_ics(ics_body).walk("VEVENT")]
    if len(events) != 1:
        raise SourceFormatError(f"Expected one event in the iCal export, found {len(events)}")
    series = events[0]
    if series.get("URL") and normalize_url(str(series["URL"])) != normalize_url(page_url):
        raise SourceFormatError("iCal export belongs to a different event page")
    first_start = to_pacific(series.decoded("DTSTART"))
    if not isinstance(series.decoded("DTSTART"), datetime):
        raise SourceFormatError("Series is an all-day event")

    _, html = fetch(page_url)
    shown_start, shown_end = page_times(html)
    if first_start.timetz().replace(tzinfo=None) != shown_start:
        raise SourceFormatError(f"iCal start {first_start:%H:%M} disagrees with the event page ({shown_start:%H:%M})")
    duration = (datetime.combine(today, shown_end) - datetime.combine(today, shown_start)) if shown_end else None
    if duration is not None and duration <= timedelta(0):
        raise SourceFormatError("Event page shows an end time before the start time")

    _, calendar_html = fetch(source["calendarUrl"])
    tiles, window_start, window_end = calendar_tiles(calendar_html)
    mine = [t for t in tiles if normalize_url(t["url"]) == normalize_url(page_url)]
    for tile in mine:
        if tile["time"] != shown_start:
            raise SourceFormatError(f"Calendar shows {tile['time']} on {tile['date']}, event page shows {shown_start}")
    calendar_dates = {t["date"] for t in mine}

    lookahead_start = datetime.combine(min(today, window_start), time(), PACIFIC)
    lookahead_end = datetime.combine(max(horizon, window_end) + timedelta(days=1), time(), PACIFIC)
    if series.get("RRULE"):
        occurrences = recurring_ical_events.of(parse_ics(ics_body)).between(lookahead_start, lookahead_end)
        rule_dates = {to_pacific(c.decoded("DTSTART")).date() for c in occurrences}
    else:
        rule_dates = {first_start.date()}
        if series.get("DTEND") and to_pacific(series.decoded("DTEND")).date() != first_start.date():
            warn(f"Event spans several days in the source; only the start date {first_start.date()} is used")
    unexpected = sorted(d for d in calendar_dates if d not in rule_dates)
    if unexpected:
        raise SourceFormatError("Calendar lists dates outside the event's recurrence rule: "
                                + ", ".join(map(str, unexpected)))
    title = plain(str(series.get("SUMMARY", "")))
    location = {}
    for item in jsonld_events(html, page_url):
        location = {k: v for k, v in item["location"].items() if k == "name"}
        break
    for day in sorted(rule_dates):
        if not today <= day <= horizon:
            continue
        if window_start <= day <= window_end and day not in calendar_dates:
            warn(f"{day} follows the recurrence rule but is not on the organizer's calendar; skipped")
            continue
        start = datetime.combine(day, shown_start, PACIFIC)
        yield dict(uid=f"{source['eventId']}@{day}", title=title, url=page_url, start=start,
                   end=start + duration if duration else start, allDay=False, description="",
                   status="scheduled", online=None, location=location)
    for tile in tiles:
        if re.search(r"\bclosed\b|\bclosure\b", tile["title"], re.I) and today <= tile["date"] <= horizon:
            start = datetime.combine(tile["date"], time(), PACIFIC)
            yield dict(uid=f"closure@{tile['date']}", title=tile["title"], url=tile["url"], start=start, end=start,
                       allDay=True, description="", status="scheduled", online=None, location={})


# Sitemaps of per-event pages (Wix and similar builders) ---------------------------------

def sitemap(source, today, horizon, warn=print):
    _, xml = fetch(source["sitemapUrl"])
    locations = [unescape(loc.strip()) for loc in re.findall(r"<loc>\s*([^<]+?)\s*</loc>", xml)]
    if not locations:
        raise SourceFormatError("Sitemap lists no pages")
    pattern = re.compile(source["urlPattern"])
    selected = []
    for loc in locations:
        match = pattern.search(loc)
        if not match or not same_site(loc, source["sitemapUrl"]):
            continue
        try:
            day = date.fromisoformat(match["date"])
        except (IndexError, ValueError):
            raise SourceFormatError("urlPattern must capture a (?P<date>YYYY-MM-DD) group") from None
        if today <= day <= horizon:
            selected.append((day, loc))
    limit = source.get("maxPages", 40)
    if len(selected) > limit:
        raise SourceFormatError(f"{len(selected)} event pages match in the horizon; maxPages is {limit}")
    for day, loc in sorted(set(selected)):
        _, html = fetch(loc)
        found = [item for item in jsonld_events(html, loc) if item["start"].date() == day]
        if len(found) != 1:
            raise SourceFormatError(f"Expected one event dated {day} on {loc}, found {len(found)}")
        found[0]["url"] = found[0]["url"] if same_site(found[0]["url"], loc) else loc
        yield found[0]


ADAPTERS = {"tribe": tribe, "ics": ics, "jsonld": jsonld, "mec": mec, "sitemap": sitemap}


# HTML pages without structured data: watch for changes, never publish ---------------------

def watch_fingerprint(html, pattern=None, context=240):
    """Hash the visible text around each orientation mention.

    Returns (hash, excerpt). Staff listings backed by the page need review when the
    hash changes; the pipeline never edits listings from page text.
    """
    text = page_text(CHROME.sub(" ", html or ""))
    finder = re.compile(pattern, re.I) if pattern else ORIENTATION_PATTERN
    cleaned = NOT_AN_EVENT.sub(" ", text)
    windows = []
    for match in finder.finditer(cleaned):
        start, end = max(0, match.start() - context), min(len(cleaned), match.end() + context)
        if windows and start <= windows[-1][1]:
            windows[-1][1] = end
        else:
            windows.append([start, end])
    excerpt = " … ".join(cleaned[a:b].strip() for a, b in windows)
    return hashlib.sha256(excerpt.encode("utf-8")).hexdigest()[:16], excerpt[:1200]
