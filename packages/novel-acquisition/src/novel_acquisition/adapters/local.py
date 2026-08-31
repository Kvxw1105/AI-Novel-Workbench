from __future__ import annotations

from pathlib import Path

from .base import AcquisitionAdapter, AdapterBook, RawChapter, path_like
from .html_tools import extract_html, strip_title_prefix

_TEXT_EXTS = {".txt", ".md", ".markdown"}
_HTML_EXTS = {".html", ".htm"}
_SUPPORTED = _TEXT_EXTS | _HTML_EXTS


class LocalPathAdapter(AcquisitionAdapter):
    name = "local-path"

    def can_handle(self, source: str) -> bool:
        return path_like(source).exists()

    def acquire(self, source: str) -> AdapterBook:
        path = path_like(source).resolve()
        files = self._collect(path)
        if not files:
            raise ValueError(f"No supported source files found under: {path}")

        chapters: list[RawChapter] = []
        for index, file_path in enumerate(files, start=1):
            raw = file_path.read_bytes()
            if file_path.suffix.lower() in _HTML_EXTS:
                title, text = extract_html(raw, file_path.stem)
                text = strip_title_prefix(text, title)
            else:
                text = raw.decode("utf-8", errors="replace").strip()
                title = self._title_from_text(text, file_path.stem)
                text = strip_title_prefix(text, title)
            chapters.append(
                RawChapter(
                    index=index,
                    title=title,
                    raw_bytes=raw,
                    raw_extension=file_path.suffix.lower().lstrip(".") or "bin",
                    text=text,
                    locator=str(file_path),
                )
            )

        book_title = path.name if path.is_dir() else chapters[0].title
        return AdapterBook(
            title=book_title,
            author=None,
            source_locator=str(path),
            chapters=chapters,
        )

    @staticmethod
    def _collect(path: Path) -> list[Path]:
        if path.is_file():
            return [path] if path.suffix.lower() in _SUPPORTED else []
        return sorted(
            (item for item in path.iterdir() if item.is_file() and item.suffix.lower() in _SUPPORTED),
            key=lambda p: p.name.lower(),
        )

    @staticmethod
    def _title_from_text(text: str, fallback: str) -> str:
        first = next((line.strip() for line in text.splitlines() if line.strip()), "")
        if first.startswith("#"):
            first = first.lstrip("#").strip()
        return first[:120] or fallback
