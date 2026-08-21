"""Integration acceptance: database initialization is idempotent across
baseline-era, fresh, and repeated opens (requirement 5).

A database created by the pre-integration baseline (10f0686 schema) must start
cleanly under the integrated code: the four new tables are created with
``CREATE TABLE IF NOT EXISTS`` and every column backport (fingerprint columns,
``run_id``, ``sampled*``) is individually idempotent, so re-running init never
fails on a duplicate column or table.
"""
from __future__ import annotations

import sqlite3
from pathlib import Path

from novel_workbench.database import Database

# The exact SCHEMA from the pre-integration baseline commit (10f0686): only the
# six original tables, no state / batch tables, no fingerprint columns.
BASELINE_SCHEMA = """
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
"""

NEW_TABLES = (
    "state_candidates",
    "applied_states",
    "candidate_contexts",
    "candidate_metrics",
)
NEW_COLUMNS = {
    "state_candidates": ("canon_fingerprint_json",),
    "applied_states": ("canon_fingerprint_json",),
    "candidate_contexts": ("run_id",),
    "candidate_metrics": ("sampled", "sampled_input_chars"),
}


def _table_names(path: Path) -> set[str]:
    with sqlite3.connect(path) as connection:
        return {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            )
        }


def _columns(path: Path, table: str) -> set[str]:
    with sqlite3.connect(path) as connection:
        return {row[1] for row in connection.execute(f"PRAGMA table_info({table})")}


def test_baseline_era_database_starts_under_integrated_code(tmp_path: Path):
    db_path = tmp_path / "baseline.db"
    with sqlite3.connect(db_path) as connection:
        connection.executescript(BASELINE_SCHEMA)
    # The baseline DB really predates the integrated schema.
    assert "state_candidates" not in _table_names(db_path)

    database = Database(db_path)  # init runs the integrated migrations
    with database.connect() as connection:
        names = {row[0] for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        )}
    assert set(NEW_TABLES) <= names
    for table, columns in NEW_COLUMNS.items():
        assert set(columns) <= _columns(db_path, table), (table, columns)

    # A second open is a clean no-op: no duplicate-table / duplicate-column
    # errors.
    Database(db_path)
    assert set(NEW_TABLES) <= _table_names(db_path)


def test_fresh_database_initializes_once_and_reopens_idempotently(tmp_path: Path):
    db_path = tmp_path / "fresh.db"
    Database(db_path)
    assert set(NEW_TABLES) <= _table_names(db_path)
    for table, columns in NEW_COLUMNS.items():
        assert set(columns) <= _columns(db_path, table)

    # Re-opening the same fresh database must not fail on identical ALTERs.
    Database(db_path)
    assert set(NEW_TABLES) <= _table_names(db_path)
    with Database(db_path).connect() as connection:
        counts = connection.execute(
            "SELECT COUNT(*) FROM candidate_metrics"
        ).fetchone()[0]
    assert counts == 0


def test_integrated_database_schema_covers_all_branch_tables():
    """The merged SCHEMA contains every table the three branches add."""
    from novel_workbench.database import SCHEMA

    for table in NEW_TABLES:
        assert f"CREATE TABLE IF NOT EXISTS {table}" in SCHEMA