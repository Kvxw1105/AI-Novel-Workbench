from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from .database import Database


@dataclass(frozen=True)
class Chapter:
    id: str
    project_id: str
    number: int
    title: str
    canon_text: str
    revision: int
    created_at: str
    updated_at: str


@dataclass(frozen=True)
class Project:
    id: str
    title: str
    premise: str
    genre: str
    created_at: str
    updated_at: str
    chapters: tuple[Chapter, ...]


class RepositoryNotFoundError(LookupError):
    pass


class StaleRevisionError(RuntimeError):
    def __init__(self, expected_revision: int, actual_revision: int) -> None:
        self.expected_revision = expected_revision
        self.actual_revision = actual_revision
        super().__init__(
            f"stale chapter revision: expected {expected_revision}, actual {actual_revision}"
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

    def get_chapter(self, chapter_id: str) -> Chapter:
        with self.database.connect() as connection:
            row = connection.execute(
                "SELECT * FROM chapters WHERE id = ?", (chapter_id,)
            ).fetchone()
        if row is None:
            raise RepositoryNotFoundError(f"chapter {chapter_id} was not found")
        return _chapter_from_row(row)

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
