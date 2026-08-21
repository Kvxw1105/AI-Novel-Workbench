from __future__ import annotations

import re
from typing import Protocol

from .models import AcceptResult, Candidate, Chapter
from .repository import NovelRepository, StaleRevisionError


class ModelAdapter(Protocol):
    def generate(self, *, chapter: Chapter, instruction: str) -> str: ...


class StateExtractor(Protocol):
    def extract(self, *, chapter: Chapter, candidate: Candidate) -> dict[str, object]: ...


class DeterministicModelAdapter:
    provider_name = "deterministic-local"

    def generate(self, *, chapter: Chapter, instruction: str) -> str:
        lead = "\n\n" if chapter.canon_text else ""
        return (
            f"{lead}【AI 续写 · {instruction}】\n"
            "雾里的广播再次响起，短促的杂音之后，有人准确叫出了他的名字。"
            "沈砚没有回头，只把那串陌生坐标记进了腕表。"
        )


class BasicNarrativeStateExtractor:
    def extract(self, *, chapter: Chapter, candidate: Candidate) -> dict[str, object]:
        active_characters = [
            name for name in ("沈砚", "林见鹿", "周循") if name in candidate.content
        ]
        fact = re.sub(r"\s+", "", candidate.content).strip("。")[:42]
        return {
            "chapter_revision": chapter.revision + 1,
            "word_count": len(re.sub(r"\s+", "", candidate.content)),
            "active_characters": active_characters,
            "introduced_facts": [fact] if fact else [],
        }


class StaleCandidateError(RuntimeError):
    def __init__(self, candidate_revision: int, chapter_revision: int) -> None:
        self.candidate_revision = candidate_revision
        self.chapter_revision = chapter_revision
        super().__init__(
            f"candidate revision {candidate_revision} is stale; chapter is {chapter_revision}"
        )


class CreationService:
    def __init__(
        self,
        repository: NovelRepository,
        model_adapter: ModelAdapter,
        *,
        state_extractor: StateExtractor | None = None,
    ) -> None:
        self.repository = repository
        self.model_adapter = model_adapter
        self.state_extractor = state_extractor or BasicNarrativeStateExtractor()

    def generate_candidate(self, chapter_id: str, instruction: str) -> Candidate:
        chapter = self.repository.get_chapter(chapter_id)
        continuation = self.model_adapter.generate(
            chapter=chapter, instruction=instruction
        )
        proposed_canon = f"{chapter.canon_text}{continuation}"
        return self.repository.create_candidate(
            chapter_id=chapter.id,
            instruction=instruction,
            content=proposed_canon,
            source_revision=chapter.revision,
        )

    def accept_candidate(self, candidate_id: str) -> AcceptResult:
        candidate = self.repository.get_candidate(candidate_id)
        chapter = self.repository.get_chapter(candidate.chapter_id)
        if chapter.revision != candidate.source_revision:
            raise StaleCandidateError(candidate.source_revision, chapter.revision)
        state = self.state_extractor.extract(chapter=chapter, candidate=candidate)
        try:
            return self.repository.accept_candidate(
                candidate.id,
                expected_chapter_revision=candidate.source_revision,
                state=state,
            )
        except StaleRevisionError as error:
            raise StaleCandidateError(
                error.expected_revision, error.actual_revision
            ) from error
