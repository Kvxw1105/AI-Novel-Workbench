from __future__ import annotations

import collections.abc
import hashlib
import json
import os
import re
import time
from dataclasses import asdict, replace
from typing import Any, Protocol
from uuid import uuid4

from pydantic import ValidationError

from . import adapters
from .evaluation import CandidateEvaluator
from .models import (
    AcceptResult,
    BatchGenerationResult,
    Blueprint,
    BlueprintAcceptResult,
    BlueprintCandidate,
    BlueprintChapterPlan,
    BlueprintCharacter,
    Candidate,
    CandidateContext,
    CandidateMetrics,
    Chapter,
)
from .repository import NovelRepository, RepositoryNotFoundError, StaleRevisionError
from .schemas import NormalizedBlueprint


class ModelAdapter(Protocol):
    def generate(self, *, chapter: Chapter, instruction: str) -> str: ...

    def stream_generate(
        self, *, chapter: Chapter, instruction: str
    ) -> collections.abc.Iterator[str]: ...

    def normalize_outline(self, *, source_text: str, source_format: str) -> str: ...


class StateExtractor(Protocol):
    def extract(self, *, chapter: Chapter, candidate: Candidate) -> dict[str, object]: ...


# ---------------------------------------------------------------------------
# Deterministic outline parsing
# ---------------------------------------------------------------------------
#
# ``DeterministicModelAdapter.normalize_outline`` is a pure, deterministic
# parser: the same input text always yields the same JSON (no randomness, no
# model call). It powers the default local provider and keeps tests stable.

_CN_DIGITS = {"一": 1, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}
_CN_UNITS = {"十": 10, "百": 100}

_PREMISE_RE = re.compile(r"^\s*(?:前提|简介|Premise)\s*[:：]\s*(.*?)\s*$")
_KIND_RE = re.compile(r"角色|人物|Character")
_RULE_RE = re.compile(r"规则|设定|Rule|World")
_BULLET_RE = re.compile(r"^\s*[-*]\s*(.*)$")
_CHAPTER_PLAN_RE = re.compile(
    r"^\s*#{0,6}\s*"
    r"(?:第\s*(?P<cn>[一二三四五六七八九十百]+)\s*章"
    r"|第\s*(?P<num>\d+)\s*章"
    r"|Chapter\s+(?P<cap>\d+))"
    r"\s*[:：]?\s*(?P<title>.*?)\s*$"
)


def _cn_to_int(text: str) -> int | None:
    """Convert a Chinese numeral up to 百 (100) into an int.

    Returns ``None`` when the text is not a well-formed numeral, so callers
    can fall back to the chapter's ordinal position.
    """
    if not text:
        return None
    total = 0
    current = 0
    for char in text:
        if char in _CN_DIGITS:
            current = _CN_DIGITS[char]
        elif char in _CN_UNITS:
            unit = _CN_UNITS[char]
            if current == 0:
                current = 1
            total += current * unit
            current = 0
        else:
            return None
    return total + current


def _parse_outline(source_text: str) -> dict[str, Any]:
    lines = source_text.splitlines()
    premise = ""
    premise_found = False
    for line in lines:
        premise_match = _PREMISE_RE.match(line)
        if premise_match:
            premise = premise_match.group(1)
            premise_found = True
            break
    if not premise_found:
        for line in lines:
            stripped = line.strip()
            if stripped:
                premise = stripped
                break

    characters: list[dict[str, str]] = []
    world_rules: list[str] = []
    chapter_plans: list[dict[str, Any]] = []
    ordinal = 0  # ordinal of each matched chapter line, for number fallback

    for line in lines:

        bullet_match = _BULLET_RE.match(line)
        if bullet_match:
            content = bullet_match.group(1).strip()
            if _KIND_RE.search(content):
                parts = re.split(r"[：:]", content)
                characters.append(
                    {
                        "name": parts[1].strip() if len(parts) > 1 else "",
                        "role": parts[2].strip() if len(parts) > 2 else "",
                        "summary": "：".join(part.strip() for part in parts[3:]),
                    }
                )
            elif _RULE_RE.search(content):
                world_rules.append(content)

        chapter_match = _CHAPTER_PLAN_RE.match(line)
        if chapter_match:
            ordinal += 1
            cn = chapter_match.group("cn")
            if cn is not None:
                number = _cn_to_int(cn)
            else:
                number = int(chapter_match.group("num") or chapter_match.group("cap"))
            if number is None:
                number = ordinal
            chapter_plans.append(
                {
                    "number": number,
                    "title": chapter_match.group("title"),
                    "summary": "",
                }
            )

    return {
        "premise": premise,
        "characters": characters,
        "world_rules": world_rules,
        "chapter_plans": chapter_plans,
    }


# Deterministic local continuation text. ``generate`` and ``stream_generate``
# produce byte-identical output so a streamed candidate never differs from a
# one-shot one; only the delivery differs.
#
# The FIRST variant is also the historical baseline: the first chapter (no
# canon yet) must stay byte-identical so stream/blueprint/state tests that
# assert the exact text keep passing. Later chapters rotate through distinct
# variants instead of repeating the baseline: the resolved instruction embeds
# the previous chapter's excerpt, so a re-used sentence would fail the real
# evaluator's ``repetition`` dimension and the run would never complete a
# second chapter (this was the actual E2E blocker). Every variant ends with
# the same canonical closing sentence so ``canon_text.endswith("记进了腕表。")``
# assertions hold for every committed chapter. Variants are pairwise
# distinct, so adjacent chapters never repeat a sentence.
_DETERMINISTIC_CONTINUATIONS = (
    (
        "雾里的广播再次响起，短促的杂音之后，有人准确叫出了他的名字。"
        "沈砚没有回头，只把那串陌生坐标记进了腕表。"
    ),
    (
        "站台的汽笛声刺破雾气，他攥紧衣领，朝东侧出口走去。"
        "确认四下无人后，他把新一组坐标记进了腕表。"
    ),
    (
        "钟楼在三响之后沉默，他数着台阶下到地下通道。"
        "灯影尽头有人留下一枚铜纽扣，他收起后将方位记进了腕表。"
    ),
    (
        "雨斜过屋檐，他在墙根停步，把伞面转了个方向。"
        "对完暗号的人影消失在巷尾，他也把第二串坐标记进了腕表。"
    ),
    (
        "江风掀起外套下摆，他沿着栏杆走了七步，忽然蹲下系鞋带。"
        "那片刻交换的纸片已被江雾浸湿，他把其上的字句记进了腕表。"
    ),
)

_DETERMINISTIC_CONTINUATION = _DETERMINISTIC_CONTINUATIONS[0]

_PUNCT_RE = re.compile(r"[。！？；：]")


def _split_fragments(text: str, size: int = 6) -> list[str]:
    """Split text into small, deterministic fragments.

    A fragment grows until it reaches ``size`` characters or ends at a
    sentence/clause punctuation mark — so the streamed pieces read as natural
    prose while staying stable across retries.
    """
    fragments: list[str] = []
    buffer = ""
    for char in text:
        buffer += char
        if len(buffer) >= size or _PUNCT_RE.match(char):
            fragments.append(buffer)
            buffer = ""
    if buffer:
        fragments.append(buffer)
    return fragments


class DeterministicModelAdapter:
    provider_name = "deterministic-local"

    def __init__(self, *, stream_fragment_delay: float | None = None) -> None:
        # Optional artificial pacing so the UI can show a real, observable
        # stream with the local provider. Defaults to 0 (no sleep) for tests;
        # override at construction or via NOVEL_WORKBENCH_STREAM_DELAY.
        if stream_fragment_delay is None:
            raw = os.environ.get("NOVEL_WORKBENCH_STREAM_DELAY")
            stream_fragment_delay = float(raw) if raw else 0.0
        self.stream_fragment_delay = stream_fragment_delay

    @staticmethod
    def _continuation_text(chapter: Chapter, instruction: str) -> str:
        lead = "\n\n" if chapter.canon_text else ""
        # Rotate variants by chapter number, NOT by whether canon exists: a
        # chapter can have empty canon (nothing committed yet) while still
        # being a later chapter whose synthetic instruction embeds the
        # previous chapter's excerpt. Re-using the baseline variant there
        # would repeat the excerpt's sentences and fail the evaluator's
        # ``repetition`` dimension (this was the real E2E blocker for
        # multi-chapter runs). Chapter 1 is the byte-identical baseline that
        # stream/state/blueprint tests assert verbatim.
        variant = _DETERMINISTIC_CONTINUATIONS[
            (chapter.number - 1) % len(_DETERMINISTIC_CONTINUATIONS)
        ]
        return (
            f"{lead}【AI 续写 · {instruction}】\n" + variant
        )

    def generate(self, *, chapter: Chapter, instruction: str) -> str:
        return self._continuation_text(chapter, instruction)

    def stream_generate(
        self, *, chapter: Chapter, instruction: str
    ) -> collections.abc.Iterator[str]:
        for fragment in _split_fragments(self._continuation_text(chapter, instruction)):
            if self.stream_fragment_delay > 0:
                time.sleep(self.stream_fragment_delay)
            yield fragment

    def normalize_outline(self, *, source_text: str, source_format: str) -> str:
        return json.dumps(_parse_outline(source_text), ensure_ascii=False)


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


class BlueprintValidationError(RuntimeError):
    """The adapter's normalized outline failed schema validation."""


class StaleBlueprintCandidateError(RuntimeError):
    def __init__(self, candidate_id: str, status: str) -> None:
        self.candidate_id = candidate_id
        self.status = status
        super().__init__(
            f"blueprint candidate {candidate_id} is already {status}; only "
            "pending candidates can be accepted or rejected"
        )


class BatchModelRequestError(Exception):
    """A provider request failed partway through a candidate batch.

    Carries how many provider calls were attempted before the failure so the
    API can report ``calls_attempted`` without leaking upstream details. The
    service purges the batch's already-created candidates before raising this.
    """

    def __init__(self, *, calls_attempted: int, cause: BaseException) -> None:
        self.calls_attempted = calls_attempted
        self.cause = cause
        super().__init__(
            f"model request failed after {calls_attempted} provider call(s)"
        )


class CreationService:
    def __init__(
        self,
        repository: NovelRepository,
        model_adapter: ModelAdapter,
        *,
        state_extractor: StateExtractor | None = None,
        state_service: StateService | None = None,
        evaluator: CandidateEvaluator | None = None,
    ) -> None:
        self.repository = repository
        self.model_adapter = model_adapter
        self.state_extractor = state_extractor or BasicNarrativeStateExtractor()
        self.state_service = state_service
        self.evaluator = evaluator or CandidateEvaluator()

    @staticmethod
    def _blueprint_context(blueprint: Blueprint, chapter_number: int) -> str:
        """Render an applied blueprint into a stable, deterministic context.

        Only the chapter plan whose ``number`` matches the target chapter is
        injected; when there is no matching plan the 本章计划 segment is
        omitted entirely.
        """
        segments = [f"【蓝图】前提：{blueprint.premise}"]
        if blueprint.characters:
            characters = "；".join(
                f"{char.name}({char.role})" if char.role else char.name
                for char in blueprint.characters
            )
            segments.append(f"角色：{characters}")
        if blueprint.world_rules:
            segments.append(f"世界规则：{'；'.join(blueprint.world_rules)}")
        for plan in blueprint.chapter_plans:
            if plan.number == chapter_number:
                segments.append(f"本章计划：第{plan.number}章 {plan.title}")
                break
        return "；".join(segments)

    def _resolve_instruction(self, chapter: Chapter, instruction: str) -> str:
        """Merge applied-blueprint context and narrative continuity into the
        instruction, deterministically.

        Shared by the single-candidate and batch paths so both feed the adapter
        byte-identical prompts for the same chapter and instruction. Narrative
        continuity is injected only when an applied state exists and is fresh
        for this chapter (see ``StateService.build_continuity_context``).
        """
        blueprint = self.repository.get_applied_blueprint(chapter.project_id)
        segments: list[str] = []
        if blueprint is not None:
            segments.append(self._blueprint_context(blueprint, chapter.number))
        if self.state_service is not None:
            continuity = self.state_service.build_continuity_context(chapter=chapter)
            if continuity:
                segments.append(continuity)
        if segments:
            instruction = f"{'\n'.join(segments)}\n{instruction}"
        return instruction

    def generate_candidate(self, chapter_id: str, instruction: str) -> Candidate:
        chapter = self.repository.get_chapter(chapter_id)
        instruction = self._resolve_instruction(chapter, instruction)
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

    def stream_candidate(
        self, chapter_id: str, instruction: str
    ) -> collections.abc.Iterator[dict[str, Any]]:
        """Stream a single candidate as a sequence of events.

        Emits ``{"event": "token", "text": ...}`` events while generating and
        exactly one terminal event: ``{"event": "done", "candidate": {...}}``
        (the candidate is persisted only here, at the very end) or
        ``{"event": "error", "code": ..., "message": ...}`` on a model
        failure. The chapter must exist; callers are expected to have
        validated that before iterating (the API does, so a missing chapter
        surfaces as 404 and not as a broken stream).

        Canon stays untouched: a client that disconnects before ``done``
        aborts the generator and no candidate row is ever created.
        """
        chapter = self.repository.get_chapter(chapter_id)
        request_instruction = self._resolve_instruction(chapter, instruction)
        fragments: list[str] = []
        try:
            for fragment in self.model_adapter.stream_generate(
                chapter=chapter, instruction=request_instruction
            ):
                fragments.append(fragment)
                yield {"event": "token", "text": fragment}
        except (
            adapters.ModelConfigurationError,
            adapters.ModelRequestError,
            BatchModelRequestError,
        ) as error:
            code = (
                "model_configuration"
                if isinstance(error, adapters.ModelConfigurationError)
                else "model_unavailable"
            )
            yield {
                "event": "error",
                "code": code,
                "message": "模型生成中断，请稍后重试或检查配置。",
            }
            return
        content = "".join(fragments)
        if not content.strip():
            yield {
                "event": "error",
                "code": "empty_output",
                "message": "模型没有返回任何内容。",
            }
            return
        proposed_canon = f"{chapter.canon_text}{content}"
        candidate = self.repository.create_candidate(
            chapter_id=chapter.id,
            instruction=request_instruction,
            content=proposed_canon,
            source_revision=chapter.revision,
        )
        yield {"event": "done", "candidate": asdict(candidate)}

    def _generate_batch_item(
        self,
        chapter: Chapter,
        instruction: str,
        index: int,
        on_token: collections.abc.Callable[[int, str], None] | None,
    ) -> str:
        """One candidate's continuation: streamed (with live fragments) when
        the caller wants tokens, else the one-shot request. Both paths
        produce identical output for the same adapter."""
        stream_generate = getattr(self.model_adapter, "stream_generate", None)
        if on_token is None or stream_generate is None:
            return self.model_adapter.generate(chapter=chapter, instruction=instruction)
        fragments: list[str] = []
        for fragment in stream_generate(chapter=chapter, instruction=instruction):
            fragments.append(fragment)
            on_token(index, fragment)
        return "".join(fragments)

    def generate_candidates_batch(
        self,
        chapter_id: str,
        instruction: str,
        count: int,
        *,
        on_token: collections.abc.Callable[[int, str], None] | None = None,
    ) -> BatchGenerationResult:
        """Generate ``count`` alternative candidates with mechanical scores.

        Semantics:
        - Exactly ``count`` provider calls, one per candidate, never more and
          never retried (adapters.py has no retry; this must not add one).
        - Every candidate is bound to a unique per-request ``batch_id``
          (persisted as ``run_id``): two identical requests are two distinct
          batches and stay distinct after a restart. ``batch_fingerprint`` is
          content-addressed and kept for audit only; it is not an identity.
        - A provider failure at call ``i`` purges every candidate already
          created for this batch and raises :class:`BatchModelRequestError`
          reporting ``calls_attempted = i + 1``. A configuration error on the
          very first call propagates unwrapped (api maps it to 503).
        - On success ``calls_made`` equals ``count`` on both the batch result
          and every per-candidate context row.
        - Evaluation runs per candidate but never fails the batch: any
          evaluator exception is recorded as a warning and the candidate keeps
          ``metrics = None``.
        - When ``on_token`` is given the adapter's ``stream_generate`` is used
          so the caller receives live fragments: ``on_token(index, text)`` for
          candidate ``index``. The assembled continuation is byte-identical
          to the one-shot path, so batch identity and content never drift.
        """
        chapter = self.repository.get_chapter(chapter_id)
        instruction = self._resolve_instruction(chapter, instruction)
        provider_name = self.model_adapter.provider_name
        # Unique per-request batch/run id: two identical requests (same
        # chapter revision + instruction + count) must remain distinguishable
        # across restarts, so the group identity is a fresh uuid, never the
        # content-addressed fingerprint below.
        batch_id = str(uuid4())
        batch_fingerprint = hashlib.sha256(
            f"{chapter.id}|{chapter.revision}|{instruction}|{provider_name}|{count}".encode(
                "utf-8"
            )
        ).hexdigest()[:16]
        candidates: list[tuple[Candidate, CandidateContext, CandidateMetrics | None]] = []
        warnings: list[str] = []
        for index in range(count):
            try:
                continuation = self._generate_batch_item(
                    chapter, instruction, index, on_token
                )
            except adapters.ModelConfigurationError as error:
                if index == 0:
                    raise
                self.repository.delete_candidates(
                    tuple(item[0].id for item in candidates)
                )
                raise BatchModelRequestError(
                    calls_attempted=index + 1, cause=error
                ) from error
            except adapters.ModelRequestError as error:
                self.repository.delete_candidates(
                    tuple(item[0].id for item in candidates)
                )
                raise BatchModelRequestError(
                    calls_attempted=index + 1, cause=error
                ) from error
            proposed_canon = f"{chapter.canon_text}{continuation}"
            candidate = self.repository.create_candidate(
                chapter_id=chapter.id,
                instruction=instruction,
                content=proposed_canon,
                source_revision=chapter.revision,
            )
            context = self.repository.create_candidate_context(
                candidate_id=candidate.id,
                run_id=batch_id,
                batch_fingerprint=batch_fingerprint,
                index_in_batch=index,
                requested_count=count,
                provider_name=provider_name,
                calls_made=count,
                instruction=instruction,
            )
            metrics = None
            try:
                result = self.evaluator.evaluate(
                    continuation=continuation, instruction=instruction
                )
                metrics = self.repository.create_candidate_metrics(
                    candidate_id=candidate.id, result=result
                )
            except Exception as error:  # noqa: BLE001 - evaluation never fails generation
                warnings.append(f"评价器运行失败：{error.__class__.__name__}")
                metrics = None
            candidates.append((candidate, context, metrics))
        return BatchGenerationResult(
            chapter=chapter,
            batch_id=batch_id,
            source_revision=chapter.revision,
            requested_count=count,
            calls_made=count,
            provider_name=provider_name,
            batch_fingerprint=batch_fingerprint,
            candidates=tuple(candidates),
            warnings=tuple(warnings),
        )

    def accept_candidate(self, candidate_id: str) -> AcceptResult:
        candidate = self.repository.get_candidate(candidate_id)
        chapter = self.repository.get_chapter(candidate.chapter_id)
        if chapter.revision != candidate.source_revision:
            raise StaleCandidateError(candidate.source_revision, chapter.revision)
        state = self.state_extractor.extract(chapter=chapter, candidate=candidate)
        try:
            result = self.repository.accept_candidate(
                candidate.id,
                expected_chapter_revision=candidate.source_revision,
                state=state,
            )
        except StaleRevisionError as error:
            raise StaleCandidateError(
                error.expected_revision, error.actual_revision
            ) from error
        if self.state_service is not None:
            state_candidate = self.state_service.generate_candidate_after_accept(
                chapter=result.chapter, commit_id=result.commit.id
            )
            result = replace(result, state_candidate=state_candidate)
        return result


class BlueprintService:
    def __init__(
        self, repository: NovelRepository, model_adapter: ModelAdapter
    ) -> None:
        self.repository = repository
        self.model_adapter = model_adapter

    def generate_blueprint_candidate(
        self,
        project_id: str,
        *,
        source_text: str,
        source_format: str,
    ) -> BlueprintCandidate:
        if self.repository.get_project(project_id) is None:
            raise RepositoryNotFoundError(f"project {project_id} was not found")
        raw = self.model_adapter.normalize_outline(
            source_text=source_text, source_format=source_format
        )
        try:
            normalized = NormalizedBlueprint.model_validate_json(raw)
        except ValidationError as error:
            raise BlueprintValidationError(
                f"normalized outline failed validation: {error}"
            ) from error
        return self.repository.create_blueprint_candidate(
            project_id=project_id,
            premise=normalized.premise,
            characters=[
                BlueprintCharacter(name=char.name, role=char.role, summary=char.summary)
                for char in normalized.characters
            ],
            world_rules=tuple(normalized.world_rules),
            chapter_plans=[
                BlueprintChapterPlan(
                    number=plan.number, title=plan.title, summary=plan.summary
                )
                for plan in normalized.chapter_plans
            ],
            source_text=source_text,
            source_format=source_format,
        )

    def list_blueprint_candidates(
        self, project_id: str
    ) -> tuple[BlueprintCandidate, ...]:
        return self.repository.list_blueprint_candidates(project_id)

    def reject_blueprint_candidate(self, candidate_id: str) -> BlueprintCandidate:
        return self.repository.reject_blueprint_candidate(candidate_id)

    def accept_blueprint_candidate(self, candidate_id: str) -> BlueprintAcceptResult:
        return self.repository.accept_blueprint_candidate(candidate_id)

    def get_applied_blueprint(self, project_id: str) -> Blueprint | None:
        return self.repository.get_applied_blueprint(project_id)
