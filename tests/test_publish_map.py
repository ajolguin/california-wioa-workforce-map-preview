import csv
import io
import json
import sys
import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import check_listings  # noqa: E402
import publish_map  # noqa: E402
from orientations.http import FetchError  # noqa: E402

NOW = datetime(2026, 12, 9, 15, 0, tzinfo=timezone.utc)
TODAY = date(2026, 12, 9)


def center(cid, name, **extra):
    return dict(id=cid, name=name, type="Affiliate", address="1 Main St", city="Fresno", zip="93721",
                county="Fresno County", lat=36.73, lng=-119.78, phone="559-555-0100",
                website=f"https://example.org/{cid}", **extra)


def program(pid, name, pathway, residential, url):
    return dict(id=pid, name=name, type="Program", pathway=pathway, provider=name, address="2 Oak Ave",
                city="Fresno", zip="93727", county="Fresno County", lat=36.78, lng=-119.7,
                sourceUrl=url, residential=residential)


def feed(*rows):
    out = io.StringIO()
    writer = csv.DictWriter(out, fieldnames=publish_map.FEED_COLUMNS)
    writer.writeheader()
    for row in rows:
        writer.writerow(row)
    return out.getvalue()


class PublishTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.root = Path(self.folder.name)
        (self.root / "sources").mkdir()
        self.centers = [center(str(1000 + i), f"Center {i}") for i in range(30)]
        self.programs = [
            program("ccc-delta", "CCC Delta", "california-conservation-corps", "Residential",
                    "https://ccc.ca.gov/locations/delta/"),
            program("ccc-greenwood", "CCC Greenwood", "california-conservation-corps", "Residential",
                    "https://ccc.ca.gov/locations/greenwood/"),
            program("jc-sac", "Sacramento Job Corps", "job-corps", "Residential", "https://sacramento.jobcorps.gov"),
        ]
        self.orientations = [dict(id="ebw-2026-12-10-1000", name="WIOA Orientation", type="Orientation",
                                  sourceId="ebw", date="2026-12-10", county="Alameda County")]
        self.write_base()

    def write_base(self):
        (self.root / "directory-data.json").write_text(json.dumps(
            {"schemaVersion": 1, "centers": self.centers, "programs": self.programs,
             "orientations": self.orientations}), encoding="utf-8")

    def publish(self, text="", health=None):
        if health is not None:
            (self.root / "listing-health.json").write_text(json.dumps(health), encoding="utf-8")
        path = self.root / "feed.csv"
        path.write_text(text or feed(), encoding="utf-8")
        status = publish_map.publish(self.root, feed=path, today=TODAY, now=NOW)
        data = json.loads((self.root / "map-data.json").read_text(encoding="utf-8"))
        return status, data

    @staticmethod
    def row(cid, action, kind, **fields):
        return dict(change_id=cid, action=action, kind=kind, **fields)

    def test_fix_updates_only_filled_fields_and_reports_back(self):
        status, data = self.publish(feed(self.row("chg-fix-1", "fix", "listing", target_id="1003",
                                                  phone="(559) 555-0199", apply_url="https://example.org/apply")))
        record = next(c for c in data["centers"] if c["id"] == "1003")
        self.assertEqual(record["phone"], "(559) 555-0199")
        self.assertEqual(record["referral"], "https://example.org/apply")
        self.assertEqual(record["address"], "1 Main St")
        self.assertTrue(record["staffEdited"])
        self.assertEqual(status["staffChanges"]["results"]["chg-fix-1"]["state"], "live")

    def test_fixing_a_program_website_replaces_its_source_link(self):
        _, data = self.publish(feed(self.row("chg-fix-2", "fix", "listing", target_id="jc-sac",
                                             website="https://sacramento.jobcorps.gov/apply", residential="Both")))
        record = next(p for p in data["programs"] if p["id"] == "jc-sac")
        self.assertEqual(record["sourceUrl"], "https://sacramento.jobcorps.gov/apply")
        self.assertEqual(record["residential"], "Both")

    def test_invalid_rows_are_rejected_with_a_plain_reason(self):
        status, data = self.publish(feed(
            self.row("chg-bad-zip", "fix", "listing", target_id="1001", zip="1234"),
            self.row("chg-bad-url", "fix", "listing", target_id="1001", website="example.org"),
            self.row("chg-outside", "fix", "listing", target_id="1001", lat="40.7", lng="-74.0"),
            self.row("chg-gone", "fix", "listing", target_id="nope", phone="559-555-0100"),
            self.row("bad id", "hide", "listing", target_id="1001"),
        ))
        results = status["staffChanges"]["results"]
        self.assertIn("ZIP", results["chg-bad-zip"]["message"])
        self.assertIn("https://", results["chg-bad-url"]["message"])
        self.assertIn("outside California", results["chg-outside"]["message"])
        self.assertIn("no longer on the map", results["chg-gone"]["message"])
        self.assertEqual(results["bad id"]["state"], "rejected")
        self.assertIn("1001", {c["id"] for c in data["centers"]})
        self.assertEqual(next(c for c in data["centers"] if c["id"] == "1001")["zip"], "93721")

    def test_add_listing_goes_to_centers_or_programs_by_type(self):
        base = dict(address="5 Elm St", city="Fresno", zip="93701", county="Fresno", lat="36.74", lng="-119.79")
        status, data = self.publish(feed(
            self.row("chg-add-wioa", "add", "listing", name="Fresno Youth Job Center", pathway="local-wioa",
                     website="https://example.org/youth", **base),
            self.row("chg-add-yb", "add", "listing", name="Fresno YouthBuild", pathway="YouthBuild",
                     phone="559-555-0111", residential="Non-residential", **base),
            self.row("chg-add-short", "add", "listing", name="Missing address", pathway="youthbuild",
                     phone="559-555-0111"),
        ))
        added = next(c for c in data["centers"] if c["id"] == "staff-add-wioa")
        self.assertEqual(added["county"], "Fresno County")
        youthbuild = next(p for p in data["programs"] if p["id"] == "staff-add-yb")
        self.assertEqual((youthbuild["type"], youthbuild["pathway"], youthbuild["residential"]),
                         ("Program", "youthbuild", "Non-residential"))
        self.assertEqual(status["staffChanges"]["results"]["chg-add-short"]["state"], "rejected")

    def test_hide_listing_and_sessions(self):
        status, data = self.publish(feed(
            self.row("chg-hide-1", "hide", "listing", target_id="1002"),
            self.row("chg-hide-2", "hide", "orientation", target_id="ebw-2026-12-10-1000"),
        ))
        self.assertNotIn("1002", {c["id"] for c in data["centers"]})
        self.assertEqual(data["orientations"], [])
        self.assertEqual(status["staffChanges"]["live"], 2)

    def test_mass_hiding_is_held_for_review(self):
        rows = [self.row(f"chg-hide-{i:02d}", "hide", "listing", target_id=str(1000 + i)) for i in range(8)]
        status, data = self.publish(feed(*rows))
        self.assertEqual(len(data["centers"]), 30)
        self.assertTrue(all(r["state"] == "rejected" for r in status["staffChanges"]["results"].values()))

    def test_staff_orientations_are_validated_and_past_ones_end(self):
        status, data = self.publish(feed(
            self.row("chg-ori-1", "add", "orientation", name="Youth Info Session", date="2026-12-15",
                     start="15:00", end="16:30", delivery="In person", venue="Fresno Youth Center",
                     address="5 Elm St", city="Fresno", zip="93701", county="Fresno County",
                     website="https://example.org/events"),
            self.row("chg-ori-2", "add", "orientation", name="Online Orientation", date="2026-12-16",
                     start="10:00", delivery="Online", website="https://example.org/online"),
            self.row("chg-ori-3", "add", "orientation", name="Old", date="2026-12-01", start="10:00",
                     delivery="Online", website="https://example.org/old"),
            self.row("chg-ori-4", "add", "orientation", name="No address", date="2026-12-20", start="10:00",
                     delivery="In person", website="https://example.org/x"),
        ))
        sessions = {o["id"]: o for o in data["orientations"]}
        self.assertEqual(sessions["sheet-ori-1"]["when"], "3–4:30 p.m. PT")
        self.assertEqual(sessions["sheet-ori-1"]["endsAt"], "2026-12-15T16:30:00-08:00")
        self.assertEqual(sessions["sheet-ori-2"]["county"], "Statewide")
        results = status["staffChanges"]["results"]
        self.assertEqual(results["chg-ori-3"]["state"], "ended")
        self.assertIn("street address", results["chg-ori-4"]["message"])

    def test_listing_checks_withdraw_bad_links_and_correct_live_in(self):
        health = {"links": {"https://example.org/1004": {"state": "broken", "failures": 2},
                            "https://example.org/1005": {"state": "broken", "failures": 1}},
                  "liveIn": {"ccc-greenwood": {"state": "closed", "note": "Under construction"},
                             "jc-sac": {"state": "contradicted", "official": "Not confirmed"},
                             "ccc-delta": {"state": "confirmed", "official": "Residential"}}}
        status, data = self.publish(health=health)
        centers = {c["id"]: c for c in data["centers"]}
        self.assertNotIn("website", centers["1004"])
        self.assertIn("website", centers["1005"])
        programs = {p["id"]: p for p in data["programs"]}
        self.assertNotIn("ccc-greenwood", programs)
        self.assertEqual(programs["jc-sac"]["residential"], "Not confirmed")
        self.assertEqual(programs["ccc-delta"]["residential"], "Residential")
        flags = status["listingChecks"]["flags"]
        self.assertEqual(sum(bool(f.get("pending")) for f in flags), 1)
        problems = publish_map.problems(status, TODAY)
        self.assertEqual({sid for sid, _ in problems}, {"1004", "jc-sac"})

    def test_inactive_programs_are_not_published(self):
        self.programs[0]["active"] = False
        self.write_base()
        status, data = self.publish()
        self.assertNotIn("ccc-delta", {p["id"] for p in data["programs"]})
        self.assertEqual(status["listingChecks"]["flags"][0]["id"], "ccc-delta")

    def test_feed_failure_falls_back_to_last_good_copy(self):
        config = self.root / "sources" / "staff-changes.json"
        config.write_text(json.dumps({"feedUrl": "https://docs.google.com/x/pub?output=csv",
                                      "lastGood": feed(self.row("chg-hide-9", "hide", "listing", target_id="1009")),
                                      "lastGoodAt": "2026-12-08T10:00:00+00:00"}), encoding="utf-8")

        def failing(*args, **kwargs):
            raise FetchError("could not be reached")

        original = publish_map.fetch
        publish_map.fetch = failing
        try:
            status = publish_map.publish(self.root, today=TODAY, now=NOW)
        finally:
            publish_map.fetch = original
        data = json.loads((self.root / "map-data.json").read_text(encoding="utf-8"))
        self.assertEqual(status["staffChanges"]["state"], "failed")
        self.assertNotIn("1009", {c["id"] for c in data["centers"]})
        self.assertTrue(publish_map.problems(status, TODAY))

    def test_feed_success_saves_last_good_copy(self):
        config = self.root / "sources" / "staff-changes.json"
        config.write_text(json.dumps({"feedUrl": "https://docs.google.com/x/pub?output=csv"}), encoding="utf-8")
        text = feed(self.row("chg-hide-9", "hide", "listing", target_id="1009"))
        original = publish_map.fetch
        publish_map.fetch = lambda *args, **kwargs: ("https://docs.google.com/x", text)
        try:
            publish_map.publish(self.root, today=TODAY, now=NOW)
        finally:
            publish_map.fetch = original
        saved = json.loads(config.read_text(encoding="utf-8"))
        self.assertEqual(saved["lastGood"], text)


CCC_PAGE = "".join(
    f'<div class="grid-col dmach-grid-item {classes}" data-id="{i}"><div data-link-url="https://ccc.ca.gov/locations/{slug}/">'
    for i, (slug, classes) in enumerate(
        [("delta", "locations_category-on"), ("greenwood", ""), ("fresno", "locations_category-off")] +
        [(f"site-{n}", "locations_category-off") for n in range(15)]))


class CheckListingsTests(unittest.TestCase):
    def setUp(self):
        self.programs = [
            program("ccc-delta", "CCC Delta", "california-conservation-corps", "Residential",
                    "https://ccc.ca.gov/locations/delta/"),
            program("ccc-greenwood", "CCC Greenwood", "california-conservation-corps", "Residential",
                    "https://ccc.ca.gov/locations/greenwood/"),
            program("ccc-fresno", "CCC Fresno", "california-conservation-corps", "Residential",
                    "https://ccc.ca.gov/locations/fresno/"),
            program("jc-sac", "Sacramento Job Corps", "job-corps", "Residential", "https://sacramento.jobcorps.gov"),
        ]

    def pages(self, url, **kwargs):
        if url == check_listings.CCC_LOCATIONS:
            return url, CCC_PAGE
        if url.endswith("/greenwood/"):
            return url, "<p>Status Under Construction</p><p>no Corpsmembers are assigned to the Greenwood Center.</p>"
        if "jobcorps" in url:
            return url, "<h3>Housing</h3><p>Furnished dorms for you and your roommate(s).</p>"
        return url, "<p>Welcome</p>"

    def test_ccc_live_in_matches_official_filter(self):
        results, extra = check_listings.check_ccc(self.programs, {}, NOW, get=self.pages)
        self.assertEqual(results["ccc-delta"]["state"], "confirmed")
        self.assertEqual(results["ccc-greenwood"]["state"], "closed")
        self.assertEqual((results["ccc-fresno"]["state"], results["ccc-fresno"]["official"]),
                         ("contradicted", "Non-residential"))
        self.assertEqual(len(extra), 15)

    def test_unreachable_official_page_keeps_previous_result(self):
        def down(url, **kwargs):
            raise FetchError("returned HTTP 503")

        previous = {"ccc-greenwood": {"state": "closed", "note": "Under construction"}}
        results, _ = check_listings.check_ccc(self.programs, previous, NOW, get=down)
        self.assertEqual(results["ccc-greenwood"]["state"], "closed")
        self.assertEqual(results["ccc-delta"]["state"], "unverified")

    def test_job_corps_housing(self):
        results = check_listings.check_job_corps(self.programs, {}, NOW, get=self.pages)
        self.assertEqual(results["jc-sac"]["state"], "confirmed")
        no_housing = check_listings.check_job_corps(self.programs, {}, NOW,
                                                    get=lambda url, **k: (url, "<p>Training</p>"))
        self.assertEqual(no_housing["jc-sac"]["official"], "Not confirmed")

    def test_broken_links_count_once_per_day(self):
        url = "https://example.org/gone"
        first = check_listings.check_links({url}, {}, NOW, probe=lambda u: {"state": "broken", "code": 404})
        again = check_listings.check_links({url}, first, NOW + timedelta(hours=1),
                                           probe=lambda u: {"state": "broken", "code": 404})
        tomorrow = check_listings.check_links({url}, again, NOW + timedelta(days=1),
                                              probe=lambda u: {"state": "broken", "code": 404})
        self.assertEqual([first[url]["failures"], again[url]["failures"], tomorrow[url]["failures"]], [1, 1, 2])
        blocked = check_listings.check_links({url}, tomorrow, NOW + timedelta(days=2),
                                             probe=lambda u: {"state": "unverified", "code": 403})
        self.assertEqual(blocked[url]["failures"], 2)
        fixed = check_listings.check_links({url}, blocked, NOW + timedelta(days=3),
                                           probe=lambda u: {"state": "ok", "code": 200})
        self.assertEqual(fixed[url]["failures"], 0)

    def test_malformed_address_is_broken_without_a_request(self):
        result = check_listings.probe("https://www.example.com/ and www.other.com/")
        self.assertEqual(result["state"], "broken")


if __name__ == "__main__":
    unittest.main()
