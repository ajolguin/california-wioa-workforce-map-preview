import json
import sys
import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from orientations import pipeline, registry  # noqa: E402
from orientations.adapters import PACIFIC, SourceFormatError  # noqa: E402
from orientations.http import FetchError  # noqa: E402

TODAY = date(2026, 12, 7)
NOW = datetime(2026, 12, 7, 16, 30, tzinfo=timezone.utc)


def source(**overrides):
    base = dict(id="demo", organizer="Demo Board", venue="Demo AJCC", county="Demo County", centerIds=["1"],
                adapter="fake", url="https://demo.example/events/", page="https://demo.example/events/",
                delivery="In person", status="active", horizonDays=60, maxStaleDays=3, minUpcoming=1)
    base.update(overrides)
    return base


def event(day, hour=10, minutes=60, title="WIOA Orientation", **extra):
    start = datetime.combine(day, datetime.min.time(), PACIFIC).replace(hour=hour)
    item = dict(uid=f"{day}", title=title, url=f"https://demo.example/event/{day}/", start=start,
                end=start + timedelta(minutes=minutes), allDay=False, description="", status="scheduled",
                online=None, location=dict(address="1 Main St.", city="Pasadena", state="CA", zip="91106"))
    item.update(extra)
    return item


def days(count, first=date(2026, 12, 8)):
    return [first + timedelta(days=7 * n) for n in range(count)]


class Harness:
    """Run refresh with a fake adapter that returns the given events or raises."""

    def __init__(self, test, rows=None, status=None):
        self.test = test
        self.snapshot = {"orientations": rows if rows is not None else []}
        self.status = status if status is not None else {}

    def run(self, src, result, today=TODAY, now=NOW):
        def fake(_source, _today, _horizon, warn):
            if isinstance(result, Exception):
                raise result
            return list(result)
        with patch.dict(pipeline.ADAPTERS, {"fake": fake}):
            pipeline.refresh(self.snapshot, self.status, [src], today, now=now, log=lambda *_: None)
        return self.status["sources"][src["id"]]

    def rows(self, sid="demo"):
        return [r for r in self.snapshot["orientations"] if r.get("sourceId") == sid]


class RowValidationTests(unittest.TestCase):
    def build(self, events, **overrides):
        warnings = []
        rows = pipeline.build_rows(source(**overrides), events, TODAY, TODAY + timedelta(days=60), warnings.append)
        return rows, warnings

    def test_builds_listing_rows_with_stable_ids(self):
        rows, _ = self.build([event(date(2026, 12, 8))])
        self.assertEqual(rows[0]["id"], "demo-2026-12-08-1000")
        self.assertEqual(rows[0]["when"], "10–11 a.m. PT")
        self.assertEqual(rows[0]["endsAt"], "2026-12-08T11:00:00-08:00")
        self.assertEqual((rows[0]["address"], rows[0]["zip"]), ("1 Main St.", "91106"))

    def test_invalid_events_are_skipped_with_warnings(self):
        good = [event(d) for d in days(5)]
        bad = [event(date(2026, 12, 9), allDay=True),
               event(date(2026, 12, 10), hour=2),
               event(date(2026, 12, 11), minutes=24 * 60),
               event(date(2026, 12, 12), location={"address": "1 Main", "city": "X"})]
        rows, warnings = self.build(good + bad)
        self.assertEqual(len(rows), 5)
        self.assertEqual(len(warnings), 4)
        self.assertTrue(any("all-day" in w for w in warnings))
        self.assertTrue(any("outside 6 a.m.–9 p.m." in w for w in warnings))
        self.assertTrue(any("different day" in w for w in warnings))
        self.assertTrue(any("California street address" in w for w in warnings))

    def test_mostly_invalid_source_fails(self):
        with self.assertRaisesRegex(SourceFormatError, "failed validation"):
            self.build([event(d, hour=3) for d in days(3)] + [event(date(2026, 12, 9))])

    def test_filters_past_closed_cancelled_and_unrelated_events(self):
        events = [event(date(2026, 12, 1)), event(date(2026, 12, 8), title="Resume Workshop"),
                  event(date(2026, 12, 15), status="cancelled"), event(date(2026, 12, 22)),
                  event(date(2026, 12, 22), title="CLOSED Holiday", allDay=True), event(date(2026, 12, 29))]
        rows, _ = self.build(events, closures=["2026-12-29"])
        self.assertEqual(rows, [])

    def test_delivery_conflicts_and_online_rows(self):
        rows, warnings = self.build([event(d, title="Virtual WIOA Orientation") for d in days(1)] +
                                    [event(d) for d in days(2, date(2026, 12, 9))])
        self.assertEqual(len(rows), 2)
        self.assertIn("online", warnings[0])
        rows, _ = self.build([event(date(2026, 12, 8), online=True)], delivery="from-source")
        self.assertEqual(rows[0]["delivery"], "Online")
        self.assertNotIn("address", rows[0])

    def test_address_override_must_agree_with_the_feed(self):
        override = {"address": "1 Main St., Room 2", "city": "Pasadena", "zip": "91106"}
        rows, _ = self.build([event(date(2026, 12, 8))], addressOverride=override)
        self.assertEqual(rows[0]["address"], "1 Main St., Room 2")
        moved = event(date(2026, 12, 8), location={"address": "99 Other Ave", "city": "Pasadena"})
        with self.assertRaises(SourceFormatError):
            self.build([moved], addressOverride=override)

    def test_offsite_links_fall_back_to_the_organizer_page(self):
        rows, _ = self.build([event(date(2026, 12, 8), url="http://tracker.example/x")])
        self.assertEqual(rows[0]["sourceUrl"], "https://demo.example/events/")

    def test_description_check_fails_the_source(self):
        with self.assertRaisesRegex(SourceFormatError, "description"):
            self.build([event(date(2026, 12, 8), description="10 a.m. only")], descriptionMustMatch="9:00 a.m.")


class RefreshTests(unittest.TestCase):
    def test_success_replaces_rows_migrates_legacy_ids_and_keeps_coordinates(self):
        rows = [{"id": "legacy-2026-12-01", "date": "2026-12-01"},
                {"id": "legacy-2026-12-08", "date": "2026-12-08", "address": "1 Main St.", "city": "Pasadena",
                 "zip": "91106", "lat": 34.1, "lng": -118.1},
                {"id": "staff-info", "name": "Staff listing"}, {"id": "other-staff"}]
        harness = Harness(self, rows)
        state = harness.run(source(legacyIdPrefixes=["legacy-"], replacesListings=["staff-*"]),
                            [event(date(2026, 12, 8)), event(date(2026, 12, 15))])
        ids = [r["id"] for r in harness.snapshot["orientations"]]
        self.assertEqual(ids, ["demo-2026-12-08-1000", "demo-2026-12-15-1000", "other-staff"])
        self.assertEqual(harness.rows()[0]["lat"], 34.1)
        self.assertEqual((state["status"], state["upcoming"], state["consecutiveFailures"]), ("ok", 2, 0))

    def test_failure_keeps_last_good_rows_then_removes_them_when_stale(self):
        harness = Harness(self)
        harness.run(source(), [event(d) for d in days(3)])
        state = harness.run(source(), FetchError("HTTP 503"), today=TODAY + timedelta(days=1),
                            now=NOW + timedelta(days=1))
        self.assertEqual((state["status"], state["consecutiveFailures"]), ("failed", 1))
        self.assertEqual(len(harness.rows()), 3)
        state = harness.run(source(), FetchError("HTTP 503"), today=TODAY + timedelta(days=2),
                            now=NOW + timedelta(days=2))
        self.assertEqual(state["status"], "failed")
        state = harness.run(source(), FetchError("HTTP 503"), today=TODAY + timedelta(days=3),
                            now=NOW + timedelta(days=3))
        self.assertEqual((state["status"], state["consecutiveFailures"]), ("stale", 3))
        self.assertEqual(harness.rows(), [])
        state = harness.run(source(), [event(date(2026, 12, 15))], today=TODAY + timedelta(days=4),
                            now=NOW + timedelta(days=4))
        self.assertEqual((state["status"], state["consecutiveFailures"], len(harness.rows())), ("ok", 0, 1))

    def test_unexpected_errors_are_contained_to_one_source(self):
        harness = Harness(self)
        state = harness.run(source(), RuntimeError("boom"))
        self.assertEqual(state["status"], "failed")
        self.assertIn("RuntimeError", state["lastError"])

    def test_zero_sessions_after_a_good_run_is_a_failure(self):
        harness = Harness(self)
        harness.run(source(), [event(d) for d in days(2)])
        state = harness.run(source(), [])
        self.assertEqual(state["status"], "failed")
        self.assertEqual(len(harness.rows()), 2)
        state = Harness(self).run(source(minUpcoming=0), [])
        self.assertEqual(state["status"], "ok")

    def test_large_drop_needs_a_second_run_to_confirm(self):
        harness = Harness(self)
        harness.run(source(), [event(d) for d in days(8)])
        state = harness.run(source(), [event(date(2026, 12, 8))])
        self.assertEqual(state["status"], "needs-confirmation")
        self.assertEqual(len(harness.rows()), 8)
        state = harness.run(source(), [event(date(2026, 12, 8))], today=TODAY + timedelta(days=1),
                            now=NOW + timedelta(days=1))
        self.assertEqual(state["status"], "ok")
        self.assertEqual(len(harness.rows()), 1)
        self.assertNotIn("pendingDrop", state)

    def test_paused_source_removes_its_rows(self):
        harness = Harness(self)
        harness.run(source(), [event(date(2026, 12, 8))])
        state = harness.run(source(status="paused"), [])
        self.assertEqual((state["status"], harness.rows()), ("paused", []))

    def test_health_check_flags_repeated_failures(self):
        harness = Harness(self)
        harness.run(source(), FetchError("down"))
        self.assertEqual(pipeline.problems(harness.status, [source()], TODAY), [])
        harness.run(source(), FetchError("down"))
        found = pipeline.problems(harness.status, [source()], TODAY)
        self.assertEqual(found[0][0], "demo")
        self.assertIn("2 runs", found[0][1])


class WatchTests(unittest.TestCase):
    def test_change_needs_review_until_accepted(self):
        watch = source(id="watch-demo", adapter="watch", backsListings=["staff-info"])
        pages = iter(["<p>Orientations on Mondays at 2 PM</p>", "<p>Orientations on Mondays at 2 PM</p>",
                      "<p>Orientations on Tuesdays at 2 PM</p>"])
        status, snapshot = {}, {"orientations": [{"id": "staff-info"}]}
        with patch.object(pipeline, "fetch", side_effect=lambda url, **_: (url, next(pages))):
            for _ in range(3):
                pipeline.refresh(snapshot, status, [watch], TODAY, now=NOW, log=lambda *_: None)
        state = status["sources"]["watch-demo"]
        self.assertEqual(state["status"], "needs-review")
        self.assertEqual(snapshot["orientations"], [{"id": "staff-info"}])
        self.assertTrue(pipeline.problems(status, [watch], TODAY))
        self.assertIn("Tuesdays", pipeline.markdown(status, [watch], TODAY))
        pipeline.accept_watch(status, "watch-demo", NOW)
        self.assertEqual(pipeline.problems(status, [watch], TODAY), [])


class RegistryTests(unittest.TestCase):
    def test_checked_in_registry_is_valid(self):
        sources, reviewed = registry.load_registry()
        self.assertGreater(len(sources), 5)
        self.assertTrue(all(s["status"] in {"active", "paused"} for s in sources))
        self.assertTrue(reviewed)

    def test_invalid_entries_are_rejected(self):
        bad = {"schemaVersion": 1, "defaults": {"horizonDays": 60, "status": "active"}, "sources": [
            {"id": "x1", "organizer": "X", "adapter": "tribe", "url": "http://insecure.example/wp-json/tribe/events/v1/events",
             "venue": "X", "county": "X County", "delivery": "In person"}]}
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "sources.json"
            path.write_text(json.dumps(bad))
            with self.assertRaisesRegex(registry.RegistryError, "https"):
                registry.load_registry(path)
            bad["sources"][0].update(url="https://ok.example/wp-json/tribe/events/v1/events", county="Nowhere")
            path.write_text(json.dumps(bad))
            with self.assertRaisesRegex(registry.RegistryError, "County"):
                registry.load_registry(path)


if __name__ == "__main__":
    unittest.main()
