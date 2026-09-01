from __future__ import annotations

from pathlib import Path

from .adapters import (
    AcquisitionAdapter,
    EbookFileAdapter,
    GenericWebPageAdapter,
    LocalPathAdapter,
    MirrorWebAdapter,
    SpiritCachePathAdapter,
    SpiritNovelDownloaderAdapter,
)
from .storage import BookStore


class AcquisitionService:
    def __init__(self, output_root: Path, adapters: list[AcquisitionAdapter] | None = None) -> None:
        self.output_root = output_root
        self.adapters = adapters if adapters is not None else [
            SpiritCachePathAdapter(),
            EbookFileAdapter(),
            LocalPathAdapter(),
            SpiritNovelDownloaderAdapter(strict=False),
            MirrorWebAdapter(raw_root=output_root / "mirror-raw"),
            GenericWebPageAdapter(),
        ]
        self.store = BookStore(output_root)

    def ingest(self, source: str) -> Path:
        for adapter in self.adapters:
            if adapter.can_handle(source):
                acquired = adapter.acquire(source)
                return self.store.persist(adapter.name, acquired)
        raise ValueError(f"No adapter can handle source: {source}")
