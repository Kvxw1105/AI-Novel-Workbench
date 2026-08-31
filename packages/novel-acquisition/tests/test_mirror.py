from __future__ import annotations

import json
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from novel_acquisition.mirror import (
    MirrorSite,
    discover_chapter_ids,
    fetch_book,
    load_mirror_raw,
    parse_chapter_page,
    search_mirror,
)
from novel_acquisition.adapters.mirror import MirrorWebAdapter
from novel_acquisition.service import AcquisitionService

INDEX_HTML = """
<html><head><title>测试书 - 目录</title></head><body>
<nav>首页 | 排行榜 | 完本小说 | 小说分类</nav>
<a href="/12/3456/9001.html">第一章 起点</a>
<a href="/12/3456/9002.html">第二章 转折</a>
<a href="/12/3456/index_2.html">下一页</a>
<footer>版权所有 测试镜像站</footer>
</body></html>
"""

INDEX_PAGE2_HTML = """
<html><head><title>测试书 - 目录 2</title></head><body>
<nav>首页 | 排行榜 | 完本小说 | 小说分类</nav>
<a href="/12/3456/9003.html">第三章 终局</a>
<footer>版权所有 测试镜像站</footer>
</body></html>
"""

SEARCH_HTML = """
<html><head><title>搜索结果</title></head><body>
<nav>首页 | 排行榜 | 完本小说 | 小说分类</nav>
<div class="col-12 col-md-6">
  <dl>
    <dt><a href="/12/3456/" target="_blank"><img src="/images/nocover.jpg" alt="测试书"></a></dt>
    <dd><h3><a href="/12/3456/" target="_blank">[科幻]测试书</a></h3></dd>
    <dd class="book_other">作者：<span>测试作者</span></dd>
    <dd class="book_other">状态：连载</dd>
    <dd class="book_other">最新章节：<a href="/12/3456/9003.html" target="_blank">第三章 终局</a></dd>
  </dl>
</div>
<footer>版权所有 测试镜像站</footer>
</body></html>
"""

CHAPTER_TEMPLATE = """
<html><head><title>x</title></head><body>
<h1>{title}-《测试书》</h1>
<article>{body}<br/>第({page}/{pages})页</article>
<a id="next" href="{next}">下一页</a>
</body></html>
"""


class MirrorHandler(BaseHTTPRequestHandler):
    def log_message(self, format: str, *args: object) -> None:
        return

    def do_GET(self) -> None:  # noqa: N802
        routes = {
            "/search.php?q=%E6%B5%8B%E8%AF%95%E4%B9%A6": (SEARCH_HTML, "text/html"),
            "/12/3456/": (INDEX_HTML, "text/html"),
            "/12/3456/index_2.html": (INDEX_PAGE2_HTML, "text/html"),
            "/12/3456/9001.html": (
                CHAPTER_TEMPLATE.format(
                    title="第一章 起点",
                    body="<br/>风从门缝里吹进来。",
                    page=1,
                    pages=2,
                    next="/12/3456/9001_2.html",
                ),
                "text/html",
            ),
            "/12/3456/9001_2.html": (
                CHAPTER_TEMPLATE.format(
                    title="第一章 起点",
                    body="天亮以后，信已经不见了。",
                    page=2,
                    pages=2,
                    next="/12/3456/9002.html",
                ),
                "text/html",
            ),
            "/12/3456/9002.html": (
                CHAPTER_TEMPLATE.format(
                    title="第二章 转折",
                    body="<br/>转折开始了。",
                    page=1,
                    pages=1,
                    next="/12/3456/9003.html",
                ),
                "text/html",
            ),
            "/12/3456/9003.html": (
                CHAPTER_TEMPLATE.format(
                    title="第三章 终局",
                    body="<br/>全书完。",
                    page=1,
                    pages=1,
                    next="/12/3456/9004.html",
                ),
                "text/html",
            ),
        }
        body, content_type = routes.get(self.path, ("not found", "text/plain"))
        status = 200 if self.path in routes else 404
        payload = body.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)


def make_test_site(base_url: str) -> MirrorSite:
    return MirrorSite(
        key="testmirror",
        base_url=base_url,
        search_url_template=base_url + "/search.php?q={query}",
        search_book_re=r'href="(?P<book_path>/\d+/\d+)/?"',
    )


class MirrorServerTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), MirrorHandler)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.base_url = f"http://127.0.0.1:{cls.server.server_port}"
        cls.site = make_test_site(cls.base_url)

    @classmethod
    def tearDownClass(cls) -> None:
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(timeout=2)

    def test_search_mirror_resolves_book_path(self) -> None:
        results = search_mirror(self.site, "测试书", limit=5)
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0]["book_path"], "/12/3456")
        self.assertEqual(results[0]["acquisition_locator"], "mirror://testmirror/12/3456")
        self.assertEqual(results[0]["title"], "测试书")
        self.assertEqual(results[0]["author"], "测试作者")
        self.assertEqual(results[0]["status"], "连载")

    def test_discover_chapter_ids_follows_pagination(self) -> None:
        ids = discover_chapter_ids(self.site, "/12/3456")
        self.assertEqual(ids, [9001, 9002, 9003])

    def test_parse_chapter_page_strips_suffix_and_page_marker(self) -> None:
        title, lines, next_url = parse_chapter_page(
            CHAPTER_TEMPLATE.format(
                title="第一章 起点", body="<br/>正文甲", page=1, pages=2,
                next="/12/3456/9001_2.html",
            ),
            chapter_id=9001,
            book_path="/12/3456",
        )
        self.assertEqual(title, "第一章 起点")
        self.assertEqual(lines, ["正文甲"])
        self.assertEqual(next_url, "/12/3456/9001_2.html")

    def test_fetch_book_writes_raw_cache_and_multi_page_chapters(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            raw_dir = Path(tmp) / "raw"
            report = fetch_book(self.site, "/12/3456", raw_dir, workers=2)
            self.assertEqual(report.chapter_count, 3)
            self.assertEqual(report.failed, [])
            first = (raw_dir / "0009001.txt").read_text(encoding="utf-8")
            self.assertIn("第一章 起点", first)
            self.assertIn("天亮以后", first)
            self.assertNotIn("第(1/2)页", first)
            self.assertTrue((raw_dir / "0009001.pages.json").is_file())

    def test_fetch_book_resumes_without_refetch(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            raw_dir = Path(tmp) / "raw"
            first = fetch_book(self.site, "/12/3456", raw_dir, workers=2)
            self.assertEqual(first.fetched, 3)
            second = fetch_book(self.site, "/12/3456", raw_dir, workers=2)
            self.assertEqual(second.fetched, 0)
            self.assertEqual(second.skipped, 3)

    def test_load_mirror_raw_builds_adapter_book_with_html_fidelity(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            raw_dir = Path(tmp) / "raw"
            fetch_book(self.site, "/12/3456", raw_dir, workers=2)
            book = load_mirror_raw(
                raw_dir,
                source_locator="mirror://testmirror/12/3456",
                site=self.site,
                book_path="/12/3456",
                title="测试书",
                author="测试作者",
            )
            self.assertEqual(book.title, "测试书")
            self.assertEqual(book.author, "测试作者")
            self.assertEqual(len(book.chapters), 3)
            self.assertEqual(book.chapters[0].title, "第一章 起点")
            self.assertEqual(book.chapters[0].raw_extension, "html")
            self.assertIn("风从门缝里吹进来。", book.chapters[0].text)
            self.assertEqual(book.metadata["upstream_raw_fidelity"], "mirror-saved-html")

    def test_mirror_web_adapter_ingests_through_canonical_pipeline(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with patch.dict(
                "novel_acquisition.mirror.MIRROR_SITES", {"testmirror": self.site}
            ):
                book_dir = AcquisitionService(root).ingest("mirror://testmirror/12/3456")
            manifest = json.loads((book_dir / "manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(manifest["source"]["adapter"], "mirror-web")
            self.assertEqual(manifest["metadata"]["upstream_site"], "testmirror")
            self.assertEqual(manifest["metadata"]["chapter_count"], 3)
            self.assertIn("转折开始了。", (book_dir / "exports" / "full.txt").read_text(encoding="utf-8"))
            self.assertTrue((book_dir / manifest["chapters"][0]["raw_ref"]).suffix == ".html")

    def test_mirror_web_adapter_resumes_into_the_same_book_directory(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with patch.dict(
                "novel_acquisition.mirror.MIRROR_SITES", {"testmirror": self.site}
            ):
                adapter = MirrorWebAdapter(raw_root=root / "mirror-raw", title="测试书", author="测试作者")
                self.assertTrue(adapter.can_handle("mirror://testmirror/12/3456"))
                first = adapter.acquire("mirror://testmirror/12/3456")
                second = adapter.acquire("mirror://testmirror/12/3456")
            self.assertEqual(len(first.chapters), 3)
            self.assertEqual(len(second.chapters), 3)

    def test_unknown_mirror_site_is_rejected_cleanly(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            adapter = MirrorWebAdapter(raw_root=Path(tmp))
            self.assertFalse(adapter.can_handle("spirit://demo/book"))
            with self.assertRaisesRegex(ValueError, "Expected mirror:// locator"):
                adapter.acquire("https://example.invalid/book")


if __name__ == "__main__":
    unittest.main()
