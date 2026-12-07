import unittest

from scripts import discover_orientation_sources as discovery


class DiscoveryTests(unittest.TestCase):
    def test_normalizes_scheme_less_websites(self):
        self.assertEqual(discovery.normalize_website("edd.ca.gov"), "https://edd.ca.gov")
        self.assertEqual(discovery.normalize_website("https://a.example/x"), "https://a.example/x")

    def test_snippets_skip_non_event_phrases(self):
        text = "We serve all regardless of sexual orientation. @media (orientation:landscape) Orientations: Mondays."
        found = discovery.snippets(text)
        self.assertEqual(len(found), 1)
        self.assertIn("Mondays", found[0])

    def test_candidates_exclude_covered_and_reviewed_titles(self):
        sources = [{"id": "demo", "adapter": "tribe", "url": "https://demo.example/wp-json/tribe/events/v1/events",
                    "include": "^WIOA Orientation$"}]
        reviewed = [{"site": "demo.example", "title": "Layoff Information Session"}]
        reports = [{"site": "old-domain.example", "probedSite": "demo.example", "centerIds": ["1"], "ics": [],
                    "jsonld": [], "tribe": {"orientationUrls": {
                        "WIOA Orientation": "https://demo.example/e/1", "Layoff Information Session": "u",
                        "Youth Orientation": "https://demo.example/e/2"}}}]
        found = discovery.find_candidates(reports, sources, reviewed)
        self.assertEqual([c["title"] for c in found], ["Youth Orientation"])


if __name__ == "__main__":
    unittest.main()
