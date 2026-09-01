"""Adapter that archives single-file ebooks (EPUB/PDF/MOBI/AZW/DJVU/TXT).

These are binary or opaque formats, so the chapter model does not apply: the
file itself becomes the content-addressed RawAsset and the canonical entry
carries format metadata. Sources: local paths, Gutenberg (``gb://<id>``), and
Libgen (``libgen://<mirror>/<md5>``).
"""

from __future__ import annotations

from pathlib import Path
from urllib.parse import urlparse

from .base import AcquisitionAdapter, AdapterBook, RawAsset, path_like
from ..ebook import (
    EbookCandidate,
    GutenbergSource,
    LibgenSource,
    get_ebook_source,
    parse_ebook_locator,
)

EBOOK_EXTS = {
    ".epub",
    ".pdf",
    ".mobi",
    ".azw",
    ".azw3",
    ".djvu",
    ".fb2",
    ".lit",
    ".chm",
    ".txt",
    ".md",
}

_GUTENBERG_DEFAULT_FORMATS = {"gb": "epub", "gutenberg": "epub"}


class EbookFileAdapter(AcquisitionAdapter):
    """Archive one ebook file into the canonical store with format metadata."""

    name = "ebook-file"

    def __init__(self, *, format_name: str = "") -> None:
        self.format_name = format_name.strip().lower()

    def can_handle(self, source: str) -> bool:
        if urlparse(source).scheme in {"gb", "gutenberg", "libgen"}:
            return True
        path = path_like(source)
        return path.is_file() and path.suffix.lower() in EBOOK_EXTS

    def acquire(self, source: str) -> AdapterBook:
        kind, key, extra = parse_ebook_locator(source)
        if kind == "file":
            return self._acquire_file(key)
        source_obj = get_ebook_source(kind)
        candidate = self._resolve_candidate(source_obj, kind, key, extra)
        requested_format = self.format_name or self._default_format(kind)
        data, content_type = source_obj.download(candidate, format_name=requested_format)
        if data[:5] == b"\xef\xbb\xbf<!DOC" or b"<!DOCTYPE" in data[:200] or data[:1] == b"<":
            raise RuntimeError(
                f"Ebook download for {kind}/{key} returned an HTML page instead of a file "
                f"({len(data)} bytes). The mirror requires an interactive session or the source "
                "is blocking automated downloads; use --source gutenberg or an accessible libgen mirror."
            )
        extension = self._detect_extension(candidate, requested_format, data)
        title = candidate.title or f"{kind}-{key}"
        return AdapterBook(
            title=title,
            author=candidate.author or None,
            source_locator=source,
            chapters=[],
            metadata={
                "upstream": kind,
                "ebook_format": extension,
                "ebook_source_id": key,
                "ebook_size_bytes": len(data),
            },
            raw_assets=[
                RawAsset(
                    name="ebook-file",
                    raw_bytes=data,
                    raw_extension=extension,
                    locator=source,
                )
            ],
        )

    @staticmethod
    def _detect_extension(candidate: EbookCandidate, requested: str, data: bytes) -> str:
        if data[:4] == b"PK\x03\x04":
            return "epub"
        if data[:4] == b"%PDF":
            return "pdf"
        if requested in {"epub", "pdf", "mobi", "txt", "azw", "djvu"}:
            return requested
        return (candidate.formats[0] if candidate.formats else "bin")

    @staticmethod
    def _default_format(kind: str) -> str:
        return _GUTENBERG_DEFAULT_FORMATS.get(kind, "epub")

    @staticmethod
    def _resolve_candidate(
        source_obj: object,
        kind: str,
        key: str,
        extra: dict[str, str],
    ) -> EbookCandidate:
        if isinstance(source_obj, GutenbergSource):
            return EbookCandidate(
                source=kind,
                source_id=key,
                title="",
                formats=["epub", "txt"],
                url=f"https://www.gutenberg.org/ebooks/{key}",
                locator=f"gb://{key}",
            )
        if isinstance(source_obj, LibgenSource):
            mirror = extra.get("mirror") or ""
            if mirror and not mirror.startswith(("http://", "https://")):
                mirror = "https://" + mirror
            return EbookCandidate(
                source=kind,
                source_id=key,
                title="",
                formats=["epub", "pdf", "mobi", "txt"],
                mirror=mirror,
                url=f"https://{mirror}/book/index.php?md5={key}" if mirror else "",
                locator=f"libgen://{mirror}/{key}",
            )
        raise NotImplementedError(f"Unhandled ebook source: {kind}")

    @staticmethod
    def _acquire_file(path_text: str) -> AdapterBook:
        path = path_like(path_text).resolve()
        if not path.is_file():
            raise ValueError(f"Ebook file not found: {path}")
        data = path.read_bytes()
        return AdapterBook(
            title=path.stem,
            author=None,
            source_locator=str(path),
            chapters=[],
            metadata={
                "upstream": "local-file",
                "ebook_format": path.suffix.lower().lstrip(".") or "bin",
                "ebook_source_id": path.name,
                "ebook_size_bytes": len(data),
            },
            raw_assets=[
                RawAsset(
                    name="ebook-file",
                    raw_bytes=data,
                    raw_extension=path.suffix.lower().lstrip(".") or "bin",
                    locator=str(path),
                )
            ],
        )