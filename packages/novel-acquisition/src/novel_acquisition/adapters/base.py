from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


@dataclass(slots=True)
class RawAsset:
    """Book-level raw evidence that should survive normalization."""

    name: str
    raw_bytes: bytes
    raw_extension: str
    locator: str


@dataclass(slots=True)
class RawChapter:
    index: int
    title: str
    raw_bytes: bytes
    raw_extension: str
    text: str
    locator: str
    source_id: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class AdapterBook:
    title: str
    author: str | None
    source_locator: str
    chapters: list[RawChapter]
    metadata: dict[str, Any] = field(default_factory=dict)
    raw_assets: list[RawAsset] = field(default_factory=list)


class AcquisitionAdapter(ABC):
    name: str

    @abstractmethod
    def can_handle(self, source: str) -> bool:
        raise NotImplementedError

    @abstractmethod
    def acquire(self, source: str) -> AdapterBook:
        raise NotImplementedError


def path_like(source: str) -> Path:
    return Path(source).expanduser()
