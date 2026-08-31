from __future__ import annotations

import json
import sqlite3
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import patch

from novel_acquisition.adapters.spirit import load_spirit_cache
from novel_acquisition.adapters.spirit_runner import _export_book_resources


class FakeExporterConfig:
    def __init__(self, *, append_timestamp: bool = True) -> None:
        self.append_timestamp = append_timestamp


class FakeExportClient:
    def __init__(self, output_dir: Path) -> None:
        self.output_dir = output_dir
        self.calls: list[dict[str, object]] = []

    def export_book(self, book, *, cfg, formats):
        self.calls.append({"book": book, "cfg": cfg, "formats": list(formats)})
        result: dict[str, list[Path]] = {}
        for format_name in formats:
            if format_name == "html":
                path = self.output_dir / "测试长篇"
                path.mkdir(parents=True, exist_ok=True)
                (path / "index.html").write_text("html", encoding="utf-8")
            else:
                path = self.output_dir / f"测试长篇.{format_name}"
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(format_name, encoding="utf-8")
            result[format_name] = [path]
        return result


def write_spirit_cache(workspace: Path, export_paths: dict[str, list[str]]) -> Path:
    book_dir = workspace / "raw_data" / "demo" / "book-42"
    book_dir.mkdir(parents=True)
    (book_dir / "book_info.raw.json").write_text(
        json.dumps(
            {
                "book_name": "测试长篇",
                "author": "测试作者",
                "volumes": [
                    {
                        "volume_name": "正文",
                        "chapters": [
                            {
                                "chapterId": "c1",
                                "title": "第一章",
                                "url": "https://example.invalid/c1",
                                "accessible": True,
                            }
                        ],
                    }
                ],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    database = sqlite3.connect(book_dir / "chapter.raw.sqlite")
    try:
        database.execute(
            "CREATE TABLE chapters (id TEXT, title TEXT, content TEXT, need_refetch INTEGER, extra TEXT)"
        )
        database.execute(
            "INSERT INTO chapters VALUES (?, ?, ?, ?, ?)",
            ("c1", "第一章", "正文内容", 0, "{}"),
        )
        database.commit()
    finally:
        database.close()
    (workspace / "spirit-run.json").write_text(
        json.dumps({"runner_schema": "1.2", "exports": export_paths}),
        encoding="utf-8",
    )
    return book_dir


class SpiritResourceExportTest(unittest.TestCase):
    def test_runner_delegates_human_formats_to_native_spirit_exporter(self) -> None:
        schemas = types.ModuleType("novel_downloader.schemas")
        schemas.ExporterConfig = FakeExporterConfig
        package = types.ModuleType("novel_downloader")
        package.schemas = schemas

        with tempfile.TemporaryDirectory() as temporary:
            output_dir = Path(temporary).resolve()
            client = FakeExportClient(output_dir)
            book = object()
            with patch.dict(
                sys.modules,
                {
                    "novel_downloader": package,
                    "novel_downloader.schemas": schemas,
                },
            ):
                result = _export_book_resources(
                    client,
                    book,
                    formats=["txt", "epub", "html"],
                )

        self.assertEqual(client.calls[0]["formats"], ["txt", "epub", "html"])
        self.assertFalse(client.calls[0]["cfg"].append_timestamp)
        self.assertEqual(set(result), {"txt", "epub", "html"})
        self.assertEqual(len(result["html"]), 1)
        self.assertEqual(Path(result["html"][0]).name, "测试长篇")
        self.assertTrue(
            all(Path(path).is_absolute() for paths in result.values() for path in paths)
        )

    def test_spirit_cache_preserves_existing_native_export_paths(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            workspace = Path(temporary).resolve()
            resource_dir = workspace / "resources"
            resource_dir.mkdir()
            epub = resource_dir / "测试长篇.epub"
            text = resource_dir / "测试长篇.txt"
            html = resource_dir / "测试长篇"
            epub.write_bytes(b"epub")
            text.write_text("txt", encoding="utf-8")
            html.mkdir()
            (html / "index.html").write_text("html", encoding="utf-8")
            book_dir = write_spirit_cache(
                workspace,
                {"epub": [str(epub)], "txt": [str(text)], "html": [str(html)]},
            )

            acquired = load_spirit_cache(book_dir)

        self.assertEqual(acquired.metadata["upstream_exports"]["epub"], [str(epub)])
        self.assertEqual(acquired.metadata["upstream_exports"]["txt"], [str(text)])
        self.assertEqual(acquired.metadata["upstream_exports"]["html"], [str(html)])

    def test_spirit_cache_drops_missing_or_relative_export_paths(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            workspace = Path(temporary).resolve()
            book_dir = write_spirit_cache(
                workspace,
                {
                    "epub": [str(workspace / "missing.epub")],
                    "txt": ["relative.txt"],
                },
            )

            acquired = load_spirit_cache(book_dir)

        self.assertEqual(acquired.metadata["upstream_exports"], {})


if __name__ == "__main__":
    unittest.main()
