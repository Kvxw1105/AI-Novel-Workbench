from .base import AcquisitionAdapter, AdapterBook, RawAsset, RawChapter
from .local import LocalPathAdapter
from .spirit import SpiritCachePathAdapter, SpiritNovelDownloaderAdapter
from .spirit_engine import SpiritEngineAdapter
from .web import GenericWebPageAdapter

__all__ = [
    "AcquisitionAdapter",
    "AdapterBook",
    "RawAsset",
    "RawChapter",
    "SpiritCachePathAdapter",
    "SpiritNovelDownloaderAdapter",
    "LocalPathAdapter",
    "GenericWebPageAdapter",
]
