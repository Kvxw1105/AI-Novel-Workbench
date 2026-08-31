from __future__ import annotations

import json
import sqlite3
import sys
import tempfile
import types
import unittest
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

from novel_acquisition.adapters.spirit import SpiritNovelDownloaderAdapter
from novel_acquisition.service import AcquisitionService


def _fake_engine_modules() -> dict[str, types.ModuleType]:
    """Fake novel_downloader tree whose registrar rejects every site."""
    root = types.ModuleType("novel_downloader")
    plugins = types.ModuleType("novel_downloader.plugins")
    registrar = types.ModuleType("novel_downloader.plugins.registrar")
    schemas = types.ModuleType("novel_downloader.schemas")

    def unsupported(site: str, cfg=None):
        raise ValueError(f"Unsupported site: {site}")

    registrar.get_client = unsupported
    plugins.registrar = registrar
    schemas.ClientConfig = type("ClientConfig", (), {"__init__": lambda self, **kwargs: None})
    schemas.BookConfig = type(
        "BookConfig", (), {"__init__": lambda self, book_id="", start_id=None, end_id=None: None}
    )
    schemas.ExporterConfig = type(
        "ExporterConfig", (), {"__init__": lambda self, append_timestamp: None}
    )
    return {
        "novel_downloader": root,
        "novel_downloader.plugins": plugins,
        "novel_downloader.plugins.registrar": registrar,
        "novel_downloader.schemas": schemas,
    }


@contextmanager
def engine_environment():
    """Swap in a deterministic fake novel_downloader tree for one test."""
    names = [name for name in sys.modules if name == "novel_downloader" or name.startswith("novel_downloader.")]
    saved = {name: sys.modules[name] for name in names}
    for name in names:
        del sys.modules[name]
    injected = _fake_engine_modules()
    sys.modules.update(injected)
    try:
        yield
    finally:
        for name in injected:
            sys.modules.pop(name, None)
        sys.modules.update(saved)


def make_spirit_cache(root: Path, *, missing_second: bool = False, with_debug: bool = False, dirty_second: bool = False, inaccessible_second: bool = False) -> Path:
    workspace = root / "workspace"
    book_dir = workspace / "raw_data" / "demo" / "book-42"
    book_dir.mkdir(parents=True)
    info = {
        "book_name": "测试长篇",
        "author": "测试作者",
        "volumes": [
            {
                "volume_name": "第一卷",
                "chapters": [
                    {"title": "第一章 起点", "url": "https://example.invalid/c1", "chapterId": "c1"},
                    {"title": "第二章 转折", "url": "https://example.invalid/c2", "chapterId": "c2", "accessible": not inaccessible_second},
                ],
            }
        ],
    }
    (book_dir / "book_info.raw.json").write_text(
        json.dumps(info, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    conn = sqlite3.connect(book_dir / "chapter.raw.sqlite")
    conn.execute(
        """
        CREATE TABLE chapters (
          id TEXT NOT NULL PRIMARY KEY,
          title TEXT NOT NULL,
          content TEXT NOT NULL,
          need_refetch BOOLEAN NOT NULL DEFAULT 0,
          extra TEXT
        )
        """
    )
    conn.execute(
        "INSERT INTO chapters (id,title,content,need_refetch,extra) VALUES (?,?,?,?,?)",
        ("c1", "第一章 起点", "风从门缝里吹进来。", 0, json.dumps({"volume": "第一卷"}, ensure_ascii=False)),
    )
    if not missing_second:
        conn.execute(
            "INSERT INTO chapters (id,title,content,need_refetch,extra) VALUES (?,?,?,?,?)",
            ("c2", "第二章 转折", "天亮以后，信已经不见了。", int(dirty_second), json.dumps({"volume": "第一卷"}, ensure_ascii=False)),
        )
    conn.commit()
    conn.close()

    if with_debug:
        debug = workspace / "debug" / "demo"
        debug.mkdir(parents=True)
        (debug / "book-42_c1_0.html").write_text("<article>风从门缝里吹进来。</article>", encoding="utf-8")
        (debug / "book-42_c2_0.html").write_text("<article>天亮以后，信已经不见了。</article>", encoding="utf-8")

    (workspace / "spirit-run.json").write_text(
        json.dumps(
            {
                "runner_schema": "1.0",
                "upstream_package": "novel-downloader-spiritlhl",
                "upstream_version": "test-fixture",
                "site": "demo",
                "book_id": "book-42",
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    return book_dir


class SpiritAdapterTest(unittest.TestCase):
    def test_spirit_cache_becomes_canonical_book_in_metadata_order(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cache = make_spirit_cache(root, with_debug=True)
            output = root / "out"
            book_dir = AcquisitionService(output).ingest(str(cache))

            manifest = json.loads((book_dir / "manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(manifest["title"], "测试长篇")
            self.assertEqual(manifest["author"], "测试作者")
            self.assertEqual(manifest["source"]["adapter"], "spirit-cache")
            self.assertEqual([c["source"]["source_id"] for c in manifest["chapters"]], ["c1", "c2"])
            self.assertEqual([c["title"] for c in manifest["chapters"]], ["第一章 起点", "第二章 转折"])
            self.assertEqual([c["metadata"]["volume"] for c in manifest["chapters"]], ["第一卷", "第一卷"])
            self.assertEqual(manifest["metadata"]["upstream_site"], "demo")
            self.assertEqual(manifest["metadata"]["upstream_raw_fidelity"], "upstream-saved-html")
            self.assertEqual(len(manifest["metadata"]["raw_assets"]), 2)
            self.assertTrue((book_dir / manifest["metadata"]["raw_assets"][0]["raw_ref"]).exists())
            self.assertTrue((book_dir / manifest["chapters"][0]["raw_ref"]).suffix == ".html")
            self.assertIn("天亮以后", (book_dir / "exports" / "full.txt").read_text(encoding="utf-8"))
            full_md = (book_dir / "exports" / "full.md").read_text(encoding="utf-8")
            self.assertIn("## 第一卷", full_md)
            self.assertIn("### 第一章 起点", full_md)

    def test_spirit_cache_reads_current_upstream_html_debug_subdirectory(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cache = make_spirit_cache(root, with_debug=True)
            debug_dir = root / "workspace" / "debug" / "demo"
            html_dir = debug_dir / "html"
            html_dir.mkdir()
            for page in debug_dir.glob("*.html"):
                page.rename(html_dir / page.name)

            book_dir = AcquisitionService(root / "out").ingest(str(cache))
            manifest = json.loads((book_dir / "manifest.json").read_text(encoding="utf-8"))

            self.assertEqual(
                manifest["metadata"]["upstream_raw_fidelity"],
                "upstream-saved-html",
            )
            self.assertTrue(all(chapter["raw_ref"].endswith(".html") for chapter in manifest["chapters"]))

    def test_spirit_cache_fails_loudly_when_metadata_and_database_disagree(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cache = make_spirit_cache(root, missing_second=True)
            with self.assertRaisesRegex(ValueError, "incomplete"):
                AcquisitionService(root / "out").ingest(str(cache))

    def test_spirit_cache_falls_back_to_lossless_sqlite_row_snapshot(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cache = make_spirit_cache(root, with_debug=False)
            book_dir = AcquisitionService(root / "out").ingest(str(cache))
            manifest = json.loads((book_dir / "manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(manifest["metadata"]["upstream_raw_fidelity"], "upstream-parsed-cache")
            raw_path = book_dir / manifest["chapters"][0]["raw_ref"]
            self.assertEqual(raw_path.suffix, ".json")
            snapshot = json.loads(raw_path.read_text(encoding="utf-8"))
            self.assertEqual(snapshot["id"], "c1")
            self.assertIn("门缝", snapshot["content"])

    def test_spirit_cache_rejects_need_refetch_rows(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cache = make_spirit_cache(root, dirty_second=True)
            with self.assertRaisesRegex(ValueError, "need_refetch"):
                AcquisitionService(root / "out").ingest(str(cache))

    def test_spirit_cache_rejects_inaccessible_chapters_in_complete_mode(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cache = make_spirit_cache(root, inaccessible_second=True)
            with self.assertRaisesRegex(ValueError, "inaccessible"):
                AcquisitionService(root / "out").ingest(str(cache))

    def test_live_spirit_locator_reports_unsupported_site_cleanly(self) -> None:
        adapter = SpiritNovelDownloaderAdapter(timeout=5)
        self.assertTrue(adapter.can_handle("spirit://demo/book-42"))
        with engine_environment(), self.assertRaisesRegex(
            RuntimeError, "Unsupported Spirit site key: demo"
        ):
            adapter.acquire("spirit://demo/book-42")

    def test_missing_upstream_reports_install_hint(self) -> None:
        adapter = SpiritNovelDownloaderAdapter(timeout=5)

        def missing_engine(self: SpiritNovelDownloaderAdapter, site: str, book_id: str):
            raise ModuleNotFoundError("No module named 'novel_downloader'")

        with patch(
            "novel_acquisition.adapters.spirit_engine.SpiritEngineAdapter._download",
            missing_engine,
        ), self.assertRaisesRegex(RuntimeError, "pip install novel-downloader-spiritlhl"):
            adapter.acquire("spirit://demo/book-42")


if __name__ == "__main__":
    unittest.main()
