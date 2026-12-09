"""Build map-data.json: the reviewed base data plus listing checks plus staff changes from the workbook.

  python3 scripts/publish_map.py                    # fetch the staff feed and publish
  python3 scripts/publish_map.py --feed changes.csv # use a local CSV instead of the feed URL
  python3 scripts/publish_map.py --no-fetch         # reuse the last good copy of the staff feed

Inputs
  directory-data.json          reviewed programs and orientations (the sync keeps orientations current)
  workforce-directory.js       built-in American Job Center list, unless directory-data.json has centers
  listing-health.json          results of scripts/check_listings.py (broken links, live-in checks)
  sources/staff-changes.json   where the workbook publishes its "Map feed" tab, plus the last good copy

Staff changes come from the Pathways Map menu in the master workbook. Each row fixes, adds or hides one
listing, or adds or hides one orientation. Every row is validated here as well as in the workbook; a row
that fails is skipped and its reason is reported back to the workbook through orientation-sync-status.json.
"""
import argparse
import csv
import io
import json
import re
import sys
from datetime import date, datetime, time, timezone
from pathlib import Path
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parent))

from orientations.adapters import PACIFIC  # noqa: E402
from orientations.centers import load_centers  # noqa: E402
from orientations.http import FetchError, fetch  # noqa: E402
from orientations.pipeline import when_text  # noqa: E402
from sync_orientations import read_status, write_json  # noqa: E402

FEED_COLUMNS = ("change_id", "action", "kind", "target_id", "name", "pathway", "residential", "address",
                "address2", "city", "zip", "county", "lat", "lng", "phone", "website", "apply_url",
                "date", "start", "end", "delivery", "venue", "submitted")
PATHWAYS = {
    "local-wioa": "local-wioa", "wioa": "local-wioa",
    "california-conservation-corps": "california-conservation-corps",
    "california conservation corps": "california-conservation-corps",
    "job-corps": "job-corps", "federal job corps": "job-corps",
    "local-conservation-corps": "local-conservation-corps", "local conservation corps": "local-conservation-corps",
    "youthbuild": "youthbuild",
}
RESIDENTIAL = {"Residential", "Non-residential", "Both", "Not confirmed"}
DELIVERY = {"in person": "In person", "online": "Online"}
LISTING_FIELDS = {"name": "name", "address": "address", "address2": "address2", "city": "city", "zip": "zip",
                  "county": "county", "phone": "phone"}
# A feed that hides this share of the listings at once is far more likely a mistake than a real change.
MAX_HIDDEN_SHARE = 0.1
BROKEN_AFTER = 2
FEED_URL = re.compile(r"https://script\.google\.com/macros/s/[A-Za-z0-9_-]+/exec|"
                      r"https://docs\.google\.com/spreadsheets/d/e/[A-Za-z0-9_-]+/pub\?[A-Za-z0-9_=&-]*output=csv[A-Za-z0-9_=&-]*")
LINK_FIELDS = ("website", "referral", "sourceUrl")


class ChangeError(ValueError):
    pass


def https_url(value):
    parts = urlsplit(value)
    if parts.scheme not in {"http", "https"} or not parts.hostname or "." not in parts.hostname \
            or parts.username is not None or re.search(r"[\s\\]", value):
        raise ChangeError(f"“{value}” is not a full web address (it should start with https://)")
    return value


def coordinates(row):
    try:
        lat, lng = float(row["lat"]), float(row["lng"])
    except ValueError:
        raise ChangeError("The address could not be placed on the map. Check the street, city and ZIP.") from None
    if not (32.4 <= lat <= 42.1 and -124.6 <= lng <= -114.1):
        raise ChangeError("That address is outside California")
    return lat, lng


def clean_fields(row):
    """Validate the optional listing fields that are present and return them in record form."""
    fields = {key: row[column] for column, key in LISTING_FIELDS.items() if row.get(column)}
    if "zip" in fields and not re.fullmatch(r"9[0-6]\d{3}", fields["zip"]):
        raise ChangeError("ZIP code must be a five-digit California ZIP")
    if "county" in fields:
        if not fields["county"].endswith(" County"):
            fields["county"] += " County"
    if "phone" in fields and len(re.sub(r"\D", "", fields["phone"])) < 10:
        raise ChangeError("Phone number needs an area code")
    if row.get("lat") or row.get("lng"):
        fields["lat"], fields["lng"] = coordinates(row)
    for column in ("website", "apply_url"):
        if row.get(column):
            fields["referral" if column == "apply_url" else "website"] = https_url(row[column])
    if row.get("residential"):
        if row["residential"] not in RESIDENTIAL:
            raise ChangeError("Live-in must be Residential, Non-residential, Both or Not confirmed")
        fields["residential"] = row["residential"]
    if row.get("pathway"):
        pathway = PATHWAYS.get(row["pathway"].strip().casefold())
        if not pathway:
            raise ChangeError(f"Unknown program type “{row['pathway']}”")
        fields["pathway"] = pathway
    return fields


def parse_time(value):
    match = re.fullmatch(r"(\d{1,2}):(\d{2})", value or "")
    if not match or int(match[1]) > 23 or int(match[2]) > 59:
        raise ChangeError("Times must look like 14:30")
    return time(int(match[1]), int(match[2]))


def read_feed(text):
    rows = list(csv.DictReader(io.StringIO(text.lstrip("\ufeff"))))
    if rows and not set(FEED_COLUMNS[:4]).issubset(rows[0]):
        raise ValueError("The staff feed is missing its header row; check that the Map feed tab is published")
    return [{key: (row.get(key) or "").strip() for key in FEED_COLUMNS} for row in rows
            if any((value or "").strip() for value in row.values() if isinstance(value, str))]


def load_feed(config_path, local_feed, fetch_feed, now):
    """Return (rows, feed status). A failed fetch falls back to the last good copy."""
    config = json.loads(config_path.read_text(encoding="utf-8")) if config_path.exists() else {}
    feed_url = config.get("feedUrl") or ""
    status = {"feedUrl": feed_url, "checkedAt": now.isoformat(timespec="seconds")}
    text = None
    if local_feed:
        text, status["state"] = local_feed.read_text(encoding="utf-8"), "ok"
    elif feed_url and fetch_feed:
        try:
            _, text = fetch(feed_url, accept="text/csv", allow_offsite_redirect=True, cache=False)
            rows = read_feed(text)
            status["state"] = "ok"
            config.update(lastGood=text, lastGoodAt=status["checkedAt"])
            write_json(config_path, config)
            return rows, status
        except (FetchError, ValueError, csv.Error) as error:
            status.update(state="failed", message=f"{error}. Using the copy from {config.get('lastGoodAt') or 'never'}.")
            text = None
    elif not feed_url:
        status.update(state="not-configured", message="The workbook's Map feed tab has not been published yet")
    else:
        status["state"] = "cached"
    if text is None:
        text = config.get("lastGood") or ""
        status.setdefault("lastGoodAt", config.get("lastGoodAt"))
    try:
        return read_feed(text), status
    except (ValueError, csv.Error) as error:
        status.update(state="failed", message=str(error))
        return [], status


def broken_links(health):
    return {url for url, state in (health.get("links") or {}).items()
            if state.get("state") == "broken" and state.get("failures", 0) >= BROKEN_AFTER}


def apply_checks(listings, health):
    """Withdraw links that stay broken and live-in labels an official source contradicts."""
    broken = broken_links(health)
    failing = {url for url, state in (health.get("links") or {}).items()
               if state.get("state") == "broken" and url not in broken}
    live_in = health.get("liveIn") or {}
    flagged = []
    kept = []
    for record in listings:
        if any(record.get(field) in failing for field in LINK_FIELDS):
            flagged.append({"id": record["id"], "name": record["name"], "problem": "Website link is broken",
                            "action": "The link comes off the map if it is still broken at the next daily check",
                            "pending": True})
        removed = [field for field in LINK_FIELDS if record.get(field) in broken]
        for field in removed:
            record.pop(field)
        if removed:
            flagged.append({"id": record["id"], "name": record["name"], "problem": "Website link is broken",
                            "action": "Removed the link from the map until it is fixed"})
        check = live_in.get(record["id"]) or {}
        if check.get("state") == "closed":
            flagged.append({"id": record["id"], "name": record["name"], "problem": check.get("note", "Not enrolling"),
                            "action": "Hidden from the map until the official page shows it enrolling again",
                            "handled": True})
            continue
        if check.get("state") == "contradicted" and check.get("official") and record.get("residential") != check["official"]:
            flagged.append({"id": record["id"], "name": record["name"],
                            "problem": f"Official page says {check['official']}, the map said {record.get('residential')}",
                            "action": f"Live-in status set to {check['official']}"})
            record["residential"] = check["official"]
        kept.append(record)
    return kept, flagged


def staff_orientation(row, today):
    if not row["name"]:
        raise ChangeError("Add the session title")
    try:
        day = date.fromisoformat(row["date"])
    except ValueError:
        raise ChangeError("Add the session date") from None
    if day < today:
        return None
    start = parse_time(row["start"])
    end = parse_time(row["end"]) if row["end"] else start
    if end < start:
        raise ChangeError("The session ends before it starts")
    delivery = DELIVERY.get(row["delivery"].casefold())
    if not delivery:
        raise ChangeError("Choose In person or Online")
    if not row["website"]:
        raise ChangeError("Add the organizer's page so students can register or confirm")
    record = {"id": "sheet-" + row["change_id"].removeprefix("chg-"), "name": row["name"], "type": "Orientation",
              "venue": row["venue"] or row["name"], "sourceUrl": https_url(row["website"]),
              "when": when_text(start, end), "delivery": delivery, "date": day.isoformat(),
              "endsAt": datetime.combine(day, end, PACIFIC).isoformat(), "staffEntered": True}
    fields = clean_fields({key: row[key] for key in ("address", "address2", "city", "zip", "county", "lat", "lng")})
    if delivery == "In person":
        missing = [label for key, label in (("address", "street address"), ("city", "city"), ("zip", "ZIP"),
                                            ("county", "county")) if not fields.get(key)]
        if missing:
            raise ChangeError("In-person sessions need a " + ", ".join(missing))
    record.update(fields)
    if not record.get("county"):
        record["county"] = "Statewide"
    return record


def apply_staff_changes(snapshot, rows, today):
    """Apply the staff feed in order. Returns per-change results keyed by change_id."""
    tables = {"centers": snapshot["centers"], "programs": snapshot["programs"]}
    listings = {r["id"]: (table, r) for table, records in tables.items() for r in records}
    sessions = {r["id"]: r for r in snapshot["orientations"]}
    results, hide_listings, hide_sessions, added = {}, set(), set(), []
    valid = [row for row in rows if re.fullmatch(r"chg-[a-z0-9-]{4,60}", row["change_id"])]
    for row in rows:
        if row not in valid:
            continue
        cid, action, kind, target = row["change_id"], row["action"], row["kind"], row["target_id"]
        try:
            if kind not in {"listing", "orientation"} or action not in {"fix", "add", "hide"}:
                raise ChangeError("Unknown kind of change")
            if action == "hide":
                if kind == "listing" and target in listings:
                    hide_listings.add(target)
                elif kind == "orientation" and target in sessions:
                    hide_sessions.add(target)
                elif kind == "orientation" and target.startswith("sheet-"):
                    hide_sessions.add(target)
                else:
                    results[cid] = {"state": "done", "message": "Already gone from the map"}
                    continue
                name = (listings.get(target, (None, {}))[1] or sessions.get(target) or {}).get("name", target)
                results[cid] = {"state": "live", "message": f"Hidden: {name}"}
            elif action == "fix":
                if kind != "listing":
                    raise ChangeError("To change a session, hide it and add the corrected one")
                if target not in listings:
                    raise ChangeError("That listing is no longer on the map")
                table, record = listings[target]
                fields = clean_fields(row)
                if table == "centers":
                    fields.pop("pathway", None)
                    fields.pop("residential", None)
                elif "website" in fields:
                    fields["sourceUrl"] = fields.pop("website")
                if not fields:
                    raise ChangeError("Nothing to change: fill in at least one field")
                record.update(fields)
                record["staffEdited"] = True
                results[cid] = {"state": "live", "message": "Updated: " + ", ".join(sorted(
                    {"lat": "map location", "lng": "map location", "sourceUrl": "website"}.get(k, k) for k in fields))}
            elif kind == "listing":
                fields = clean_fields(row)
                for key, label in (("name", "name"), ("pathway", "program type"), ("address", "street address"),
                                   ("city", "city"), ("zip", "ZIP"), ("county", "county"), ("lat", "map location")):
                    if key not in fields:
                        raise ChangeError(f"New listings need a {label}")
                if not (fields.get("website") or fields.get("phone")):
                    raise ChangeError("New listings need a website or phone number")
                record = dict(fields, id="staff-" + cid.removeprefix("chg-"), staffAdded=True)
                if record["pathway"] == "local-wioa":
                    record.pop("residential", None)
                    record["type"] = "Affiliate"
                    table = "centers"
                else:
                    record.update(type="Program", provider=record["name"],
                                  residential=record.get("residential", "Not confirmed"))
                    record["sourceUrl"] = record.pop("website", None) or record.get("referral")
                    if not record["sourceUrl"]:
                        record.pop("sourceUrl")
                    table = "programs"
                tables[table].append(record)
                listings[record["id"]] = (table, record)
                results[cid] = {"state": "live", "message": f"Added: {record['name']}"}
            else:
                record = staff_orientation(row, today)
                if record is None:
                    results[cid] = {"state": "ended", "message": "This session date has passed"}
                    continue
                added.append(record)
                results[cid] = {"state": "live", "message": f"Added: {record['name']} on {record['date']}"}
        except ChangeError as error:
            results[cid] = {"state": "rejected", "message": str(error)}
    for row in rows:
        if row not in valid and row["change_id"]:
            results[row["change_id"]] = {"state": "rejected", "message": "Change ID is malformed"}

    total = len(listings)
    if len(hide_listings) > max(5, total * MAX_HIDDEN_SHARE):
        for row in valid:
            if row["action"] == "hide" and row["kind"] == "listing" and results.get(row["change_id"], {}).get("state") == "live":
                results[row["change_id"]] = {
                    "state": "rejected",
                    "message": f"Not applied: {len(hide_listings)} listings were hidden at once, which needs a review"}
        hide_listings = set()
    for table in tables:
        tables[table][:] = [r for r in tables[table] if r["id"] not in hide_listings]
    snapshot["orientations"] = [r for r in snapshot["orientations"] if r["id"] not in hide_sessions]
    snapshot["orientations"] += [r for r in added if r["id"] not in hide_sessions]
    return results


def careeronestop_flags(root, published_ids):
    """Review items from the last CareerOneStop import, while they still apply to the published map."""
    path = root / "sources" / "careeronestop" / "last-import.json"
    result = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    flags = []
    failed = result.get("lastAttempt") or {}
    if failed.get("state") == "failed":
        flags.append({"id": "careeronestop-import", "name": f"CareerOneStop export {failed.get('file', '')}".strip(),
                      "problem": f"The job center export could not be imported: {failed.get('message')}",
                      "action": "Kept the current job center list"})
    for item in result.get("added") or []:
        if item["id"] in published_ids:
            flags.append({"id": item["id"], "name": item["name"], "review": True,
                          "problem": "New American Job Center from CareerOneStop",
                          "action": "Added to the map. Check the details are right"})
    for item in result.get("missing") or []:
        if item["id"] in published_ids:
            flags.append({"id": item["id"], "name": item["name"], "review": True,
                          "problem": "No longer listed by CareerOneStop (closed, merged or renamed)",
                          "action": "Still on the map. If it closed, hide it with Update the map, Hide a listing"})
    flags += [dict(item, review=True) for item in result.get("unplaced") or []
              if not item["id"] or item["id"] in published_ids]
    return flags


def publish(root, *, feed=None, fetch_feed=True, today=None, now=None):
    now = now or datetime.now(timezone.utc)
    today = today or now.astimezone(PACIFIC).date()
    base = json.loads((root / "directory-data.json").read_text(encoding="utf-8"))
    centers = [dict(c) for c in load_centers(root)]
    programs = [dict(p) for p in base.get("programs") or []]
    inactive = [p for p in programs if p.get("active") is False]
    programs = [p for p in programs if p.get("active") is not False]
    health_path = root / "listing-health.json"
    health = json.loads(health_path.read_text(encoding="utf-8")) if health_path.exists() else {}
    centers, center_flags = apply_checks(centers, health)
    programs, program_flags = apply_checks(programs, health)
    snapshot = {"schemaVersion": 1, "publishedAt": now.isoformat(timespec="seconds"), "centers": centers,
                "programs": programs, "orientations": [dict(o) for o in base.get("orientations") or []]}
    rows, feed_status = load_feed(root / "sources" / "staff-changes.json", feed, fetch_feed, now)
    results = apply_staff_changes(snapshot, rows, today)
    import_flags = careeronestop_flags(root, {r["id"] for r in snapshot["centers"]})
    write_json(root / "map-data.json", snapshot)

    status_path = root / "orientation-sync-status.json"
    status = read_status(status_path)
    counts = {state: sum(r["state"] == state for r in results.values()) for state in ("live", "rejected", "ended")}
    status["staffChanges"] = dict(feed_status, changes=len(rows), **counts, results=results)
    status["listingChecks"] = {
        "checkedAt": health.get("checkedAt"), "linksChecked": len(health.get("links") or {}),
        "liveInChecked": len(health.get("liveIn") or {}),
        "flags": center_flags + program_flags + [
            {"id": p["id"], "name": p["name"], "problem": p.get("inactiveReason", "Marked inactive"),
             "action": "Hidden from the map", "handled": True} for p in inactive] + import_flags,
        "unverified": [{"id": k, "name": v.get("name", k), "note": v.get("note", "")}
                       for k, v in (health.get("liveIn") or {}).items() if v.get("state") == "unverified"],
    }
    status["published"] = {"at": now.isoformat(timespec="seconds"), "centers": len(snapshot["centers"]),
                           "programs": len(snapshot["programs"]), "orientations": len(snapshot["orientations"])}
    write_json(status_path, status)
    return status


def problems(status, today):
    """Publishing conditions that need a person; used by sync_orientations.py --check."""
    found = []
    feed = status.get("staffChanges") or {}
    if feed.get("state") == "failed":
        found.append(("staff-changes", f"Could not read the workbook's Map feed: {feed.get('message')}"))
    for flag in (status.get("listingChecks") or {}).get("flags", []):
        if flag.get("pending") or flag.get("handled") or flag.get("review"):
            continue
        found.append((flag["id"], f"{flag['name']}: {flag['problem']}. {flag['action']}."))
    return found


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--feed", type=Path, help="read staff changes from this CSV instead of the feed URL")
    parser.add_argument("--no-fetch", action="store_true", help="use the last good copy of the staff feed")
    parser.add_argument("--feed-url", help="save this as the workbook feed address (sent by the workbook when it connects)")
    args = parser.parse_args(argv)
    if args.feed_url:
        if not FEED_URL.fullmatch(args.feed_url):
            parser.error("the feed address must be a Google Apps Script web app or a published Google Sheet")
        config_path = args.root / "sources" / "staff-changes.json"
        config = json.loads(config_path.read_text(encoding="utf-8")) if config_path.exists() else {}
        config["feedUrl"] = args.feed_url
        write_json(config_path, config)
    status = publish(args.root, feed=args.feed, fetch_feed=not args.no_fetch)
    changes, published = status["staffChanges"], status["published"]
    print(f"Published {published['centers']} centers, {published['programs']} programs and "
          f"{published['orientations']} orientations. Staff feed: {changes['state']}, "
          f"{changes['live']} live, {changes['rejected']} need a fix.")
    for flag in status["listingChecks"]["flags"]:
        print(f"Check: {flag['name']}: {flag['problem']} ({flag['action']})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
