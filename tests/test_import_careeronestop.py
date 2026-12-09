import csv
import io
import json
import sys
import tempfile
import unittest
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from xml.sax.saxutils import escape

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import import_careeronestop as importer  # noqa: E402
import publish_map  # noqa: E402
from orientations.http import FetchError  # noqa: E402

NOW = datetime(2026, 12, 9, 15, 0, tzinfo=timezone.utc)
HEADERS = ["Name", "Type", "Address1", "Address2", "City", "State", "Zip", "Phone", "Email", "Website", "Hours"]


def center(cid, name, zip_code="93721", address=None, **extra):
    return dict(id=cid, name=name, type="Affiliate", address=address or f"{cid} Main St", address2="", city="Fresno",
                zip=zip_code, phone="559-555-0100", email="", website=f"https://example.org/{cid}",
                lat=36.73, lng=-119.78, county="Fresno County", **extra)


def row(record, **changes):
    values = dict(Name=record["name"], Type=record["type"], Address1=record["address"], Address2="",
                  City=record["city"], State="CA", Zip=record["zip"], Phone=record["phone"], Email="",
                  Website=record["website"], Hours="")
    values.update(changes)
    return [values[h] for h in HEADERS]


def xlsx(rows):
    """A minimal workbook laid out the way Excel writes one, with shared strings."""
    strings, sheet_rows = [], []
    for r, values in enumerate(rows, 1):
        cells = []
        for c, value in enumerate(values):
            if value == "":
                continue
            strings.append(value)
            cells.append(f'<c r="{chr(65 + c)}{r}" t="s"><v>{len(strings) - 1}</v></c>')
        sheet_rows.append(f'<row r="{r}">{"".join(cells)}</row>')
    ns = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as book:
        book.writestr("xl/sharedStrings.xml", f'<sst {ns}>' + "".join(
            f"<si><t>{escape(s)}</t></si>" for s in strings) + "</sst>")
        book.writestr("xl/worksheets/sheet1.xml", f'<worksheet {ns}><sheetData>{"".join(sheet_rows)}</sheetData></worksheet>')
    return out.getvalue()


def geocoder(lat=36.8, lng=-119.8, county="Fresno County", calls=None):
    def fetch(url, **_):
        if calls is not None:
            calls.append(url)
        return url, json.dumps({"result": {"addressMatches": [{
            "coordinates": {"x": lng, "y": lat}, "geographies": {"Counties": [{"NAME": county}]}}]}})
    return fetch


def no_match(url, **_):
    return url, json.dumps({"result": {"addressMatches": []}})


class ImportTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.root = Path(self.folder.name)
        (self.root / "sources" / "careeronestop").mkdir(parents=True)
        self.centers = [center(str(1000 + i), f"Center {i}") for i in range(20)]
        (self.root / "directory-data.json").write_text(json.dumps(
            {"schemaVersion": 1, "centers": self.centers, "programs": [], "orientations": []}))
        (self.root / "sources" / "datasets.json").write_text(json.dumps({"datasets": [
            {"id": "careeronestop-centers", "name": "American Job Centers", "method": "manual"}]}))

    def upload(self, rows, name="AJC.xlsx", header=HEADERS):
        path = self.root / "sources" / "careeronestop" / name
        if name.endswith(".xlsx"):
            path.write_bytes(xlsx([["American Job Center Finder results"], header, *rows]))
        else:
            out = io.StringIO()
            csv.writer(out).writerows([header, *rows])
            path.write_text(out.getvalue())
        return path

    def run_import(self, fetcher=None):
        return importer.run(self.root, fetcher=fetcher or geocoder(), now=NOW)

    def published_centers(self):
        return {c["id"]: c for c in json.loads((self.root / "directory-data.json").read_text())["centers"]}

    def test_applies_changes_adds_new_and_keeps_missing(self):
        rows = [row(c) for c in self.centers[1:]]
        rows[0] = row(self.centers[1], Phone="559-555-0199", Hours="Mon-Fri 8-5")
        rows[1] = row(self.centers[2], Address1="9 New Ave", Zip="93722")
        rows.append(["Brand New AJCC", "Comprehensive", "5 Elm St", "", "Fresno", "CA", "93710",
                     "559-555-0111", "", "www.new.example.org", ""])
        self.upload(rows)
        calls = []
        outcome = self.run_import(geocoder(lat=36.81, lng=-119.81, calls=calls))

        self.assertEqual(outcome["state"], "imported")
        centers = self.published_centers()
        self.assertEqual(centers["1001"]["phone"], "559-555-0199")
        self.assertEqual(centers["1001"]["hours"], "Mon-Fri 8-5")
        self.assertEqual((centers["1002"]["address"], centers["1002"]["lat"]), ("9 New Ave", 36.81))
        self.assertIn("1000", centers, "a center missing from the export stays on the map")
        added = [c for c in centers.values() if c["name"] == "Brand New AJCC"][0]
        self.assertEqual((added["type"], added["county"], added["website"]),
                         ("Comprehensive", "Fresno County", "https://www.new.example.org"))
        self.assertEqual(len(calls), 2, "only the moved and the new center are geocoded")
        self.assertEqual([m["name"] for m in outcome["missing"]], ["Center 0"])
        self.assertEqual({u["name"]: u["fields"] for u in outcome["updated"]},
                         {"Center 1": ["hours", "phone"], "Center 2": ["address"]})
        dataset = json.loads((self.root / "sources" / "datasets.json").read_text())["datasets"][0]
        self.assertEqual(dataset["lastUpdated"], "2026-12-09")
        self.assertIn("1 added", dataset["note"])

    def test_renamed_center_matches_by_street_and_keeps_its_id(self):
        rows = [row(c) for c in self.centers]
        rows[3] = row(self.centers[3], Name="Center 3 Renamed")
        self.upload(rows)
        outcome = self.run_import()
        self.assertEqual(self.published_centers()["1003"]["name"], "Center 3 Renamed")
        self.assertEqual(outcome["added"], [])
        self.assertEqual(outcome["missing"], [])

    def test_unplaceable_new_center_is_reported_not_added(self):
        rows = [row(c) for c in self.centers]
        rows.append(["Nowhere AJCC", "Affiliate", "1 Unknown Rd", "", "Fresno", "CA", "93799", "", "", "", ""])
        self.upload(rows)
        outcome = self.run_import(no_match)
        self.assertEqual(len(self.published_centers()), 20)
        self.assertEqual(outcome["unplaced"][0]["name"], "Nowhere AJCC")

    def test_moved_center_that_cannot_be_placed_keeps_its_old_pin(self):
        rows = [row(c) for c in self.centers]
        rows[4] = row(self.centers[4], Address1="77 Elsewhere Blvd")
        self.upload(rows)

        def offline(url, **_):
            raise FetchError("unreachable")
        outcome = self.run_import(offline)
        moved = self.published_centers()["1004"]
        self.assertEqual((moved["address"], moved["lat"]), ("77 Elsewhere Blvd", 36.73))
        self.assertEqual(outcome["unplaced"][0]["id"], "1004")

    def test_partial_export_is_refused_and_the_map_is_unchanged(self):
        before = (self.root / "directory-data.json").read_text()
        self.upload([row(c) for c in self.centers[:5]])
        outcome = self.run_import()
        self.assertEqual(outcome["state"], "failed")
        self.assertIn("statewide", outcome["message"])
        self.assertEqual((self.root / "directory-data.json").read_text(), before)

    def test_same_export_is_imported_once(self):
        self.upload([row(c) for c in self.centers])
        self.assertEqual(self.run_import()["state"], "imported")
        self.assertIsNone(self.run_import())

    def test_other_states_are_ignored_and_csv_is_read(self):
        rows = [row(c) for c in self.centers] + [["Reno Center", "Affiliate", "1 Virginia St", "", "Reno", "NV",
                                                  "89501", "", "", "", ""]]
        self.upload(rows, name="AJC.csv")
        outcome = self.run_import()
        self.assertEqual((outcome["added"], outcome["centers"]), ([], 20))

    def test_html_export_with_a_single_location_column(self):
        cells = "".join(
            f"<tr><td>{c['name']} Affiliate</td><td>{c['address']}<br>Fresno, CA {c['zip']}</td>"
            f"<td>{c['phone']}</td></tr>" for c in self.centers)
        (self.root / "sources" / "careeronestop" / "AJC.xls").write_text(
            f"<table><tr><th>Name</th><th>Location</th><th>Phone</th></tr>{cells}</table>")
        outcome = self.run_import()
        self.assertEqual((outcome["state"], outcome["updated"], outcome["added"]), ("imported", [], []))

    def test_finder_excel_layout_with_notices_in_the_name(self):
        header = ["Name", "Website", "Location", "Phone", "Center Hours", "Business Rep", "Veterans Rep",
                  "Youth Services Contact", "Program Type", "Last Updated"]
        rows = [[c["name"], c["website"], f"{c['address']}\nFresno, CA {c['zip']}", c["phone"], "", "Yes", "No",
                 "No", "Affiliate", "10/22/2026"] for c in self.centers]
        rows[0][0] = "Center 0\n\nThis location will be closed from December 8 through December 21, 2026."
        rows[1][4] = "Monday - Friday 8:00am-5:00pm"
        path = self.root / "sources" / "careeronestop" / "AmericanJobCenterFinderResults.xlsx"
        path.write_bytes(xlsx([["", "CareerOneStop American Job Center Finder"],
                               ["We found 20 American Job Centers in California."], header, *rows]))
        outcome = self.run_import()
        centers = self.published_centers()
        self.assertEqual(centers["1000"]["name"], "Center 0")
        self.assertEqual(centers["1000"]["statusNote"],
                         "This location will be closed from December 8 through December 21, 2026.")
        self.assertEqual(centers["1001"]["hours"], "Monday - Friday 8:00am-5:00pm")
        self.assertEqual({u["name"]: u["fields"] for u in outcome["updated"]},
                         {"Center 0": ["notice"], "Center 1": ["hours"]})

    def test_old_binary_xls_asks_for_xlsx(self):
        (self.root / "sources" / "careeronestop" / "AJC.xls").write_bytes(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"0" * 64)
        outcome = self.run_import()
        self.assertEqual(outcome["state"], "failed")
        self.assertIn(".xlsx", outcome["message"])

    def test_two_exports_in_the_folder_is_an_error(self):
        self.upload([row(c) for c in self.centers], name="a.csv")
        self.upload([row(c) for c in self.centers], name="b.csv")
        with self.assertRaises(importer.ExportError):
            self.run_import()

    def test_review_items_reach_needs_attention_until_handled(self):
        rows = [row(c) for c in self.centers[1:]]
        rows.append(["Brand New AJCC", "Affiliate", "5 Elm St", "", "Fresno", "CA", "93710", "559-555-0111", "", "", ""])
        self.upload(rows)
        self.run_import()
        published = set(self.published_centers())
        flags = publish_map.careeronestop_flags(self.root, published)
        self.assertEqual(sorted(f["problem"].split(" (")[0] for f in flags),
                         ["New American Job Center from CareerOneStop", "No longer listed by CareerOneStop"])
        self.assertTrue(all(f["review"] for f in flags))
        self.assertEqual(publish_map.careeronestop_flags(self.root, published - {"1000"})[0]["name"], "Brand New AJCC")

    def test_failed_import_is_flagged_for_a_person(self):
        self.upload([row(c) for c in self.centers[:3]])
        self.run_import()
        flags = publish_map.careeronestop_flags(self.root, set())
        self.assertEqual(len(flags), 1)
        self.assertNotIn("review", flags[0])
        self.assertEqual(len(publish_map.problems({"listingChecks": {"flags": flags}}, None)), 1)


if __name__ == "__main__":
    unittest.main()
