from __future__ import annotations

import json
import tempfile
import threading
import unittest
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from novel_acquisition.service import AcquisitionService


class QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self, format: str, *args: object) -> None:
        return


class VerticalSliceTest(unittest.TestCase):
    def test_local_directory_to_canonical_book(self) -> None:
        fixture = Path(__file__).parent / "fixtures" / "sample_book"
        with tempfile.TemporaryDirectory() as tmp:
            book_dir = AcquisitionService(Path(tmp)).ingest(str(fixture))
            manifest = json.loads((book_dir / "manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(manifest["metadata"]["chapter_count"], 2)
            self.assertEqual(manifest["chapters"][0]["title"], "第一章 雨夜")
            self.assertEqual(manifest["chapters"][0]["text"].count("第一章 雨夜"), 0)
            self.assertNotIn("目录 登录 推荐", manifest["chapters"][0]["text"])
            self.assertIn("雨从傍晚一直下到深夜", manifest["chapters"][0]["text"])
            self.assertEqual(manifest["chapters"][1]["text"].count("第二章 来信"), 0)
            self.assertTrue((book_dir / manifest["chapters"][0]["raw_ref"]).exists())
            self.assertTrue((book_dir / "exports" / "full.md").exists())
            self.assertTrue((book_dir / "exports" / "full.txt").exists())

    def test_raw_archive_is_content_addressed_and_not_rewritten(self) -> None:
        fixture = Path(__file__).parent / "fixtures" / "sample_book"
        with tempfile.TemporaryDirectory() as tmp:
            service = AcquisitionService(Path(tmp))
            first_dir = service.ingest(str(fixture))
            first = json.loads((first_dir / "manifest.json").read_text(encoding="utf-8"))
            raw_path = first_dir / first["chapters"][0]["raw_ref"]
            before = raw_path.stat().st_mtime_ns
            second_dir = service.ingest(str(fixture))
            second = json.loads((second_dir / "manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(first["chapters"][0]["source_sha256"], second["chapters"][0]["source_sha256"])
            self.assertEqual(before, raw_path.stat().st_mtime_ns)

    def test_generic_web_page_adapter_through_local_http_server(self) -> None:
        fixture_dir = Path(__file__).parent / "fixtures" / "sample_book"
        previous = Path.cwd()
        try:
            import os
            os.chdir(fixture_dir)
            server = ThreadingHTTPServer(("127.0.0.1", 0), QuietHandler)
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                url = f"http://127.0.0.1:{server.server_port}/0001.html"
                with tempfile.TemporaryDirectory() as tmp:
                    book_dir = AcquisitionService(Path(tmp)).ingest(url)
                    manifest = json.loads((book_dir / "manifest.json").read_text(encoding="utf-8"))
                    self.assertEqual(manifest["source"]["adapter"], "generic-web-page")
                    self.assertEqual(len(manifest["chapters"]), 1)
                    self.assertIn("雨从傍晚一直下到深夜", manifest["chapters"][0]["text"])
                    self.assertNotIn("目录 登录 推荐", manifest["chapters"][0]["text"])
            finally:
                server.shutdown()
                server.server_close()
                thread.join(timeout=2)
        finally:
            import os
            os.chdir(previous)


if __name__ == "__main__":
    unittest.main()
