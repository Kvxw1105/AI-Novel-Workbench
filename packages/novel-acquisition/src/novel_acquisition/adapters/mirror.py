"""Product adapter for the mirror-site framework: ``mirror://<site>/<book_path>``."""

from __future__ import annotations

from pathlib import Path
from urllib.parse import urlparse

from .base import AcquisitionAdapter, AdapterBook
from ..mirror import MIRROR_SITES, MirrorSite, fetch_book, load_mirror_raw


class MirrorWebAdapter(AcquisitionAdapter):
    """Acquire public mirror books through the config-driven mirror framework.

    The raw chapter cache lives under ``raw_root/<site>-<book_path>`` so a
    repeated or update acquisition resumes instead of re-downloading.
    """

    name = "mirror-web"

    def __init__(
        self,
        *,
        raw_root: Path | None = None,
        workers: int = 10,
        max_chapters: int = 0,
        title: str = "",
        author: str = "",
    ) -> None:
        self.raw_root = raw_root.resolve() if raw_root else None
        self.workers = max(1, workers)
        self.max_chapters = max(0, max_chapters)
        self.title = title
        self.author = author

    def can_handle(self, source: str) -> bool:
        return urlparse(source).scheme == "mirror"

    def acquire(self, source: str) -> AdapterBook:
        site_key, book_path = self._parse(source)
        site = MIRROR_SITES[site_key]
        raw_root = self.raw_root if self.raw_root is not None else Path("mirror-raw").resolve()
        raw_dir = raw_root / f"{site.key}-{book_path.strip('/').replace('/', '-')}"
        fetch_book(
            site,
            book_path,
            raw_dir,
            workers=self.workers,
            max_chapters=self.max_chapters,
        )
        return load_mirror_raw(
            raw_dir,
            source_locator=source,
            site=site,
            book_path=book_path,
            title=self.title,
            author=self.author,
        )

    @staticmethod
    def _parse(source: str) -> tuple[str, str]:
        parsed = urlparse(source)
        if parsed.scheme != "mirror":
            raise ValueError(f"Expected mirror:// locator, got: {source}")
        site_key = parsed.netloc.strip()
        if site_key not in MIRROR_SITES:
            raise ValueError(f"Unknown mirror site: {site_key}")
        raw_book_path = "/" + parsed.path.strip("/")
        return site_key, MIRROR_SITES[site_key].normalize_book_path(raw_book_path)
