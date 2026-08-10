from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class Chapter:
    id: str
    project_id: str
    number: int
    title: str
    canon_text: str
    revision: int
    created_at: str
    updated_at: str


@dataclass(frozen=True)
class Project:
    id: str
    title: str
    premise: str
    genre: str
    created_at: str
    updated_at: str
    chapters: tuple[Chapter, ...]


@dataclass(frozen=True)
class Candidate:
    id: str
    chapter_id: str
    instruction: str
    content: str
    source_revision: int
    status: str
    created_at: str
    accepted_at: str | None


@dataclass(frozen=True)
class Commit:
    id: str
    chapter_id: str
    candidate_id: str
    chapter_revision: int
    rollback_text: str
    committed_text: str
    created_at: str


@dataclass(frozen=True)
class NarrativeStateSnapshot:
    id: str
    project_id: str
    chapter_id: str
    chapter_revision: int
    state: dict[str, Any]
    created_at: str


@dataclass(frozen=True)
class AcceptResult:
    chapter: Chapter
    candidate: Candidate
    commit: Commit
    state_snapshot: NarrativeStateSnapshot

