from __future__ import annotations

import hashlib
import json
import re
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path

from .adapters.base import AdapterBook
from .models import Book, Chapter, SourceRef

_SAFE = re.compile(r"[^A-Za-z0-9._-]+")


def utc_now() -> str:
    return datetime.now(UTC).isoformat()


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def stable_book_id(title: str, source_locator: str) -> str:
    digest = hashlib.sha256(f"{title}\n{source_locator}".encode("utf-8")).hexdigest()[:12]
    stem = _SAFE.sub("-", title.strip()).strip("-._")[:40] or "book"
    return f"{stem}-{digest}"


class BookStore:
    """Persist canonical books while keeping raw inputs immutable and content-addressed."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.root.mkdir(parents=True, exist_ok=True)

    def persist(self, adapter_name: str, acquired: AdapterBook) -> Path:
        book_id = stable_book_id(acquired.title, acquired.source_locator)
        book_dir = self.root / book_id
        raw_dir = book_dir / "raw"
        asset_dir = raw_dir / "assets"
        chapter_dir = book_dir / "chapters"
        export_dir = book_dir / "exports"
        for path in (raw_dir, asset_dir, chapter_dir, export_dir):
            path.mkdir(parents=True, exist_ok=True)

        fetched_at = utc_now()
        asset_records: list[dict] = []
        for asset in acquired.raw_assets:
            raw_ref, digest = self._persist_raw(asset_dir, asset.raw_bytes, asset.raw_extension, book_dir)
            asset_records.append(
                {
                    "name": asset.name,
                    "raw_ref": raw_ref,
                    "source_sha256": digest,
                    "locator": asset.locator,
                }
            )

        chapters: list[Chapter] = []
        for raw_chapter in acquired.chapters:
            raw_ref, digest = self._persist_raw(
                raw_dir,
                raw_chapter.raw_bytes,
                raw_chapter.raw_extension,
                book_dir,
            )
            source = SourceRef(
                adapter=adapter_name,
                locator=raw_chapter.locator,
                source_id=raw_chapter.source_id,
                fetched_at=fetched_at,
            )
            chapter = Chapter(
                index=raw_chapter.index,
                title=raw_chapter.title,
                text=raw_chapter.text.strip(),
                source=source,
                raw_ref=raw_ref,
                source_sha256=digest,
                metadata=dict(raw_chapter.metadata),
            )
            chapters.append(chapter)
            md_path = chapter_dir / f"{raw_chapter.index:04d}.md"
            md_path.write_text(self._chapter_markdown(chapter), encoding="utf-8")

        metadata = dict(acquired.metadata)
        metadata.update(
            {
                "chapter_count": len(chapters),
                "schema_version": "1.1",
                "raw_assets": asset_records,
            }
        )
        book = Book(
            book_id=book_id,
            title=acquired.title,
            author=acquired.author,
            source=SourceRef(adapter=adapter_name, locator=acquired.source_locator, fetched_at=fetched_at),
            chapters=chapters,
            metadata=metadata,
        )
        self._write_json(book_dir / "metadata.json", self._metadata(book))
        self._write_json(book_dir / "manifest.json", book.to_dict())
        (export_dir / "full.md").write_text(self._book_markdown(book), encoding="utf-8")
        (export_dir / "full.txt").write_text(self._book_text(book), encoding="utf-8")
        return book_dir

    @staticmethod
    def _persist_raw(raw_dir: Path, data: bytes, extension: str, book_dir: Path) -> tuple[str, str]:
        digest = sha256_bytes(data)
        normalized_extension = extension.strip(".") or "bin"
        raw_path = raw_dir / f"{digest}.{normalized_extension}"
        if not raw_path.exists():
            raw_path.write_bytes(data)
        return str(raw_path.relative_to(book_dir)), digest

    @staticmethod
    def _write_json(path: Path, payload: dict) -> None:
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    @staticmethod
    def _metadata(book: Book) -> dict:
        return {
            "schema_version": book.metadata.get("schema_version", "1.1"),
            "book_id": book.book_id,
            "title": book.title,
            "author": book.author,
            "chapter_count": len(book.chapters),
            "source": asdict(book.source) if book.source else None,
            "adapter_metadata": {k: v for k, v in book.metadata.items() if k not in {"chapter_count", "schema_version"}},
        }

    @staticmethod
    def _chapter_markdown(chapter: Chapter) -> str:
        return f"# {chapter.title}\n\n{chapter.text.strip()}\n"

    @staticmethod
    def _book_markdown(book: Book) -> str:
        parts = [f"# {book.title}"]
        if book.author:
            parts.append(f"\n作者：{book.author}")
        current_volume: str | None = None
        has_volumes = any(bool(chapter.metadata.get("volume")) for chapter in book.chapters)
        for chapter in book.chapters:
            volume = str(chapter.metadata.get("volume") or "").strip() or None
            if has_volumes and volume != current_volume:
                current_volume = volume
                if volume:
                    parts.append(f"\n\n## {volume}")
            heading = "###" if has_volumes else "##"
            parts.append(f"\n\n{heading} {chapter.title}\n\n{chapter.text.strip()}")
        return "".join(parts).strip() + "\n"

    @staticmethod
    def _book_text(book: Book) -> str:
        parts = [book.title]
        if book.author:
            parts.append(f"作者：{book.author}")
        current_volume: str | None = None
        for chapter in book.chapters:
            volume = str(chapter.metadata.get("volume") or "").strip() or None
            if volume and volume != current_volume:
                current_volume = volume
                parts.extend(["", volume])
            parts.extend(["", chapter.title, chapter.text.strip()])
        return "\n".join(parts).strip() + "\n"
