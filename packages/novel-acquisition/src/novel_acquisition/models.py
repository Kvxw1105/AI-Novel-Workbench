from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any


@dataclass(frozen=True, slots=True)
class SourceRef:
    adapter: str
    locator: str
    source_id: str | None = None
    fetched_at: str | None = None


@dataclass(slots=True)
class Chapter:
    index: int
    title: str
    text: str
    source: SourceRef
    raw_ref: str
    source_sha256: str
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(slots=True)
class Book:
    book_id: str
    title: str
    author: str | None = None
    source: SourceRef | None = None
    chapters: list[Chapter] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)
