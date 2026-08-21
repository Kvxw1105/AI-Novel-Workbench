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


@dataclass(frozen=True)
class CandidateContext:
    """Per-candidate record of the batch it was generated in.

    ``run_id`` is the unique id of the generation request (one per batch,
    never reused across requests — even identical ones). ``batch_fingerprint``
    is the content-addressed audit fingerprint (chapter + revision +
    instruction + provider + count), which identical requests legitimately
    share; it must never be used as a batch identity.
    """

    candidate_id: str
    run_id: str
    batch_fingerprint: str
    index_in_batch: int
    requested_count: int
    provider_name: str
    calls_made: int
    instruction: str
    created_at: str


@dataclass(frozen=True)
class CandidateMetrics:
    """Persisted mechanical evaluation outcome for one candidate."""

    candidate_id: str
    evaluator_version: str
    dimensions_json: str
    issues_json: str
    overall_score: float
    is_heuristic: bool
    disclaimer: str
    sampled: bool
    sampled_input_chars: int
    evaluated_at: str


@dataclass(frozen=True)
class BatchGenerationResult:
    """Outcome of a multi-candidate generation batch.

    ``batch_id`` is the unique run id of the request (persisted per candidate
    as ``CandidateContext.run_id``); ``batch_fingerprint`` is the
    content-addressed audit fingerprint and is not unique per request.
    """

    chapter: Chapter
    batch_id: str
    source_revision: int
    requested_count: int
    calls_made: int
    provider_name: str
    batch_fingerprint: str
    candidates: tuple[tuple[Candidate, CandidateContext, CandidateMetrics | None], ...]
    warnings: tuple[str, ...]


@dataclass(frozen=True)
class CandidateListItem:
    """A candidate with its optional batch context and evaluation metrics."""

    candidate: Candidate
    context: CandidateContext | None
    metrics: CandidateMetrics | None

