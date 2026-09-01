from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from novel_acquisition.cli import main
from novel_acquisition.service import AcquisitionService

FIXTURE = Path(__file__).parent / "fixtures" / "sample_book"


class UpdateCliTest(unittest.TestCase):
    def test_update_reingests_locator_and_reports_delta(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            book_dir = AcquisitionService(root).ingest(str(FIXTURE))
            manifest_path = book_dir / "manifest.json"
            before = json.loads(manifest_path.read_text(encoding="utf-8"))
            before_count = before["metadata"]["chapter_count"]

            with patch("builtins.print") as printer:
                code = main(["update", str(manifest_path), "--json"])
            payload = json.loads(printer.call_args.args[0])

            self.assertEqual(code, 0)
            self.assertEqual(payload["status"], "current")
            self.assertEqual(payload["previous_chapter_count"], before_count)
            self.assertEqual(payload["chapter_count"], before_count)
            self.assertTrue(Path(payload["manifest"]).is_file())
            self.assertTrue(Path(payload["exports"]["txt"]).is_file())

    def test_update_without_locator_fails_cleanly(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            bogus = Path(tmp) / "manifest.json"
            bogus.write_text(json.dumps({"title": "x", "chapter_count": 0}), encoding="utf-8")
            with patch("builtins.print") as printer:
                code = main(["update", str(bogus), "--json"])
            payload = json.loads(printer.call_args.args[0])
            self.assertEqual(code, 1)
            self.assertEqual(payload["status"], "failed")


class DoctorCliTest(unittest.TestCase):
    def test_doctor_reports_structure_without_network(self) -> None:
        fake_probe = {
            "site": "testmirror",
            "base_url": "http://127.0.0.1:1",
            "alive": False,
            "http_status": None,
            "latency_ms": 0,
            "error": "offline in tests",
        }
        fake_ebook = [
            {
                "source": "gutenberg",
                "display_name": "Project Gutenberg",
                "group": "global",
                "group_label": "国内/直连可用",
                "mirrors": [],
                "configured": True,
            }
        ]
        with patch("novel_acquisition.mirror.probe_site", return_value=fake_probe), patch(
            "novel_acquisition.cli.ebook_sources_status", return_value=fake_ebook
        ):
            with patch("builtins.print") as printer:
                code = main(["doctor", "--json"])
        payload = json.loads(printer.call_args.args[0])
        self.assertEqual(code, 0)
        self.assertIn("mirrors", payload)
        self.assertIn("spirit_engine", payload)
        self.assertIn("ebook_sources", payload)
        self.assertIn("installed", payload["spirit_engine"])


if __name__ == "__main__":
    unittest.main()
