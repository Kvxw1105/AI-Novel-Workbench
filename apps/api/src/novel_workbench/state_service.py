from __future__ import annotations

import re
from typing import Any

from .models import AppliedState, Chapter, StateAcceptResult, StateCandidate
from .repository import NovelRepository

DEFAULT_CHARACTER_REGISTRY = ("沈砚", "林见鹿", "周循")

WORLD_FACT_MARKERS = (
    "世界", "规则", "大陆", "帝国", "王朝", "门派", "家族", "城市", "港口",
    "科技", "能力", "灵力", "血脉", "禁忌", "传说", "据说",
)
PLOT_THREAD_MARKERS = (
    "线索", "调查", "追查", "寻找", "目标", "任务", "计划", "约定", "秘密",
    "疑点", "谜团", "失踪", "威胁", "坐标", "尚未", "还没有", "未知",
)
FORESHADOW_MARKERS = (
    "预感", "似乎", "隐约", "仿佛", "暗示", "总有一天", "终将", "即将",
    "留下", "记住", "伏笔", "征兆",
)

MAX_WORLD_FACTS = 12
MAX_PLOT_THREADS = 10
MAX_FORESHADOWS = 6
MAX_KNOWLEDGE_CHARS = 120
PREV_CHAPTER_EXCERPT_CHARS = 4000
STATE_CONTEXT_CHARS = 6000


class StateCandidateStateError(RuntimeError):
    def __init__(self, candidate_id: str, status: str) -> None:
        self.candidate_id = candidate_id
        self.status = status
        super().__init__(
            f"state candidate {candidate_id} is already {status}; only "
            "pending candidates can be accepted or rejected"
        )


class StaleStateCandidateError(RuntimeError):
    """The candidate's canonical dependency fingerprint no longer matches the
    project's current Canon (an earlier chapter was edited after generation);
    applying it would bake inherited state on top of changed canon."""

    def __init__(self, candidate_id: str) -> None:
        self.candidate_id = candidate_id
        super().__init__(
            f"state candidate {candidate_id} is stale: its source Canon "
            "chapters were edited since it was generated"
        )


_SENTENCE_SPLIT_RE = re.compile(r"([。！？；!?;.]+|\n+)")
_WS_RE = re.compile(r"\s+")


def _split_sentences(text: str) -> list[str]:
    """Split text into sentences, keeping the trailing delimiter attached."""
    parts = _SENTENCE_SPLIT_RE.split(text)
    sentences = [
        parts[i] + (parts[i + 1] if i + 1 < len(parts) else "")
        for i in range(0, len(parts), 2)
    ]
    return [sentence for sentence in sentences if sentence]


def _compact(text: str) -> str:
    """Remove all whitespace (existing ``BasicNarrativeStateExtractor`` idiom)."""
    return _WS_RE.sub("", text)


def _dedupe(values: list[str]) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for value in values:
        if value and value not in seen:
            seen.add(value)
            result.append(value)
    return result


def _merge_capped(previous: list[str], current: list[str], cap: int) -> list[str]:
    """Merge previous-then-current marker sentences, dedupe, and cap.

    Stable order keeps the older（前章）material before this chapter's, and
    duplicates are dropped while preserving first occurrence.
    """
    return _dedupe(list(previous) + current)[:cap]


class StructuredNarrativeStateExtractor:
    """Deterministic, rule-based narrative-state extraction.

    The same canon always yields the same structured state: no randomness and
    no model call. Sentences are split on ``。！？；!?;.`` and newlines;
    character knowledge comes from the sentence where the name last appears;
    marker hits feed the world-fact / plot-thread / foreshadow lists, merged
    with (and de-duplicated against) the previous state.
    """

    def extract(
        self,
        *,
        canon: str,
        previous_state: dict[str, Any] | None,
        character_names: tuple[str, ...] | None,
    ) -> dict[str, Any]:
        previous_state = previous_state or {}
        registry = tuple(dict.fromkeys(character_names or ()))
        if not registry:
            registry = DEFAULT_CHARACTER_REGISTRY

        previous = {
            key: list(previous_state.get(key, []) or [])
            for key in ("world_facts", "plot_threads", "foreshadows")
        }

        if not canon.strip():
            return {
                "characters": [
                    {"name": name, "knowledge": self._inherit_knowledge(
                        previous_state, name
                    )}
                    for name in registry
                ],
                "world_facts": [],
                "plot_threads": [],
                "foreshadows": [],
            }

        sentences = _split_sentences(canon)

        characters = []
        for name in registry:
            last_sentence = ""
            for sentence in sentences:
                if name in sentence:
                    last_sentence = sentence
            if last_sentence:
                knowledge = _compact(last_sentence)[:MAX_KNOWLEDGE_CHARS]
            else:
                knowledge = self._inherit_knowledge(previous_state, name)
            characters.append({"name": name, "knowledge": knowledge})

        world_facts = _merge_capped(
            previous["world_facts"],
            [
                _compact(sentence).strip("。")
                for sentence in sentences
                if any(marker in sentence for marker in WORLD_FACT_MARKERS)
            ],
            MAX_WORLD_FACTS,
        )
        plot_threads = _merge_capped(
            previous["plot_threads"],
            [
                _compact(sentence).strip("。")
                for sentence in sentences
                if any(marker in sentence for marker in PLOT_THREAD_MARKERS)
            ],
            MAX_PLOT_THREADS,
        )
        foreshadows = _merge_capped(
            previous["foreshadows"],
            [
                _compact(sentence).strip("。")
                for sentence in sentences
                if any(marker in sentence for marker in FORESHADOW_MARKERS)
            ],
            MAX_FORESHADOWS,
        )

        return {
            "characters": characters,
            "world_facts": world_facts,
            "plot_threads": plot_threads,
            "foreshadows": foreshadows,
        }

    @staticmethod
    def _inherit_knowledge(previous_state: dict[str, Any], name: str) -> str:
        for character in previous_state.get("characters", []) or []:
            if character.get("name") == name:
                return character.get("knowledge", "") or ""
        return ""


class StateService:
    def __init__(
        self, repository: NovelRepository, *, extractor: Any | None = None
    ) -> None:
        self.repository = repository
        self.extractor = extractor or StructuredNarrativeStateExtractor()

    def _extract_state(self, *, project_id: str, chapter: Chapter) -> dict[str, Any]:
        applied = self.repository.get_applied_state(project_id)
        previous_state = applied.state if applied is not None else None
        blueprint = self.repository.get_applied_blueprint(project_id)
        character_names = (
            tuple(character.name for character in blueprint.characters)
            if blueprint is not None
            else None
        )
        return self.extractor.extract(
            canon=chapter.canon_text,
            previous_state=previous_state,
            character_names=character_names,
        )

    def generate_candidate_after_accept(
        self, *, chapter: Chapter, commit_id: str
    ) -> StateCandidate | None:
        """Best-effort state candidate right after a chapter accept.

        Never raises: any internal failure is swallowed and ``None`` is
        returned so a state-derivation hiccup can never roll back (or fail
        to return from) an already-committed chapter accept.
        """
        try:
            state = self._extract_state(project_id=chapter.project_id, chapter=chapter)
            return self.repository.create_state_candidate(
                project_id=chapter.project_id,
                chapter_id=chapter.id,
                chapter_revision=chapter.revision,
                source_commit_id=commit_id,
                state=state,
            )
        except Exception:  # noqa: BLE001 - best-effort by design
            return None

    def generate_candidate_for_chapter(self, chapter_id: str) -> StateCandidate:
        chapter = self.repository.get_chapter(chapter_id)
        commit = self.repository.get_latest_commit(chapter_id)
        source_commit_id = (
            commit.id
            if commit is not None and commit.chapter_revision == chapter.revision
            else None
        )
        state = self._extract_state(project_id=chapter.project_id, chapter=chapter)
        return self.repository.create_state_candidate(
            project_id=chapter.project_id,
            chapter_id=chapter.id,
            chapter_revision=chapter.revision,
            source_commit_id=source_commit_id,
            state=state,
        )

    def list_state_candidates(
        self, project_id: str
    ) -> tuple[StateCandidate, ...]:
        return self.repository.list_state_candidates(project_id)

    def reject_state_candidate(self, candidate_id: str) -> StateCandidate:
        return self.repository.reject_state_candidate(candidate_id)

    def accept_state_candidate(self, candidate_id: str) -> StateAcceptResult:
        return self.repository.accept_state_candidate(candidate_id)

    def get_applied_state(self, project_id: str) -> AppliedState | None:
        return self.repository.get_applied_state(project_id)

    def _state_is_stale(self, applied: AppliedState) -> bool:
        """True when the applied state no longer matches its Canon dependency.

        The comparison uses the stored canonical fingerprint (every chapter
        revision up to and including the source chapter). Editing any earlier
        chapter therefore makes the state stale — the extracted facts inherited
        from it are no longer the current truth. Applied states without a
        fingerprint (legacy rows) are conservatively treated as stale.
        """
        if applied.canon_fingerprint is None:
            return True
        project = self.repository.get_project(applied.project_id)
        if project is None:
            return True
        current = {chapter.id: chapter.revision for chapter in project.chapters}
        return any(
            current.get(chapter_id) != revision
            for chapter_id, revision in applied.canon_fingerprint
        )

    def applied_state_is_stale(self, applied: AppliedState) -> bool:
        """Public read-side staleness check used by the API layer."""
        return self._state_is_stale(applied)

    def _render_narrative_state(self, applied: AppliedState) -> str:
        source_chapter = self.repository.get_chapter(applied.source_chapter_id)
        state = applied.state or {}
        parts: list[str] = []
        characters = [
            {
                "name": character.get("name", ""),
                "knowledge": character.get("knowledge", ""),
            }
            for character in state.get("characters", []) or []
            if character.get("name")
        ]
        if characters:
            parts.append(
                "角色：" + "；".join(
                    f"{character['name']}：{character['knowledge']}"
                    for character in characters
                )
            )
        world_facts = state.get("world_facts", []) or []
        if world_facts:
            parts.append("世界事实：" + "；".join(world_facts))
        plot_threads = state.get("plot_threads", []) or []
        if plot_threads:
            parts.append("情节线：" + "；".join(plot_threads))
        foreshadows = state.get("foreshadows", []) or []
        if foreshadows:
            parts.append("伏笔：" + "；".join(foreshadows))
        rendered = (
            f"【叙事状态】v{applied.version}"
            f"（基于第{source_chapter.number}章 r{applied.source_chapter_revision}）："
            + "；".join(parts)
        )
        if len(rendered) > STATE_CONTEXT_CHARS:
            rendered = rendered[:STATE_CONTEXT_CHARS] + "…"
        return rendered

    def build_continuity_context(self, *, chapter: Chapter) -> str:
        """Assemble the narrative-state and previous-chapter context segments.

        Returns ``''`` when there is nothing to inject. The【叙事状态】segment
        is only rendered when an applied state exists and is not stale —
        stale state is never injected as if it were current — and the
        【前章摘要】segment only when the preceding chapter has canon text.
        """
        segments: list[str] = []
        applied = self.repository.get_applied_state(chapter.project_id)
        if applied is not None and not self._state_is_stale(applied):
            segments.append(self._render_narrative_state(applied))
        previous = self.repository.get_previous_chapter(chapter.id)
        if previous is not None and previous.canon_text:
            excerpt = previous.canon_text[-PREV_CHAPTER_EXCERPT_CHARS:]
            prefix = "…" if len(previous.canon_text) > PREV_CHAPTER_EXCERPT_CHARS else ""
            segments.append(f"【前章摘要】第{previous.number}章：{prefix}{excerpt}")
        return "\n".join(segments)