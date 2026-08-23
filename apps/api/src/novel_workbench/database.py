from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator


SCHEMA = """
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS projects (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    premise TEXT NOT NULL DEFAULT '',
    genre TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS chapters (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    number INTEGER NOT NULL,
    title TEXT NOT NULL,
    canon_text TEXT NOT NULL DEFAULT '',
    revision INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE(project_id, number)
);

CREATE TABLE IF NOT EXISTS candidates (
    id TEXT PRIMARY KEY,
    chapter_id TEXT NOT NULL REFERENCES chapters(id) ON DELETE CASCADE,
    instruction TEXT NOT NULL,
    content TEXT NOT NULL,
    source_revision INTEGER NOT NULL,
    status TEXT NOT NULL CHECK(status IN ('pending', 'accepted', 'rejected')),
    created_at TEXT NOT NULL,
    accepted_at TEXT
);

CREATE TABLE IF NOT EXISTS commits (
    id TEXT PRIMARY KEY,
    chapter_id TEXT NOT NULL REFERENCES chapters(id) ON DELETE CASCADE,
    candidate_id TEXT NOT NULL UNIQUE REFERENCES candidates(id),
    chapter_revision INTEGER NOT NULL,
    rollback_text TEXT NOT NULL,
    committed_text TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS narrative_state_snapshots (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    chapter_id TEXT NOT NULL REFERENCES chapters(id) ON DELETE CASCADE,
    chapter_revision INTEGER NOT NULL,
    state_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE(chapter_id, chapter_revision)
);

CREATE TABLE IF NOT EXISTS blueprint_candidates (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    premise TEXT NOT NULL,
    characters_json TEXT NOT NULL,
    world_rules_json TEXT NOT NULL,
    chapter_plans_json TEXT NOT NULL,
    source_text TEXT NOT NULL,
    source_format TEXT NOT NULL CHECK(source_format IN ('markdown', 'plain_text')),
    status TEXT NOT NULL CHECK(status IN ('pending', 'accepted', 'rejected')),
    created_at TEXT NOT NULL,
    accepted_at TEXT
);

CREATE TABLE IF NOT EXISTS blueprints (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL UNIQUE REFERENCES projects(id) ON DELETE CASCADE,
    revision INTEGER NOT NULL DEFAULT 0,
    premise TEXT NOT NULL,
    characters_json TEXT NOT NULL,
    world_rules_json TEXT NOT NULL,
    chapter_plans_json TEXT NOT NULL,
    source_text TEXT NOT NULL,
    source_format TEXT NOT NULL,
    candidate_id TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS state_candidates (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    chapter_id TEXT NOT NULL REFERENCES chapters(id) ON DELETE CASCADE,
    chapter_revision INTEGER NOT NULL,
    source_commit_id TEXT,
    state_json TEXT NOT NULL,
    status TEXT NOT NULL CHECK(status IN ('pending', 'accepted', 'rejected')),
    created_at TEXT NOT NULL,
    accepted_at TEXT,
    canon_fingerprint_json TEXT
);

CREATE TABLE IF NOT EXISTS applied_states (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL UNIQUE REFERENCES projects(id) ON DELETE CASCADE,
    version INTEGER NOT NULL DEFAULT 0,
    state_json TEXT NOT NULL,
    source_candidate_id TEXT NOT NULL,
    source_chapter_id TEXT NOT NULL REFERENCES chapters(id) ON DELETE CASCADE,
    source_chapter_revision INTEGER NOT NULL,
    source_commit_id TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    canon_fingerprint_json TEXT
);

CREATE TABLE IF NOT EXISTS candidate_contexts (
    id TEXT PRIMARY KEY,
    candidate_id TEXT NOT NULL UNIQUE REFERENCES candidates(id) ON DELETE CASCADE,
    run_id TEXT NOT NULL,
    batch_fingerprint TEXT NOT NULL,
    index_in_batch INTEGER NOT NULL,
    requested_count INTEGER NOT NULL,
    provider_name TEXT NOT NULL,
    calls_made INTEGER NOT NULL,
    instruction TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS candidate_metrics (
    id TEXT PRIMARY KEY,
    candidate_id TEXT NOT NULL UNIQUE REFERENCES candidates(id) ON DELETE CASCADE,
    evaluator_version TEXT NOT NULL,
    dimensions_json TEXT NOT NULL,
    issues_json TEXT NOT NULL,
    overall_score REAL NOT NULL,
    is_heuristic INTEGER NOT NULL,
    disclaimer TEXT NOT NULL,
    sampled INTEGER NOT NULL DEFAULT 0,
    sampled_input_chars INTEGER NOT NULL DEFAULT 0,
    evaluated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS director_runs (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    status TEXT NOT NULL CHECK(status IN ('running', 'advancing', 'paused', 'completed', 'cancelled', 'failed', 'awaiting_approval')),
    requested_chapters INTEGER NOT NULL CHECK(requested_chapters BETWEEN 1 AND 5),
    completed_chapters INTEGER NOT NULL DEFAULT 0,
    next_chapter_number INTEGER NOT NULL,
    instruction TEXT NOT NULL,
    mode TEXT NOT NULL CHECK(mode IN ('rules', 'auto', 'manual')),
    candidate_count INTEGER NOT NULL,
    min_overall_score REAL NOT NULL,
    max_provider_calls_per_chapter INTEGER NOT NULL,
    reject_on_warn INTEGER NOT NULL DEFAULT 0,
    stop_reason TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    stop_request TEXT,
    last_event_sequence INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS director_run_steps (
    id TEXT PRIMARY KEY,
    run_id TEXT NOT NULL REFERENCES director_runs(id) ON DELETE CASCADE,
    step_number INTEGER NOT NULL,
    chapter_id TEXT NOT NULL REFERENCES chapters(id) ON DELETE CASCADE,
    status TEXT NOT NULL CHECK(status IN ('committed', 'paused', 'awaiting_approval', 'recovered')),
    reason_code TEXT NOT NULL,
    selected_candidate_id TEXT,
    calls_made INTEGER NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE(run_id, step_number)
);

CREATE TABLE IF NOT EXISTS director_events (
    run_id TEXT NOT NULL REFERENCES director_runs(id) ON DELETE CASCADE,
    sequence INTEGER NOT NULL,
    event_type TEXT NOT NULL,
    chapter_id TEXT,
    chapter_number INTEGER,
    payload_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL,
    PRIMARY KEY (run_id, sequence)
);

CREATE TABLE IF NOT EXISTS director_run_pending_approvals (
    run_id TEXT PRIMARY KEY REFERENCES director_runs(id) ON DELETE CASCADE,
    candidate_id TEXT NOT NULL UNIQUE REFERENCES candidates(id),
    chapter_id TEXT NOT NULL REFERENCES chapters(id) ON DELETE CASCADE,
    chapter_number INTEGER NOT NULL,
    created_at TEXT NOT NULL
);
"""


class Database:
    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._initialize()

    def connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.path)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("PRAGMA journal_mode = WAL")
        return connection

    @contextmanager
    def transaction(
        self, *, immediate: bool = False
    ) -> Iterator[sqlite3.Connection]:
        connection = self.connect()
        try:
            # IMMEDIATE takes the write lock up front, serializing writers
            # instead of letting two transactions both read a MAX(...) and
            # then collide on an insert. Used only where the write path needs
            # it (e.g. computing the next per-project chapter number).
            connection.execute("BEGIN IMMEDIATE" if immediate else "BEGIN")
            yield connection
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    def _initialize(self) -> None:
        with self.connect() as connection:
            connection.executescript(SCHEMA)
            self._add_canon_fingerprint_columns(connection)
            # Additive column backports. CREATE TABLE IF NOT EXISTS never
            # alters tables that already exist, so a database created by an
            # earlier build of this branch keeps working: each column is added
            # once, and a second run is a no-op ("duplicate column name").
            # New-column writes on old rows fall back to the DEFAULT (metrics)
            # or NULL (run_id -> treated as a standalone candidate).
            backports = (
                "ALTER TABLE candidate_contexts ADD COLUMN run_id TEXT",
                "ALTER TABLE candidate_metrics ADD COLUMN "
                "sampled INTEGER NOT NULL DEFAULT 0",
                "ALTER TABLE candidate_metrics ADD COLUMN "
                "sampled_input_chars INTEGER NOT NULL DEFAULT 0",
            )
            for statement in backports:
                try:
                    connection.execute(statement)
                except sqlite3.OperationalError as error:
                    if "duplicate column name" not in str(error):
                        raise
            self._migrate_director_run_schema_v2(connection)
            self._migrate_director_step_recovered_status(connection)

    @staticmethod
    def _migrate_director_run_schema_v2(connection: sqlite3.Connection) -> None:
        """Rebuild the director-run tables with the v2 shape.

        v2 widens the status/mode CHECK constraints (new ``awaiting_approval``
        status and ``manual`` mode), adds ``stop_request`` and
        ``last_event_sequence`` to ``director_runs``, and relaxes the step
        status check. SQLite cannot alter CHECK constraints or add columns
        mid-table, so old databases are rebuilt in place: every existing row
        is preserved and new columns default (``stop_request`` NULL, sequence
        0). Fresh databases already carry the v2 shape and skip this entirely
        (the ``stop_request`` column is present).
        """
        columns = {
            row[1]
            for row in connection.execute("PRAGMA table_info(director_runs)")
        }
        if "stop_request" in columns:
            return

        connection.execute("PRAGMA foreign_keys = OFF")
        try:
            connection.execute(
                """
                CREATE TABLE director_runs_v2 (
                    id TEXT PRIMARY KEY,
                    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
                    status TEXT NOT NULL CHECK(status IN ('running', 'advancing', 'paused', 'completed', 'cancelled', 'failed', 'awaiting_approval')),
                    requested_chapters INTEGER NOT NULL CHECK(requested_chapters BETWEEN 1 AND 5),
                    completed_chapters INTEGER NOT NULL DEFAULT 0,
                    next_chapter_number INTEGER NOT NULL,
                    instruction TEXT NOT NULL,
                    mode TEXT NOT NULL CHECK(mode IN ('rules', 'auto', 'manual')),
                    candidate_count INTEGER NOT NULL,
                    min_overall_score REAL NOT NULL,
                    max_provider_calls_per_chapter INTEGER NOT NULL,
                    reject_on_warn INTEGER NOT NULL DEFAULT 0,
                    stop_reason TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    stop_request TEXT,
                    last_event_sequence INTEGER NOT NULL DEFAULT 0
                )
                """
            )
            connection.execute(
                """
                INSERT INTO director_runs_v2 (
                    id, project_id, status, requested_chapters, completed_chapters,
                    next_chapter_number, instruction, mode, candidate_count,
                    min_overall_score, max_provider_calls_per_chapter,
                    reject_on_warn, stop_reason, created_at, updated_at
                )
                SELECT id, project_id, status, requested_chapters, completed_chapters,
                    next_chapter_number, instruction, mode, candidate_count,
                    min_overall_score, max_provider_calls_per_chapter,
                    reject_on_warn, stop_reason, created_at, updated_at
                FROM director_runs
                """
            )
            connection.execute("DROP TABLE director_runs")
            connection.execute("ALTER TABLE director_runs_v2 RENAME TO director_runs")

            connection.execute(
                """
                CREATE TABLE director_run_steps_v2 (
                    id TEXT PRIMARY KEY,
                    run_id TEXT NOT NULL REFERENCES director_runs(id) ON DELETE CASCADE,
                    step_number INTEGER NOT NULL,
                    chapter_id TEXT NOT NULL REFERENCES chapters(id) ON DELETE CASCADE,
                    status TEXT NOT NULL CHECK(status IN ('committed', 'paused', 'awaiting_approval', 'recovered')),
                    reason_code TEXT NOT NULL,
                    selected_candidate_id TEXT,
                    calls_made INTEGER NOT NULL,
                    created_at TEXT NOT NULL,
                    UNIQUE(run_id, step_number)
                )
                """
            )
            connection.execute(
                """
                INSERT INTO director_run_steps_v2 (
                    id, run_id, step_number, chapter_id, status, reason_code,
                    selected_candidate_id, calls_made, created_at
                )
                SELECT id, run_id, step_number, chapter_id, status, reason_code,
                    selected_candidate_id, calls_made, created_at
                FROM director_run_steps
                """
            )
            connection.execute("DROP TABLE director_run_steps")
            connection.execute(
                "ALTER TABLE director_run_steps_v2 RENAME TO director_run_steps"
            )
        finally:
            connection.execute("PRAGMA foreign_keys = ON")

    @staticmethod
    def _migrate_director_step_recovered_status(connection: sqlite3.Connection) -> None:
        """Widen ``director_run_steps.status`` to accept the ``recovered``
        audit marker.

        A restarted driver writes ``recovered`` onto a stale committed
        placeholder whose chapter was never accepted (revision 0, crash
        before the accept took effect). Fresh databases already carry the
        widened CHECK in SCHEMA; databases created before it existed are
        rebuilt in place, preserving every row.
        """
        row = connection.execute(
            "SELECT sql FROM sqlite_master "
            "WHERE type = 'table' AND name = 'director_run_steps'"
        ).fetchone()
        if row is None or "recovered" in (row[0] or ""):
            return

        connection.execute("PRAGMA foreign_keys = OFF")
        try:
            connection.execute(
                """
                CREATE TABLE director_run_steps_v3 (
                    id TEXT PRIMARY KEY,
                    run_id TEXT NOT NULL REFERENCES director_runs(id) ON DELETE CASCADE,
                    step_number INTEGER NOT NULL,
                    chapter_id TEXT NOT NULL REFERENCES chapters(id) ON DELETE CASCADE,
                    status TEXT NOT NULL CHECK(status IN ('committed', 'paused', 'awaiting_approval', 'recovered')),
                    reason_code TEXT NOT NULL,
                    selected_candidate_id TEXT,
                    calls_made INTEGER NOT NULL,
                    created_at TEXT NOT NULL,
                    UNIQUE(run_id, step_number)
                )
                """
            )
            connection.execute(
                """
                INSERT INTO director_run_steps_v3 (
                    id, run_id, step_number, chapter_id, status, reason_code,
                    selected_candidate_id, calls_made, created_at
                )
                SELECT id, run_id, step_number, chapter_id, status, reason_code,
                    selected_candidate_id, calls_made, created_at
                FROM director_run_steps
                """
            )
            connection.execute("DROP TABLE director_run_steps")
            connection.execute(
                "ALTER TABLE director_run_steps_v3 RENAME TO director_run_steps"
            )
        finally:
            connection.execute("PRAGMA foreign_keys = ON")

    @staticmethod
    def _add_canon_fingerprint_columns(connection: sqlite3.Connection) -> None:
        """Additive migration for the canonical fingerprint columns.

        ``CREATE TABLE IF NOT EXISTS`` never alters tables that already exist,
        so a database created before the narrative-state fingerprint existed
        must gain the column here. Rows that predate the column keep a NULL
        fingerprint, which upper layers treat conservatively (never fresh).
        """
        for table in ("state_candidates", "applied_states"):
            columns = {
                row[1]
                for row in connection.execute(f"PRAGMA table_info({table})")
            }
            if "canon_fingerprint_json" not in columns:
                connection.execute(
                    f"ALTER TABLE {table} ADD COLUMN canon_fingerprint_json TEXT"
                )
