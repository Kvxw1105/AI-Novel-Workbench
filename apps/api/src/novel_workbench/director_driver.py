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

            # Exactly-once checkpoint: a committed step row for this chapter
            # means a previous process already recorded the pre-accept
            # placeholder (or finished accepting) before crashing. The truth
            # for "the accept already committed Canon" is an accepted
            # candidate row — never the chapter revision, which an author edit
            # also increments. Recover without ever generating and accepting
            # the chapter twice.
            committed_step = self.run_service.has_committed_step(run_id, chapter.id)
            if committed_step is not None:
                if not self.run_service.chapter_has_accepted_candidate(chapter.id):
                    # Crash happened before the accept took effect (or the
                    # placeholder pre-dates it): the placeholder is stale.
                    # Mark it recovered (audit trail) and regenerate the
                    # chapter normally below.
                    self.run_service._update_step_status(
                        run_id=run_id,
                        step_number=committed_step["step_number"],
                        status="recovered",
                        reason_code="recovered_before_accept",
                        selected_candidate_id=committed_step["selected_candidate_id"],
                    )
                    run = self.run_service.get_run(run_id)
                else:
                    # The accept already committed Canon; the previous process
                    # crashed before writing the ledger/cursor work. Carry the
                    # run forward without regenerating or re-accepting.
                    self._carry_forward(run, chapter, committed_step)
                    continue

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

            # Auto / rules mode: reserve this chapter's step row BEFORE the
            # accept. A crash in the accept→finish window is then detectable
            # on restart (a committed placeholder with chapter revision > 0)
            # and the accept is never re-run; finish_committed reuses this
            # row, keeping step numbers contiguous.
            step_number = self.run_service._next_step_number(run)
            self.run_service._record_step(
                run_id=run_id,
                step_number=step_number,
                chapter_id=chapter.id,
                status="committed",
                reason_code="winner_selected",
                selected_candidate_id=result.selected_candidate_id,
                calls_made=result.calls_made,
            )
            try:
                accept, applied, _state_note = (
                    self.director_service._accept_winner(result.selected_candidate_id)
                )
            except StaleCandidateError:
                # The chapter moved under the run (author edited it): convert
                # the placeholder into the paused step (the run already has
                # that step row — no second insert) and park the run. Canon
                # stays untouched.
                self.run_service._update_step_status(
                    run_id=run_id,
                    step_number=step_number,
                    status="paused",
                    reason_code="stale_chapter_revision",
                    selected_candidate_id=result.selected_candidate_id,
                )
                self.run_service.pause_with_reason(
                    run,
                    chapter_id=chapter.id,
                    chapter_number=chapter.number,
                    reason_code="stale_chapter_revision",
                    calls_made=result.calls_made,
                    step_number=step_number,
                )
                return

            run = self.run_service.finish_committed(run, result, accept, applied)
            # Loop: next iteration re-reads status (completed → exit) and any
            # stop request recorded at this boundary.

    def _carry_forward(
        self,
        run: dict[str, Any],
        chapter: Any,
        committed_step: dict,
    ) -> None:
        """Finish the ledger + cursor work a crashed process never wrote after
        an accept that already committed Canon (chapter revision > 0).

        The committed step row and the Canon commit already exist; only the
        ``committed``/``state_updated`` events and the run cursor are missing.
        Emits the events first; the terminal ``completed`` flip is atomic with
        its event, exactly like :meth:`DirectorRunService.finish_committed`.
        """
        run_id = run["id"]
        completed = run["completed_chapters"] + 1
        finished = completed >= run["requested_chapters"]
        next_number = run["next_chapter_number"] + 1
        # Idempotence guard: a crash between the event write and the cursor
        # write leaves this run restartable again, so only emit the chapter's
        # commit events when the ledger does not already carry them.
        if not self.run_service.has_committed_event(run_id, chapter.id):
            self.run_service._emit(
                run_id,
                "committed",
                chapter_id=chapter.id,
                chapter_number=chapter.number,
                payload={
                    "candidate_id": committed_step["selected_candidate_id"],
                    "chapter_revision": chapter.revision,
                    "completed_chapters": completed,
                    "requested_chapters": run["requested_chapters"],
                },
            )
            self.run_service._emit(
                run_id,
                "state_updated",
                chapter_id=chapter.id,
                chapter_number=chapter.number,
                payload={"chapter_revision": chapter.revision},
            )
        now = _now()
        if finished:
            self.run_service.events.append_with_run_update(
                run_id=run_id,
                event_type="completed",
                run_updates={
                    "status": "completed",
                    "completed_chapters": completed,
                    "next_chapter_number": next_number,
                    "stop_reason": None,
                    "updated_at": now,
                },
                payload={
                    "completed_chapters": completed,
                    "requested_chapters": run["requested_chapters"],
                },
            )
        else:
            # No terminal event accompanies the cursor move; the events above
            # are already durable.
            with self.repository.database.transaction(immediate=True) as connection:
                connection.execute(
                    """
                    UPDATE director_runs
                    SET status = 'running', completed_chapters = ?,
                        next_chapter_number = ?, stop_reason = NULL, updated_at = ?
                    WHERE id = ?
                    """,
                    (completed, next_number, now, run_id),
                )

    def _safe_fail(self, run_id: str, error: Exception) -> None:
        """Terminal failure: mark the run failed and emit the ``failed`` event
        in one immediate transaction, so a poller that sees ``failed`` also
        sees its event. No Canon was written by the failed step by
        construction."""
        try:
            self.run_service.events.append_with_run_update(
                run_id=run_id,
                event_type="failed",
                run_updates={
                    "status": "failed",
                    "stop_reason": error.__class__.__name__,
                    "updated_at": _now(),
                },
                payload={"error_class": error.__class__.__name__},
                run_where="status = 'running'",
                run_where_params=(),
            )
        except Exception:  # noqa: BLE001 - best effort
            pass