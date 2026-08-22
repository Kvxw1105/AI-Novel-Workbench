from __future__ import annotations

import threading
from typing import Any

from .director_run_service import DirectorRunService, _now
from .director_service import DirectorService
from .repository import RepositoryNotFoundError
from .service import CreationService, StaleCandidateError
from .state_service import StateService


class DirectorDriver:
    """Backend-owned driving of every active director run.

    One daemon thread per active run advances chapters on its own (generate →
    judge → commit or park on approval), writing every observable transition
    into the per-run event ledger; the client only subscribes to events and
    sends pause/resume/cancel. A restarted API re-arms stranded runs
    (``running``, or zombie ``advancing`` left by a mid-step crash) from their
    persisted cursor via :meth:`start`'s reconciliation pass.

    Canon safety: the only writes to Canon happen through the same atomic
    accept path the manual flow uses, after a full candidate generation and
    quality gate; any exception or stale-revision conflict anywhere before
    that point leaves Canon untouched and the run marked failed/paused.
    """

    def __init__(
        self,
        *,
        repository: Any,
        creation_service: CreationService,
        state_service: StateService,
        run_service: DirectorRunService,
        director_service: DirectorService,
    ) -> None:
        self.repository = repository
        self.creation_service = creation_service
        self.state_service = state_service
        self.run_service = run_service
        self.director_service = director_service
        self._active: set[str] = set()
        self._lock = threading.Lock()

    # ------------------------------------------------------------------
    # Lifespan
    # ------------------------------------------------------------------

    def start(self) -> None:
        """Start the supervisor. Safe to call once per application."""
        threading.Thread(
            target=self._supervise, name="director-supervisor", daemon=True
        ).start()

    def _supervise(self) -> None:
        """Restart recovery: re-arm runs stranded by the previous process."""
        for run_id in self.run_service.recover_after_crash():
            self.run_service.mark_recovered(run_id)
            self.spawn(run_id)

    def spawn(self, run_id: str) -> bool:
        """Start (or re-arm) the driver thread for a run. No-op when the run
        already has a live thread; returns False."""
        with self._lock:
            if run_id in self._active:
                return False
            self._active.add(run_id)
        threading.Thread(
            target=self._drive,
            args=(run_id,),
            name=f"director-{run_id[:8]}",
            daemon=True,
        ).start()
        return True

    def is_active(self, run_id: str) -> bool:
        """Whether a live driver thread currently owns the run (used to
        decide between boundary stop requests and immediate transitions)."""
        with self._lock:
            return run_id in self._active

    def _drive(self, run_id: str) -> None:
        try:
            self._loop(run_id)
        except Exception as error:  # noqa: BLE001 - boundary guard
            self._safe_fail(run_id, error)
        finally:
            with self._lock:
                self._active.discard(run_id)

    # ------------------------------------------------------------------
    # Loop
    # ------------------------------------------------------------------

    def _loop(self, run_id: str) -> None:
        while True:
            try:
                run = self.run_service.get_run(run_id)
            except RepositoryNotFoundError:
                return
            if run["status"] != "running":
                return

            # Safe-boundary stop request (pause/cancel) before any work.
            if self.run_service.consume_stop(run_id):
                return

            run = self.run_service.get_run(run_id)
            pending = run["pending_approval"]
            if pending is not None:
                # A parked approval survived a pause/resume cycle: re-park
                # without regenerating anything (the candidate is untouched).
                self.run_service.park_awaiting(run_id)
                return

            chapter = self.run_service._chapter_for_number(
                run["project_id"], run["next_chapter_number"]
            )
            self.run_service._emit(
                run_id,
                "chapter_started",
                chapter_id=chapter.id,
                chapter_number=chapter.number,
                payload={"revision": chapter.revision},
            )

            result = self.director_service.manual_step(
                chapter_id=chapter.id,
                instruction=run["instruction"],
                mode=run["mode"],
                candidate_count=run["candidate_count"],
                min_overall_score=run["min_overall_score"],
                max_provider_calls=run["max_provider_calls_per_chapter"],
                reject_on_warn=run["reject_on_warn"],
                on_token=lambda index, text: self.run_service._emit(
                    run_id,
                    "token",
                    chapter_id=chapter.id,
                    chapter_number=chapter.number,
                    payload={"candidate_index": index, "text": text},
                ),
            )

            for verdict in result.candidates:
                self.run_service._emit(
                    run_id,
                    "candidate_ready",
                    chapter_id=chapter.id,
                    chapter_number=chapter.number,
                    payload={
                        "candidate_id": verdict.candidate.id,
                        "candidate_index": verdict.index_in_batch,
                        "overall_score": verdict.overall_score,
                        "dimension_statuses": verdict.dimension_statuses,
                        "rejection_codes": list(verdict.rejection_codes),
                        "eligible": verdict.eligible,
                        "content": verdict.candidate.content,
                        "source_revision": verdict.candidate.source_revision,
                    },
                )
            self.run_service._emit(
                run_id,
                "quality_checked",
                chapter_id=chapter.id,
                chapter_number=chapter.number,
                payload={
                    "eligible_count": sum(1 for v in result.candidates if v.eligible),
                    "selected_candidate_id": result.selected_candidate_id,
                    "min_overall_score": result.min_overall_score,
                    "reject_on_warn": result.reject_on_warn,
                },
            )

            if result.selected_candidate_id is None:
                # No candidate passed the quality gate: pause, Canon intact.
                self.run_service.pause_with_reason(
                    run,
                    chapter_id=chapter.id,
                    chapter_number=chapter.number,
                    reason_code=result.reason_code,
                    calls_made=result.calls_made,
                )
                return

            if run["mode"] == "manual":
                # Park the best eligible candidate for author approval. The
                # accept/reject endpoints release the run (see
                # run_service.on_candidate_decision) and the API re-spawns
                # the driver.
                self.run_service.open_approval(run, result)
                return

            # Auto / rules mode: accept exactly once, then keep going.
            try:
                accept, applied, _state_note = (
                    self.director_service._accept_winner(result.selected_candidate_id)
                )
            except StaleCandidateError:
                # The chapter moved under the run (author edited it): pause at
                # the boundary rather than forcing a commit onto the new
                # revision. Canon stays untouched.
                self.run_service.pause_with_reason(
                    run,
                    chapter_id=chapter.id,
                    chapter_number=chapter.number,
                    reason_code="stale_chapter_revision",
                    calls_made=result.calls_made,
                )
                return

            run = self.run_service.finish_committed(run, result, accept, applied)
            # Loop: next iteration re-reads status (completed → exit) and any
            # stop request recorded at this boundary.

    def _safe_fail(self, run_id: str, error: Exception) -> None:
        """Terminal failure: mark the run failed and emit one event. No Canon
        was written by the failed step by construction."""
        try:
            with self.repository.database.transaction(immediate=True) as connection:
                connection.execute(
                    """
                    UPDATE director_runs
                    SET status = 'failed', stop_reason = ?, updated_at = ?
                    WHERE id = ? AND status = 'running'
                    """,
                    (error.__class__.__name__, _now(), run_id),
                )
            self.run_service._emit(
                run_id,
                "failed",
                payload={"error_class": error.__class__.__name__},
            )
        except Exception:  # noqa: BLE001 - best effort
            pass