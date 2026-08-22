from __future__ import annotations

import sqlite3
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from .director_service import DirectorService, DirectorStepResult
from .models import Chapter
from .repository import NovelRepository, RepositoryNotFoundError


def _now() -> str:
    return datetime.now(UTC).isoformat()


class DirectorRunStateError(RuntimeError):
    def __init__(self, run_id: str, status: str) -> None:
        self.run_id = run_id
        self.status = status
        super().__init__(f"director run {run_id} is {status}")


class DirectorRunService:
    """Persistent, chapter-atomic driver around the single-step Director."""

    def __init__(self, repository: NovelRepository, director: DirectorService) -> None:
        self.repository = repository
        self.director = director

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
                    reject_on_warn, stop_reason, created_at, updated_at
                ) VALUES (?, ?, 'running', ?, 0, ?, ?, ?, ?, ?, ?, ?, NULL, ?, ?)
                """,
                (
                    run_id, project_id, chapter_count, first_unwritten,
                    instruction, mode, candidate_count, min_overall_score,
                    max_provider_calls_per_chapter, int(reject_on_warn), now, now,
                ),
            )
        return self.get_run(run_id)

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

        ``advancing`` is included: it is the in-flight state a run is left in
        when the process dies mid-step, so after a restart the frontend can
        rediscover that run and resume it (resume accepts ``advancing``).
        """
        if self.repository.get_project(project_id) is None:
            raise RepositoryNotFoundError(f"project {project_id} was not found")
        with self.repository.database.connect() as connection:
            row = connection.execute(
                """
                SELECT * FROM director_runs
                WHERE project_id = ?
                  AND status IN ('running', 'paused', 'advancing')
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

    @staticmethod
    def _serialize_run(row: sqlite3.Row, steps: list) -> dict[str, Any]:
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

    def advance(self, run_id: str) -> tuple[dict[str, Any], DirectorStepResult]:
        run = self._claim(run_id)
        try:
            chapter = self._chapter_for_number(
                run["project_id"], run["next_chapter_number"]
            )
            result = self.director.run_step(
                chapter_id=chapter.id,
                instruction=run["instruction"],
                mode=run["mode"],
                candidate_count=run["candidate_count"],
                min_overall_score=run["min_overall_score"],
                max_provider_calls=run["max_provider_calls_per_chapter"],
                reject_on_warn=run["reject_on_warn"],
            )
        except Exception as error:
            self._fail_claim(run_id, error.__class__.__name__)
            raise

        committed = result.status == "committed"
        completed = run["completed_chapters"] + (1 if committed else 0)
        if result.status == "paused":
            next_status = "paused"
            stop_reason = result.reason_code
        elif completed >= run["requested_chapters"]:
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
                    len(run["steps"]) + 1,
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
                    run["next_chapter_number"] + (1 if committed else 0),
                    stop_reason,
                    now,
                    run_id,
                ),
            )
        return self.get_run(run_id), result

    def pause(self, run_id: str) -> dict[str, Any]:
        return self._transition(
            run_id, allowed=("running",), target="paused", reason="user_paused"
        )

    def resume(self, run_id: str) -> dict[str, Any]:
        """Resume a run.

        ``paused`` is the explicit user pause. ``advancing`` is the in-flight
        state a run is stranded in when the process dies or restarts mid-step
        — no step is actually executing anymore (the claim is not ownerless in
        the DB but nothing is driving it), so resuming re-arms the run and
        lets the frontend drive the next step.
        """
        return self._transition(
            run_id, allowed=("paused", "advancing"), target="running", reason=None
        )

    def cancel(self, run_id: str) -> dict[str, Any]:
        return self._transition(
            run_id,
            allowed=("running", "paused"),
            target="cancelled",
            reason="user_cancelled",
        )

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

    def _chapter_for_number(self, project_id: str, number: int) -> Chapter:
        project = self.repository.get_project(project_id)
        if project is None:
            raise RepositoryNotFoundError(f"project {project_id} was not found")
        by_number = {chapter.number: chapter for chapter in project.chapters}
        while number not in by_number:
            chapter = self.repository.create_chapter(project_id)
            by_number[chapter.number] = chapter
        return by_number[number]
