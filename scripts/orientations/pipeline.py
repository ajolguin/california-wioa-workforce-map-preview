"""Fetch, filter, validate and merge organizer calendars into the orientation listings.

The pipeline fails closed: a source that cannot be read completely, or whose events
mostly fail validation, publishes nothing new. Its last good listings stay up for
maxStaleDays and are then removed, because an unverified schedule is worse than none.
"""
import re
from datetime import date, datetime, time, timedelta, timezone

from .adapters import ADAPTERS, PACIFIC, SourceFormatError, is_orientation, page_text, watch_fingerprint
from .http import FetchError, fetch, same_site
from .registry import WEEKDAYS

EARLIEST, LATEST = time(6), time(21)
DROP_RATIO, DROP_MIN_PREVIOUS = 0.4, 5
CLOSURE = re.compile(r"\bclosed\b|\bclosure\b", re.I)
SAYS_ONLINE = re.compile(r"\b(?:virtual|online|zoom|teams|webinar)\b", re.I)
SAYS_IN_PERSON = re.compile(r"\bin[- ]person\b|\bon[- ]?site\b", re.I)


class InvalidEvent(ValueError):
    pass


def matches_listing(row_id, patterns):
    return any(row_id.startswith(p[:-1]) if p.endswith("*") else row_id == p for p in patterns)


def clock(value, meridiem=True):
    hour = value.hour % 12 or 12
    text = f"{hour}:{value.minute:02d}" if value.minute else str(hour)
    return f"{text} {'a.m.' if value.hour < 12 else 'p.m.'}" if meridiem else text


def when_text(start, end):
    if end == start:
        return f"{clock(start)} PT"
    if (start.hour < 12) == (end.hour < 12):
        return f"{clock(start, meridiem=False)}–{clock(end)} PT"
    return f"{clock(start)}–{clock(end)} PT"


def house_number(address):
    match = re.match(r"\s*(\d+)", address or "")
    return match[1] if match else None


def public_hosts(source):
    return [source[k] for k in ("url", "page", "calendarUrl", "sitemapUrl") if source.get(k)] + \
           [p.replace("{month", "").split("}")[0] for p in source.get("pages", [])]


def make_row(source, event):
    title = event["title"].strip()
    start, end = event["start"], event["end"]
    if not title:
        raise InvalidEvent("no title")
    if event.get("allDay"):
        raise InvalidEvent("listed as an all-day event")
    if end < start:
        raise InvalidEvent("ends before it starts")
    if end.date() != start.date():
        raise InvalidEvent(f"ends on a different day ({end.date()})")
    if start.timetz().replace(tzinfo=None) < EARLIEST or end.timetz().replace(tzinfo=None) > LATEST:
        raise InvalidEvent(f"time {start:%H:%M}–{end:%H:%M} is outside 6 a.m.–9 p.m. PT")
    weekday = WEEKDAYS[start.weekday()]
    if source.get("expectedWeekdays") and weekday not in source["expectedWeekdays"]:
        raise InvalidEvent(f"falls on a {weekday}; the organizer's schedule says {'/'.join(source['expectedWeekdays'])}")

    url = event.get("url") or ""
    if not (url.startswith("https://") and any(same_site(url, h) for h in public_hosts(source))):
        url = source.get("page") or source["url"]

    delivery = source["delivery"]
    if delivery == "from-source":
        online = event.get("online")
        if online is None:
            online = True if SAYS_ONLINE.search(title) and not SAYS_IN_PERSON.search(title) else (
                False if SAYS_IN_PERSON.search(title) else None)
        if online is None:
            raise InvalidEvent("cannot tell whether it is online or in person")
        delivery = "Online" if online else "In person"
    elif delivery == "In person" and SAYS_ONLINE.search(title) and not SAYS_IN_PERSON.search(title):
        raise InvalidEvent("title says the session is online, but the source is configured as in person")
    elif delivery == "Online" and SAYS_IN_PERSON.search(title):
        raise InvalidEvent("title says the session is in person, but the source is configured as online")

    row = dict(id=f"{source['id']}-{start.date()}-{start:%H%M}", sourceId=source["id"],
               name=source.get("displayTitle") or title, type="Orientation", venue=source["venue"],
               county=source["county"], sourceUrl=url, when=source.get("when") or when_text(start, end),
               date=start.date().isoformat(), endsAt=end.isoformat(), delivery=delivery)
    if delivery == "In person":
        published = event.get("location") or {}
        override = source.get("addressOverride")
        if override:
            if house_number(published.get("address")) and house_number(published["address"]) != house_number(
                    override["address"]):
                raise InvalidEvent(f"the organizer now lists {published['address']!r}; review addressOverride")
            if published.get("city") and published["city"].casefold() != override["city"].casefold():
                raise InvalidEvent(f"the organizer now lists {published['city']}; review addressOverride")
            venue = override
        else:
            venue = published
        if venue.get("state") and venue["state"].strip().upper() not in {"CA", "CALIFORNIA"}:
            raise InvalidEvent(f"venue is outside California ({venue['state']})")
        zip_code = (venue.get("zip") or "").strip()[:5]
        if not (venue.get("address") and venue.get("city") and re.fullmatch(r"9\d{4}", zip_code)):
            raise InvalidEvent("in-person session without a full California street address")
        row.update(address=venue["address"].strip(), city=venue["city"].strip(), zip=zip_code)
    return row


def build_rows(source, raw, today, horizon, warn):
    include = re.compile(source["include"], re.I) if source.get("include") else None
    exclude = re.compile(source["exclude"], re.I) if source.get("exclude") else None
    url_rule = re.compile(source["urlMustMatch"]) if source.get("urlMustMatch") else None
    closures = {date.fromisoformat(d) for d in source.get("closures", [])}
    if source.get("feedClosures", True):
        closures |= {e["start"].date() for e in raw if CLOSURE.search(e["title"])}
    rows, matched, invalid = {}, 0, 0
    for event in raw:
        title = event["title"]
        if not (include.search(title) if include else is_orientation(title)):
            continue
        if (exclude and exclude.search(title)) or (url_rule and not url_rule.search(event.get("url") or "")):
            continue
        day = event["start"].date()
        if not today <= day <= horizon:
            continue
        if event.get("status") != "scheduled":
            warn(f"{day}: organizer marked “{title}” {event.get('status')}")
            continue
        if day in closures:
            warn(f"{day}: skipped; the organizer is closed")
            continue
        matched += 1
        if source.get("descriptionMustMatch") and not re.search(source["descriptionMustMatch"],
                                                                event.get("description") or "", re.I):
            raise SourceFormatError(f"{day}: description no longer confirms the expected schedule")
        try:
            row = make_row(source, event)
        except InvalidEvent as error:
            invalid += 1
            warn(f"{day}: skipped “{title}”: {error}")
            continue
        if row["id"] in rows and rows[row["id"]] != row:
            if rows[row["id"]]["name"] == row["name"]:
                raise SourceFormatError(f"Two different listings for {row['name']} at the same time on {day}")
            row["id"] += "-" + re.sub(r"[^a-z0-9]+", "-", row["name"].lower()).strip("-")[:24]
        rows[row["id"]] = row
    if matched and invalid * 2 > matched:
        raise SourceFormatError(f"{invalid} of {matched} matching events failed validation")
    return sorted(rows.values(), key=lambda r: (r["date"], r["id"]))


def confirm(source):
    for check in source.get("confirm", []):
        _, html = fetch(check["url"])
        if not re.search(check["mustMatch"], page_text(html), re.I | re.S):
            raise SourceFormatError(f"{check['url']} no longer confirms /{check['mustMatch']}/")


def iso(moment):
    return moment.astimezone(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def pacific_date(stamp):
    return datetime.fromisoformat(stamp.replace("Z", "+00:00")).astimezone(PACIFIC).date()


def upcoming(rows, sid, today):
    return [r for r in rows if r.get("sourceId") == sid and (r.get("date") or "9999") >= today.isoformat()]


def migrate(rows, sources):
    for row in rows:
        if row.get("sourceId"):
            continue
        for source in sources:
            if matches_listing(row["id"], [p + "*" for p in source.get("legacyIdPrefixes", [])]):
                row["sourceId"] = source["id"]
                break


def carry_coordinates(new_rows, old_rows):
    by_id = {r["id"]: r for r in old_rows}
    by_address = {(r.get("address"), r.get("city"), r.get("zip")): r for r in old_rows
                  if r.get("address") and "lat" in r and "lng" in r}
    for row in new_rows:
        if not row.get("address"):
            continue
        key = (row["address"], row["city"], row["zip"])
        old = by_id.get(row["id"])
        if not (old and (old.get("address"), old.get("city"), old.get("zip")) == key and "lat" in old):
            old = by_address.get(key)
        if old and "lat" in old and "lng" in old:
            row.update(lat=old["lat"], lng=old["lng"])


def run_watch(source, state, now):
    _, html = fetch(source["url"])
    digest, excerpt = watch_fingerprint(html, source.get("pattern"))
    watch = state.setdefault("watch", {})
    watch.update(hash=digest, excerpt=excerpt, checkedAt=iso(now))
    if not watch.get("baselineHash"):
        watch.update(baselineHash=digest, baselineExcerpt=excerpt, baselineAt=iso(now))
    if not excerpt:
        state["status"] = "needs-review"
        state["lastError"] = "The page no longer mentions an orientation or information session"
    elif digest != watch["baselineHash"]:
        state["status"] = "needs-review"
        watch.setdefault("changedAt", iso(now))
        state["lastError"] = "Orientation text on the page changed; review the backed listings, then accept"
    else:
        state["status"] = "ok"
        watch.pop("changedAt", None)
        state["lastError"] = None


def accept_watch(status, sid, now):
    state = status.get("sources", {}).get(sid)
    if not state or "watch" not in state:
        raise ValueError(f"{sid} is not a watched page with a recorded check")
    watch = state["watch"]
    watch.update(baselineHash=watch["hash"], baselineExcerpt=watch["excerpt"], baselineAt=iso(now))
    watch.pop("changedAt", None)
    state.update(status="ok", lastError=None)


def refresh(snapshot, status, sources, today, now=None, only=None, log=print, candidates=None):
    """Update snapshot["orientations"] and status in place. Returns the list of source ids attempted."""
    now = now or datetime.now(timezone.utc)
    rows = snapshot.get("orientations")
    if not isinstance(rows, list):
        raise ValueError("directory-data.json has no orientation list to update")
    migrate(rows, sources)
    states = status.setdefault("sources", {})
    attempted = []
    for source in sources:
        sid = source["id"]
        if only and sid not in only:
            continue
        attempted.append(sid)
        state = states.setdefault(sid, {"consecutiveFailures": 0, "lastSuccessAt": None})
        state.update(organizer=source["organizer"], county=source.get("county", ""), adapter=source["adapter"],
                     url=source.get("page") or source["url"], centerIds=source.get("centerIds", []),
                     lastAttemptAt=iso(now))
        if source["status"] == "paused":
            rows = [r for r in rows if r.get("sourceId") != sid]
            state.update(status="paused", upcoming=0, warnings=[], lastError=None)
            continue
        warnings = []
        try:
            if source["adapter"] == "watch":
                state["backsListings"] = source.get("backsListings", [])
                run_watch(source, state, now)
                state.update(consecutiveFailures=0, lastSuccessAt=iso(now), warnings=[])
                state.pop("failingSince", None)
                log(f"{sid}: {state['status']}")
                continue
            horizon = today + timedelta(days=source["horizonDays"])
            raw = list(ADAPTERS[source["adapter"]](source, today, horizon, warnings.append))
            confirm(source)
            fresh = build_rows(source, raw, today, horizon, warnings.append)
            previous = len(upcoming(rows, sid, today))
            if not fresh and source["minUpcoming"] > 0 and previous >= source["minUpcoming"]:
                raise SourceFormatError(f"No upcoming sessions found (the last good check had {previous})")
            if previous >= DROP_MIN_PREVIOUS and len(fresh) < previous * DROP_RATIO:
                pending = state.get("pendingDrop")
                if not pending or pacific_date(pending["firstSeenAt"]) >= today:
                    state["pendingDrop"] = pending or {"previous": previous, "found": len(fresh),
                                                       "firstSeenAt": iso(now)}
                    state.update(status="needs-confirmation", warnings=warnings[:10] + [
                        f"Found {len(fresh)} sessions, down from {previous}; kept the previous listings until the "
                        "next run confirms the drop"])
                    log(f"::warning::{sid}: large drop ({previous} → {len(fresh)}) needs confirmation")
                    continue
                warnings.append(f"Confirmed drop from {previous} to {len(fresh)} sessions on a second run")
            state.pop("pendingDrop", None)
        except Exception as error:  # one broken source must not stop the others; it is reported below
            message = f"{type(error).__name__}: {error}" if not isinstance(error, (FetchError, SourceFormatError)) \
                else str(error)
            state["consecutiveFailures"] = state.get("consecutiveFailures", 0) + 1
            state.setdefault("failingSince", iso(now))
            state.update(lastError=message, lastFailureAt=iso(now), warnings=warnings[:10])
            if source["adapter"] == "watch":
                state["status"] = "failed"
                log(f"::warning::{sid}: {message}")
                continue
            since = pacific_date(state["lastSuccessAt"] or state["failingSince"])
            if (today - since).days >= source["maxStaleDays"]:
                rows = [r for r in rows if r.get("sourceId") != sid]
                state.update(status="stale", upcoming=0)
                log(f"::error::{sid}: no successful check since {since}; its listings were removed. {message}")
            else:
                state.update(status="failed", upcoming=len(upcoming(rows, sid, today)))
                log(f"::warning::{sid}: {message}; kept the last good listings")
            continue
        replaced = [r for r in rows if r.get("sourceId") == sid or (
            not r.get("sourceId") and matches_listing(r["id"], source.get("replacesListings", [])))]
        carry_coordinates(fresh, replaced)
        rows = [r for r in rows if not any(r is old for old in replaced)] + fresh
        state.update(status="ok", lastSuccessAt=iso(now), consecutiveFailures=0, upcoming=len(fresh),
                     lastError=None, warnings=warnings[:10])
        state.pop("failingSince", None)
        log(f"{sid}: {len(fresh)} upcoming sessions" + (f" ({len(warnings)} warnings)" if warnings else ""))
    rows = [r for r in rows if not (r.get("sourceId") and (r.get("date") or "9999") < today.isoformat())]
    snapshot["orientations"] = sorted(rows, key=lambda r: (r.get("date") or "9999", r["id"]))
    summarize(status, sources, snapshot["orientations"], today, now, candidates)
    return attempted


def summarize(status, sources, rows, today, now, candidates=None):
    states = status.get("sources", {})
    if candidates is not None:
        status["candidates"] = candidates
    known = {s["id"] for s in sources}
    for sid in list(states):
        if sid not in known:
            del states[sid]
    calendars = [s for s in sources if s["adapter"] != "watch" and s["status"] == "active"]
    watched = [s for s in sources if s["adapter"] == "watch" and s["status"] == "active"]
    ok = [s for s in calendars if states.get(s["id"], {}).get("status") == "ok"]
    automated = {c for s in calendars for c in s.get("centerIds", [])}
    watched_centers = {c for s in watched for c in s.get("centerIds", [])} - automated
    status.update(schemaVersion=1, lastRunAt=iso(now), today=today.isoformat(), summary=dict(
        organizerCalendars=len(calendars), calendarsOk=len(ok), watchedPages=len(watched),
        upcomingSessions=sum(1 for r in rows if r.get("sourceId") and r.get("date", "") >= today.isoformat()),
        centersWithSyncedCalendars=len(automated), centersWithWatchedPagesOnly=len(watched_centers)))


def problems(status, sources, today):
    """Conditions that need a person: repeated failures, stale data, changed watched pages."""
    found = []
    states = status.get("sources", {})
    if not status.get("lastRunAt") or (today - pacific_date(status["lastRunAt"])).days > 2:
        found.append(("sync", "The daily sync has not run for more than two days"))
    for source in sources:
        if source["status"] != "active":
            continue
        state = states.get(source["id"])
        if not state:
            found.append((source["id"], "Never checked"))
        elif state.get("status") == "stale":
            found.append((source["id"], f"Stale; listings removed. {state.get('lastError')}"))
        elif state.get("consecutiveFailures", 0) >= 2:
            found.append((source["id"], f"Failed {state['consecutiveFailures']} runs in a row. {state.get('lastError')}"))
        elif state.get("status") == "needs-review":
            found.append((source["id"], state.get("lastError") or "Watched page changed"))
        elif state.get("pendingDrop") and (today - pacific_date(state["pendingDrop"]["firstSeenAt"])).days >= 2:
            found.append((source["id"], "A large drop in sessions has not been confirmed"))
    return found


def markdown(status, sources, today, issues=None):
    states = status.get("sources", {})
    summary = status.get("summary", {})
    lines = ["## Orientation sync", "",
             f"Run {status.get('lastRunAt', 'never')} · {summary.get('calendarsOk', 0)} of "
             f"{summary.get('organizerCalendars', 0)} organizer calendars OK · "
             f"{summary.get('upcomingSessions', 0)} upcoming synced sessions · "
             f"{summary.get('watchedPages', 0)} watched pages", ""]
    if issues:
        lines += ["### Needs attention", ""] + [f"- **{sid}**: {text}" for sid, text in issues] + [""]
    lines += ["| Source | Status | Upcoming | Last success | Failures | Note |", "| --- | --- | --- | --- | --- | --- |"]
    for source in sources:
        state = states.get(source["id"], {})
        note = state.get("lastError") or "; ".join(state.get("warnings", [])[:2])
        note = re.sub(r"\s+", " ", note or "").replace("|", "/")[:180]
        upcoming_text = "—" if source["adapter"] == "watch" else str(state.get("upcoming", "—"))
        lines.append(f"| {source['id']} ({source['adapter']}) | {state.get('status', 'never run')} | {upcoming_text} | "
                     f"{(state.get('lastSuccessAt') or 'never')[:16]} | {state.get('consecutiveFailures', 0)} | {note} |")
    if status.get("candidates"):
        lines += ["", f"### Possible new sources ({len(status['candidates'])})", "",
                  "Found by the weekly discovery run and not yet in sources/orientation-sources.json:", ""]
        lines += [f"- {c.get('site')}: {c.get('title')} ({c.get('url')})" for c in status["candidates"][:20]]
    for source in sources:
        watch = states.get(source["id"], {}).get("watch", {})
        if states.get(source["id"], {}).get("status") == "needs-review":
            lines += ["", f"### {source['id']}: watched page changed", "", f"Page: {source['url']}",
                      f"Listings backed by this page: {', '.join(source.get('backsListings', [])) or 'none'}", "",
                      "Before:", "", "> " + (watch.get("baselineExcerpt") or "(nothing)")[:600], "",
                      "Now:", "", "> " + (watch.get("excerpt") or "(no orientation mention)")[:600], "",
                      f"After updating any staff listings, run `python3 scripts/sync_orientations.py --accept "
                      f"{source['id']}` and commit orientation-sync-status.json."]
    return "\n".join(lines) + "\n"
