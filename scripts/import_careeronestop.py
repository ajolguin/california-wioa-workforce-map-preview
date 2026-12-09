"""Refresh the American Job Center list from a CareerOneStop export.

CareerOneStop is not accepting new web API registrations, and its finder blocks automated requests,
so a person downloads the California list in a browser and uploads it to sources/careeronestop/:

  1. Open https://www.careeronestop.org/LocalHelp/AmericanJobCenters/find-american-job-centers.aspx?location=California&radius=0&pagesize=500
  2. Download -> The first 500 centers -> Excel -> Download file
  3. On GitHub, open sources/careeronestop/, Add file -> Upload files, and replace the previous export

The next map update imports it (this script does nothing when the export was already imported):

  python3 scripts/import_careeronestop.py              # import a new export if there is one
  python3 scripts/import_careeronestop.py --dry-run    # show what would change

Matching uses the CareerOneStop center ID when the export has one, then name and ZIP, then street and ZIP.
Changed details are applied; a center whose address changed is placed again with the Census geocoder.
New centers are added when the geocoder can place them. Centers missing from the export stay on the map
and are listed in the workbook's Needs Attention tab, so nothing disappears without a person checking.
Staff fixes made in the workbook still apply on top of the imported list.
"""
import argparse
import csv
import hashlib
import html
import io
import json
import re
import sys
import zipfile
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlencode
from xml.etree import ElementTree

sys.path.insert(0, str(Path(__file__).resolve().parent))

from orientations.adapters import PACIFIC  # noqa: E402
from orientations.centers import load_centers  # noqa: E402
from orientations.http import FetchError, fetch  # noqa: E402
from sync_orientations import write_json  # noqa: E402

EXPORT_DIR = Path("sources") / "careeronestop"
RESULT_FILE = "last-import.json"
EXPORT_SUFFIXES = {".xlsx", ".xls", ".csv", ".htm", ".html"}
FINDER_URL = ("https://www.careeronestop.org/LocalHelp/AmericanJobCenters/find-american-job-centers.aspx"
              "?location=California&radius=0&pagesize=500")
GEOCODER = "https://geocoding.geo.census.gov/geocoder/geographies/onelineaddress"
# Bump when the importer reads exports differently, so the current export is imported again.
IMPORTER_VERSION = 2
# An export with far fewer centers than the map is almost always a local search rather than the statewide list.
MIN_SHARE = 0.75

COLUMNS = {
    "id": ("id", "centerid", "ajcid", "orgid", "organizationid"),
    "name": ("name", "centername", "ajcname", "organizationname", "center", "officename"),
    "type": ("type", "centertype", "programtype", "ajctype", "comprehensiveaffiliate"),
    "address": ("address", "address1", "addressline1", "street", "streetaddress", "location"),
    "address2": ("address2", "addressline2", "street2"),
    "city": ("city",),
    "state": ("state", "st"),
    "zip": ("zip", "zipcode", "postalcode", "zip5"),
    "phone": ("phone", "phonenumber", "telephone", "mainphone"),
    "email": ("email", "emailaddress", "centeremail"),
    "website": ("website", "web", "websiteurl", "webaddress", "url", "webpage"),
    "hours": ("hours", "centerhours", "hoursofoperation", "officehours"),
    "lat": ("latitude", "lat"),
    "lng": ("longitude", "lng", "lon", "long"),
}
UPDATED_FIELDS = ("name", "type", "address", "address2", "city", "zip", "phone", "email", "website", "hours")
FIELD_LABELS = {"statusNote": "notice", "address": "address", "address2": "address", "city": "address", "zip": "address",
                "type": "center type", "website": "website", "hours": "hours"}


class ExportError(ValueError):
    pass


def norm(value):
    return re.sub(r"[^a-z0-9]", "", str(value or "").casefold())


def text(value):
    return re.sub(r"[ \t]+", " ", str(value or "").replace("\xa0", " ")).strip()


def differs(field, new, old):
    if field == "name":
        return norm(new) != norm(old)
    return new != (old or "")


# --- reading the export -------------------------------------------------------------------------

def xlsx_rows(data):
    namespace = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
    with zipfile.ZipFile(io.BytesIO(data)) as book:
        names = set(book.namelist())
        shared = []
        if "xl/sharedStrings.xml" in names:
            for item in ElementTree.fromstring(book.read("xl/sharedStrings.xml")).findall("m:si", namespace):
                shared.append("".join(node.text or "" for node in item.iter(f"{{{namespace['m']}}}t")))
        sheets = sorted(n for n in names if re.fullmatch(r"xl/worksheets/sheet\d+\.xml", n))
        if not sheets:
            raise ExportError("The Excel file has no worksheet")
        rows = []
        for row in ElementTree.fromstring(book.read(sheets[0])).iter(f"{{{namespace['m']}}}row"):
            cells = {}
            for cell in row.findall("m:c", namespace):
                column = re.match(r"[A-Z]+", cell.get("r", "")) if cell.get("r") else None
                index = len(cells)
                if column:
                    index = 0
                    for letter in column[0]:
                        index = index * 26 + ord(letter) - 64
                    index -= 1
                kind, value = cell.get("t"), cell.find("m:v", namespace)
                if kind == "inlineStr":
                    cells[index] = "".join(n.text or "" for n in cell.iter(f"{{{namespace['m']}}}t"))
                elif value is not None:
                    cells[index] = shared[int(value.text)] if kind == "s" else value.text or ""
            rows.append([cells.get(i, "") for i in range(max(cells) + 1)] if cells else [])
        return rows


class TableParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.rows, self.row, self.cell = [], None, None

    def handle_starttag(self, tag, attrs):
        if tag == "tr":
            self.row = []
        elif tag in {"td", "th"} and self.row is not None:
            self.cell = []
        elif tag == "br" and self.cell is not None:
            self.cell.append("\n")

    def handle_endtag(self, tag):
        if tag in {"td", "th"} and self.cell is not None and self.row is not None:
            self.row.append("".join(self.cell))
            self.cell = None
        elif tag == "tr" and self.row is not None:
            self.rows.append(self.row)
            self.row = None

    def handle_data(self, data):
        if self.cell is not None:
            self.cell.append(data)


def read_rows(path):
    data = path.read_bytes()
    if data[:2] == b"PK":
        return xlsx_rows(data)
    if data[:8] == b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1":
        raise ExportError("This is an old-style .xls file. Open it in Excel or Google Sheets and save it as "
                           ".xlsx or .csv, then upload that instead")
    content = data.decode("utf-8-sig", errors="replace")
    if re.search(r"<table", content, re.I):
        parser = TableParser()
        parser.feed(content)
        return [[html.unescape(cell) for cell in row] for row in parser.rows]
    return list(csv.reader(io.StringIO(content)))


def header_map(row):
    found = {}
    for index, cell in enumerate(row):
        key = norm(cell)
        for field, aliases in COLUMNS.items():
            if field not in found and key in aliases:
                found[field] = index
    return found


def split_location(value):
    """Split a one-cell location such as '500 Jefferson Blvd\\nSuite 1\\nWest Sacramento, CA 95605'."""
    lines = [text(line) for line in re.split(r"[\r\n]+", value or "") if text(line)]
    if lines:
        match = re.fullmatch(r"(.+?),?\s+([A-Z]{2})\s+(\d{5})(?:-\d{4})?", lines[-1])
        if match and len(lines) >= 2:
            return {"address": lines[0], "address2": ", ".join(lines[1:-1]), "city": match[1],
                    "state": match[2], "zip": match[3]}
    return {"address": text(value)}


def read_export(path):
    rows = read_rows(path)
    for start, row in enumerate(rows[:20]):
        columns = header_map(row)
        if "name" in columns and ("address" in columns or "city" in columns):
            break
    else:
        raise ExportError("Could not find the header row. The export needs at least a name and an address column")
    centers = []
    for row in rows[start + 1:]:
        cell = {field: text(row[index]) if index < len(row) else "" for field, index in columns.items()}
        if not cell.get("name"):
            continue
        if "city" not in columns:
            cell.update({k: v for k, v in split_location(row[columns["address"]]).items() if v or k == "address2"})
        # CareerOneStop writes apostrophes as backticks ("America`s Job Center"), and puts temporary
        # notices such as closures on the lines after the name.
        lines = [text(line) for line in re.sub(r"[`']", "’", cell["name"]).splitlines() if text(line)]
        name = cell["name"] = lines[0]
        note = " ".join(lines[1:])
        kind = re.search(r"\b(Comprehensive|Affiliate)\s*$", name)
        if kind and not cell.get("type"):
            cell["type"], cell["name"] = kind[1], name[:kind.start()].strip(" -")
        cell["zip"] = (re.match(r"\d{5}", cell.get("zip", "")) or [""])[0]
        if cell.get("state") and cell["state"].upper() not in {"CA", "CALIFORNIA"}:
            continue
        if not cell.get("state") and not re.fullmatch(r"9[0-6]\d{3}", cell["zip"]):
            continue
        if cell.get("type"):
            cell["type"] = "Comprehensive" if "comprehensive" in cell["type"].casefold() else "Affiliate"
        if cell.get("website") and not re.match(r"https?://", cell["website"], re.I):
            cell["website"] = "https://" + cell["website"].lstrip("/")
        cell.pop("state", None)
        centers.append(dict({k: v for k, v in cell.items() if v}, statusNote=note))
    return centers


# --- matching and applying ----------------------------------------------------------------------

def street_key(record):
    return norm(record.get("address")) + "|" + (record.get("zip") or "")


def match(current, incoming):
    """Pair each exported center with a current one. Returns (pairs, new, missing)."""
    keys = {
        "id": lambda r: str(r.get("id") or ""),
        "name": lambda r: norm(r.get("name")) + "|" + (r.get("zip") or ""),
        "street": street_key,
        "bare": lambda r: norm(r.get("name")),
    }
    unmatched = {id(r): r for r in current}
    pairs, new = [], []
    for record in incoming:
        partner = None
        for key in keys.values():
            value = key(record)
            if not value.strip("|"):
                continue
            candidates = [r for r in unmatched.values() if key(r) == value]
            if len(candidates) == 1:
                partner = candidates[0]
                break
        if partner:
            unmatched.pop(id(partner))
            pairs.append((partner, record))
        else:
            new.append(record)
    return pairs, new, list(unmatched.values())


def geocode(record, fetcher):
    query = ", ".join(filter(None, (record.get("address"), record.get("city"), "CA", record.get("zip"))))
    url = GEOCODER + "?" + urlencode({"address": query, "benchmark": "Public_AR_Current",
                                      "vintage": "Current_Current", "layers": "Counties", "format": "json"})
    try:
        _, body = fetcher(url, accept="application/json", cache=False)
        found = json.loads(body)["result"]["addressMatches"]
    except (FetchError, ValueError, KeyError, TypeError):
        return None
    if not found:
        return None
    place = found[0]
    counties = (place.get("geographies") or {}).get("Counties") or []
    lat, lng = round(place["coordinates"]["y"], 6), round(place["coordinates"]["x"], 6)
    if not (32.4 <= lat <= 42.1 and -124.6 <= lng <= -114.1):
        return None
    return {"lat": lat, "lng": lng, **({"county": counties[0]["NAME"]} if counties else {})}


def new_id(record, taken):
    base = "cos-" + (str(record["id"]) if record.get("id") else
                     re.sub(r"-+", "-", re.sub(r"[^a-z0-9]+", "-", record["name"].casefold())).strip("-")[:40]
                     + "-" + record.get("zip", ""))
    candidate, n = base, 2
    while candidate in taken:
        candidate, n = f"{base}-{n}", n + 1
    return candidate


def apply_export(current, incoming, fetcher):
    pairs, new, missing = match(current, incoming)
    result = {"updated": [], "added": [], "unplaced": [], "missing": [], "unchanged": 0}
    centers = []
    for old, fresh in pairs:
        record = dict(old)
        changed = sorted({field for field in UPDATED_FIELDS
                          if fresh.get(field) and differs(field, fresh[field], old.get(field))})
        if "statusNote" in fresh and fresh["statusNote"] != (old.get("statusNote") or ""):
            changed.append("statusNote")
        for field in changed:
            record[field] = fresh[field]
        if "address2" not in fresh and any(f in changed for f in ("address", "city", "zip")):
            record.pop("address2", None)
        if any(field in changed for field in ("address", "city", "zip")):
            place = ({"lat": float(fresh["lat"]), "lng": float(fresh["lng"])}
                     if fresh.get("lat") and fresh.get("lng") else geocode(record, fetcher))
            if place:
                record.update(place)
            else:
                result["unplaced"].append({"id": record["id"], "name": record["name"],
                                           "problem": "CareerOneStop lists a new address the map could not place",
                                           "action": "Kept the old map pin. Check the address and fix the listing"})
        if changed:
            result["updated"].append({"id": record["id"], "name": record["name"],
                                      "fields": sorted({FIELD_LABELS.get(f, f) for f in changed})})
        else:
            result["unchanged"] += 1
        centers.append(record)
    taken = {str(r["id"]) for r in current}
    for fresh in new:
        place = ({"lat": float(fresh["lat"]), "lng": float(fresh["lng"])}
                 if fresh.get("lat") and fresh.get("lng") else geocode(fresh, fetcher))
        if not place or "county" not in place:
            result["unplaced"].append({"id": "", "name": fresh["name"],
                                       "problem": "New CareerOneStop center the map could not place",
                                       "action": "Not added. Add it with Update the map, Add a listing"})
            continue
        record = {k: v for k, v in fresh.items() if k in UPDATED_FIELDS or k == "statusNote"}
        record.setdefault("type", "Affiliate")
        record.update(place, id=new_id(fresh, taken), importedNew=True)
        taken.add(record["id"])
        centers.append(record)
        result["added"].append({"id": record["id"], "name": record["name"]})
    for old in missing:
        centers.append(old)
        result["missing"].append({"id": old["id"], "name": old["name"]})
    centers.sort(key=lambda r: (r.get("city", ""), r.get("name", "")))
    return centers, result


# --- entry point --------------------------------------------------------------------------------

def find_export(folder):
    files = sorted(p for p in folder.glob("*") if p.is_file() and p.suffix.lower() in EXPORT_SUFFIXES)
    if len(files) > 1:
        raise ExportError("More than one export is in sources/careeronestop/. Keep only the newest one: "
                           + ", ".join(p.name for p in files))
    return files[0] if files else None


def run(root, *, fetcher=fetch, now=None, dry_run=False):
    now = now or datetime.now(timezone.utc)
    folder = root / EXPORT_DIR
    result_path = folder / RESULT_FILE
    previous = json.loads(result_path.read_text(encoding="utf-8")) if result_path.exists() else {}
    export = find_export(folder) if folder.exists() else None
    if not export:
        return None
    digest = hashlib.sha256(export.read_bytes()).hexdigest()
    if previous.get("sha256") == digest and previous.get("state") == "imported" \
            and previous.get("importer") == IMPORTER_VERSION:
        return None
    outcome = {"file": export.name, "sha256": digest, "importer": IMPORTER_VERSION, "checkedAt": now.isoformat(timespec="seconds")}
    current = [dict(c) for c in load_centers(root)]
    try:
        incoming = read_export(export)
        if len(incoming) < len(current) * MIN_SHARE:
            raise ExportError(f"The export has only {len(incoming)} California centers and the map has "
                               f"{len(current)}. Search for California statewide (radius 0, 500 per page) "
                               f"and download the first 500 centers")
        centers, changes = apply_export(current, incoming, fetcher)
    except (ExportError, zipfile.BadZipFile, ElementTree.ParseError, csv.Error, UnicodeError) as error:
        outcome.update(state="failed", message=str(error))
        if not dry_run:
            write_json(result_path, dict(previous, lastAttempt=outcome))
        return outcome
    if previous.get("sha256") == digest:
        # Re-reading the same export: centers it added last time are already on the map but still need review.
        changes["added"] = previous.get("added", []) + changes["added"]
    outcome.update(state="imported", importedAt=outcome["checkedAt"], centers=len(centers), **changes)
    if dry_run:
        return outcome
    snapshot_path = root / "directory-data.json"
    snapshot = json.loads(snapshot_path.read_text(encoding="utf-8"))
    snapshot["centers"] = centers
    write_json(snapshot_path, snapshot)
    write_json(result_path, outcome)
    datasets_path = root / "sources" / "datasets.json"
    if datasets_path.exists():
        registry = json.loads(datasets_path.read_text(encoding="utf-8"))
        day = now.astimezone(PACIFIC).date()
        for entry in registry.get("datasets", []):
            if entry["id"] == "careeronestop-centers":
                entry.update(methodLabel="Monthly CareerOneStop finder export", lastUpdated=day.isoformat(),
                             version="CareerOneStop finder export", url=FINDER_URL,
                             note=("CareerOneStop is not accepting new API registrations, so the California list "
                                   "is downloaded from its finder each month and imported. "
                                   f"Last import: {len(changes['updated'])} updated, {len(changes['added'])} added, "
                                   f"{len(changes['missing'])} no longer listed."))
        write_json(datasets_path, registry)
    return outcome


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    try:
        outcome = run(args.root, dry_run=args.dry_run)
    except ExportError as error:
        print(f"CareerOneStop import skipped: {error}")
        return 1
    if outcome is None:
        print("CareerOneStop import: no new export")
        return 0
    if outcome["state"] == "failed":
        print(f"CareerOneStop import failed, kept the current centers: {outcome['message']}")
        return 1
    print(f"CareerOneStop import of {outcome['file']}: {outcome['centers']} centers, "
          f"{len(outcome['updated'])} updated, {len(outcome['added'])} added, "
          f"{len(outcome['missing'])} no longer listed, {len(outcome['unplaced'])} could not be placed")
    for item in outcome["updated"]:
        print(f"  updated {item['name']}: {', '.join(item['fields'])}")
    for key in ("added", "missing", "unplaced"):
        for item in outcome[key]:
            print(f"  {key} {item['name']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
