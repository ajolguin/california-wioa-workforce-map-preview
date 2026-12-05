import csv
import json
from pathlib import Path
import tempfile
import unittest

from scripts.export_directory import export


class DirectoryExportTest(unittest.TestCase):
    def test_reviewed_public_fields_and_failed_refresh(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            incoming = root / "programs.csv"
            output = root / "directory-data.json"
            headers = ["Program ID", "Program name", "Provider", "Official program URL",
                       "Last verified", "Publication review", "Service area", "Staff notes"]

            def write(rows):
                with incoming.open("w", newline="", encoding="utf-8") as stream:
                    writer = csv.writer(stream)
                    writer.writerow(headers)
                    writer.writerows(rows)

            approved = ["test-one", "Sample program", "Sample provider", "https://example.org/",
                        "2026-12-04", "Approved", "California", "Internal information"]
            pending = ["test-two", "Pending program", "", "", "", "Needs review", "", ""]
            write([approved, pending])
            self.assertEqual(export({"programs": incoming}, output)["programs"], 1)
            before = output.read_text()
            snapshot = json.loads(before)
            self.assertEqual(snapshot["programs"][0]["id"], "test-one")
            self.assertIsNone(snapshot["centers"])
            self.assertNotIn("Internal information", before)
            self.assertNotIn("verified", snapshot["programs"][0])
            self.assertNotIn("test-two", before)
            for invalid in (
                [approved, approved],
                [[*approved[:3], "javascript:invalid", *approved[4:]]],
                [pending],
            ):
                write(invalid)
                with self.assertRaises(ValueError):
                    export({"programs": incoming}, output)
                self.assertEqual(output.read_text(), before)


if __name__ == "__main__":
    unittest.main()
