from .base import AcquisitionAdapter, AdapterBook, RawAsset, RawChapter
from .ebook_file import EbookFileAdapter
from .local import LocalPathAdapter
from .mirror import MirrorWebAdapter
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
    "SpiritEngineAdapter",
    "MirrorWebAdapter",
    "EbookFileAdapter",
    "LocalPathAdapter",
    "GenericWebPageAdapter",
]
