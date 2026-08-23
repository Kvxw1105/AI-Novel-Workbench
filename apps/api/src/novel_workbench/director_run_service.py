from __future__ import annotations

import sqlite3
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from .director_service import DirectorService, DirectorStepResult
from .models import AcceptResult, Chapter
from .repository import (
    DirectorEventLedger,
    DirectorPendingApprovalStore,
    NovelRepository,
    RepositoryNotFoundError,
)


def _now() -> str:
    return datetime.now(UTC).isoformat()


class DirectorRunStateError(RuntimeError):
    def __init__(self, run_id: str, status: str) -> None:
        self.run_id = run_id
        self.status = status
        super().__init__(f"director run {run_id} is {status}")


# Run statuses that never produce new work on their own.
_TERMINAL_STATUSES = frozenset({"completed", "cancelled", "failed", "paused"})
# Statuses a restarting process must re-arm and drive again.
_RECOVERABLE_STATUSES = frozenset({"running", "advancing"})


class DirectorRunService:
    """Persistent, chapter-atomic driver around the single-step Director.

    A run is advanced by :class:`~.director_driver.DirectorDriver` worker
    threads (one per active run) rather than by the client: the client
    observes progress through the per-run event ledger and controls the run
    with pause/resume/cancel. The legacy ``advance`` method is kept for
    backward compatibility (direct, manual step-per-call driving) but refuses
    manual-mode runs, which must go through the driver to preserve the
    Candidate → author approval → Canon boundary.
    """

    def __init__(
        self,
        repository: NovelRepository,
        director: DirectorService,
        *,
        events: DirectorEventLedger | None = None,
        pending: DirectorPendingApprovalStore | None = None,
    ) -> None:
        self.repository = repository
        self.director = director
        self.events = events or DirectorEventLedger(repository.database)
        self.pending = pending or DirectorPendingApprovalStore(repository.database)
        # Wired by the API layer to the in-process driver; when set and the
        # run has a live driver thread, pause/cancel are boundary requests
        # (stop_request); otherwise (legacy/offline flow) they apply
        # immediately, preserving the pre-driver semantics.
        self._driver_active = None

    def set_driver_active(self, checker: Any) -> None:
        self._driver_active = checker

    def _has_live_driver(self, run_id: str) -> bool:
        return self._driver_active is not None and bool(self._driver_active(run_id))

    # ------------------------------------------------------------------
    # Event emission (safe payloads only — never instructions or secrets)
    # ------------------------------------------------------------------

    def _emit(
        self,
        run_id: str,
        event_type: str,
        *,
        chapter_id: str | None = None,
        chapter_number: int | None = None,
        payload: dict | None = None,
    ) -> int:
        return self.events.append(
            run_id=run_id,
            event_type=event_type,
            chapter_id=chapter_id,
            chapter_number=chapter_number,
            payload=payload,
        )

    def create_run(
        self,
        *,
        project_id: str,
        chapter_count: int,
        instruction: str,
        mode: str,
        candidate_count: int,
        min_overall_score: float,
        max_provider_calls_per_chapter: int,
        reject_on_warn: bool,
    ) -> dict[str, Any]:
        project = self.repository.get_project(project_id)
        if project is None:
            raise RepositoryNotFoundError(f"project {project_id} was not found")
        first_unwritten = next(
            (
                chapter.number
                for chapter in project.chapters
                if chapter.revision == 0 and not chapter.canon_text
            ),
            max((chapter.number for chapter in project.chapters), default=0) + 1,
        )
        run_id = str(uuid4())
        now = _now()
        with self.repository.database.transaction() as connection:
            connection.execute(
                """
                INSERT INTO director_runs (
                    id, project_id, status, requested_chapters, completed_chapters,
                    next_chapter_number, instruction, mode, candidate_count,
                    min_overall_score, max_provider_calls_per_chapter,
                    reject_on_warn, stop_reason, created_at, updated_at,
                    stop_request, last_event_sequence
                ) VALUES (?, ?, 'running', ?, 0, ?, ?, ?, ?, ?, ?, ?, NULL, ?, ?, NULL, 0)
                """,
                (
                    run_id, project_id, chapter_count, first_unwritten,
                    instruction, mode, candidate_count, min_overall_score,
                    max_provider_calls_per_chapter, int(reject_on_warn), now, now,
                ),
            )
        run = self.get_run(run_id)
        self._emit(
            run_id,
            "run_started",
            payload={
                "requested_chapters": run["requested_chapters"],
                "completed_chapters": 0,
                "mode": run["mode"],
                "candidate_count": run["candidate_count"],
                "min_overall_score": run["min_overall_score"],
                "reject_on_warn": run["reject_on_warn"],
            },
        )
        return run

    def get_run(self, run_id: str) -> dict[str, Any]:
        with self.repository.database.connect() as connection:
            row = connection.execute(
                "SELECT * FROM director_runs WHERE id = ?", (run_id,)
            ).fetchone()
            if row is None:
                raise RepositoryNotFoundError(f"director run {run_id} was not found")
            steps = connection.execute(
                "SELECT * FROM director_run_steps WHERE run_id = ? ORDER BY step_number",
                (run_id,),
            ).fetchall()
        return self._serialize_run(row, steps)

    def active_run(self, project_id: str) -> dict[str, Any] | None:
        """Return the newest non-terminal run of a project, if any.

        Includes ``advancing`` (stranded by a mid-step crash, recoverable via
        resume) and ``awaiting_approval`` (a manual run parked on a candidate
        the author has not decided on yet), so a refreshed page or restarted
        API can rediscover and re-attach to everything still live.
        """
        if self.repository.get_project(project_id) is None:
            raise RepositoryNotFoundError(f"project {project_id} was not found")
        with self.repository.database.connect() as connection:
            row = connection.execute(
                """
                SELECT * FROM director_runs
                WHERE project_id = ?
                  AND status IN ('running', 'paused', 'advancing', 'awaiting_approval')
                ORDER BY created_at DESC, rowid DESC
                LIMIT 1
                """,
                (project_id,),
            ).fetchone()
            if row is None:
                return None
            steps = connection.execute(
                "SELECT * FROM director_run_steps WHERE run_id = ? ORDER BY step_number",
                (row["id"],),
            ).fetchall()
        return self._serialize_run(row, steps)

    def _serialize_run(self, row: sqlite3.Row, steps: list) -> dict[str, Any]:
        return {
            "id": row["id"],
            "project_id": row["project_id"],
            "status": row["status"],
            "requested_chapters": row["requested_chapters"],
            "completed_chapters": row["completed_chapters"],
            "next_chapter_number": row["next_chapter_number"],
            "instruction": row["instruction"],
            "mode": row["mode"],
            "candidate_count": row["candidate_count"],
            "min_overall_score": row["min_overall_score"],
            "max_provider_calls_per_chapter": row["max_provider_calls_per_chapter"],
            "reject_on_warn": bool(row["reject_on_warn"]),
            "stop_reason": row["stop_reason"],
            "stop_request": row["stop_request"],
            "last_event_sequence": row["last_event_sequence"],
            "pending_approval": self.pending.get(row["id"]),
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
            "steps": [
                {
                    "id": step["id"],
                    "step_number": step["step_number"],
                    "chapter_id": step["chapter_id"],
                    "status": step["status"],
                    "reason_code": step["reason_code"],
                    "selected_candidate_id": step["selected_candidate_id"],
                    "calls_made": step["calls_made"],
                    "created_at": step["created_at"],
                }
                for step in steps
            ],
        }

    # ------------------------------------------------------------------
    # Legacy direct driving (kept for backward compatibility and tests)
    # ------------------------------------------------------------------

    def advance(self, run_id: str) -> tuple[dict[str, Any], DirectorStepResult]:
        run = self.get_run(run_id)
        if run["mode"] == "manual":
            # A manual-mode run must never auto-commit through the legacy
            # path; the driver owns it and parks on author approval.
            raise DirectorRunStateError(run_id, "manual_run_requires_driver")
        if self._has_live_driver(run_id):
            # The backend driver is already advancing this run; a second
            # driver (legacy step-per-call flow) must not race it.
            raise DirectorRunStateError(run_id, "driver_owns_run")
        claimed = self._claim(run_id)
        try:
            chapter = self._chapter_for_number(
                claimed["project_id"], claimed["next_chapter_number"]
            )
            result = self.director.run_step(
                chapter_id=chapter.id,
                instruction=claimed["instruction"],
                mode=claimed["mode"],
                candidate_count=claimed["candidate_count"],
                min_overall_score=claimed["min_overall_score"],
                max_provider_calls=claimed["max_provider_calls_per_chapter"],
                reject_on_warn=claimed["reject_on_warn"],
            )
        except Exception as error:
            self._fail_claim(run_id, error.__class__.__name__)
            raise

        committed = result.status == "committed"
        completed = claimed["completed_chapters"] + (1 if committed else 0)
        if result.status == "paused":
            next_status = "paused"
            stop_reason = result.reason_code
        elif completed >= claimed["requested_chapters"]:
            next_status = "completed"
            stop_reason = None
        else:
            next_status = "running"
            stop_reason = None
        now = _now()
        with self.repository.database.transaction(immediate=True) as connection:
            current = connection.execute(
                "SELECT status FROM director_runs WHERE id = ?", (run_id,)
            ).fetchone()
            if current is None or current["status"] != "advancing":
                raise DirectorRunStateError(
                    run_id, current["status"] if current else "missing"
                )
            connection.execute(
                """
                INSERT INTO director_run_steps (
                    id, run_id, step_number, chapter_id, status, reason_code,
                    selected_candidate_id, calls_made, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    str(uuid4()),
                    run_id,
                    len(claimed["steps"]) + 1,
                    result.chapter_id,
                    result.status,
                    result.reason_code,
                    result.selected_candidate_id,
                    result.calls_made,
                    now,
                ),
            )
            connection.execute(
                """
                UPDATE director_runs
                SET status = ?, completed_chapters = ?, next_chapter_number = ?,
                    stop_reason = ?, updated_at = ?
                WHERE id = ?
                """,
                (
                    next_status,
                    completed,
                    claimed["next_chapter_number"] + (1 if committed else 0),
                    stop_reason,
                    now,
                    run_id,
                ),
            )
        return self.get_run(run_id), result

    def _claim(self, run_id: str) -> dict[str, Any]:
        with self.repository.database.transaction(immediate=True) as connection:
            row = connection.execute(
                "SELECT status FROM director_runs WHERE id = ?", (run_id,)
            ).fetchone()
            if row is None:
                raise RepositoryNotFoundError(f"director run {run_id} was not found")
            if row["status"] != "running":
                raise DirectorRunStateError(run_id, row["status"])
            connection.execute(
                "UPDATE director_runs SET status = 'advancing', updated_at = ? WHERE id = ?",
                (_now(), run_id),
            )
        claimed = self.get_run(run_id)
        claimed["status"] = "advancing"
        return claimed

    def _fail_claim(self, run_id: str, reason: str) -> None:
        with self.repository.database.transaction() as connection:
            connection.execute(
                """
                UPDATE director_runs
                SET status = 'failed', stop_reason = ?, updated_at = ?
                WHERE id = ? AND status = 'advancing'
                """,
                (reason, _now(), run_id),
            )

    def _transition(
        self,
        run_id: str,
        *,
        allowed: tuple[str, ...],
        target: str,
        reason: str | None,
    ) -> dict[str, Any]:
        run = self.get_run(run_id)
        if run["status"] not in allowed:
            raise DirectorRunStateError(run_id, run["status"])
        with self.repository.database.transaction(immediate=True) as connection:
            placeholders = ",".join("?" for _ in allowed)
            cursor = connection.execute(
                f"""
                UPDATE director_runs
                SET status = ?, stop_reason = ?, updated_at = ?
                WHERE id = ? AND status IN ({placeholders})
                """,
                (target, reason, _now(), run_id, *allowed),
            )
            if cursor.rowcount != 1:
                raise DirectorRunStateError(run_id, "changed_concurrently")
        return self.get_run(run_id)

    # ------------------------------------------------------------------
    # Driver control: pause / resume / cancel with safe boundaries
    # ------------------------------------------------------------------

    def pause(self, run_id: str) -> dict[str, Any]:
        """Request a pause at the next safe chapter boundary.

        While the driver is mid-step the request is recorded (``stop_request``
        = 'pause') and a ``pause_requested`` event is emitted; the driver
        consumes it between chapters and emits ``paused``. Idle states
        (``advancing`` zombie, ``awaiting_approval``) pause immediately, and
        so does a run that has no live driver thread (legacy flow).
        """
        run = self.get_run(run_id)
        if run["status"] == "running" and self._has_live_driver(run_id):
            with self.repository.database.transaction(immediate=True) as connection:
                connection.execute(
                    """
                    UPDATE director_runs SET stop_request = 'pause', updated_at = ?
                    WHERE id = ? AND status = 'running'
                    """,
                    (_now(), run_id),
                )
            self._emit(run_id, "pause_requested", payload={"action": "pause"})
            return self.get_run(run_id)
        if run["status"] == "running":
            updated = self.events.append_with_run_update(
                run_id=run_id,
                event_type="paused",
                run_updates={
                    "status": "paused",
                    "stop_reason": "user_paused",
                    "updated_at": _now(),
                },
                payload={"reason": "user_paused"},
                run_where="status = 'running'",
                run_where_params=(),
            )
            if updated is None:
                raise DirectorRunStateError(run_id, "changed_concurrently")
            return self.get_run(run_id)
        if run["status"] in ("advancing", "awaiting_approval"):
            updated = self.events.append_with_run_update(
                run_id=run_id,
                event_type="paused",
                run_updates={
                    "status": "paused",
                    "stop_reason": "user_paused",
                    "updated_at": _now(),
                },
                payload={"reason": "user_paused", "phase": "idle"},
                run_where="status IN ('advancing', 'awaiting_approval')",
                run_where_params=(),
            )
            if updated is None:
                raise DirectorRunStateError(run_id, "changed_concurrently")
            return self.get_run(run_id)
        raise DirectorRunStateError(run_id, run["status"])

    def cancel(self, run_id: str) -> dict[str, Any]:
        """Cancel the run.

        A live run is stopped at the next safe boundary (``stop_request`` =
        'cancel'); idle runs and runs without a live driver cancel
        immediately. Either way the terminal ``cancelled`` event is emitted
        exactly when the run becomes cancelled.
        """
        run = self.get_run(run_id)
        if run["status"] == "running" and self._has_live_driver(run_id):
            with self.repository.database.transaction(immediate=True) as connection:
                connection.execute(
                    """
                    UPDATE director_runs SET stop_request = 'cancel', updated_at = ?
                    WHERE id = ? AND status = 'running'
                    """,
                    (_now(), run_id),
                )
            self._emit(run_id, "pause_requested", payload={"action": "cancel"})
            return self.get_run(run_id)
        if run["status"] == "running":
            updated = self.events.append_with_run_update(
                run_id=run_id,
                event_type="cancelled",
                run_updates={
                    "status": "cancelled",
                    "stop_reason": "user_cancelled",
                    "updated_at": _now(),
                },
                payload={"reason": "user_cancelled", "completed_chapters": 0},
                run_where="status = 'running'",
                run_where_params=(),
            )
            if updated is None:
                raise DirectorRunStateError(run_id, "changed_concurrently")
            return self.get_run(run_id)
        if run["status"] in ("paused", "advancing", "awaiting_approval"):
            updated = self.events.append_with_run_update(
                run_id=run_id,
                event_type="cancelled",
                run_updates={
                    "status": "cancelled",
                    "stop_reason": "user_cancelled",
                    "updated_at": _now(),
                },
                payload={
                    "reason": "user_cancelled",
                    "completed_chapters": run["completed_chapters"],
                },
                run_where="status IN ('paused', 'advancing', 'awaiting_approval')",
                run_where_params=(),
            )
            if updated is None:
                raise DirectorRunStateError(run_id, "changed_concurrently")
            return self.get_run(run_id)
        raise DirectorRunStateError(run_id, run["status"])

    def resume(self, run_id: str) -> dict[str, Any]:
        """Resume a paused (or crash-stranded ``advancing``) run.

        The caller (API layer) is responsible for re-spawning the driver
        thread; this method arms the run and records the transition.
        """
        run = self.get_run(run_id)
        if run["status"] in ("paused", "advancing"):
            applied = self.events.append_with_run_update(
                run_id=run_id,
                event_type="resumed",
                run_updates={
                    "status": "running",
                    "stop_reason": None,
                    "updated_at": _now(),
                },
                payload={},
                run_where="status IN ('paused', 'advancing')",
                run_where_params=(),
            )
            if applied is None:
                raise DirectorRunStateError(run_id, "changed_concurrently")
            return self.get_run(run_id)
        raise DirectorRunStateError(run_id, run["status"])

    def consume_stop(self, run_id: str) -> str | None:
        """Driver boundary hook: apply a pending stop request if any.

        Returns the action ('pause' | 'cancel') that was applied, or None.
        The terminal ``paused``/``cancelled`` event is written in the same
        immediate transaction as the status flip, so a poller that observes
        the terminal status is guaranteed to also observe its event.
        """
        run = self.get_run(run_id)
        action = run["stop_request"]
        if action is None:
            return None
        paused = action == "pause"
        status = "paused" if paused else "cancelled"
        reason = "user_paused" if paused else "user_cancelled"
        payload: dict[str, Any] = {"reason": reason}
        if not paused:
            payload["completed_chapters"] = run["completed_chapters"]
        applied = self.events.append_with_run_update(
            run_id=run_id,
            event_type=status,
            run_updates={
                "status": status,
                "stop_reason": reason,
                "stop_request": None,
                "updated_at": _now(),
            },
            payload=payload,
            run_where="status = 'running' AND stop_request = ?",
            run_where_params=(action,),
        )
        return action if applied is not None else None

    def recover_after_crash(self) -> tuple[str, ...]:
        """Return run ids stranded by a previous process that must be driven
        again (status ``running`` or zombie ``advancing``)."""
        with self.repository.database.connect() as connection:
            rows = connection.execute(
                "SELECT id FROM director_runs WHERE status IN ('running', 'advancing')"
            ).fetchall()
        return tuple(str(row["id"]) for row in rows)

    def mark_recovered(self, run_id: str) -> None:
        """Flip a crash-stranded ``advancing`` run back to ``running`` so the
        driver can re-arm it from its persisted cursor."""
        with self.repository.database.transaction(immediate=True) as connection:
            connection.execute(
                """
                UPDATE director_runs SET status = 'running', updated_at = ?
                WHERE id = ? AND status = 'advancing'
                """,
                (_now(), run_id),
            )

    # ------------------------------------------------------------------
    # Driver step outcomes
    # ------------------------------------------------------------------

    def _next_step_number(self, run: dict[str, Any]) -> int:
        return len(run["steps"]) + 1

    def _record_step(
        self,
        *,
        run_id: str,
        step_number: int,
        chapter_id: str,
        status: str,
        reason_code: str,
        selected_candidate_id: str | None,
        calls_made: int,
    ) -> None:
        now = _now()
        with self.repository.database.transaction() as connection:
            connection.execute(
                """
                INSERT INTO director_run_steps (
                    id, run_id, step_number, chapter_id, status, reason_code,
                    selected_candidate_id, calls_made, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    str(uuid4()),
                    run_id,
                    step_number,
                    chapter_id,
                    status,
                    reason_code,
                    selected_candidate_id,
                    calls_made,
                    now,
                ),
            )

    def _update_step_status(
        self,
        *,
        run_id: str,
        step_number: int,
        status: str,
        reason_code: str,
        selected_candidate_id: str | None = None,
    ) -> None:
        with self.repository.database.transaction() as connection:
            connection.execute(
                """
                UPDATE director_run_steps
                SET status = ?, reason_code = ?, selected_candidate_id = ?
                WHERE run_id = ? AND step_number = ?
                """,
                (status, reason_code, selected_candidate_id, run_id, step_number),
            )

    def has_committed_step(self, run_id: str, chapter_id: str) -> dict | None:
        """Earliest ``committed`` step row of a run for one chapter, if any.

        The driver uses this as its restart checkpoint: a committed step
        means a previous process already accepted a candidate for the chapter
        (or at least pre-recorded the placeholder before accepting), so the
        chapter must never be accepted twice.
        """
        with self.repository.database.connect() as connection:
            row = connection.execute(
                """
                SELECT * FROM director_run_steps
                WHERE run_id = ? AND chapter_id = ? AND status = 'committed'
                ORDER BY step_number
                LIMIT 1
                """,
                (run_id, chapter_id),
            ).fetchone()
        return dict(row) if row is not None else None

    def chapter_has_accepted_candidate(self, chapter_id: str) -> bool:
        """Whether a canonical commit really happened for the chapter.

        The truth for "the accept took effect" is a candidate row flipped to
        ``accepted`` inside the accept's own immediate transaction — never the
        chapter revision, which an author edit also increments.
        """
        with self.repository.database.connect() as connection:
            row = connection.execute(
                """
                SELECT 1 FROM candidates
                WHERE chapter_id = ? AND status = 'accepted'
                LIMIT 1
                """,
                (chapter_id,),
            ).fetchone()
        return row is not None

    def has_committed_event(self, run_id: str, chapter_id: str) -> bool:
        """Whether the ledger already carries this chapter's ``committed``
        event (used as idempotence guard by the crash-recovery carry-forward,
        so a crash between the event write and the cursor write never emits
        the same chapter's commit twice)."""
        with self.repository.database.connect() as connection:
            row = connection.execute(
                """
                SELECT 1 FROM director_events
                WHERE run_id = ? AND chapter_id = ? AND event_type = 'committed'
                LIMIT 1
                """,
                (run_id, chapter_id),
            ).fetchone()
        return row is not None

    def open_approval(self, run: dict[str, Any], result: DirectorStepResult) -> dict[str, Any]:
        """Park a manual run on the selected candidate awaiting author
        approval. No Canon change happens here — only the candidate row
        (created by the step) and this park record."""
        pending = self.pending.get(run["id"])
        if pending:
            return run
        self.pending.create(
            run_id=run["id"],
            candidate_id=result.selected_candidate_id,  # type: ignore[arg-type]
            chapter_id=result.chapter_id,
            chapter_number=self._chapter_number_for_step(run, result.chapter_id),
        )
        step_number = self._next_step_number(run)
        self._record_step(
            run_id=run["id"],
            step_number=step_number,
            chapter_id=result.chapter_id,
            status="awaiting_approval",
            reason_code="awaiting_approval",
            selected_candidate_id=result.selected_candidate_id,
            calls_made=result.calls_made,
        )
        if (
            self.events.append_with_run_update(
                run_id=run["id"],
                event_type="awaiting_approval",
                run_updates={
                    "status": "awaiting_approval",
                    "updated_at": _now(),
                },
                chapter_id=result.chapter_id,
                chapter_number=self._chapter_number_for_step(run, result.chapter_id),
                payload={
                    "candidate_id": result.selected_candidate_id,
                    "requested_count": result.requested_count,
                    "calls_made": result.calls_made,
                },
                run_where="status = 'running'",
                run_where_params=(),
            )
            is None
        ):
            raise DirectorRunStateError(run["id"], "changed_concurrently")
        return self.get_run(run["id"])

    def _chapter_number_for_step(self, run: dict[str, Any], chapter_id: str) -> int | None:
        project = self.repository.get_project(run["project_id"])
        if project is None:
            return None
        for chapter in project.chapters:
            if chapter.id == chapter_id:
                return chapter.number
        return None

    def pause_quality(self, run: dict[str, Any], result: DirectorStepResult) -> dict[str, Any]:
        """Pause the run because no candidate passed the quality gate. Canon
        is untouched."""
        return self.pause_with_reason(
            run,
            chapter_id=result.chapter_id,
            chapter_number=self._chapter_number_for_step(run, result.chapter_id),
            reason_code=result.reason_code,
            calls_made=result.calls_made,
        )

    def pause_with_reason(
        self,
        run: dict[str, Any],
        *,
        chapter_id: str | None,
        chapter_number: int | None,
        reason_code: str,
        calls_made: int,
        step_number: int | None = None,
    ) -> dict[str, Any]:
        """Record a paused step and park the run; ``reason_code`` lands in
        both the step row and the ``paused`` event.

        The status flip and the ``paused`` event are written in one immediate
        transaction (never a visible ``paused`` without its event). When the
        caller already recorded the step row (the driver's stale-revision
        path reuses its committed placeholder), pass its ``step_number`` to
        skip the fresh insert.
        """
        if step_number is None:
            step_number = self._next_step_number(run)
            self._record_step(
                run_id=run["id"],
                step_number=step_number,
                chapter_id=chapter_id or "",
                status="paused",
                reason_code=reason_code,
                selected_candidate_id=None,
                calls_made=calls_made,
            )
        if (
            self.events.append_with_run_update(
                run_id=run["id"],
                event_type="paused",
                run_updates={
                    "status": "paused",
                    "stop_reason": reason_code,
                    "updated_at": _now(),
                },
                chapter_id=chapter_id,
                chapter_number=chapter_number,
                payload={"reason": reason_code},
                run_where="status = 'running'",
                run_where_params=(),
            )
            is None
        ):
            raise DirectorRunStateError(run["id"], "changed_concurrently")
        return self.get_run(run["id"])

    def park_awaiting(self, run_id: str) -> dict[str, Any]:
        """Re-park a manual run on its existing pending approval (used after
        a pause/resume cycle: nothing is regenerated)."""
        run = self.get_run(run_id)
        pending = run["pending_approval"]
        if pending is None:
            return run
        if (
            self.events.append_with_run_update(
                run_id=run_id,
                event_type="awaiting_approval",
                run_updates={
                    "status": "awaiting_approval",
                    "updated_at": _now(),
                },
                chapter_id=pending["chapter_id"],
                chapter_number=pending["chapter_number"],
                payload={"candidate_id": pending["candidate_id"]},
                run_where="status = 'running'",
                run_where_params=(),
            )
            is None
        ):
            raise DirectorRunStateError(run_id, "changed_concurrently")
        return self.get_run(run_id)

    def finish_committed(
        self,
        run: dict[str, Any],
        result: DirectorStepResult,
        accept: AcceptResult,
        applied_state: Any,
    ) -> dict[str, Any]:
        """Record a driver-committed chapter and advance the run cursor.

        The commit itself was performed (and is atomic) inside
        ``CreationService.accept_candidate``; this only updates the run's
        own ledger and fields, so a failure here can never corrupt Canon.

        Ledger ordering: the ``committed`` and ``state_updated`` events are
        durable before any status change, and the terminal ``completed``
        event is written in the same immediate transaction as the
        ``completed`` flip — a poller that sees the run finished is
        guaranteed the full ledger. The driver pre-records this chapter's
        step row before accepting (exactly-once restart guard), so when it
        already exists it is reused, never re-inserted.
        """
        run_id = run["id"]
        step = self.has_committed_step(run_id, result.chapter_id)
        if step is not None:
            step_number = step["step_number"]
            self._update_step_status(
                run_id=run_id,
                step_number=step_number,
                status="committed",
                reason_code="winner_selected",
                selected_candidate_id=result.selected_candidate_id,
            )
        else:
            step_number = self._next_step_number(run)
            self._record_step(
                run_id=run_id,
                step_number=step_number,
                chapter_id=result.chapter_id,
                status="committed",
                reason_code="winner_selected",
                selected_candidate_id=result.selected_candidate_id,
                calls_made=result.calls_made,
            )
        completed = run["completed_chapters"] + 1
        finished = completed >= run["requested_chapters"]
        chapter_number = self._chapter_number_for_step(run, result.chapter_id)
        self._emit(
            run_id,
            "committed",
            chapter_id=result.chapter_id,
            chapter_number=chapter_number,
            payload={
                "candidate_id": result.selected_candidate_id,
                "chapter_revision": accept.chapter.revision,
                "completed_chapters": completed,
                "requested_chapters": run["requested_chapters"],
            },
        )
        state_payload: dict[str, Any] = {
            "chapter_revision": accept.chapter.revision,
        }
        if applied_state is not None:
            state_payload["version"] = applied_state.version
            state_payload["characters"] = len(applied_state.state.get("characters", []))
        self._emit(
            run_id,
            "state_updated",
            chapter_id=result.chapter_id,
            chapter_number=chapter_number,
            payload=state_payload,
        )
        now = _now()
        if finished:
            self.events.append_with_run_update(
                run_id=run_id,
                event_type="completed",
                run_updates={
                    "status": "completed",
                    "completed_chapters": completed,
                    "next_chapter_number": run["next_chapter_number"] + 1,
                    "stop_reason": None,
                    "updated_at": now,
                },
                payload={
                    "completed_chapters": completed,
                    "requested_chapters": run["requested_chapters"],
                },
            )
        else:
            # No terminal event accompanies a mid-run flip back to running;
            # the committed/state_updated events are already durable, so a
            # plain immediate status UPDATE cannot race the ledger.
            with self.repository.database.transaction(immediate=True) as connection:
                connection.execute(
                    """
                    UPDATE director_runs
                    SET status = 'running', completed_chapters = ?,
                        next_chapter_number = ?, stop_reason = NULL, updated_at = ?
                    WHERE id = ?
                    """,
                    (
                        completed,
                        run["next_chapter_number"] + 1,
                        now,
                        run_id,
                    ),
                )
        return self.get_run(run_id)

    def on_candidate_decision(
        self,
        candidate_id: str,
        *,
        accepted: bool,
        accept_result: AcceptResult | None = None,
    ) -> dict[str, Any] | None:
        """Hook fired by the API after the author accepted/rejected a
        candidate of a manual run. Returns the updated run when the candidate
        released a parked run, None otherwise (non-run candidate)."""
        pending = self.pending.for_candidate(candidate_id)
        if pending is None:
            return None
        run_id = pending["run_id"]
        self.pending.delete(run_id)
        run = self.get_run(run_id)
        if run["status"] != "awaiting_approval":
            # Run moved on (cancelled etc.); nothing more to drive.
            return run

        step_number = self._next_step_number(run) - 1
        if accepted and accept_result is not None:
            self._update_step_status(
                run_id=run_id,
                step_number=step_number,
                status="committed",
                reason_code="winner_selected",
                selected_candidate_id=candidate_id,
            )
            completed = run["completed_chapters"] + 1
            finished = completed >= run["requested_chapters"]
            chapter_number = pending["chapter_number"]
            self._emit(
                run_id,
                "committed",
                chapter_id=pending["chapter_id"],
                chapter_number=chapter_number,
                payload={
                    "candidate_id": candidate_id,
                    "chapter_revision": accept_result.chapter.revision,
                    "completed_chapters": completed,
                    "requested_chapters": run["requested_chapters"],
                },
            )
            self._emit(
                run_id,
                "state_updated",
                chapter_id=pending["chapter_id"],
                chapter_number=chapter_number,
                payload={
                    "chapter_revision": accept_result.chapter.revision,
                    "state_candidate_id": (
                        accept_result.state_candidate.id
                        if accept_result.state_candidate is not None
                        else None
                    ),
                },
            )
            now = _now()
            if finished:
                # Terminal flip + completed event are one durable unit.
                self.events.append_with_run_update(
                    run_id=run_id,
                    event_type="completed",
                    run_updates={
                        "status": "completed",
                        "completed_chapters": completed,
                        "next_chapter_number": run["next_chapter_number"] + 1,
                        "stop_reason": None,
                        "updated_at": now,
                    },
                    payload={
                        "completed_chapters": completed,
                        "requested_chapters": run["requested_chapters"],
                    },
                    run_where="status = 'awaiting_approval'",
                    run_where_params=(),
                )
            else:
                # No terminal event accompanies the flip back to running;
                # committed/state_updated are already durable.
                with self.repository.database.transaction(
                    immediate=True
                ) as connection:
                    connection.execute(
                        """
                        UPDATE director_runs
                        SET status = 'running', completed_chapters = ?,
                            next_chapter_number = ?, stop_reason = NULL,
                            updated_at = ?
                        WHERE id = ?
                        """,
                        (
                            completed,
                            run["next_chapter_number"] + 1,
                            now,
                            run_id,
                        ),
                    )
            return self.get_run(run_id)

        # Rejected: mark the step, arm the run to regenerate the same chapter.
        self._update_step_status(
            run_id=run_id,
            step_number=step_number,
            status="paused",
            reason_code="candidate_rejected",
            selected_candidate_id=candidate_id,
        )
        self._emit(
            run_id,
            "candidate_rejected",
            chapter_id=pending["chapter_id"],
            chapter_number=pending["chapter_number"],
            payload={"candidate_id": candidate_id},
        )
        updated = self._transition(
            run_id, allowed=("awaiting_approval",), target="running", reason=None
        )
        return updated

    def _chapter_for_number(self, project_id: str, number: int) -> Chapter:
        project = self.repository.get_project(project_id)
        if project is None:
            raise RepositoryNotFoundError(f"project {project_id} was not found")
        by_number = {chapter.number: chapter for chapter in project.chapters}
        while number not in by_number:
            chapter = self.repository.create_chapter(project_id)
            by_number[chapter.number] = chapter
        return by_number[number]