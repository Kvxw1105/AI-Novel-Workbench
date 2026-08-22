from __future__ import annotations

import collections.abc
from dataclasses import dataclass
from typing import Any

from .evaluation import metrics_to_dict
from .models import (
    AcceptResult,
    AppliedState,
    Candidate,
    CandidateContext,
    CandidateMetrics,
)
from .service import CreationService
from .state_service import StateService


class DirectorBudgetExceededError(RuntimeError):
    """The requested candidate count cannot be produced within the model-call
    budget, so the step is refused before any provider call is made."""

    def __init__(self, candidate_count: int, max_provider_calls: int) -> None:
        self.candidate_count = candidate_count
        self.max_provider_calls = max_provider_calls
        super().__init__(
            f"candidate_count {candidate_count} exceeds max_provider_calls "
            f"{max_provider_calls}; no model call was made"
        )


@dataclass(frozen=True)
class CandidateVerdict:
    """Audit record of one candidate's eligibility for automatic acceptance."""

    candidate: Candidate
    index_in_batch: int | None
    metrics: CandidateMetrics | None
    metrics_payload: dict[str, Any] | None
    overall_score: float | None
    dimension_statuses: dict[str, str]
    fail_dimensions: tuple[str, ...]
    warn_dimensions: tuple[str, ...]
    rejection_codes: tuple[str, ...]
    eligible: bool


@dataclass(frozen=True)
class DirectorStepResult:
    """Outcome of one automatic-director step for a single chapter."""

    status: str  # "committed" | "paused"
    reason_code: str
    reason_detail: str
    chapter_id: str
    mode: str  # "rules" | "auto" — passthrough for auditing
    batch_id: str | None
    source_revision: int | None
    requested_count: int
    calls_made: int
    provider_name: str | None
    min_overall_score: float
    max_provider_calls: int
    reject_on_warn: bool
    selected_candidate_id: str | None
    candidates: tuple[CandidateVerdict, ...]
    accept: AcceptResult | None
    applied_state: AppliedState | None


class DirectorService:
    """Single-chapter automatic director.

    Runs one rule-based step: generate a candidate batch within the provider
    call budget, score every candidate against mechanical metrics, and accept
    exactly the best eligible one (ties broken by batch generation order).
    When no candidate is eligible the step pauses: candidates stay pending and
    Canon is left untouched.

    ``mode`` (``rules`` / ``auto``) is recorded for auditing; both values run
    the same deterministic acceptance pipeline below.
    """

    STATUS_COMMITTED = "committed"
    STATUS_PAUSED = "paused"
    STATUS_AWAITING = "awaiting_approval"

    REASON_WINNER = "winner_selected"
    REASON_NO_ELIGIBLE = "no_eligible_candidate"
    REASON_BUDGET = "budget_exceeded"
    REASON_AWAITING = "awaiting_approval"

    CODE_NO_METRICS = "no_metrics"
    CODE_INVALID_METRICS = "invalid_metrics"
    CODE_BELOW_THRESHOLD = "below_threshold"
    CODE_DIMENSION_FAIL = "dimension_fail"
    CODE_WARN_REJECTED = "warn_rejected"

    def __init__(
        self,
        *,
        creation_service: CreationService,
        state_service: StateService,
    ) -> None:
        self.creation_service = creation_service
        self.state_service = state_service

    def run_step(
        self,
        *,
        chapter_id: str,
        instruction: str,
        mode: str,
        candidate_count: int,
        min_overall_score: float,
        max_provider_calls: int,
        reject_on_warn: bool,
    ) -> DirectorStepResult:
        """Run one automatic director step.

        Generates the batch, judges every candidate, accepts exactly the best
        eligible one (auto-completing the single-chapter step with a Commit
        and a narrative-state update). Raises
        :class:`DirectorBudgetExceededError` before any provider call when
        ``candidate_count > max_provider_calls``. ``RepositoryNotFoundError``
        propagates for a missing chapter.
        """
        batch, verdicts, eligible = self._generate_and_judge(
            chapter_id=chapter_id,
            instruction=instruction,
            candidate_count=candidate_count,
            min_overall_score=min_overall_score,
            max_provider_calls=max_provider_calls,
            reject_on_warn=reject_on_warn,
        )
        return self._auto_outcome(
            batch,
            verdicts,
            eligible,
            mode=mode,
            min_overall_score=min_overall_score,
            max_provider_calls=max_provider_calls,
            reject_on_warn=reject_on_warn,
        )

    def manual_step(
        self,
        *,
        chapter_id: str,
        instruction: str,
        mode: str,
        candidate_count: int,
        min_overall_score: float,
        max_provider_calls: int,
        reject_on_warn: bool,
        on_token: collections.abc.Callable[[int, str], None] | None = None,
    ) -> DirectorStepResult:
        """Generate and judge WITHOUT committing.

        Used by the driver for manual-approval runs: the best eligible
        candidate (if any) is surfaced for the author
        (``status="awaiting_approval"``, ``selected_candidate_id`` set) and
        Canon is left untouched; when nothing is eligible the step pauses
        (``status="paused"``, ``reason_code="no_eligible_candidate"``).
        ``on_token(index, fragment)`` receives live generation fragments per
        candidate, which the driver turns into ``token`` ledger events.
        """
        if candidate_count > max_provider_calls:
            raise DirectorBudgetExceededError(candidate_count, max_provider_calls)

        batch = self.creation_service.generate_candidates_batch(
            chapter_id, instruction, candidate_count, on_token=on_token
        )
        verdicts = [
            self._build_verdict(item, min_overall_score, reject_on_warn)
            for item in batch.candidates
        ]
        eligible = [verdict for verdict in verdicts if verdict.eligible]
        winner = self._pick_winner(eligible)
        if winner is None:
            return DirectorStepResult(
                status=self.STATUS_PAUSED,
                reason_code=self.REASON_NO_ELIGIBLE,
                reason_detail=self._paused_detail(verdicts),
                chapter_id=batch.chapter.id,
                mode=mode,
                batch_id=batch.batch_id,
                source_revision=batch.source_revision,
                requested_count=batch.requested_count,
                calls_made=batch.calls_made,
                provider_name=batch.provider_name,
                min_overall_score=min_overall_score,
                max_provider_calls=max_provider_calls,
                reject_on_warn=reject_on_warn,
                selected_candidate_id=None,
                candidates=tuple(verdicts),
                accept=None,
                applied_state=None,
            )
        return DirectorStepResult(
            status=self.STATUS_AWAITING,
            reason_code=self.REASON_AWAITING,
            reason_detail=(
                f"选出得分最高候选（overall {winner.overall_score:.3f}），"
                "等待作者审阅；Canon 尚未改变。"
            ),
            chapter_id=batch.chapter.id,
            mode=mode,
            batch_id=batch.batch_id,
            source_revision=batch.source_revision,
            requested_count=batch.requested_count,
            calls_made=batch.calls_made,
            provider_name=batch.provider_name,
            min_overall_score=min_overall_score,
            max_provider_calls=max_provider_calls,
            reject_on_warn=reject_on_warn,
            selected_candidate_id=winner.candidate.id,
            candidates=tuple(verdicts),
            accept=None,
            applied_state=None,
        )

    def _generate_and_judge(
        self,
        *,
        chapter_id: str,
        instruction: str,
        candidate_count: int,
        min_overall_score: float,
        max_provider_calls: int,
        reject_on_warn: bool,
        on_token: collections.abc.Callable[[int, str], None] | None = None,
    ) -> tuple[Any, list[CandidateVerdict], list[CandidateVerdict]]:
        """Shared batch generation + eligibility judgement for both the
        automatic and the manual step."""
        if candidate_count > max_provider_calls:
            raise DirectorBudgetExceededError(candidate_count, max_provider_calls)

        batch = self.creation_service.generate_candidates_batch(
            chapter_id, instruction, candidate_count, on_token=on_token
        )
        verdicts = [
            self._build_verdict(item, min_overall_score, reject_on_warn)
            for item in batch.candidates
        ]
        eligible = [verdict for verdict in verdicts if verdict.eligible]
        return batch, verdicts, eligible

    @staticmethod
    def _pick_winner(
        eligible: list[CandidateVerdict],
    ) -> CandidateVerdict | None:
        if not eligible:
            return None
        # Highest overall score wins; ties are broken by batch generation
        # order (index ascending — the earliest candidate in the batch).
        return min(
            eligible,
            key=lambda verdict: (
                -verdict.overall_score,
                verdict.index_in_batch if verdict.index_in_batch is not None else 0,
            ),
        )

    def _accept_winner(
        self, candidate_id: str
    ) -> tuple[AcceptResult, AppliedState | None, str]:
        """Accept a candidate exactly once and (best-effort) apply the
        narrative-state candidate for the new Canon. Never raises on the
        state step, so a committed accept is never rolled back by it."""
        accept = self.creation_service.accept_candidate(candidate_id)
        applied = None
        state_note = ""
        if accept.state_candidate is not None:
            try:
                state_accept = self.state_service.accept_state_candidate(
                    accept.state_candidate.id
                )
                applied = state_accept.applied_state
            except Exception as error:  # noqa: BLE001 - never fail a committed accept
                state_note = f"叙事状态自动应用失败：{error.__class__.__name__}。"
        return accept, applied, state_note

    def _auto_outcome(
        self,
        batch: Any,
        verdicts: list[CandidateVerdict],
        eligible: list[CandidateVerdict],
        *,
        mode: str,
        min_overall_score: float,
        max_provider_calls: int,
        reject_on_warn: bool,
    ) -> DirectorStepResult:
        winner = self._pick_winner(eligible)
        if winner is None:
            return DirectorStepResult(
                status=self.STATUS_PAUSED,
                reason_code=self.REASON_NO_ELIGIBLE,
                reason_detail=self._paused_detail(verdicts),
                chapter_id=batch.chapter.id,
                mode=mode,
                batch_id=batch.batch_id,
                source_revision=batch.source_revision,
                requested_count=batch.requested_count,
                calls_made=batch.calls_made,
                provider_name=batch.provider_name,
                min_overall_score=min_overall_score,
                max_provider_calls=max_provider_calls,
                reject_on_warn=reject_on_warn,
                selected_candidate_id=None,
                candidates=tuple(verdicts),
                accept=None,
                applied_state=None,
            )

        # Accept exactly once: commits the winner and (with a state service
        # wired in) auto-creates a pending state candidate for the new Canon.
        accept, applied, state_note = self._accept_winner(winner.candidate.id)

        detail = (
            f"从 {len(eligible)} 个合格候选中选出得分最高者"
            f"（overall {winner.overall_score:.3f}）。"
        )
        if state_note:
            detail += state_note
        return DirectorStepResult(
            status=self.STATUS_COMMITTED,
            reason_code=self.REASON_WINNER,
            reason_detail=detail,
            chapter_id=batch.chapter.id,
            mode=mode,
            batch_id=batch.batch_id,
            source_revision=batch.source_revision,
            requested_count=batch.requested_count,
            calls_made=batch.calls_made,
            provider_name=batch.provider_name,
            min_overall_score=min_overall_score,
            max_provider_calls=max_provider_calls,
            reject_on_warn=reject_on_warn,
            selected_candidate_id=winner.candidate.id,
            candidates=tuple(verdicts),
            accept=accept,
            applied_state=applied,
        )

    # ------------------------------------------------------------------
    # Eligibility
    # ------------------------------------------------------------------

    @staticmethod
    def _dimension_statuses(dimensions: list[Any]) -> dict[str, str]:
        return {
            str(dimension.get("name", "")): str(dimension.get("status", ""))
            for dimension in dimensions
            if isinstance(dimension, dict) and dimension.get("name")
        }

    def _build_verdict(
        self,
        item: tuple[Candidate, CandidateContext | None, CandidateMetrics | None],
        min_overall_score: float,
        reject_on_warn: bool,
    ) -> CandidateVerdict:
        candidate, context, metrics = item
        index_in_batch = context.index_in_batch if context is not None else None

        if metrics is None:
            return CandidateVerdict(
                candidate=candidate,
                index_in_batch=index_in_batch,
                metrics=None,
                metrics_payload=None,
                overall_score=None,
                dimension_statuses={},
                fail_dimensions=(),
                warn_dimensions=(),
                rejection_codes=(self.CODE_NO_METRICS,),
                eligible=False,
            )

        # The expanded payload is verified once here and becomes the single
        # source of truth for the audit trail: dimension status is read from
        # it, and the API serializes it verbatim — never re-parsing the row.
        try:
            payload = metrics_to_dict(metrics)
        except ValueError:
            payload = None
        if payload is None or not isinstance(payload.get("dimensions"), list):
            return CandidateVerdict(
                candidate=candidate,
                index_in_batch=index_in_batch,
                metrics=metrics,
                metrics_payload=None,
                overall_score=None,
                dimension_statuses={},
                fail_dimensions=(),
                warn_dimensions=(),
                rejection_codes=(self.CODE_INVALID_METRICS,),
                eligible=False,
            )

        statuses = self._dimension_statuses(payload["dimensions"])
        fail_dimensions = tuple(
            name for name, status in statuses.items() if status == "fail"
        )
        warn_dimensions = tuple(
            name for name, status in statuses.items() if status == "warn"
        )
        # Overall below threshold and dimension fail/warn overlap: report the
        # sorted union once so the audit trail stays deterministic.
        codes: list[str] = []
        if metrics.overall_score < min_overall_score:
            codes.append(self.CODE_BELOW_THRESHOLD)
        if fail_dimensions:
            codes.append(self.CODE_DIMENSION_FAIL)
        if reject_on_warn and warn_dimensions:
            codes.append(self.CODE_WARN_REJECTED)
        return CandidateVerdict(
            candidate=candidate,
            index_in_batch=index_in_batch,
            metrics=metrics,
            metrics_payload=payload,
            overall_score=metrics.overall_score,
            dimension_statuses=statuses,
            fail_dimensions=fail_dimensions,
            warn_dimensions=warn_dimensions,
            rejection_codes=tuple(codes),
            eligible=not codes,
        )

    @staticmethod
    def _paused_detail(verdicts: list[CandidateVerdict]) -> str:
        counts: dict[str, int] = {}
        for verdict in verdicts:
            for code in verdict.rejection_codes:
                counts[code] = counts.get(code, 0) + 1
        if not counts:
            return "无候选进入合格判定。"
        breakdown = "、".join(
            f"{code}×{count}" for code, count in sorted(counts.items())
        )
        return f"无合格候选（{breakdown}），候选已保留为 pending，Canon 未改动。"