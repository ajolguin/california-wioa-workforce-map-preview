"""Publish approved rows from private Google Sheets CSV exports as one public snapshot."""

import argparse
import csv
from datetime import date, datetime, timezone
import json
import math
import os
from pathlib import Path
import re
import tempfile
from urllib.parse import urlsplit

STATUSES = {"Needs review", "Approved", "Archived"}
PROGRAM_PATHWAYS = {
    "Local WIOA": "local-wioa",
    "California Conservation Corps": "california-conservation-corps",
    "Federal Job Corps": "job-corps",
    "Local Conservation Corps": "local-conservation-corps",
    "Federally Funded YouthBuild": "youthbuild",
    "YouthBuild": "youthbuild",
}
RESIDENTIAL = {"Residential", "Non-residential", "Both", "Not confirmed"}
KINDS = {
    "centers": ("Center ID", "Center name", "Source URL", "Last verified"),
    "programs": ("Program ID", "Program name", "Official program URL", "Last verified"),
    "orientations": ("Event ID", "Title", "Organizer URL", "Source checked"),
}
FIELDS = {
    "County": "county", "City": "city", "ZIP": "zip", "Street address": "address",
    "Address line 2": "address2", "Office phone": "phone", "Provider": "provider",
    "Program category": "category", "Service area": "serviceArea",
    "In person or virtual": "delivery", "Eligibility summary": "eligibility",
    "Site or venue": "venue", "Time or schedule (PT)": "when",
}


def url(value):
    parts = urlsplit(value)
    if parts.scheme not in {"http", "https"} or not parts.hostname or parts.username is not None:
        raise ValueError("expected an official HTTP or HTTPS URL")
    if any(character.isspace() or character == "\\" for character in value):
        raise ValueError("URL contains whitespace or a backslash")
    return value


def required(row, field):
    if not row.get(field):
        raise ValueError(f"{field} is required")
    return row[field]


def iso_date(value):
    parsed = date.fromisoformat(value)
    if parsed.isoformat() != value:
        raise ValueError("use YYYY-MM-DD for dates")
    return value


def record_from_row(kind, row):
    id_key, name_key, source_key, date_key = KINDS[kind]
    record_id = required(row, id_key)
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", record_id):
        raise ValueError(f"{id_key} must use letters, digits, hyphens, or underscores")
    iso_date(required(row, date_key))
    record = {field: row[key] for key, field in FIELDS.items() if row.get(key)}
    record.update(
        id=record_id, name=required(row, name_key),
        sourceUrl=url(required(row, source_key)),
    )
    if "county" in record and not record["county"].endswith(" County"):
        raise ValueError("County must end in ' County'")
    if kind == "orientations":
        record["type"] = required(row, "Listing type")
        for field in ("County", "Site or venue", "Time or schedule (PT)"):
            required(row, field)
        if row.get("Event date (PT)"):
            record["date"] = iso_date(row["Event date (PT)"])
        return record

    lat, lng = row.get("Latitude"), row.get("Longitude")
    if lat or lng or kind == "centers":
        latitude, longitude = float(required(row, "Latitude")), float(required(row, "Longitude"))
        if not (32 <= latitude <= 42.1 and -125 <= longitude <= -114):
            raise ValueError("coordinates fall outside the California bounding box")
        if not all(map(math.isfinite, (latitude, longitude))):
            raise ValueError("coordinates must be finite")
        record.update(lat=latitude, lng=longitude)
    if row.get("State") and row["State"] != "CA":
        raise ValueError("State must be CA")
    if record.get("zip") and not re.fullmatch(r"\d{5}", record["zip"]):
        raise ValueError("ZIP must have five digits")
    if kind == "centers":
        for field in ("County", "City", "State", "ZIP", "Street address"):
            required(row, field)
        record["type"] = required(row, "Center type")
        if record["type"] not in {"Comprehensive", "Affiliate"}:
            raise ValueError("unknown center type")
        if row.get("Website"):
            record["website"] = url(row["Website"])
        return record

    pathway = row.get("Program pathway")
    record["type"] = "Youth program"
    if pathway:
        if pathway not in PROGRAM_PATHWAYS:
            raise ValueError("unknown program pathway")
        record.update(type="Program", pathway=PROGRAM_PATHWAYS[pathway])
    if row.get("Federal grant source URL"):
        record["fundingSourceUrl"] = url(row["Federal grant source URL"])
    record["provider"] = required(row, "Provider")
    if not any(record.get(field) for field in ("county", "city", "serviceArea", "delivery")):
        raise ValueError("provide a location, service area, or delivery mode")
    record["residential"] = row.get("Residential status") or "Not confirmed"
    if record["residential"] not in RESIDENTIAL:
        raise ValueError("unknown residential status")
    record["partner"] = row.get("Pathways partner confirmed") == "Yes"
    if row.get("Referral or application URL"):
        record["referral"] = url(row["Referral or application URL"])
    ages = {}
    for column, key in (("Age minimum", "minAge"), ("Age maximum", "maxAge")):
        if row.get(column):
            age = int(row[column])
            if not 0 <= age <= 120:
                raise ValueError("age out of range")
            ages[key] = age
    if ages.get("minAge", 0) > ages.get("maxAge", 120):
        raise ValueError("minimum age exceeds maximum age")
    record.update(ages)
    record["services"] = [item.strip() for item in row.get("Services", "").split(";") if item.strip()]
    return record


def read_csv(kind, path):
    id_key, name_key, source_key, date_key = KINDS[kind]
    reviewed_ids, approved = set(), []
    with path.open(encoding="utf-8-sig", newline="") as file:
        reader = csv.DictReader(file)
        headers = reader.fieldnames or []
        if not {id_key, name_key, source_key, date_key, "Publication review"}.issubset(headers):
            raise ValueError(f"{kind}: required CSV headers are missing")
        if len(headers) != len(set(headers)):
            raise ValueError(f"{kind}: duplicate column names")
        for raw_row in reader:
            if None in raw_row:
                raise ValueError(f"{kind} row {reader.line_num}: too many columns")
            row = {key: (value or "").strip() for key, value in raw_row.items()}
            if not any(row.values()):
                continue
            try:
                status = required(row, "Publication review")
                if status not in STATUSES:
                    raise ValueError("unknown Publication review status")
                if row.get(id_key):
                    key = row[id_key].casefold()
                    if key in reviewed_ids:
                        raise ValueError(f"duplicate {id_key}")
                    reviewed_ids.add(key)
                if status == "Approved":
                    approved.append(record_from_row(kind, row))
            except ValueError as error:
                raise ValueError(f"{kind} row {reader.line_num}: {error}") from error
    # Same public program may have multiple locations; only reject identical listing identities.
    seen = set()
    for record in approved:
        signature = tuple(re.sub(r"[^\w]+", "", str(record.get(field, "")).casefold()) for field in
                          ("provider", "name", "county", "city", "address", "address2", "zip",
                           "serviceArea", "date", "venue", "when"))
        if signature in seen:
            raise ValueError(f"{kind}: duplicate listing for ID {record['id']}")
        seen.add(signature)
    return approved


DATASET_IDS = {"centers": "careeronestop-centers", "programs": "workbook-programs",
               "orientations": "workbook-orientations"}


def record_publication(datasets_path, kinds):
    """Stamp today's date on the published tabs so the sync status shows when manual data last changed."""
    if not datasets_path.exists():
        return
    registry = json.loads(datasets_path.read_text(encoding="utf-8"))
    published = {DATASET_IDS[kind] for kind in kinds}
    for entry in registry.get("datasets", []):
        if entry["id"] in published:
            entry["lastUpdated"] = date.today().isoformat()
            if entry["id"] == "careeronestop-centers":
                entry["methodLabel"], entry["version"] = "Staff-approved workbook export", "Reviewed workbook rows"
    datasets_path.write_text(json.dumps(registry, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def export(paths, output, *, allow_large_removals=False):
    snapshot = {"schemaVersion": 1, "centers": None, "programs": [], "orientations": None}
    if output.exists():
        snapshot = json.loads(output.read_text(encoding="utf-8"))
        if snapshot.get("schemaVersion") != 1 or any(
            kind not in snapshot or (snapshot[kind] is not None and not isinstance(snapshot[kind], list))
            for kind in KINDS
        ):
            raise ValueError("existing snapshot has an unsupported format")
    for kind, path in paths.items():
        rows = read_csv(kind, path)
        previous = snapshot.get(kind)
        if not rows and (kind == "centers" or not allow_large_removals):
            raise ValueError(f"{kind}: no approved rows; the existing snapshot was kept")
        if previous and not allow_large_removals:
            previous_ids = {row["id"] for row in previous}
            removed = previous_ids - {row["id"] for row in rows}
            if len(removed) > len(previous_ids) / 4:
                raise ValueError(f"{kind}: large removal needs review ({len(removed)} records)")
        snapshot[kind] = rows

    # Write on the same filesystem and replace only after the complete export is valid.
    scratch = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=output.parent, delete=False) as file:
            scratch = Path(file.name)
            json.dump({key: snapshot[key] for key in ("schemaVersion", *KINDS)}, file,
                      ensure_ascii=False, separators=(",", ":"), allow_nan=False)
            file.write("\n")
        os.replace(scratch, output)
    finally:
        if scratch is not None:
            scratch.unlink(missing_ok=True)
    record_publication(output.parent / "sources" / "datasets.json", paths)
    return {kind: len(snapshot[kind]) if snapshot[kind] is not None else "existing site snapshot"
            for kind in KINDS}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for kind in KINDS:
        parser.add_argument(f"--{kind}", type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--allow-large-removals", action="store_true")
    args = parser.parse_args()
    paths = {kind: getattr(args, kind) for kind in KINDS if getattr(args, kind)}
    if not paths:
        parser.error("provide at least one CSV")
    try:
        counts = export(paths, args.output, allow_large_removals=args.allow_large_removals)
    except (ValueError, OSError, csv.Error) as error:
        parser.exit(1, f"Export failed. Previous snapshot kept. {error}\n")
    print(json.dumps({"publishedAt": datetime.now(timezone.utc).isoformat(),
                      "updatedTabs": list(paths), "recordCounts": counts}))


if __name__ == "__main__":
    main()
