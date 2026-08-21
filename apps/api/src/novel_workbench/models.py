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
    state_candidate: StateCandidate | None = None


@dataclass(frozen=True)
class BlueprintCharacter:
    name: str
    role: str
    summary: str


@dataclass(frozen=True)
class BlueprintChapterPlan:
    number: int
    title: str
    summary: str


@dataclass(frozen=True)
class BlueprintCandidate:
    id: str
    project_id: str
    premise: str
    characters: tuple[BlueprintCharacter, ...]
    world_rules: tuple[str, ...]
    chapter_plans: tuple[BlueprintChapterPlan, ...]
    source_text: str
    source_format: str
    status: str
    created_at: str
    accepted_at: str | None


@dataclass(frozen=True)
class Blueprint:
    id: str
    project_id: str
    revision: int
    premise: str
    characters: tuple[BlueprintCharacter, ...]
    world_rules: tuple[str, ...]
    chapter_plans: tuple[BlueprintChapterPlan, ...]
    source_text: str
    source_format: str
    candidate_id: str
    created_at: str
    updated_at: str


@dataclass(frozen=True)
class BlueprintAcceptResult:
    blueprint: Blueprint
    candidate: BlueprintCandidate


@dataclass(frozen=True)
class StateCandidate:
    id: str
    project_id: str
    chapter_id: str
    chapter_revision: int
    source_commit_id: str | None
    state: dict[str, Any]
    status: str
    created_at: str
    accepted_at: str | None
    # Stable fingerprint of every Canon chapter revision up to (and including)
    # the source chapter — the full dependency the extracted state was derived
    # from. ``None`` marks a legacy row that predates fingerprinting and must
    # never be treated as fresh.
    canon_fingerprint: tuple[tuple[str, int], ...] | None = None


@dataclass(frozen=True)
class AppliedState:
    id: str
    project_id: str
    version: int
    state: dict[str, Any]
    source_candidate_id: str
    source_chapter_id: str
    source_chapter_revision: int
    source_commit_id: str | None
    created_at: str
    updated_at: str
    canon_fingerprint: tuple[tuple[str, int], ...] | None = None


@dataclass(frozen=True)
class StateAcceptResult:
    applied_state: AppliedState
    candidate: StateCandidate

