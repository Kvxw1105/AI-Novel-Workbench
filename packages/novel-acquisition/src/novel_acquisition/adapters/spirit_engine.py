"""In-process acquisition adapter driving the novel-downloader engine directly.

Replaces the v0.4 subprocess runner: the engine is imported and driven here so
downloads get real progress logging, persistent workspaces (resumable caches),
and tunable concurrency. Lenient integrity mode delivers partial books instead
of refusing them.
"""

from __future__ import annotations

import asyncio
import inspect
import json
import logging
import shutil
from importlib import metadata
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from .base import AcquisitionAdapter
from .spirit import _parse_spirit_locator, load_spirit_cache

logger = logging.getLogger("novel_acquisition.spirit_engine")

_UPSTREAM_DISTS = ("novel-downloader-spiritlhl", "novel-downloader")


def upstream_version() -> str:
    for dist in _UPSTREAM_DISTS:
        try:
            return metadata.version(dist)
        except metadata.PackageNotFoundError:
            continue
    return "unknown"


def _select_chapter_ids(book_info: dict[str, Any], limit: int) -> list[str]:
    selected: list[str] = []
    for volume in book_info.get("volumes", []):
        if not isinstance(volume, dict):
            continue
        for chapter in volume.get("chapters", []):
            if not isinstance(chapter, dict):
                continue
            if chapter.get("accessible", True) is False:
                continue
            chapter_id = str(chapter.get("chapterId") or "").strip()
            if not chapter_id:
                continue
            selected.append(chapter_id)
            if limit > 0 and len(selected) >= limit:
                return selected
    return selected


def _filter_book_info(book_info: dict[str, Any], selected_ids: list[str]) -> dict[str, Any]:
    selected = set(selected_ids)
    filtered = json.loads(json.dumps(book_info))  # deep copy
    volumes_out: list[dict[str, Any]] = []
    for volume in filtered.get("volumes", []):
        if not isinstance(volume, dict):
            continue
        chapters = [
            chapter
            for chapter in volume.get("chapters", [])
            if isinstance(chapter, dict) and str(chapter.get("chapterId") or "") in selected
        ]
        if chapters:
            volume["chapters"] = chapters
            volumes_out.append(volume)
    filtered["volumes"] = volumes_out
    return filtered


class SpiritEngineAdapter(AcquisitionAdapter):
    """Acquire ``spirit://<site>/<book_id>`` by importing the engine in-process."""

    name = "spirit-novel-downloader"

    def __init__(
        self,
        *,
        request_interval: float = 0.5,
        workers: int = 8,
        max_connections: int = 16,
        timeout: float = 7200.0,
        max_chapters: int = 0,
        export_formats: list[str] | tuple[str, ...] | None = None,
        export_output_dir: Path | None = None,
        workspace: Path | None = None,
        strict: bool = False,
    ) -> None:
        self.request_interval = request_interval
        self.workers = max(1, workers)
        self.max_connections = max(1, max_connections)
        self.timeout = timeout
        self.max_chapters = max(0, max_chapters)
        self.export_formats = [str(item).lower() for item in export_formats or ()]
        self.export_output_dir = export_output_dir.resolve() if export_output_dir else None
        self.workspace = workspace.resolve() if workspace else None
        self.strict = strict

    def can_handle(self, source: str) -> bool:
        return urlparse(source).scheme == "spirit"

    # -- engine driving -------------------------------------------------

    def _client_config_kwargs(self) -> dict[str, Any]:
        from novel_downloader.schemas import ClientConfig

        desired: dict[str, Any] = {
            "request_interval": self.request_interval,
            "workers": self.workers,
            "max_connections": self.max_connections,
            "raw_data_dir": str(self._workspace / "raw_data"),
            "cache_dir": str(self._workspace / "cache"),
            "save_html": False,
        }
        if self.export_output_dir is not None:
            desired["output_dir"] = str(self.export_output_dir)
        signature = inspect.signature(ClientConfig)
        return {key: value for key, value in desired.items() if key in signature.parameters}

    async def _download(self, site: str, book_id: str) -> tuple[dict[str, list[str]], list[str]]:
        try:
            from novel_downloader.plugins import registrar
            from novel_downloader.schemas import BookConfig, ClientConfig
        except ModuleNotFoundError as exc:
            raise RuntimeError(
                "Optional Spirit adapter is unavailable. Install the upstream package in the same Python environment: pip install novel-downloader-spiritlhl"
            ) from exc

        cfg = ClientConfig(**self._client_config_kwargs())
        try:
            client = registrar.get_client(site, cfg)
        except ValueError as exc:
            raise RuntimeError(f"Unsupported Spirit site key: {site}") from exc
        book = BookConfig(book_id=book_id)
        async with client:
            if self.max_chapters > 0:
                info = await client.get_book_info(book_id)
                book_info = info if isinstance(info, dict) else getattr(info, "model_dump", lambda: info)()
                selected = _select_chapter_ids(book_info, self.max_chapters)
                if len(selected) < self.max_chapters:
                    raise RuntimeError(
                        f"Only {len(selected)} accessible chapters found; need {self.max_chapters}"
                    )
                book = BookConfig(book_id=book_id, start_id=selected[0], end_id=selected[-1])
            logger.info("engine: downloading %s/%s ...", site, book_id)
            await client.download_book(book)
            exports: dict[str, list[str]] = {}
            if self.export_formats:
                from novel_downloader.schemas import ExporterConfig

                exported = client.export_book(
                    book,
                    cfg=ExporterConfig(append_timestamp=False),
                    formats=list(self.export_formats),
                )
                for format_name, paths in exported.items():
                    exports[str(format_name)] = [
                        str(Path(path).resolve()) for path in paths if Path(path).resolve().exists()
                    ]
        raw_book_dir = self._workspace / "raw_data" / site / book_id
        if self.max_chapters > 0:
            self._sample_book_info(raw_book_dir, selected)
        return exports, selected if self.max_chapters > 0 else []

    def _sample_book_info(self, raw_book_dir: Path, selected: list[str]) -> None:
        """Rewrite book_info.raw.json to the sampled plan so normalization matches."""
        info_path = raw_book_dir / "book_info.raw.json"
        if not info_path.is_file():
            raise RuntimeError(f"Upstream metadata missing after download: {info_path}")
        full_path = raw_book_dir / "book_info.full.raw.json"
        if not full_path.exists():
            shutil.copyfile(info_path, full_path)
        full_info = json.loads(full_path.read_text(encoding="utf-8"))
        info_path.write_text(
            json.dumps(_filter_book_info(full_info, selected), ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )

    # -- AcquisitionAdapter ---------------------------------------------

    def acquire(self, source: str) -> Any:
        site, book_id = _parse_spirit_locator(source)
        if self.workspace is not None:
            self._workspace = self.workspace
        else:
            import tempfile

            self._tmp = tempfile.TemporaryDirectory(prefix="novel-acq-engine-")
            self._workspace = Path(self._tmp.name)

        try:
            exports, _selected = asyncio.run(
                asyncio.wait_for(self._download(site, book_id), timeout=self.timeout)
            )
            self._last_exports = exports
        except asyncio.TimeoutError as exc:
            raise RuntimeError(f"Engine download timed out for {source}") from exc
        except ValueError as exc:
            message = str(exc)
            if message.startswith("Unsupported site:"):
                raise RuntimeError(f"Unsupported Spirit site key: {site}") from exc
            raise RuntimeError(message) from exc
        except ModuleNotFoundError as exc:
            raise RuntimeError(
                "Optional Spirit adapter is unavailable. Install the upstream package in the same Python environment: pip install novel-downloader-spiritlhl"
            ) from exc

        raw_book_dir = self._workspace / "raw_data" / site / book_id
        book = load_spirit_cache(
            raw_book_dir,
            source_locator=source,
            site=site,
            book_id=book_id,
            strict=self.strict,
        )
        book.metadata["upstream"] = "novel-downloader-engine"
        book.metadata["upstream_version"] = upstream_version()
        book.metadata["upstream_exports"] = exports
        return book
