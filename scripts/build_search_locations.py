"""Build a browser lookup from the Census 2026 Gazetteer place and ZCTA ZIPs."""
import argparse
import csv
import io
import json
import re
from pathlib import Path
from zipfile import ZipFile


def rows(path):
    with ZipFile(path) as archive, archive.open(archive.namelist()[0]) as source:
        yield from csv.DictReader(io.TextIOWrapper(source, encoding="utf-8-sig"), delimiter="|")


def point(row):
    return [round(float(row[column]), 5) for column in ("INTPTLAT", "INTPTLONG")]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("places")
    parser.add_argument("zctas")
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    places = [
        [re.sub(r" (?:city|town|CDP)$", "", row["NAME"]), *point(row)]
        for row in rows(args.places) if row["USPS"] == "CA"
    ]
    # California standard ZIP prefixes. ZCTAs omit some USPS-only ZIP codes.
    zip_codes = {
        row["GEOID"]: point(row) for row in rows(args.zctas)
        if 900 <= int(row["GEOID"][:3]) <= 961
    }
    data = {"places": sorted(places), "zipCodes": zip_codes}
    args.output.write_text(
        "// Source: U.S. Census Bureau 2026 Gazetteer Files. See scripts/build_search_locations.py.\n"
        "const SEARCH_LOCATIONS = " + json.dumps(data, ensure_ascii=True, separators=(",", ":")) + ";\n",
        encoding="utf-8",
    )


if __name__ == "__main__":
    main()
