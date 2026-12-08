import json
import sys
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from scripts import sync_orientations  # noqa: E402
from orientations import pipeline  # noqa: E402
from orientations.adapters import PACIFIC  # noqa: E402
from orientations.http import FetchError  # noqa: E402


def av_event(day):
    start = datetime.fromisoformat(f"{day}T09:00:00").replace(tzinfo=PACIFIC)
    return dict(uid=day, title="WIOA Orientation", url=f"https://avworklocal.com/event/wioa-orientation-{day}/",
                start=start, end=start + timedelta(hours=5), allDay=False,
                description="Sessions at 9:00 a.m. & 2:00 p.m.", status="scheduled", online=None,
                location=dict(address="1420 W. Avenue I", city="Lancaster", state="CA", zip="93534"))


class SyncCommandTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        root = Path(self.folder.name)
        self.data = root / "directory-data.json"
        self.status = root / "orientation-sync-status.json"
        self.sources = root / "sources.json"
        self.sources.write_text(json.dumps({"schemaVersion": 1, "defaults": {"horizonDays": 89, "status": "active"},
                                            "sources": [
            {"id": "antelope-valley", "organizer": "AV", "venue": "Antelope Valley AJCC",
             "county": "Los Angeles County", "adapter": "tribe",
             "url": "https://avworklocal.com/wp-json/tribe/events/v1/events", "include": "^WIOA Orientation$",
             "delivery": "In person", "when": "9 a.m. and 2 p.m. PT", "legacyIdPrefixes": ["antelope-"],
             "descriptionMustMatch": "9:00\\s*a\\.m\\.\\s*&\\s*2:00\\s*p\\.m\\.", "maxStaleDays": 3, "minUpcoming": 1},
            {"id": "sonoma-job-link", "organizer": "Sonoma", "venue": "Sonoma County Job Link",
             "county": "Sonoma County", "adapter": "jsonld", "url": "https://joblink.sonomacounty.gov/workshops/",
             "delivery": "In person", "legacyIdPrefixes": ["job-link-orientation-3-2-"], "maxStaleDays": 3,
             "minUpcoming": 1}]}))
        self.data.write_text(json.dumps({"schemaVersion": 1, "orientations": [
            {"id": "staff-event"},
            {"id": "antelope-2026-12-14", "date": "2026-12-14"},
            {"id": "antelope-2026-12-21", "date": "2026-12-21", "address": "1420 W. Avenue I", "city": "Lancaster",
             "zip": "93534", "lat": 34.7, "lng": -118.15},
            {"id": "job-link-orientation-3-2-2026-12-10", "date": "2026-12-10"},
        ]}))

    def sync(self, *extra):
        return sync_orientations.main(["--file", str(self.data), "--sources", str(self.sources),
                                       "--today", "2026-12-07", *extra])

    def test_success_replaces_legacy_rows_and_a_failed_source_keeps_its_rows(self):
        def tribe(*_):
            return [av_event("2026-12-21")]

        def jsonld(*_):
            raise FetchError("Service unavailable")

        with patch.dict(pipeline.ADAPTERS, {"tribe": tribe, "jsonld": jsonld}):
            self.assertEqual(self.sync(), 0)
        rows = {row["id"]: row for row in json.loads(self.data.read_text())["orientations"]}
        self.assertEqual(set(rows), {"staff-event", "antelope-valley-2026-12-21-0900",
                                     "job-link-orientation-3-2-2026-12-10"})
        self.assertEqual(rows["antelope-valley-2026-12-21-0900"]["lat"], 34.7)
        self.assertEqual(rows["antelope-valley-2026-12-21-0900"]["when"], "9 a.m. and 2 p.m. PT")
        self.assertEqual(rows["job-link-orientation-3-2-2026-12-10"]["sourceId"], "sonoma-job-link")
        status = json.loads(self.status.read_text())
        self.assertEqual(status["sources"]["sonoma-job-link"]["status"], "failed")
        self.assertEqual(status["sources"]["antelope-valley"]["status"], "ok")
        self.assertEqual(self.sync("--check"), 0)

    def test_dry_run_writes_nothing(self):
        before = self.data.read_text()
        with patch.dict(pipeline.ADAPTERS, {"tribe": lambda *_: [av_event("2026-12-21")], "jsonld": lambda *_: []}), \
                patch("builtins.print"):
            self.sync("--dry-run", "--only", "antelope-valley")
        self.assertEqual(self.data.read_text(), before)
        self.assertFalse(self.status.exists())

    def test_check_fails_after_two_failed_runs(self):
        def down(*_):
            raise FetchError("down")

        with patch.dict(pipeline.ADAPTERS, {"tribe": down, "jsonld": down}):
            self.sync()
            self.sync()
        with patch("builtins.print"):
            self.assertEqual(self.sync("--check"), 1)


class DatasetStatusTests(unittest.TestCase):
    def test_lists_manual_datasets_with_counts_and_fills_watch_counties(self):
        with tempfile.TemporaryDirectory() as folder:
            registry = Path(folder) / "datasets.json"
            registry.write_text(json.dumps({"datasets": [
                {"id": "careeronestop-centers", "name": "Centers", "method": "manual", "lastUpdated": "2026-12-05"},
                {"id": "workbook-programs", "name": "Programs", "method": "manual", "lastUpdated": "2026-12-05"},
                {"id": "workbook-orientations", "name": "Staff", "method": "manual", "lastUpdated": "2026-12-07"},
            ]}), encoding="utf-8")
            snapshot = {"centers": [{"id": "1", "county": "Alameda County", "website": "https://www.example.org/"}],
                        "programs": [{"id": "p"}], "orientations": [
                            {"id": "staff", "through": "2027-01-01"}, {"id": "old", "date": "2026-12-01"},
                            {"id": "synced", "sourceId": "x", "date": "2026-12-09"}]}
            status = {"sources": {"watch-a": {"adapter": "watch", "url": "https://example.org/orientation"}}}
            sync_orientations.describe_datasets(status, snapshot, registry, Path(folder),
                                                datetime(2026, 12, 7).date())
        self.assertEqual([(d["id"], d["records"]) for d in status["datasets"]],
                         [("careeronestop-centers", 1), ("workbook-programs", 1), ("workbook-orientations", 1)])
        self.assertEqual(status["sources"]["watch-a"]["county"], "Alameda County")


if __name__ == "__main__":
    unittest.main()
