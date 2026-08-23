from __future__ import annotations

import json
import sqlite3
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from .database import Database
from .evaluation import EvaluationResult, eval_to_dict
from .models import (
    AcceptResult,
    AppliedState,
    Blueprint,
    BlueprintAcceptResult,
    BlueprintCandidate,
    BlueprintChapterPlan,
    BlueprintCharacter,
    Candidate,
    CandidateContext,
    CandidateListItem,
    CandidateMetrics,
    Chapter,
    Commit,
    NarrativeStateSnapshot,
    Project,
    StateAcceptResult,
    StateCandidate,
)


class RepositoryNotFoundError(LookupError):
    pass


class StaleRevisionError(RuntimeError):
    def __init__(self, expected_revision: int, actual_revision: int) -> None:
        self.expected_revision = expected_revision
        self.actual_revision = actual_revision
        super().__init__(
            f"stale chapter revision: expected {expected_revision}, actual {actual_revision}"
        )


class StaleCandidateStatusError(RuntimeError):
    """Raised when a candidate is no longer pending at mutation time.

    Single home for this error is repository.py: the conditional status UPDATEs
    (reject, and by extension accept) arbitrate the pending state, and api.py
    maps this to HTTP 409 "candidate_not_pending".
    """

    def __init__(self, candidate_id: str, status: str) -> None:
        self.candidate_id = candidate_id
        self.status = status
        super().__init__(
            f"candidate {candidate_id} is already {status}; only pending "
            "candidates can be rejected"
        )


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="microseconds")


def _chapter_from_row(row: sqlite3.Row) -> Chapter:
    return Chapter(
        id=row["id"],
        project_id=row["project_id"],
        number=row["number"],
        title=row["title"],
        canon_text=row["canon_text"],
        revision=row["revision"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


def _candidate_from_row(row: sqlite3.Row) -> Candidate:
    return Candidate(
        id=row["id"],
        chapter_id=row["chapter_id"],
        instruction=row["instruction"],
        content=row["content"],
        source_revision=row["source_revision"],
        status=row["status"],
        created_at=row["created_at"],
        accepted_at=row["accepted_at"],
    )


def _candidate_context_from_row(row: sqlite3.Row) -> CandidateContext:
    return CandidateContext(
        candidate_id=row["candidate_id"],
        run_id=row["run_id"] or "",
        batch_fingerprint=row["batch_fingerprint"],
        index_in_batch=row["index_in_batch"],
        requested_count=row["requested_count"],
        provider_name=row["provider_name"],
        calls_made=row["calls_made"],
        instruction=row["instruction"],
        created_at=row["created_at"],
    )


def _candidate_metrics_from_row(row: sqlite3.Row) -> CandidateMetrics:
    return CandidateMetrics(
        candidate_id=row["candidate_id"],
        evaluator_version=row["evaluator_version"],
        dimensions_json=row["dimensions_json"],
        issues_json=row["issues_json"],
        overall_score=row["overall_score"],
        is_heuristic=bool(row["is_heuristic"]),
        disclaimer=row["disclaimer"],
        sampled=bool(row["sampled"]),
        sampled_input_chars=row["sampled_input_chars"],
        evaluated_at=row["evaluated_at"],
    )


def _commit_from_row(row: sqlite3.Row) -> Commit:
    return Commit(
        id=row["id"],
        chapter_id=row["chapter_id"],
        candidate_id=row["candidate_id"],
        chapter_revision=row["chapter_revision"],
        rollback_text=row["rollback_text"],
        committed_text=row["committed_text"],
        created_at=row["created_at"],
    )


def _snapshot_from_row(row: sqlite3.Row) -> NarrativeStateSnapshot:
    return NarrativeStateSnapshot(
        id=row["id"],
        project_id=row["project_id"],
        chapter_id=row["chapter_id"],
        chapter_revision=row["chapter_revision"],
        state=json.loads(row["state_json"]),
        created_at=row["created_at"],
    )


def _blueprint_candidate_from_row(row: sqlite3.Row) -> BlueprintCandidate:
    return BlueprintCandidate(
        id=row["id"],
        project_id=row["project_id"],
        premise=row["premise"],
        characters=tuple(
            BlueprintCharacter(**item)
            for item in json.loads(row["characters_json"])
        ),
        world_rules=tuple(json.loads(row["world_rules_json"])),
        chapter_plans=tuple(
            BlueprintChapterPlan(**item)
            for item in json.loads(row["chapter_plans_json"])
        ),
        source_text=row["source_text"],
        source_format=row["source_format"],
        status=row["status"],
        created_at=row["created_at"],
        accepted_at=row["accepted_at"],
    )


def _blueprint_from_row(row: sqlite3.Row) -> Blueprint:
    return Blueprint(
        id=row["id"],
        project_id=row["project_id"],
        revision=row["revision"],
        premise=row["premise"],
        characters=tuple(
            BlueprintCharacter(**item)
            for item in json.loads(row["characters_json"])
        ),
        world_rules=tuple(json.loads(row["world_rules_json"])),
        chapter_plans=tuple(
            BlueprintChapterPlan(**item)
            for item in json.loads(row["chapter_plans_json"])
        ),
        source_text=row["source_text"],
        source_format=row["source_format"],
        candidate_id=row["candidate_id"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


def _fingerprint_from_json(raw: str | None) -> tuple[tuple[str, int], ...] | None:
    """Parse a stored canon fingerprint; ``None`` marks a legacy row that
    predates fingerprinting and must never be treated as fresh."""
    if raw is None:
        return None
    return tuple((item[0], int(item[1])) for item in json.loads(raw))


def _state_candidate_from_row(row: sqlite3.Row) -> StateCandidate:
    return StateCandidate(
        id=row["id"],
        project_id=row["project_id"],
        chapter_id=row["chapter_id"],
        chapter_revision=row["chapter_revision"],
        source_commit_id=row["source_commit_id"],
        state=json.loads(row["state_json"]),
        status=row["status"],
        created_at=row["created_at"],
        accepted_at=row["accepted_at"],
        canon_fingerprint=_fingerprint_from_json(row["canon_fingerprint_json"]),
    )


def _applied_state_from_row(row: sqlite3.Row) -> AppliedState:
    return AppliedState(
        id=row["id"],
        project_id=row["project_id"],
        version=row["version"],
        state=json.loads(row["state_json"]),
        source_candidate_id=row["source_candidate_id"],
        source_chapter_id=row["source_chapter_id"],
        source_chapter_revision=row["source_chapter_revision"],
        source_commit_id=row["source_commit_id"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
        canon_fingerprint=_fingerprint_from_json(row["canon_fingerprint_json"]),
    )


def _chapter_revisions(
    connection: sqlite3.Connection, project_id: str
) -> dict[str, int]:
    """Map of chapter id → current revision for a project's whole Canon."""
    return {
        row["id"]: row["revision"]
        for row in connection.execute(
            "SELECT id, revision FROM chapters WHERE project_id = ?",
            (project_id,),
        )
    }


class NovelRepository:
    def __init__(self, database_path: str | Path) -> None:
        self.database = Database(database_path)

    def create_project(self, *, title: str, premise: str, genre: str) -> Project:
        project_id = str(uuid4())
        chapter_id = str(uuid4())
        now = _now()
        with self.database.transaction() as connection:
            connection.execute(
                """
                INSERT INTO projects (id, title, premise, genre, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (project_id, title, premise, genre, now, now),
            )
            connection.execute(
                """
                INSERT INTO chapters
                    (id, project_id, number, title, canon_text, revision, created_at, updated_at)
                VALUES (?, ?, 1, '未命名章节', '', 0, ?, ?)
                """,
                (chapter_id, project_id, now, now),
            )
        project = self.get_project(project_id)
        if project is None:
            raise RuntimeError("created project could not be loaded")
        return project

    def get_project(self, project_id: str) -> Project | None:
        with self.database.connect() as connection:
            project_row = connection.execute(
                "SELECT * FROM projects WHERE id = ?", (project_id,)
            ).fetchone()
            if project_row is None:
                return None
            chapter_rows = connection.execute(
                "SELECT * FROM chapters WHERE project_id = ? ORDER BY number",
                (project_id,),
            ).fetchall()
        return Project(
            id=project_row["id"],
            title=project_row["title"],
            premise=project_row["premise"],
            genre=project_row["genre"],
            created_at=project_row["created_at"],
            updated_at=project_row["updated_at"],
            chapters=tuple(_chapter_from_row(row) for row in chapter_rows),
        )

    def list_projects(self) -> tuple[Project, ...]:
        with self.database.connect() as connection:
            rows = connection.execute(
                "SELECT id FROM projects ORDER BY created_at DESC, rowid DESC"
            ).fetchall()
        return tuple(
            project
            for row in rows
            if (project := self.get_project(row["id"])) is not None
        )

    def create_chapter(
        self,
        project_id: str,
        *,
        title: str = "未命名章节",
    ) -> Chapter:
        """Create a new chapter for a project with the next in-project number.

        The next ``number`` is computed inside the same transaction as the
        insert, and the write path runs with a SQLite IMMEDIATE transaction so
        concurrent creations serialize instead of both picking the same
        ``MAX(number) + 1`` and colliding on ``UNIQUE(project_id, number)``.
        Raises :class:`RepositoryNotFoundError` when the project does not
        exist.
        """
        chapter_id = str(uuid4())
        now = _now()
        with self.database.transaction(immediate=True) as connection:
            project_row = connection.execute(
                "SELECT id FROM projects WHERE id = ?", (project_id,)
            ).fetchone()
            if project_row is None:
                raise RepositoryNotFoundError(f"project {project_id} was not found")
            next_row = connection.execute(
                "SELECT COALESCE(MAX(number), 0) + 1 AS next_number FROM chapters WHERE project_id = ?",
                (project_id,),
            ).fetchone()
            next_number = next_row["next_number"]
            connection.execute(
                """
                INSERT INTO chapters
                    (id, project_id, number, title, canon_text, revision, created_at, updated_at)
                VALUES (?, ?, ?, ?, '', 0, ?, ?)
                """,
                (chapter_id, project_id, next_number, title, now, now),
            )
            connection.execute(
                "UPDATE projects SET updated_at = ? WHERE id = ?",
                (now, project_id),
            )
        return self.get_chapter(chapter_id)

    def get_chapter(self, chapter_id: str) -> Chapter:
        with self.database.connect() as connection:
            row = connection.execute(
                "SELECT * FROM chapters WHERE id = ?", (chapter_id,)
            ).fetchone()
        if row is None:
            raise RepositoryNotFoundError(f"chapter {chapter_id} was not found")
        return _chapter_from_row(row)

    def get_previous_chapter(self, chapter_id: str) -> Chapter | None:
        """Return the chapter preceding ``chapter_id`` in the same project.

        The predecessor is the chapter with the largest ``number`` strictly
        below the given chapter's number. Raises
        :class:`RepositoryNotFoundError` when the chapter itself does not
        exist; returns ``None`` when the chapter is the first one.
        """
        with self.database.connect() as connection:
            row = connection.execute(
                "SELECT * FROM chapters WHERE id = ?", (chapter_id,)
            ).fetchone()
            if row is None:
                raise RepositoryNotFoundError(f"chapter {chapter_id} was not found")
            current = _chapter_from_row(row)
            previous = connection.execute(
                """
                SELECT * FROM chapters
                WHERE project_id = ? AND number < ?
                ORDER BY number DESC
                LIMIT 1
                """,
                (current.project_id, current.number),
            ).fetchone()
        return _chapter_from_row(previous) if previous is not None else None

    def update_chapter(
        self,
        chapter_id: str,
        *,
        title: str,
        canon_text: str,
        expected_revision: int,
    ) -> Chapter:
        now = _now()
        with self.database.transaction() as connection:
            result = connection.execute(
                """
                UPDATE chapters
                SET title = ?, canon_text = ?, revision = revision + 1, updated_at = ?
                WHERE id = ? AND revision = ?
                """,
                (title, canon_text, now, chapter_id, expected_revision),
            )
            if result.rowcount == 0:
                row = connection.execute(
                    "SELECT revision FROM chapters WHERE id = ?", (chapter_id,)
                ).fetchone()
                if row is None:
                    raise RepositoryNotFoundError(f"chapter {chapter_id} was not found")
                raise StaleRevisionError(expected_revision, row["revision"])
            connection.execute(
                "UPDATE projects SET updated_at = ? WHERE id = (SELECT project_id FROM chapters WHERE id = ?)",
                (now, chapter_id),
            )
        return self.get_chapter(chapter_id)

    def create_candidate(
        self,
        *,
        chapter_id: str,
        instruction: str,
        content: str,
        source_revision: int,
    ) -> Candidate:
        candidate_id = str(uuid4())
        now = _now()
        with self.database.transaction() as connection:
            connection.execute(
                """
                INSERT INTO candidates
                    (id, chapter_id, instruction, content, source_revision, status, created_at)
                VALUES (?, ?, ?, ?, ?, 'pending', ?)
                """,
                (candidate_id, chapter_id, instruction, content, source_revision, now),
            )
        return self.get_candidate(candidate_id)

    def get_candidate(self, candidate_id: str) -> Candidate:
        with self.database.connect() as connection:
            row = connection.execute(
                "SELECT * FROM candidates WHERE id = ?", (candidate_id,)
            ).fetchone()
        if row is None:
            raise RepositoryNotFoundError(f"candidate {candidate_id} was not found")
        return _candidate_from_row(row)

    # ------------------------------------------------------------------
    # Candidate batches: contexts and mechanical metrics
    # ------------------------------------------------------------------

    def create_candidate_context(
        self,
        *,
        candidate_id: str,
        run_id: str,
        batch_fingerprint: str,
        index_in_batch: int,
        requested_count: int,
        provider_name: str,
        calls_made: int,
        instruction: str,
    ) -> CandidateContext:
        context_id = str(uuid4())
        now = _now()
        with self.database.transaction() as connection:
            connection.execute(
                """
                INSERT INTO candidate_contexts
                    (id, candidate_id, run_id, batch_fingerprint, index_in_batch,
                     requested_count, provider_name, calls_made, instruction, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    context_id,
                    candidate_id,
                    run_id,
                    batch_fingerprint,
                    index_in_batch,
                    requested_count,
                    provider_name,
                    calls_made,
                    instruction,
                    now,
                ),
            )
        return CandidateContext(
            candidate_id=candidate_id,
            run_id=run_id,
            batch_fingerprint=batch_fingerprint,
            index_in_batch=index_in_batch,
            requested_count=requested_count,
            provider_name=provider_name,
            calls_made=calls_made,
            instruction=instruction,
            created_at=now,
        )

    def create_candidate_metrics(
        self, *, candidate_id: str, result: EvaluationResult
    ) -> CandidateMetrics:
        metrics_id = str(uuid4())
        data = eval_to_dict(result)
        with self.database.transaction() as connection:
            connection.execute(
                """
                INSERT INTO candidate_metrics
                    (id, candidate_id, evaluator_version, dimensions_json,
                     issues_json, overall_score, is_heuristic, disclaimer,
                     sampled, sampled_input_chars, evaluated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    metrics_id,
                    candidate_id,
                    data["evaluator_version"],
                    json.dumps(data["dimensions"], ensure_ascii=False),
                    json.dumps(data["issues"], ensure_ascii=False),
                    data["overall_score"],
                    int(data["is_heuristic"]),
                    data["disclaimer"],
                    int(data["sampled"]),
                    int(data["sampled_input_chars"]),
                    data["evaluated_at"],
                ),
            )
        metrics = self.get_candidate_metrics(candidate_id)
        if metrics is None:
            raise RuntimeError("created candidate metrics could not be loaded")
        return metrics

    def get_candidate_context(self, candidate_id: str) -> CandidateContext | None:
        with self.database.connect() as connection:
            row = connection.execute(
                "SELECT * FROM candidate_contexts WHERE candidate_id = ?",
                (candidate_id,),
            ).fetchone()
        return _candidate_context_from_row(row) if row is not None else None

    def get_candidate_metrics(self, candidate_id: str) -> CandidateMetrics | None:
        with self.database.connect() as connection:
            row = connection.execute(
                "SELECT * FROM candidate_metrics WHERE candidate_id = ?",
                (candidate_id,),
            ).fetchone()
        return _candidate_metrics_from_row(row) if row is not None else None

    def list_candidates(self, chapter_id: str) -> tuple[CandidateListItem, ...]:
        """List a chapter's candidates under a stable ordering contract.

        Ordering guarantees (never derived from random ids or microsecond-tied
        ``created_at`` values):

        * Newest generation first. The base order is SQLite ``rowid``
          descending, i.e. the true insertion order, which is monotonic by
          construction and independent of wall-clock resolution.
        * Batch grouping uses the unique per-request ``run_id`` (persisted in
          ``candidate_contexts``), never the content-addressed
          ``batch_fingerprint``: two identical requests are two separate
          batches and their candidates never interleave.
        * Within the same batch, candidates appear in generation order
          (``index_in_batch`` ascending), so the UI can always tell which
          candidate was produced first.
        * Candidates created through the legacy single path have no batch
          context (context/metrics come back ``None``); each forms its own
          single-item group and never interleaves a batch.

        The chapter itself is checked by the caller (get_chapter) before this
        is called.
        """
        with self.database.connect() as connection:
            rows = connection.execute(
                """
                SELECT rowid AS _insertion_order, c.*
                FROM candidates c
                WHERE c.chapter_id = ?
                ORDER BY c.rowid DESC
                """,
                (chapter_id,),
            ).fetchall()
        items = (
            CandidateListItem(
                candidate=_candidate_from_row(row),
                context=self.get_candidate_context(row["id"]),
                metrics=self.get_candidate_metrics(row["id"]),
            )
            for row in rows
        )
        # Group by the unique batch run id (or by candidate for standalone
        # rows), preserving the newest-first insertion order of the groups.
        # batch_fingerprint is content-addressed and may be shared by distinct
        # batches, so it must never be used as a grouping key.
        groups: dict[str, list[CandidateListItem]] = {}
        for item in items:
            context_run_id = (
                item.context.run_id if item.context is not None else ""
            )
            key = (
                context_run_id
                if context_run_id
                else f"standalone:{item.candidate.id}"
            )
            groups.setdefault(key, []).append(item)
        ordered: list[CandidateListItem] = []
        for group in groups.values():
            if group[0].context is None:
                # Legacy single candidate: its own group of one.
                ordered.append(group[0])
            else:
                # Same-batch candidates: stable generation order, not rowid.
                ordered.extend(
                    sorted(group, key=lambda item: item.context.index_in_batch)
                )
        return tuple(ordered)

    def reject_candidate(self, candidate_id: str) -> Candidate:
        """Mark a pending candidate as rejected.

        Runs in an IMMEDIATE write transaction and flips the status through a
        conditional ``WHERE status = 'pending'`` update, so a concurrent
        accept/reject serializes: only one caller wins the pending state and
        the loser raises :class:`StaleCandidateStatusError` (409 upstream).
        """
        with self.database.transaction(immediate=True) as connection:
            updated = connection.execute(
                """
                UPDATE candidates SET status = 'rejected'
                WHERE id = ? AND status = 'pending'
                """,
                (candidate_id,),
            )
            if updated.rowcount == 0:
                row = connection.execute(
                    "SELECT id, status FROM candidates WHERE id = ?", (candidate_id,)
                ).fetchone()
                if row is None:
                    raise RepositoryNotFoundError(
                        f"candidate {candidate_id} was not found"
                    )
                raise StaleCandidateStatusError(candidate_id, row["status"])
        return self.get_candidate(candidate_id)

    def delete_candidates(self, candidate_ids: tuple[str, ...]) -> None:
        """Delete the given candidates in one transaction (purge of a batch).

        Context and metrics rows cascade via foreign keys. Empty input is a
        no-op.
        """
        if not candidate_ids:
            return
        placeholders = ", ".join("?" for _ in candidate_ids)
        with self.database.transaction() as connection:
            connection.execute(
                f"DELETE FROM candidates WHERE id IN ({placeholders})",
                candidate_ids,
            )

    def list_commits(self, chapter_id: str) -> tuple[Commit, ...]:
        with self.database.connect() as connection:
            rows = connection.execute(
                "SELECT * FROM commits WHERE chapter_id = ? ORDER BY chapter_revision",
                (chapter_id,),
            ).fetchall()
        return tuple(_commit_from_row(row) for row in rows)

    def get_latest_commit(self, chapter_id: str) -> Commit | None:
        with self.database.connect() as connection:
            row = connection.execute(
                """
                SELECT * FROM commits
                WHERE chapter_id = ?
                ORDER BY chapter_revision DESC
                LIMIT 1
                """,
                (chapter_id,),
            ).fetchone()
        return _commit_from_row(row) if row is not None else None

    def get_latest_state(self, project_id: str) -> NarrativeStateSnapshot | None:
        with self.database.connect() as connection:
            row = connection.execute(
                """
                SELECT * FROM narrative_state_snapshots
                WHERE project_id = ?
                ORDER BY created_at DESC, rowid DESC
                LIMIT 1
                """,
                (project_id,),
            ).fetchone()
        return _snapshot_from_row(row) if row is not None else None

    def accept_candidate(
        self,
        candidate_id: str,
        *,
        expected_chapter_revision: int,
        state: dict[str, object],
    ) -> AcceptResult:
        from .service import StaleCandidateError

        commit_id = str(uuid4())
        snapshot_id = str(uuid4())
        now = _now()
        # IMMEDIATE takes the write lock up front so a concurrent reject (also
        # IMMEDIATE) serializes instead of interleaving: exactly one of them
        # wins the pending state and the loser sees the final status.
        with self.database.transaction(immediate=True) as connection:
            candidate_row = connection.execute(
                "SELECT * FROM candidates WHERE id = ?", (candidate_id,)
            ).fetchone()
            if candidate_row is None:
                raise RepositoryNotFoundError(f"candidate {candidate_id} was not found")
            candidate = _candidate_from_row(candidate_row)
            if candidate.status != "pending":
                # Not pending (already accepted/rejected): surface as a stale
                # conflict so the API maps it to 409 instead of a generic 500.
                chapter_row = connection.execute(
                    "SELECT revision FROM chapters WHERE id = ?",
                    (candidate.chapter_id,),
                ).fetchone()
                chapter_revision = (
                    chapter_row["revision"]
                    if chapter_row is not None
                    else candidate.source_revision
                )
                raise StaleCandidateError(
                    candidate.source_revision, chapter_revision
                )
            chapter_row = connection.execute(
                "SELECT * FROM chapters WHERE id = ?", (candidate.chapter_id,)
            ).fetchone()
            if chapter_row is None:
                raise RepositoryNotFoundError(
                    f"chapter {candidate.chapter_id} was not found"
                )
            chapter = _chapter_from_row(chapter_row)
            if chapter.revision != expected_chapter_revision:
                raise StaleRevisionError(
                    expected_chapter_revision, chapter.revision
                )
            next_revision = chapter.revision + 1
            connection.execute(
                """
                UPDATE chapters
                SET canon_text = ?, revision = ?, updated_at = ?
                WHERE id = ?
                """,
                (candidate.content, next_revision, now, chapter.id),
            )
            connection.execute(
                "UPDATE candidates SET status = 'accepted', accepted_at = ? WHERE id = ?",
                (now, candidate.id),
            )
            connection.execute(
                """
                INSERT INTO commits
                    (id, chapter_id, candidate_id, chapter_revision, rollback_text, committed_text, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    commit_id,
                    chapter.id,
                    candidate.id,
                    next_revision,
                    chapter.canon_text,
                    candidate.content,
                    now,
                ),
            )
            connection.execute(
                """
                INSERT INTO narrative_state_snapshots
                    (id, project_id, chapter_id, chapter_revision, state_json, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    snapshot_id,
                    chapter.project_id,
                    chapter.id,
                    next_revision,
                    json.dumps(state, ensure_ascii=False),
                    now,
                ),
            )
            connection.execute(
                "UPDATE projects SET updated_at = ? WHERE id = ?",
                (now, chapter.project_id),
            )
        with self.database.connect() as connection:
            commit_row = connection.execute(
                "SELECT * FROM commits WHERE id = ?", (commit_id,)
            ).fetchone()
            snapshot_row = connection.execute(
                "SELECT * FROM narrative_state_snapshots WHERE id = ?",
                (snapshot_id,),
            ).fetchone()
        if commit_row is None or snapshot_row is None:
            raise RuntimeError("accepted candidate records could not be loaded")
        return AcceptResult(
            chapter=self.get_chapter(chapter.id),
            candidate=self.get_candidate(candidate.id),
            commit=_commit_from_row(commit_row),
            state_snapshot=_snapshot_from_row(snapshot_row),
        )

    # ------------------------------------------------------------------
    # Blueprint candidates / applied blueprints
    # ------------------------------------------------------------------

    def create_blueprint_candidate(
        self,
        *,
        project_id: str,
        premise: str,
        characters: list[BlueprintCharacter],
        world_rules: tuple[str, ...],
        chapter_plans: list[BlueprintChapterPlan],
        source_text: str,
        source_format: str,
    ) -> BlueprintCandidate:
        """Persist a normalized blueprint draft for a project.

        The project must exist, checked inside the same transaction as the
        insert. JSON columns are serialized with ``json.dumps(...,
        ensure_ascii=False)`` so CJK text round-trips unchanged.
        """
        candidate_id = str(uuid4())
        now = _now()
        with self.database.transaction() as connection:
            project_row = connection.execute(
                "SELECT id FROM projects WHERE id = ?", (project_id,)
            ).fetchone()
            if project_row is None:
                raise RepositoryNotFoundError(f"project {project_id} was not found")
            connection.execute(
                """
                INSERT INTO blueprint_candidates
                    (id, project_id, premise, characters_json, world_rules_json,
                     chapter_plans_json, source_text, source_format, status, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'pending', ?)
                """,
                (
                    candidate_id,
                    project_id,
                    premise,
                    json.dumps(
                        [asdict(character) for character in characters],
                        ensure_ascii=False,
                    ),
                    json.dumps(list(world_rules), ensure_ascii=False),
                    json.dumps(
                        [asdict(plan) for plan in chapter_plans],
                        ensure_ascii=False,
                    ),
                    source_text,
                    source_format,
                    now,
                ),
            )
        return self.get_blueprint_candidate(candidate_id)

    def list_blueprint_candidates(
        self, project_id: str
    ) -> tuple[BlueprintCandidate, ...]:
        with self.database.connect() as connection:
            rows = connection.execute(
                """
                SELECT * FROM blueprint_candidates
                WHERE project_id = ?
                ORDER BY created_at DESC, rowid DESC
                """,
                (project_id,),
            ).fetchall()
        return tuple(_blueprint_candidate_from_row(row) for row in rows)

    def get_blueprint_candidate(self, candidate_id: str) -> BlueprintCandidate:
        with self.database.connect() as connection:
            row = connection.execute(
                "SELECT * FROM blueprint_candidates WHERE id = ?", (candidate_id,)
            ).fetchone()
        if row is None:
            raise RepositoryNotFoundError(
                f"blueprint candidate {candidate_id} was not found"
            )
        return _blueprint_candidate_from_row(row)

    def reject_blueprint_candidate(self, candidate_id: str) -> BlueprintCandidate:
        """Mark a pending blueprint candidate as rejected.

        Runs in an IMMEDIATE write transaction and flips the status through a
        conditional ``WHERE status = 'pending'`` update, so a concurrent
        accept/reject serializes: only one caller wins the pending state and
        the loser raises :class:`StaleBlueprintCandidateError` (409 upstream).
        """
        from .service import StaleBlueprintCandidateError

        with self.database.transaction(immediate=True) as connection:
            row = connection.execute(
                "SELECT * FROM blueprint_candidates WHERE id = ?", (candidate_id,)
            ).fetchone()
            if row is None:
                raise RepositoryNotFoundError(
                    f"blueprint candidate {candidate_id} was not found"
                )
            candidate = _blueprint_candidate_from_row(row)
            if candidate.status != "pending":
                raise StaleBlueprintCandidateError(candidate.id, candidate.status)
            updated = connection.execute(
                """
                UPDATE blueprint_candidates SET status = 'rejected'
                WHERE id = ? AND status = 'pending'
                """,
                (candidate.id,),
            )
            if updated.rowcount == 0:  # pragma: no cover - defensive
                current = connection.execute(
                    "SELECT status FROM blueprint_candidates WHERE id = ?",
                    (candidate.id,),
                ).fetchone()
                if current is None:
                    raise RepositoryNotFoundError(
                        f"blueprint candidate {candidate_id} was not found"
                    )
                raise StaleBlueprintCandidateError(candidate.id, current["status"])
        return self.get_blueprint_candidate(candidate_id)

    def accept_blueprint_candidate(self, candidate_id: str) -> BlueprintAcceptResult:
        """Apply a pending blueprint candidate as the project's blueprint.

        Runs as a single IMMEDIATE write transaction so concurrent accept and
        reject calls serialize instead of racing. Arbitration happens through
        a conditional ``WHERE status = 'pending'`` update: exactly one caller
        wins the pending→accepted flip, and only that caller may upsert the
        blueprint row and bump ``revision``. Losers observe the final status
        and raise :class:`StaleBlueprintCandidateError` (409 upstream), so a
        formal blueprint can never end up pointing at a rejected candidate.
        Accepting a blueprint never creates or mutates chapters.
        """
        from .service import StaleBlueprintCandidateError

        blueprint_id = str(uuid4())
        now = _now()
        with self.database.transaction(immediate=True) as connection:
            row = connection.execute(
                "SELECT * FROM blueprint_candidates WHERE id = ?", (candidate_id,)
            ).fetchone()
            if row is None:
                raise RepositoryNotFoundError(
                    f"blueprint candidate {candidate_id} was not found"
                )
            candidate = _blueprint_candidate_from_row(row)
            if candidate.status != "pending":
                raise StaleBlueprintCandidateError(candidate.id, candidate.status)
            updated = connection.execute(
                """
                UPDATE blueprint_candidates SET status = 'accepted', accepted_at = ?
                WHERE id = ? AND status = 'pending'
                """,
                (now, candidate.id),
            )
            if updated.rowcount == 0:
                current = connection.execute(
                    "SELECT status FROM blueprint_candidates WHERE id = ?",
                    (candidate.id,),
                ).fetchone()
                if current is None:
                    raise RepositoryNotFoundError(
                        f"blueprint candidate {candidate_id} was not found"
                    )
                raise StaleBlueprintCandidateError(candidate.id, current["status"])
            connection.execute(
                """
                INSERT INTO blueprints
                    (id, project_id, revision, premise, characters_json,
                     world_rules_json, chapter_plans_json, source_text,
                     source_format, candidate_id, created_at, updated_at)
                VALUES (?, ?, 1, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(project_id) DO UPDATE SET
                    revision = revision + 1,
                    premise = excluded.premise,
                    characters_json = excluded.characters_json,
                    world_rules_json = excluded.world_rules_json,
                    chapter_plans_json = excluded.chapter_plans_json,
                    source_text = excluded.source_text,
                    source_format = excluded.source_format,
                    candidate_id = excluded.candidate_id,
                    updated_at = excluded.updated_at
                """,
                (
                    blueprint_id,
                    candidate.project_id,
                    candidate.premise,
                    json.dumps(
                        [asdict(character) for character in candidate.characters],
                        ensure_ascii=False,
                    ),
                    json.dumps(list(candidate.world_rules), ensure_ascii=False),
                    json.dumps(
                        [asdict(plan) for plan in candidate.chapter_plans],
                        ensure_ascii=False,
                    ),
                    candidate.source_text,
                    candidate.source_format,
                    candidate.id,
                    now,
                    now,
                ),
            )
            connection.execute(
                "UPDATE projects SET updated_at = ? WHERE id = ?",
                (now, candidate.project_id),
            )
        blueprint = self.get_applied_blueprint(candidate.project_id)
        if blueprint is None:
            raise RuntimeError("applied blueprint could not be loaded")
        return BlueprintAcceptResult(
            blueprint=blueprint,
            candidate=self.get_blueprint_candidate(candidate.id),
        )

    def get_applied_blueprint(self, project_id: str) -> Blueprint | None:
        with self.database.connect() as connection:
            row = connection.execute(
                "SELECT * FROM blueprints WHERE project_id = ?", (project_id,)
            ).fetchone()
        return _blueprint_from_row(row) if row is not None else None

    # ------------------------------------------------------------------
    # State candidates / applied narrative state
    # ------------------------------------------------------------------

    def create_state_candidate(
        self,
        *,
        project_id: str,
        chapter_id: str,
        chapter_revision: int,
        source_commit_id: str | None,
        state: dict[str, Any],
    ) -> StateCandidate:
        """Persist a pending narrative-state draft for a chapter.

        The project must exist, checked inside the same transaction as the
        insert. ``source_commit_id`` is kept as an audit reference without a
        foreign key, mirroring ``blueprints.candidate_id``.

        The candidate also captures its canonical dependency fingerprint: the
        id/revision of every chapter up to (and including) the source chapter.
        Because extraction inherits facts from earlier chapters, editing any
        of those chapters later must mark this candidate stale.
        """
        candidate_id = str(uuid4())
        now = _now()
        with self.database.transaction() as connection:
            project_row = connection.execute(
                "SELECT id FROM projects WHERE id = ?", (project_id,)
            ).fetchone()
            if project_row is None:
                raise RepositoryNotFoundError(f"project {project_id} was not found")
            chapter_row = connection.execute(
                "SELECT number FROM chapters WHERE id = ?", (chapter_id,)
            ).fetchone()
            if chapter_row is None:
                raise RepositoryNotFoundError(f"chapter {chapter_id} was not found")
            fingerprint = [
                [row["id"], row["revision"]]
                for row in connection.execute(
                    """
                    SELECT id, revision FROM chapters
                    WHERE project_id = ? AND number <= ?
                    ORDER BY number
                    """,
                    (project_id, chapter_row["number"]),
                )
            ]
            connection.execute(
                """
                INSERT INTO state_candidates
                    (id, project_id, chapter_id, chapter_revision, source_commit_id,
                     state_json, status, created_at, canon_fingerprint_json)
                VALUES (?, ?, ?, ?, ?, ?, 'pending', ?, ?)
                """,
                (
                    candidate_id,
                    project_id,
                    chapter_id,
                    chapter_revision,
                    source_commit_id,
                    json.dumps(state, ensure_ascii=False),
                    now,
                    json.dumps(fingerprint),
                ),
            )
        return self.get_state_candidate(candidate_id)

    def list_state_candidates(
        self, project_id: str
    ) -> tuple[StateCandidate, ...]:
        with self.database.connect() as connection:
            rows = connection.execute(
                """
                SELECT * FROM state_candidates
                WHERE project_id = ?
                ORDER BY created_at DESC, rowid DESC
                """,
                (project_id,),
            ).fetchall()
        return tuple(_state_candidate_from_row(row) for row in rows)

    def get_state_candidate(self, candidate_id: str) -> StateCandidate:
        with self.database.connect() as connection:
            row = connection.execute(
                "SELECT * FROM state_candidates WHERE id = ?", (candidate_id,)
            ).fetchone()
        if row is None:
            raise RepositoryNotFoundError(
                f"state candidate {candidate_id} was not found"
            )
        return _state_candidate_from_row(row)

    def reject_state_candidate(self, candidate_id: str) -> StateCandidate:
        """Mark a pending state candidate as rejected.

        Runs in an IMMEDIATE write transaction and flips the status through a
        conditional ``WHERE status = 'pending'`` update, so a concurrent
        accept/reject serializes: only one caller wins the pending state and
        the loser raises :class:`StateCandidateStateError` (409 upstream).
        """
        from .state_service import StateCandidateStateError

        with self.database.transaction(immediate=True) as connection:
            row = connection.execute(
                "SELECT * FROM state_candidates WHERE id = ?", (candidate_id,)
            ).fetchone()
            if row is None:
                raise RepositoryNotFoundError(
                    f"state candidate {candidate_id} was not found"
                )
            candidate = _state_candidate_from_row(row)
            if candidate.status != "pending":
                raise StateCandidateStateError(candidate.id, candidate.status)
            updated = connection.execute(
                """
                UPDATE state_candidates SET status = 'rejected'
                WHERE id = ? AND status = 'pending'
                """,
                (candidate.id,),
            )
            if updated.rowcount == 0:  # pragma: no cover - defensive
                current = connection.execute(
                    "SELECT status FROM state_candidates WHERE id = ?",
                    (candidate.id,),
                ).fetchone()
                if current is None:
                    raise RepositoryNotFoundError(
                        f"state candidate {candidate_id} was not found"
                    )
                raise StateCandidateStateError(candidate.id, current["status"])
        return self.get_state_candidate(candidate_id)

    def accept_state_candidate(self, candidate_id: str) -> StateAcceptResult:
        """Apply a pending state candidate as the project's applied state.

        Runs as a single IMMEDIATE write transaction so concurrent accept and
        reject calls serialize instead of racing. Arbitration happens through
        a conditional ``WHERE status = 'pending'`` update: exactly one caller
        wins the pending→accepted flip and may upsert the ``applied_states``
        row. The first application stores ``version = 1``; later applications
        bump ``version`` and replace the payload while keeping the original
        ``created_at``.

        Before applying, the candidate's canonical dependency fingerprint is
        re-checked against the project's current Canon inside the same write
        transaction. If any earlier chapter has moved since the candidate was
        generated, the accept is rejected with :class:`StaleStateCandidateError`
        (409 upstream) and the transaction rolls back, so the candidate stays
        pending. Candidates without a fingerprint (legacy rows) are never
        accepted silently as fresh.
        """
        from .state_service import StateCandidateStateError, StaleStateCandidateError

        applied_id = str(uuid4())
        now = _now()
        with self.database.transaction(immediate=True) as connection:
            row = connection.execute(
                "SELECT * FROM state_candidates WHERE id = ?", (candidate_id,)
            ).fetchone()
            if row is None:
                raise RepositoryNotFoundError(
                    f"state candidate {candidate_id} was not found"
                )
            candidate = _state_candidate_from_row(row)
            if candidate.status != "pending":
                raise StateCandidateStateError(candidate.id, candidate.status)
            if candidate.canon_fingerprint is None:
                # No dependency fingerprint (legacy row): nothing proves this
                # candidate still matches Canon, so refuse conservatively.
                raise StaleStateCandidateError(candidate.id)
            current = _chapter_revisions(connection, candidate.project_id)
            if any(
                current.get(chapter_id) != revision
                for chapter_id, revision in candidate.canon_fingerprint
            ):
                raise StaleStateCandidateError(candidate.id)
            updated = connection.execute(
                """
                UPDATE state_candidates SET status = 'accepted', accepted_at = ?
                WHERE id = ? AND status = 'pending'
                """,
                (now, candidate.id),
            )
            if updated.rowcount == 0:  # pragma: no cover - defensive
                current_row = connection.execute(
                    "SELECT status FROM state_candidates WHERE id = ?",
                    (candidate.id,),
                ).fetchone()
                if current_row is None:
                    raise RepositoryNotFoundError(
                        f"state candidate {candidate_id} was not found"
                    )
                raise StateCandidateStateError(candidate.id, current_row["status"])
            connection.execute(
                """
                INSERT INTO applied_states
                    (id, project_id, version, state_json, source_candidate_id,
                     source_chapter_id, source_chapter_revision, source_commit_id,
                     created_at, updated_at, canon_fingerprint_json)
                VALUES (?, ?, 1, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(project_id) DO UPDATE SET
                    version = version + 1,
                    state_json = excluded.state_json,
                    source_candidate_id = excluded.source_candidate_id,
                    source_chapter_id = excluded.source_chapter_id,
                    source_chapter_revision = excluded.source_chapter_revision,
                    source_commit_id = excluded.source_commit_id,
                    updated_at = excluded.updated_at,
                    canon_fingerprint_json = excluded.canon_fingerprint_json
                """,
                (
                    applied_id,
                    candidate.project_id,
                    json.dumps(candidate.state, ensure_ascii=False),
                    candidate.id,
                    candidate.chapter_id,
                    candidate.chapter_revision,
                    candidate.source_commit_id,
                    now,
                    now,
                    json.dumps(
                        [list(item) for item in candidate.canon_fingerprint]
                    ),
                ),
            )
            connection.execute(
                "UPDATE projects SET updated_at = ? WHERE id = ?",
                (now, candidate.project_id),
            )
        applied = self.get_applied_state(candidate.project_id)
        if applied is None:
            raise RuntimeError("applied state could not be loaded")
        return StateAcceptResult(
            applied_state=applied,
            candidate=self.get_state_candidate(candidate.id),
        )

    def get_applied_state(self, project_id: str) -> AppliedState | None:
        with self.database.connect() as connection:
            row = connection.execute(
                "SELECT * FROM applied_states WHERE project_id = ?",
                (project_id,),
            ).fetchone()
        return _applied_state_from_row(row) if row is not None else None


# Columns an :meth:`DirectorEventLedger.append_with_run_update` call may write
# on director_runs alongside the appended event. Locked to this set so the
# dynamic SET clause can never be injection-driven.
_RUN_UPDATE_COLUMNS = frozenset(
    {
        "status",
        "completed_chapters",
        "next_chapter_number",
        "stop_reason",
        "stop_request",
        "updated_at",
    }
)


class DirectorEventLedger:
    """Append-only, per-run ordered event ledger.

    ``sequence`` is derived from the existing maximum inside the same
    immediate transaction as the insert, so two concurrent appends serialize
    on the SQLite write lock and can never produce a duplicate or a gap.
    Payloads are stored as JSON and re-read as dicts; secrets are never
    written here by construction (upper layers build the payloads).
    """

    def __init__(self, database: "Database") -> None:
        self.database = database

    def append(
        self,
        *,
        run_id: str,
        event_type: str,
        chapter_id: str | None = None,
        chapter_number: int | None = None,
        payload: dict | None = None,
        created_at: str | None = None,
    ) -> int:
        now = created_at or _now()
        with self.database.transaction(immediate=True) as connection:
            row = connection.execute(
                "SELECT COALESCE(MAX(sequence), 0) + 1 FROM director_events "
                "WHERE run_id = ?",
                (run_id,),
            ).fetchone()
            sequence = int(row[0])
            connection.execute(
                """
                INSERT INTO director_events
                    (run_id, sequence, event_type, chapter_id, chapter_number,
                     payload_json, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    run_id,
                    sequence,
                    event_type,
                    chapter_id,
                    chapter_number,
                    json.dumps(payload or {}, ensure_ascii=False),
                    now,
                ),
            )
            connection.execute(
                "UPDATE director_runs SET last_event_sequence = ? WHERE id = ?",
                (sequence, run_id),
            )
        return sequence

    def append_with_run_update(
        self,
        *,
        run_id: str,
        event_type: str,
        run_updates: dict[str, Any],
        chapter_id: str | None = None,
        chapter_number: int | None = None,
        payload: dict | None = None,
        created_at: str | None = None,
        run_where: str | None = None,
        run_where_params: tuple = (),
    ) -> int | None:
        """Append one ledger event and update the run row in a single
        immediate transaction, so an observable status flip is never ahead of
        the event that explains it (and vice versa): a poller that sees the
        run in its new state is guaranteed the full ledger up to that event.

        ``run_updates`` keys are validated against :data:`_RUN_UPDATE_COLUMNS`
        (insertion-proof; unknown keys raise ``ValueError``). The run's
        ``last_event_sequence`` is always set to the newly appended sequence.
        When ``run_where`` is given and the UPDATE matches no row the whole
        transaction is rolled back and ``None`` is returned.
        """
        invalid = set(run_updates) - _RUN_UPDATE_COLUMNS
        if invalid:
            raise ValueError(
                f"unsupported director run update keys: {sorted(invalid)}"
            )
        now = created_at or _now()
        if "updated_at" not in run_updates:
            run_updates = {**run_updates, "updated_at": now}

        class _NotApplied(Exception):
            pass

        try:
            with self.database.transaction(immediate=True) as connection:
                row = connection.execute(
                    "SELECT COALESCE(MAX(sequence), 0) + 1 FROM director_events "
                    "WHERE run_id = ?",
                    (run_id,),
                ).fetchone()
                sequence = int(row[0])
                connection.execute(
                    """
                    INSERT INTO director_events
                        (run_id, sequence, event_type, chapter_id, chapter_number,
                         payload_json, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        run_id,
                        sequence,
                        event_type,
                        chapter_id,
                        chapter_number,
                        json.dumps(payload or {}, ensure_ascii=False),
                        now,
                    ),
                )
                assignments = ", ".join(
                    f"{key} = ?" for key in run_updates
                )
                where_sql = "WHERE id = ?"
                params: list = [*run_updates.values(), sequence, run_id]
                if run_where:
                    where_sql += f" AND ({run_where})"
                    params.extend(run_where_params)
                cursor = connection.execute(
                    f"UPDATE director_runs SET {assignments}, "
                    "last_event_sequence = ? " + where_sql,
                    params,
                )
                if cursor.rowcount == 0:
                    raise _NotApplied
        except _NotApplied:
            return None
        return sequence

    def list_after(
        self, run_id: str, *, after_sequence: int = 0, limit: int = 500
    ) -> tuple[dict, ...]:
        with self.database.connect() as connection:
            rows = connection.execute(
                """
                SELECT * FROM director_events
                WHERE run_id = ? AND sequence > ?
                ORDER BY sequence
                LIMIT ?
                """,
                (run_id, after_sequence, limit),
            ).fetchall()
        return tuple(
            {
                "run_id": row["run_id"],
                "sequence": row["sequence"],
                "event_type": row["event_type"],
                "chapter_id": row["chapter_id"],
                "chapter_number": row["chapter_number"],
                "payload": json.loads(row["payload_json"]),
                "created_at": row["created_at"],
            }
            for row in rows
        )

    def latest_sequence(self, run_id: str) -> int:
        with self.database.connect() as connection:
            row = connection.execute(
                "SELECT MAX(sequence) FROM director_events WHERE run_id = ?",
                (run_id,),
            ).fetchone()
        return int(row[0]) if row and row[0] is not None else 0


class DirectorPendingApprovalStore:
    """One per-run pending manual-approval record.

    A run parks here (status ``awaiting_approval``) after a manual step
    selected an eligible candidate; the author's accept/reject on that exact
    candidate releases the run (delete → hook continues the run).
    """

    def __init__(self, database: "Database") -> None:
        self.database = database

    def create(
        self,
        *,
        run_id: str,
        candidate_id: str,
        chapter_id: str,
        chapter_number: int,
    ) -> None:
        with self.database.transaction() as connection:
            connection.execute(
                """
                INSERT INTO director_run_pending_approvals
                    (run_id, candidate_id, chapter_id, chapter_number, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (run_id, candidate_id, chapter_id, chapter_number, _now()),
            )

    def get(self, run_id: str) -> dict | None:
        with self.database.connect() as connection:
            row = connection.execute(
                "SELECT * FROM director_run_pending_approvals WHERE run_id = ?",
                (run_id,),
            ).fetchone()
        if row is None:
            return None
        return {
            "run_id": row["run_id"],
            "candidate_id": row["candidate_id"],
            "chapter_id": row["chapter_id"],
            "chapter_number": row["chapter_number"],
            "created_at": row["created_at"],
        }

    def for_candidate(self, candidate_id: str) -> dict | None:
        with self.database.connect() as connection:
            row = connection.execute(
                "SELECT * FROM director_run_pending_approvals WHERE candidate_id = ?",
                (candidate_id,),
            ).fetchone()
        if row is None:
            return None
        return {
            "run_id": row["run_id"],
            "candidate_id": row["candidate_id"],
            "chapter_id": row["chapter_id"],
            "chapter_number": row["chapter_number"],
            "created_at": row["created_at"],
        }

    def delete(self, run_id: str) -> None:
        with self.database.transaction() as connection:
            connection.execute(
                "DELETE FROM director_run_pending_approvals WHERE run_id = ?",
                (run_id,),
            )
