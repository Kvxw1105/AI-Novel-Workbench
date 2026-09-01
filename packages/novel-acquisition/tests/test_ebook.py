from __future__ import annotations

import json
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from novel_acquisition.cli import main
from novel_acquisition.ebook import (
    GutenbergSource,
    LibgenSource,
    parse_ebook_locator,
    search_ebooks,
)
from novel_acquisition.service import AcquisitionService

EPUB_BYTES = b"PK\x03\x04" + b"\x00" * 400  # zip magic, not a real epub
ATOM_FEED = """<?xml version="1.0" encoding="utf-8"?>
<feed xmlns="http://www.w3.org/2005/Atom">
  <entry>
    <id>https://www.gutenberg.org/ebooks/408.opds</id>
    <title>Dream of the Red Chamber</title>
    <author><name>Tsao Hsueh-chin</name></author>
  </entry>
  <entry>
    <id>https://www.gutenberg.org/ebooks/505.opds</id>
    <title>Another Book</title>
    <author><name>Some Author</name></author>
  </entry>
</feed>
"""

LIBGEN_SEARCH = """<html><body>
<table class="c">
<tr><td>1</td><td><a href="/book/index.php?md5=ABC123DEF456ABC123DEF456ABC12345">Some Author</a></td>
<td><a href="/book/index.php?md5=ABC123DEF456ABC123DEF456ABC12345">Test Ebook</a></td>
<td>Pub</td><td>2020</td><td>100</td><td>English</td><td>1.2M</td><td>epub</td></tr>
</table>
</body></html>
"""


class EbookHandler(BaseHTTPRequestHandler):
    def log_message(self, format: str, *args: object) -> None:
        return

    def do_GET(self) -> None:  # noqa: N802
        if self.path == "/":
            payload = b"<html><body>Libgen home page with enough text to pass the probe.</body></html>"
            ctype = "text/html"
        elif self.path.startswith("/ebooks/search.opds/"):
            payload = ATOM_FEED.encode("utf-8")
            ctype = "application/atom+xml"
        elif self.path == "/ebooks/408.epub.noimages":
            payload = EPUB_BYTES
            ctype = "application/epub+zip"
        elif self.path == "/cache/epub/408/pg408.txt":
            payload = b"This is the plain text body.\n"
            ctype = "text/plain; charset=utf-8"
        elif self.path.startswith("/search.php?"):
            payload = LIBGEN_SEARCH.encode("utf-8")
            ctype = "text/html"
        elif self.path.startswith("/get.php?"):
            self.send_response(302)
            self.send_header("Location", "/files/ebook.epub")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        elif self.path == "/files/ebook.epub":
            payload = EPUB_BYTES
            ctype = "application/epub+zip"
        else:
            payload = b"not found"
            ctype = "text/plain"
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)


class EbookSourceTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), EbookHandler)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.base = f"http://127.0.0.1:{cls.server.server_port}"

    @classmethod
    def tearDownClass(cls) -> None:
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(timeout=2)

    def test_gutenberg_search_parses_atom(self) -> None:
        with patch("novel_acquisition.ebook.GUTENBERG_BASE", self.base):
            results = GutenbergSource().search("dream of the red chamber", limit=5)
        self.assertEqual(len(results), 2)
        self.assertEqual(results[0].source_id, "408")
        self.assertEqual(results[0].title, "Dream of the Red Chamber")
        self.assertEqual(results[0].author, "Tsao Hsueh-chin")
        self.assertEqual(results[0].locator, "gb://408")

    def test_ebook_ingest_via_service_builds_book_entry(self) -> None:
        source = GutenbergSource()
        with tempfile.TemporaryDirectory() as tmp, patch(
            "novel_acquisition.ebook.GUTENBERG_BASE", self.base
        ), patch("novel_acquisition.ebook.SOURCES", {"gutenberg": source}):
            book_dir = AcquisitionService(Path(tmp)).ingest("gb://408")
            manifest = json.loads((book_dir / "manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(manifest["metadata"]["ebook_source_id"], "408")
            self.assertEqual(manifest["metadata"]["ebook_format"], "epub")
            asset = manifest["metadata"]["raw_assets"][0]
            archived = book_dir / asset["raw_ref"]
            self.assertTrue(archived.is_file())
            self.assertTrue(archived.read_bytes().startswith(b"PK"))

    def test_parse_ebook_locator(self) -> None:
        self.assertEqual(parse_ebook_locator("gb://408"), ("gutenberg", "408", {}))
        kind, key, extra = parse_ebook_locator("libgen://libgen.rs/ABC123DEF456ABC123DEF456ABC12345")
        self.assertEqual(kind, "libgen")
        self.assertEqual(key, "abc123def456abc123def456abc12345")
        self.assertEqual(extra["mirror"], "libgen.rs")
        self.assertEqual(parse_ebook_locator(r"C:\tmp\a.epub")[0], "file")

    def test_libgen_search_and_download_with_redirect(self) -> None:
        source = LibgenSource(mirrors=[self.base], file_mirrors=[self.base])
        results = source.search("test ebook", limit=5)
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0].source_id.lower(), "abc123def456abc123def456abc12345")
        self.assertEqual(results[0].title, "Test Ebook")
        self.assertEqual(results[0].author, "Some Author")
        data, _ctype = source.download(results[0], format_name="epub")
        self.assertTrue(data.startswith(b"PK"))

    def test_search_ebooks_aggregates_and_reports_errors(self) -> None:
        dead = LibgenSource(mirrors=["http://127.0.0.1:1"], file_mirrors=[])
        with patch(
            "novel_acquisition.ebook.SOURCES",
            {"gutenberg": GutenbergSource(), "libgen": dead},
        ), patch("novel_acquisition.ebook.GUTENBERG_BASE", self.base):
            payload = search_ebooks("dream", sources=["gutenberg", "libgen"], limit=5)
        self.assertGreaterEqual(payload["result_count"], 2)
        self.assertTrue(payload["errors"])
        self.assertIn("libgen", payload["errors"][0]["source"])


class EbookCliTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), EbookHandler)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.base = f"http://127.0.0.1:{cls.server.server_port}"

    @classmethod
    def tearDownClass(cls) -> None:
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(timeout=2)

    def test_ebook_get_gutenberg_archives_epub_file(self) -> None:
        source = GutenbergSource()
        with tempfile.TemporaryDirectory() as tmp, patch(
            "novel_acquisition.ebook.GUTENBERG_BASE", self.base
        ), patch("novel_acquisition.ebook.SOURCES", {"gutenberg": source}):
            from novel_acquisition.cli import main as cli_main

            with patch("builtins.print") as printer:
                code = cli_main(["ebook", "get", "gb://408", "--output", tmp, "--json"])
            payload = json.loads(printer.call_args.args[0])
            self.assertEqual(code, 0)
            self.assertEqual(payload["format"], "epub")
            self.assertTrue(Path(payload["ebook_file"]).is_file())
            self.assertTrue(Path(payload["ebook_file"]).read_bytes().startswith(b"PK"))
            self.assertTrue(Path(payload["manifest"]).is_file())

    def test_ebook_add_local_file_archives(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            book_file = Path(tmp) / "测试书.epub"
            book_file.write_bytes(EPUB_BYTES)
            from novel_acquisition.cli import main as cli_main
            with patch("builtins.print") as printer:
                code = cli_main(["ebook", "add", str(book_file), "--output", str(Path(tmp) / "lib"), "--json"])
            payload = json.loads(printer.call_args.args[0])
            self.assertEqual(code, 0)
            self.assertEqual(payload["title"], "测试书")
            self.assertEqual(payload["format"], "epub")
            archived = Path(payload["ebook_file"])
            self.assertTrue(archived.is_file())
            self.assertTrue(archived.read_bytes().startswith(b"PK"))
            self.assertNotEqual(archived, book_file)

    def test_ebook_search_prints_candidates(self) -> None:
        source = GutenbergSource()
        with patch("novel_acquisition.ebook.GUTENBERG_BASE", self.base), patch(
            "novel_acquisition.ebook.SOURCES", {"gutenberg": source}
        ):
            with patch("builtins.print") as printer:
                code = main(["ebook", "search", "dream", "--source", "gutenberg", "--json"])
            payload = json.loads(printer.call_args.args[0])
        self.assertEqual(code, 0)
        self.assertGreaterEqual(payload["result_count"], 2)
        self.assertIn("gb://408", {item["locator"] for item in payload["results"]})


if __name__ == "__main__":
    unittest.main()