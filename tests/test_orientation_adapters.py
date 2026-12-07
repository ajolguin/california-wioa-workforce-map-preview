import json
import sys
import unittest
from datetime import date, datetime
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from orientations import adapters  # noqa: E402
from orientations.adapters import PACIFIC, SourceFormatError  # noqa: E402

TODAY, HORIZON = date(2026, 12, 7), date(2027, 2, 5)


def serve(pages):
    """Patch adapters.fetch with a dict of url -> body (or a callable returning one)."""
    def fake(url, **_):
        if url not in pages:
            raise AssertionError(f"unexpected fetch {url}")
        body = pages[url]
        return url, body() if callable(body) else body
    return patch.object(adapters, "fetch", side_effect=fake)


def tribe_event(event_id, title, day, start="10:00:00", end="11:00:00", url=None, **extra):
    item = dict(id=event_id, title=title, url=url or f"https://example.org/event/{event_id}/",
                start_date=f"{day} {start}", end_date=f"{day} {end}", all_day=False,
                timezone="America/Los_Angeles", description="", status="publish",
                venue=dict(venue="Center", address="1 Main St.", city="Pasadena", zip="91106"))
    item.update(extra)
    return item


class TribeTests(unittest.TestCase):
    endpoint = "https://example.org/wp-json/tribe/events/v1/events"
    source = {"url": endpoint, "maxPages": 3}

    def first_url(self):
        return f"{self.endpoint}?start_date=2026-12-07&end_date=2027-02-05&per_page=50"

    def test_follows_pagination_and_removes_repeated_occurrences(self):
        page2 = f"{self.endpoint}?page=2"
        duplicate = tribe_event(2, "Orientation", "2026-12-08")
        pages = {
            self.first_url(): json.dumps({"events": [tribe_event(1, "Orientation", "2026-12-08"), duplicate],
                                          "total": 3, "next_rest_url": page2}),
            page2: json.dumps({"events": [dict(duplicate, id=3)], "total": 3}),
        }
        warnings = []
        with serve(pages):
            events = list(adapters.tribe(self.source, TODAY, HORIZON, warnings.append))
        self.assertEqual([e["uid"] for e in events], ["1", "2"])
        self.assertEqual(events[0]["start"], datetime(2026, 12, 8, 10, tzinfo=PACIFIC))
        self.assertIn("3 entries, 2 distinct", warnings[0])

    def test_incomplete_or_offsite_pagination_fails(self):
        with serve({self.first_url(): json.dumps({"events": [tribe_event(1, "x", "2026-12-08")], "total": 2})}):
            with self.assertRaisesRegex(SourceFormatError, "1 of 2"):
                list(adapters.tribe(self.source, TODAY, HORIZON))
        offsite = json.dumps({"events": [], "total": 0, "next_rest_url": "https://evil.example/next"})
        with serve({self.first_url(): offsite}):
            with self.assertRaisesRegex(SourceFormatError, "left the organizer"):
                list(adapters.tribe(self.source, TODAY, HORIZON))

    def test_too_many_pages_fails_instead_of_truncating(self):
        looping = json.dumps({"events": [], "total": 0, "next_rest_url": f"{self.endpoint}?page=n"})
        with serve({self.first_url(): looping, f"{self.endpoint}?page=n": looping}):
            with self.assertRaisesRegex(SourceFormatError, "more than 3 pages"):
                list(adapters.tribe(self.source, TODAY, HORIZON))


WEEKLY_ICS = """BEGIN:VCALENDAR
VERSION:2.0
PRODID:test
BEGIN:VEVENT
UID:weekly@example.org
SUMMARY:WIOA Orientation
DTSTART;TZID=America/Los_Angeles:20261202T140000
DTEND;TZID=America/Los_Angeles:20261202T150000
RRULE:FREQ=WEEKLY;BYDAY=WE
EXDATE;TZID=America/Los_Angeles:20261223T140000
LOCATION:Online
END:VEVENT
END:VCALENDAR
"""


class IcsTests(unittest.TestCase):
    def test_expands_recurrence_and_honors_exceptions(self):
        with serve({"https://example.org/cal.ics": WEEKLY_ICS}):
            events = list(adapters.ics({"url": "webcal://example.org/cal.ics".replace("webcal", "https")},
                                       TODAY, date(2026, 12, 31)))
        self.assertEqual([e["start"].date().isoformat() for e in events], ["2026-12-09", "2026-12-16", "2026-12-30"])
        self.assertEqual(events[0]["start"].hour, 14)
        self.assertEqual(events[0]["end"].hour, 15)

    def test_splits_location_text_into_address_fields(self):
        fields = adapters.location_fields("Santa Ana WORK Center, 801 W. Civic Center Dr., Suite 200, Santa Ana, "
                                          "California, 92701, United States")
        self.assertEqual((fields["address"], fields["city"], fields["zip"]),
                         ("801 W. Civic Center Dr., Suite 200", "Santa Ana", "92701"))
        self.assertEqual(adapters.location_fields("Virtual/Remote Services Available"),
                         {"text": "Virtual/Remote Services Available"})

    def test_rejects_non_calendar(self):
        with serve({"https://example.org/cal.ics": "<html>Not found</html>"}):
            with self.assertRaises(SourceFormatError):
                list(adapters.ics({"url": "https://example.org/cal.ics"}, TODAY, HORIZON))


def jsonld_page(*events):
    return "<html><head>" + "".join(
        f'<script type="application/ld+json">{json.dumps(e)}</script>' for e in events) + "</head></html>"


class JsonLdTests(unittest.TestCase):
    def test_reads_events_and_addresses_from_graph(self):
        page = jsonld_page({"@graph": [{"@type": "Event", "name": "Job Link Orientation",
                                        "startDate": "2026-12-10T13:00:00-08:00", "endDate": "2026-12-10T14:00:00-08:00",
                                        "url": "https://example.org/event/a/", "eventStatus": "https://schema.org/EventScheduled",
                                        "location": {"@type": "Place", "name": "Job Link", "address": {
                                            "streetAddress": "2227 Capricorn Way", "addressLocality": "Santa Rosa",
                                            "addressRegion": "CA", "postalCode": "95407"}}}]})
        with serve({"https://example.org/events/": page}):
            events = list(adapters.jsonld({"url": "https://example.org/events/"}, TODAY, HORIZON))
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["location"]["zip"], "95407")
        self.assertIs(events[0]["online"], False)

    def test_page_without_structured_data_fails(self):
        with serve({"https://example.org/events/": "<html></html>"}):
            with self.assertRaises(SourceFormatError):
                list(adapters.jsonld({"url": "https://example.org/events/"}, TODAY, HORIZON))


MEC_ICS = """BEGIN:VCALENDAR
VERSION:2.0
PRODID:-//WordPress - MECv7//EN
BEGIN:VEVENT
UID:MEC-1@example.org
DTSTART;TZID=America/Los_Angeles:20251112T100000
DTEND;TZID=America/Los_Angeles:20251112T110000
RRULE:FREQ=MONTHLY;WKST=MO;BYDAY=2TU
SUMMARY:WIOA In Person Information Session
URL:https://www.example.org/events/wioa-info/
LOCATION:Virtual/Remote Services Available
END:VEVENT
END:VCALENDAR
"""


def mec_page(time_text="10:00 am - 11:00 am"):
    return (f'<div class="mec-single-event-time"><h3>Time</h3><i class="mec-time-comment"></i>'
            f'<dd><abbr class="mec-events-abbr">{time_text}</abbr></dd></div>')


def mec_calendar(*tiles):
    articles = "".join(
        f'<article data-href="{url}" class="mec-event-article"><div class="mec-event-month">'
        f'<span class="mec-start-date-label">{label}</span></div><div class="mec-event-time">'
        f'<i class="mec-sl-clock"></i>{clock}</div><h4 class="mec-event-title">{title}</h4></article>'
        for url, label, clock, title in tiles)
    return ('<div class="mec-month-container mec-month-container-selected" id="m" data-month-id="202612">'
            + articles + "</div>")


class MecTests(unittest.TestCase):
    page = "https://www.example.org/events/wioa-info/"
    source = {"url": page, "eventId": 1, "calendarUrl": "https://www.example.org/calendar/"}
    ics_url = "https://www.example.org/?method=ical&id=1"

    def run_mec(self, page_html, calendar_html, ics=MEC_ICS):
        warnings = []
        with serve({self.ics_url: ics, self.page: page_html, self.source["calendarUrl"]: calendar_html}):
            events = list(adapters.mec(self.source, TODAY, HORIZON, warnings.append))
        return events, warnings

    def test_uses_ical_dates_with_the_visible_time_and_reports_closures(self):
        calendar = mec_calendar((self.page, "8 Dec", "10:00 am", "WIOA In Person Information Session"),
                                ("https://www.example.org/events/closed/", "25 Dec", "12:00 am", "OFFICE CLOSED"))
        events, _ = self.run_mec(mec_page(), calendar)
        sessions = [e for e in events if not e["allDay"]]
        self.assertEqual([e["start"] for e in sessions], [datetime(2026, 12, 8, 10, tzinfo=PACIFIC),
                                                          datetime(2027, 1, 12, 10, tzinfo=PACIFIC)])
        self.assertEqual(sessions[0]["end"], datetime(2026, 12, 8, 11, tzinfo=PACIFIC))
        self.assertEqual([e["start"].date() for e in events if e["allDay"]], [date(2026, 12, 25)])

    def test_time_disagreement_fails_the_source(self):
        calendar = mec_calendar((self.page, "8 Dec", "10:00 am", "x"))
        with self.assertRaisesRegex(SourceFormatError, "disagrees with the event page"):
            self.run_mec(mec_page("2:00 am - 3:00 am"), calendar)
        with self.assertRaisesRegex(SourceFormatError, "Calendar shows"):
            self.run_mec(mec_page(), mec_calendar((self.page, "8 Dec", "2:00 am", "x")))

    def test_calendar_date_outside_the_rule_fails(self):
        calendar = mec_calendar((self.page, "8 Dec", "10:00 am", "x"), (self.page, "9 Dec", "10:00 am", "x"))
        with self.assertRaisesRegex(SourceFormatError, "outside the event's recurrence rule"):
            self.run_mec(mec_page(), calendar)

    def test_rule_date_missing_from_calendar_is_skipped(self):
        events, warnings = self.run_mec(mec_page(), mec_calendar())
        self.assertEqual([e["start"].date() for e in events], [date(2027, 1, 12)])
        self.assertIn("not on the organizer's calendar", warnings[0])


class SitemapTests(unittest.TestCase):
    sitemap_url = "https://www.example.org/event-pages-sitemap.xml"
    source = {"sitemapUrl": sitemap_url, "maxPages": 5,
              "urlPattern": r"/event-details/info-session-(?P<date>\d{4}-\d{2}-\d{2})-10-00$"}

    def test_fetches_only_upcoming_pages_in_the_horizon(self):
        base = "https://www.example.org/event-details/info-session-"
        xml = "".join(f"<url><loc>{base}{d}-10-00</loc></url>" for d in ("2026-12-02", "2026-12-09", "2027-06-01"))
        xml += "<url><loc>https://www.example.org/event-details/hiring-fair-2026-12-10-10-00</loc></url>"
        page = jsonld_page({"@type": "Event", "name": "Info Session", "startDate": "2026-12-09T10:00:00-08:00",
                            "endDate": "2026-12-09T10:30:00-08:00",
                            "eventAttendanceMode": "https://schema.org/OnlineEventAttendanceMode",
                            "location": {"@type": "VirtualLocation", "url": "https://teams.example"}})
        with serve({self.sitemap_url: f"<urlset>{xml}</urlset>", f"{base}2026-12-09-10-00": page}):
            events = list(adapters.sitemap(self.source, TODAY, HORIZON))
        self.assertEqual(len(events), 1)
        self.assertTrue(events[0]["online"])
        self.assertEqual(events[0]["url"], f"{base}2026-12-09-10-00")

    def test_page_without_the_dated_event_fails(self):
        base = "https://www.example.org/event-details/info-session-"
        with serve({self.sitemap_url: f"<loc>{base}2026-12-09-10-00</loc>", f"{base}2026-12-09-10-00": "<html/>"}):
            with self.assertRaisesRegex(SourceFormatError, "Expected one event"):
                list(adapters.sitemap(self.source, TODAY, HORIZON))


class WatchTests(unittest.TestCase):
    def test_fingerprint_ignores_scripts_and_non_event_phrases(self):
        page = ('<script>var orientation = "landscape";</script><style>@media (orientation:landscape){}</style>'
                "<p>We do not discriminate based on sexual orientation.</p><p>Orientations: Mondays at 2 PM.</p>")
        digest, excerpt = adapters.watch_fingerprint(page)
        self.assertIn("Mondays at 2 PM", excerpt)
        self.assertNotIn("landscape", excerpt)
        changed, _ = adapters.watch_fingerprint(page.replace("Mondays", "Tuesdays"))
        self.assertNotEqual(digest, changed)
        same, _ = adapters.watch_fingerprint(page.replace('"landscape"', '"portrait"'))
        self.assertEqual(digest, same)


if __name__ == "__main__":
    unittest.main()
