import unittest
from datetime import date
from unittest.mock import patch

from scripts import sync_orientations


class OrientationSyncTests(unittest.TestCase):
    def test_success_removes_disappeared_entries_and_retains_failed_source(self):
        snapshot = {"orientations": [
            {"id": "staff-event"},
            {"id": "antelope-2026-12-14"},
            {"id": "antelope-2026-12-21", "address": "Address", "city": "City",
             "zip": "90001", "lat": 34, "lng": -118},
            {"id": "job-link-orientation-3-2-2026-12-10"},
        ]}
        latest = {"id": "antelope-2026-12-21", "address": "Address", "city": "City", "zip": "90001"}
        with patch.object(sync_orientations, "antelope", return_value=[latest]), patch.object(
            sync_orientations, "sonoma", side_effect=OSError("Service unavailable")
        ):
            failures = sync_orientations.refresh(snapshot, date(2026, 12, 7))
        self.assertEqual(failures, ["Sonoma County"])
        rows = {row["id"]: row for row in snapshot["orientations"]}
        self.assertEqual(set(rows), {"staff-event", latest["id"], "job-link-orientation-3-2-2026-12-10"})
        self.assertEqual(rows[latest["id"]]["lat"], 34)
