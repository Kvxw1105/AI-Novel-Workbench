"""Single-project portable backup: export / import as a v1 ZIP archive.

Format v1 is a ZIP with exactly two root members:

* ``manifest.json`` — provenance: format name, schema version, export time,
  source project id/title.
* ``project.json`` — the project's current data: project metadata, chapters
  (ordered by number), commits, narrative state snapshots, the applied
  blueprint when present, and the single applied narrative state when present
  (with its version and canonical fingerprint). No ids, no candidates (text or
  state), no quality metrics, no environment/config material ever enters the
  archive.

Import always creates a brand-new project (fresh UUIDs) — it never overwrites
or updates existing rows — and performs the whole validation pass *before* any
database write, then inserts everything in one transaction.
"""

from __future__ import annotations

import io
import json
import zipfile
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from .database import Database
from .models import Project
from .repository import NovelRepository

FORMAT_NAME = "ai-novel-workbench-backup"
SCHEMA_VERSION = 1

# Hard ceiling for an uploaded archive (and for the exported payload source
# size). Everything larger is rejected before any parsing.
MAX_IMPORT_BYTES = 100 * 1024 * 1024

# The only members an archive may contain, both at the ZIP root.
_MEMBER_NAMES = frozenset({"manifest.json", "project.json"})
MAX_MEMBERS = 2

# ZIP-bomb guards, checked against the *declared* ZipInfo sizes before any
# member is read, and re-enforced while reading (bounded read, below).
MAX_MEMBER_UNCOMPRESSED = 128 * 1024 * 1024  # per-member declared size
MAX_TOTAL_UNCOMPRESSED = 256 * 1024 * 1024  # sum of member declared sizes
MAX_COMPRESSION_RATIO = 1000  # file_size / compress_size sanity ceiling

# Hard caps on list sizes so a structurally valid payload still cannot
# exhaust memory or the database (the API would never produce these).
MAX_CHAPTERS = 1000
MAX_COMMITS = 20_000
MAX_NARRATIVE_STATES = 20_000

# Bounds mirrored from schemas.py so a backup can never smuggle in a row the
# live API would refuse to create.
MAX_CHAPTER_TITLE = 160
MAX_CANON_TEXT = 2_000_000
MAX_PROJECT_TITLE = 120
MAX_PREMISE = 4000
MAX_GENRE = 120
MAX_BLUEPRINT_PREMISE = 4000
MAX_NAME = 200
MAX_ROLE = 500
MAX_SUMMARY = 2000
MAX_WORLD_RULES = 200
MIN_CHAPTER_PLANS = 1
MAX_CHAPTER_PLANS = 1000
MAX_PLAN_TITLE = 300
SOURCE_FORMATS = frozenset({"markdown", "plain_text"})


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="microseconds")


class BackupNotFoundError(LookupError):
    """Raised when exporting a project that does not exist."""


class BackupValidationError(RuntimeError):
    """Raised when an uploaded archive fails validation.

    ``code`` is one of ``{"too_large", "not_zip", "missing_member",
    "invalid_json", "unsupported_schema", "invalid_payload"}``; ``message`` is
    user-facing Chinese text and never carries upstream details or secrets.
    """

    def __init__(self, code: str, message: str) -> None:
        self.code = code
        self.message = message
        super().__init__(f"{code}: {message}")


@dataclass(frozen=True)
class ImportResult:
    project: Project
    imported: dict[str, Any]


def _raise_payload(message: str) -> None:
    raise BackupValidationError("invalid_payload", message)


def _check_str(value: Any, field: str, min_len: int, max_len: int) -> None:
    if not isinstance(value, str):
        _raise_payload(f"{field} 必须是字符串。")
    if len(value) < min_len or len(value) > max_len:
        _raise_payload(f"{field} 长度必须在 {min_len}..{max_len} 之间。")


def _check_int(value: Any, field: str, min_value: int, max_value: int) -> None:
    if isinstance(value, bool) or not isinstance(value, int):
        _raise_payload(f"{field} 必须是整数。")
    if value < min_value or value > max_value:
        _raise_payload(f"{field} 必须在 {min_value}..{max_value} 之间。")


# ---------------------------------------------------------------------------
# Archive construction (export)
# ---------------------------------------------------------------------------


def _build_manifest(project: Any) -> dict[str, Any]:
    return {
        "format": FORMAT_NAME,
        "schema_version": SCHEMA_VERSION,
        "exported_at": _now(),
        "source_project_id": project["id"],
        "source_project_title": project["title"],
    }


def _build_payload(
    project: Any,
    chapter_rows: list[Any],
    commit_rows: list[Any],
    snapshot_rows: list[Any],
    blueprint_row: Any,
    applied_state_row: Any = None,
) -> dict[str, Any]:
    blueprint = None
    if blueprint_row is not None:
        blueprint = {
            "revision": blueprint_row["revision"],
            "premise": blueprint_row["premise"],
            "characters": json.loads(blueprint_row["characters_json"]),
            "world_rules": json.loads(blueprint_row["world_rules_json"]),
            "chapter_plans": json.loads(blueprint_row["chapter_plans_json"]),
            "source_text": blueprint_row["source_text"],
            "source_format": blueprint_row["source_format"],
            "created_at": blueprint_row["created_at"],
            "updated_at": blueprint_row["updated_at"],
        }
    # Chapter id -> number, used below to re-key the applied state's canonical
    # fingerprint by chapter *number* (ids are foreign to a backup).
    chapter_number_by_id = {
        row["id"]: row["number"] for row in chapter_rows
    }
    applied_state = None
    if applied_state_row is not None:
        # The fingerprint is ordered (chapter_id, revision) pairs over every
        # Canon chapter up to the source chapter. Re-key each id to its
        # chapter number so an import (fresh chapter ids) can remap them back.
        fingerprint = applied_state_row["canon_fingerprint_json"]
        fingerprint_pairs = None
        if fingerprint is not None:
            fingerprint_pairs = []
            for chapter_id, revision in json.loads(fingerprint):
                number = chapter_number_by_id.get(chapter_id)
                if number is None:
                    continue
                fingerprint_pairs.append([number, revision])
        applied_state = {
            "version": applied_state_row["version"],
            "state": json.loads(applied_state_row["state_json"]),
            "source_chapter_number": chapter_number_by_id.get(
                applied_state_row["source_chapter_id"]
            ),
            "source_chapter_revision": applied_state_row["source_chapter_revision"],
            # The source commit is re-keyed by its (chapter_number, revision)
            # pair below so an import points at the freshly created commit.
            "canon_fingerprint": fingerprint_pairs,
            "created_at": applied_state_row["created_at"],
            "updated_at": applied_state_row["updated_at"],
        }
    return {
        "schema_version": SCHEMA_VERSION,
        "project": {
            "title": project["title"],
            "premise": project["premise"],
            "genre": project["genre"],
            "created_at": project["created_at"],
            "updated_at": project["updated_at"],
        },
        # Chapters ordered by number; ids are never exported.
        "chapters": [
            {
                "number": row["number"],
                "title": row["title"],
                "canon_text": row["canon_text"],
                "revision": row["revision"],
                "created_at": row["created_at"],
                "updated_at": row["updated_at"],
            }
            for row in chapter_rows
        ],
        # Commits carry the chapter *number* (ids are foreign to a backup).
        "commits": [
            {
                "chapter_number": row["chapter_number"],
                "chapter_revision": row["chapter_revision"],
                "rollback_text": row["rollback_text"],
                "committed_text": row["committed_text"],
                "created_at": row["created_at"],
            }
            for row in commit_rows
        ],
        "narrative_state": [
            {
                "chapter_number": row["chapter_number"],
                "chapter_revision": row["chapter_revision"],
                "state": json.loads(row["state_json"]),
                "created_at": row["created_at"],
            }
            for row in snapshot_rows
        ],
        "blueprint": blueprint,
        # The single applied narrative state when present. This is the formal
        # narrative asset: it is exported (with its version and fingerprint),
        # while *candidate* rows (text or state) are never exported.
        "applied_state": applied_state,
    }


def _zip_bytes(manifest: dict[str, Any], payload: dict[str, Any]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False))
        archive.writestr("project.json", json.dumps(payload, ensure_ascii=False))
    return buffer.getvalue()


# ---------------------------------------------------------------------------
# Archive validation (import)
# ---------------------------------------------------------------------------


def _validate_manifest(manifest: Any) -> None:
    if not isinstance(manifest, dict):
        _raise_payload("manifest 结构无效。")
    if manifest.get("format") != FORMAT_NAME:
        raise BackupValidationError("unsupported_schema", "备份格式不受支持。")
    if manifest.get("schema_version") != SCHEMA_VERSION:
        raise BackupValidationError("unsupported_schema", "备份 schema 版本不受支持。")


def _validate_chapters(chapters: Any) -> None:
    if not isinstance(chapters, list):
        _raise_payload("chapters 必须是数组。")
    if len(chapters) > MAX_CHAPTERS:
        _raise_payload(f"章节数量超过上限 {MAX_CHAPTERS}。")
    seen: set[int] = set()
    for index, chapter in enumerate(chapters):
        prefix = f"chapters[{index}]"
        if not isinstance(chapter, dict):
            _raise_payload(f"{prefix} 必须是对象。")
        number = chapter.get("number")
        _check_int(number, f"{prefix}.number", 1, 1_000_000_000)
        if number in seen:
            _raise_payload(f"{prefix}.number 与前面的章节编号重复。")
        seen.add(number)
        _check_str(chapter.get("title"), f"{prefix}.title", 1, MAX_CHAPTER_TITLE)
        _check_str(chapter.get("canon_text"), f"{prefix}.canon_text", 0, MAX_CANON_TEXT)
        _check_int(chapter.get("revision"), f"{prefix}.revision", 0, 1_000_000_000)
        _check_str(chapter.get("created_at"), f"{prefix}.created_at", 0, 1000)
        _check_str(chapter.get("updated_at"), f"{prefix}.updated_at", 0, 1000)


def _validate_commits(commits: Any, chapter_revisions: dict[int, int]) -> None:
    if not isinstance(commits, list):
        _raise_payload("commits 必须是数组。")
    if len(commits) > MAX_COMMITS:
        _raise_payload(f"提交记录数量超过上限 {MAX_COMMITS}。")
    seen: set[tuple[int, int]] = set()
    for index, commit in enumerate(commits):
        prefix = f"commits[{index}]"
        if not isinstance(commit, dict):
            _raise_payload(f"{prefix} 必须是对象。")
        number = commit.get("chapter_number")
        _check_int(number, f"{prefix}.chapter_number", 1, 1_000_000_000)
        if number not in chapter_revisions:
            _raise_payload(f"{prefix}.chapter_number 引用了不存在的章节。")
        _check_int(
            commit.get("chapter_revision"),
            f"{prefix}.chapter_revision",
            1,
            chapter_revisions[number],
        )
        # Each (chapter, revision) pair can only be committed once; anything
        # else would later trip UNIQUE constraints during the write.
        pair = (number, commit["chapter_revision"])
        if pair in seen:
            _raise_payload(
                f"{prefix} 与前面的提交重复（同一章节与修订版本的组合只能出现一次）。"
            )
        seen.add(pair)
        _check_str(commit.get("rollback_text"), f"{prefix}.rollback_text", 0, 10_000_000)
        _check_str(commit.get("committed_text"), f"{prefix}.committed_text", 0, 10_000_000)
        _check_str(commit.get("created_at"), f"{prefix}.created_at", 0, 1000)


def _validate_narrative_state(
    narrative_state: Any, chapter_revisions: dict[int, int]
) -> None:
    if not isinstance(narrative_state, list):
        _raise_payload("narrative_state 必须是数组。")
    if len(narrative_state) > MAX_NARRATIVE_STATES:
        _raise_payload(f"叙事状态快照数量超过上限 {MAX_NARRATIVE_STATES}。")
    seen: set[tuple[int, int]] = set()
    for index, snapshot in enumerate(narrative_state):
        prefix = f"narrative_state[{index}]"
        if not isinstance(snapshot, dict):
            _raise_payload(f"{prefix} 必须是对象。")
        number = snapshot.get("chapter_number")
        _check_int(number, f"{prefix}.chapter_number", 1, 1_000_000_000)
        if number not in chapter_revisions:
            _raise_payload(f"{prefix}.chapter_number 引用了不存在的章节。")
        _check_int(
            snapshot.get("chapter_revision"),
            f"{prefix}.chapter_revision",
            1,
            chapter_revisions[number],
        )
        # narrative_state_snapshots has UNIQUE(chapter_id, chapter_revision);
        # a duplicate pair must be rejected here, not by an IntegrityError.
        pair = (number, snapshot["chapter_revision"])
        if pair in seen:
            _raise_payload(
                f"{prefix} 与前面的叙事状态重复（同一章节与修订版本的组合只能出现一次）。"
            )
        seen.add(pair)
        if not isinstance(snapshot.get("state"), dict):
            _raise_payload(f"{prefix}.state 必须是对象。")
        _check_str(snapshot.get("created_at"), f"{prefix}.created_at", 0, 1000)


def _validate_blueprint(blueprint: Any) -> None:
    if blueprint is None:
        return
    if not isinstance(blueprint, dict):
        _raise_payload("blueprint 必须是对象或 null。")
    _check_int(blueprint.get("revision"), "blueprint.revision", 0, 1_000_000_000)
    _check_str(blueprint.get("premise"), "blueprint.premise", 1, MAX_BLUEPRINT_PREMISE)

    characters = blueprint.get("characters")
    if not isinstance(characters, list):
        _raise_payload("blueprint.characters 必须是数组。")
    if len(characters) > MAX_WORLD_RULES:
        _raise_payload(f"blueprint.characters 不能超过 {MAX_WORLD_RULES} 项。")
    for index, character in enumerate(characters):
        prefix = f"blueprint.characters[{index}]"
        if not isinstance(character, dict):
            _raise_payload(f"{prefix} 必须是对象。")
        _check_str(character.get("name"), f"{prefix}.name", 1, MAX_NAME)
        _check_str(character.get("role"), f"{prefix}.role", 0, MAX_ROLE)
        _check_str(character.get("summary"), f"{prefix}.summary", 0, MAX_SUMMARY)

    world_rules = blueprint.get("world_rules")
    if not isinstance(world_rules, list):
        _raise_payload("blueprint.world_rules 必须是数组。")
    if len(world_rules) > MAX_WORLD_RULES:
        _raise_payload(f"blueprint.world_rules 不能超过 {MAX_WORLD_RULES} 项。")
    for index, rule in enumerate(world_rules):
        if not isinstance(rule, str):
            _raise_payload(f"blueprint.world_rules[{index}] 必须是字符串。")

    chapter_plans = blueprint.get("chapter_plans")
    if not isinstance(chapter_plans, list):
        _raise_payload("blueprint.chapter_plans 必须是数组。")
    if not (MIN_CHAPTER_PLANS <= len(chapter_plans) <= MAX_CHAPTER_PLANS):
        _raise_payload(
            f"blueprint.chapter_plans 数量必须在 {MIN_CHAPTER_PLANS}..{MAX_CHAPTER_PLANS} 之间。"
        )
    for index, plan in enumerate(chapter_plans):
        prefix = f"blueprint.chapter_plans[{index}]"
        if not isinstance(plan, dict):
            _raise_payload(f"{prefix} 必须是对象。")
        _check_int(plan.get("number"), f"{prefix}.number", 1, 1_000_000_000)
        _check_str(plan.get("title"), f"{prefix}.title", 1, MAX_PLAN_TITLE)
        _check_str(plan.get("summary"), f"{prefix}.summary", 0, MAX_SUMMARY)

    _check_str(blueprint.get("source_text"), "blueprint.source_text", 0, 10_000_000)
    source_format = blueprint.get("source_format")
    if source_format not in SOURCE_FORMATS:
        _raise_payload("blueprint.source_format 必须是 markdown 或 plain_text。")
    _check_str(blueprint.get("created_at"), "blueprint.created_at", 0, 1000)
    _check_str(blueprint.get("updated_at"), "blueprint.updated_at", 0, 1000)


def _validate_applied_state(
    applied_state: Any, chapter_revisions: dict[int, int]
) -> None:
    """Validate the single applied narrative state (when present).

    The applied state is a *formal* narrative asset (exported, imported,
    remapped to fresh row ids); it is not a candidate, so it is allowed here
    while candidate rows never enter the archive. Its canonical fingerprint
    re-keys chapter ids as chapter numbers; when present it must only refer to
    chapters that exist in this backup.
    """
    if applied_state is None:
        return
    if not isinstance(applied_state, dict):
        _raise_payload("applied_state 必须是对象或 null。")
    _check_int(applied_state.get("version"), "applied_state.version", 0, 1_000_000_000)
    if not isinstance(applied_state.get("state"), dict):
        _raise_payload("applied_state.state 必须是对象。")
    number = applied_state.get("source_chapter_number")
    _check_int(number, "applied_state.source_chapter_number", 1, 1_000_000_000)
    if number not in chapter_revisions:
        _raise_payload("applied_state.source_chapter_number 引用了不存在的章节。")
    _check_int(
        applied_state.get("source_chapter_revision"),
        "applied_state.source_chapter_revision",
        1,
        chapter_revisions[number],
    )
    fingerprint = applied_state.get("canon_fingerprint")
    if fingerprint is not None:
        if not isinstance(fingerprint, list):
            _raise_payload("applied_state.canon_fingerprint 必须是数组或 null。")
        if len(fingerprint) > MAX_CHAPTERS:
            _raise_payload(
                f"applied_state.canon_fingerprint 超过上限 {MAX_CHAPTERS} 项。"
            )
        seen: set[tuple[int, int]] = set()
        for index, pair in enumerate(fingerprint):
            prefix = f"applied_state.canon_fingerprint[{index}]"
            if not isinstance(pair, list) or len(pair) != 2:
                _raise_payload(f"{prefix} 必须是 [章节编号, 修订版本] 数组。")
            chapter_number, revision = pair
            _check_int(chapter_number, f"{prefix}[0]", 1, 1_000_000_000)
            if chapter_number not in chapter_revisions:
                _raise_payload(f"{prefix} 引用了不存在的章节。")
            _check_int(
                revision, f"{prefix}[1]", 0, chapter_revisions[chapter_number]
            )
            pair_key = (chapter_number, revision)
            if pair_key in seen:
                _raise_payload(f"{prefix} 与前面的指纹项重复。")
            seen.add(pair_key)
    _check_str(applied_state.get("created_at"), "applied_state.created_at", 0, 1000)
    _check_str(applied_state.get("updated_at"), "applied_state.updated_at", 0, 1000)


def _validate_payload(payload: Any) -> None:
    if not isinstance(payload, dict):
        _raise_payload("project.json 结构无效。")
    if payload.get("schema_version") != SCHEMA_VERSION:
        raise BackupValidationError("unsupported_schema", "备份 schema 版本不受支持。")

    project = payload.get("project")
    if not isinstance(project, dict):
        _raise_payload("project 必须是对象。")
    _check_str(project.get("title"), "project.title", 1, MAX_PROJECT_TITLE)
    _check_str(project.get("premise"), "project.premise", 0, MAX_PREMISE)
    _check_str(project.get("genre"), "project.genre", 0, MAX_GENRE)
    _check_str(project.get("created_at"), "project.created_at", 0, 1000)
    _check_str(project.get("updated_at"), "project.updated_at", 0, 1000)

    chapters = payload.get("chapters")
    _validate_chapters(chapters)
    chapter_revisions = {
        chapter["number"]: chapter["revision"] for chapter in chapters
    }
    _validate_commits(payload.get("commits"), chapter_revisions)
    _validate_narrative_state(payload.get("narrative_state"), chapter_revisions)
    _validate_blueprint(payload.get("blueprint"))
    _validate_applied_state(payload.get("applied_state"), chapter_revisions)


def _read_member_bounded(archive: zipfile.ZipFile, name: str, limit: int) -> bytes:
    """Read one member with a hard cap, guarding against lying metadata.

    The ZipInfo size fields above are advisory claims — a crafted archive can
    declare one size and decompress another. Reading ``limit + 1`` bytes and
    comparing the length stops that before it can allocate beyond ``limit``.
    """
    with archive.open(name) as member:
        data = member.read(limit + 1)
    if len(data) > limit:
        raise BackupValidationError(
            "too_large", f"备份成员 {name} 解压后超过大小上限，无法导入。"
        )
    return data


def validate_archive(data: bytes) -> tuple[dict[str, Any], dict[str, Any]]:
    """Validate an archive end to end; raises BackupValidationError on failure.

    Returns ``(manifest, payload)`` when the archive is well-formed. This is a
    pure read — no database is touched, so import can run it fully before the
    first write.

    Security checks run in this order: upload size, member count/name
    whitelist, *declared* per-member and total uncompressed sizes and
    compression ratio (ZIP-bomb guards), then a bounded read that catches a
    metadata lie by refusing to read past the declared cap.
    """
    if len(data) > MAX_IMPORT_BYTES:
        raise BackupValidationError("too_large", "备份文件超过大小上限，无法导入。")
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile:
        raise BackupValidationError("not_zip", "上传文件不是有效的 ZIP 备份包。") from None
    with archive:
        infos = archive.infolist()
        names = [info.filename for info in infos]
        if len(infos) > MAX_MEMBERS:
            raise BackupValidationError(
                "invalid_payload", f"备份包含过多成员（上限 {MAX_MEMBERS} 个）。"
            )
        if len(names) != len(set(names)):
            raise BackupValidationError("invalid_payload", "备份包包含重复的成员名。")
        total_uncompressed = 0
        for info in infos:
            if info.filename not in _MEMBER_NAMES:
                raise BackupValidationError(
                    "invalid_payload", f"备份包包含非法成员名：{info.filename}。"
                )
            if info.file_size > MAX_MEMBER_UNCOMPRESSED:
                raise BackupValidationError(
                    "too_large",
                    f"备份成员 {info.filename} 声明解压大小超过上限，无法导入。",
                )
            if info.compress_size > 0 and (
                info.file_size / info.compress_size > MAX_COMPRESSION_RATIO
            ):
                raise BackupValidationError(
                    "too_large",
                    f"备份成员 {info.filename} 压缩比异常（疑似 ZIP 炸弹），无法导入。",
                )
            total_uncompressed += info.file_size
        if total_uncompressed > MAX_TOTAL_UNCOMPRESSED:
            raise BackupValidationError(
                "too_large", "备份包成员总解压大小超过上限，无法导入。"
            )
        missing = _MEMBER_NAMES - set(names)
        if missing:
            names_text = "、".join(sorted(missing))
            raise BackupValidationError(
                "missing_member", f"备份包缺少必需成员：{names_text}。"
            )
        try:
            manifest = json.loads(
                _read_member_bounded(
                    archive, "manifest.json", MAX_MEMBER_UNCOMPRESSED
                ).decode("utf-8")
            )
        except (json.JSONDecodeError, UnicodeDecodeError):
            raise BackupValidationError(
                "invalid_json", "manifest.json 不是合法的 JSON。"
            ) from None
        try:
            payload = json.loads(
                _read_member_bounded(
                    archive, "project.json", MAX_MEMBER_UNCOMPRESSED
                ).decode("utf-8")
            )
        except (json.JSONDecodeError, UnicodeDecodeError):
            raise BackupValidationError(
                "invalid_json", "project.json 不是合法的 JSON。"
            ) from None
    _validate_manifest(manifest)
    _validate_payload(payload)
    return manifest, payload


# ---------------------------------------------------------------------------
# Service
# ---------------------------------------------------------------------------


class BackupService:
    def __init__(self, database: Database) -> None:
        self.database = database
        # Import returns the new Project through the repository so the API
        # payload matches the existing ``asdict(Project)`` convention.
        self._repository = NovelRepository(database.path)

    def export_project(self, project_id: str) -> bytes:
        """Serialize all of a project's current data into a v1 ZIP archive.

        Every read runs inside a single Database.transaction() so the export
        is a consistent snapshot (safe on WAL databases). Candidates are never
        exported in any status — only their accepted outcomes (commits, state
        snapshots and the applied narrative state) are. Restored projects can
        therefore continue generating: the applied state carries its fingerprint
        (re-keyed to chapter numbers) so it stays fresh after an import.
        """
        with self.database.transaction() as connection:
            project_row = connection.execute(
                "SELECT * FROM projects WHERE id = ?", (project_id,)
            ).fetchone()
            if project_row is None:
                raise BackupNotFoundError(f"project {project_id} was not found")
            chapter_rows = connection.execute(
                "SELECT * FROM chapters WHERE project_id = ? ORDER BY number",
                (project_id,),
            ).fetchall()
            commit_rows = connection.execute(
                """
                SELECT ch.number AS chapter_number, c.chapter_revision,
                       c.rollback_text, c.committed_text, c.created_at
                FROM commits c JOIN chapters ch ON ch.id = c.chapter_id
                WHERE ch.project_id = ?
                ORDER BY ch.number, c.chapter_revision
                """,
                (project_id,),
            ).fetchall()
            snapshot_rows = connection.execute(
                """
                SELECT ch.number AS chapter_number, s.chapter_revision,
                       s.state_json, s.created_at
                FROM narrative_state_snapshots s
                JOIN chapters ch ON ch.id = s.chapter_id
                WHERE s.project_id = ?
                ORDER BY ch.number, s.chapter_revision
                """,
                (project_id,),
            ).fetchall()
            blueprint_row = connection.execute(
                "SELECT * FROM blueprints WHERE project_id = ?", (project_id,)
            ).fetchone()
            applied_state_row = connection.execute(
                "SELECT * FROM applied_states WHERE project_id = ?",
                (project_id,),
            ).fetchone()
        manifest = _build_manifest(project_row)
        payload = _build_payload(
            project_row,
            chapter_rows,
            commit_rows,
            snapshot_rows,
            blueprint_row,
            applied_state_row,
        )
        return _zip_bytes(manifest, payload)

    def import_archive(self, data: bytes) -> ImportResult:
        """Import an archive as a brand-new project.

        Validation (including the size gate) completes before any write; only
        then is a single transaction opened, so a failure anywhere rolls back
        to zero writes. Archive ids are never reused — every row gets fresh
        UUIDs.
        """
        manifest, payload = validate_archive(data)
        project_data = payload["project"]
        project_id = str(uuid4())
        with self.database.transaction() as connection:
            connection.execute(
                """
                INSERT INTO projects (id, title, premise, genre, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    project_id,
                    project_data["title"],
                    project_data["premise"],
                    project_data["genre"],
                    project_data["created_at"],
                    project_data["updated_at"],
                ),
            )
            chapter_ids: dict[int, str] = {}
            for chapter in payload["chapters"]:
                chapter_id = str(uuid4())
                chapter_ids[chapter["number"]] = chapter_id
                connection.execute(
                    """
                    INSERT INTO chapters
                        (id, project_id, number, title, canon_text, revision, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        chapter_id,
                        project_id,
                        chapter["number"],
                        chapter["title"],
                        chapter["canon_text"],
                        chapter["revision"],
                        chapter["created_at"],
                        chapter["updated_at"],
                    ),
                )
            commit_ids: dict[tuple[int, int], str] = {}
            for commit in payload["commits"]:
                chapter_id = chapter_ids[commit["chapter_number"]]
                # commits.candidate_id is a NOT NULL UNIQUE FK to candidates
                # (PRAGMA foreign_keys=ON), but a backup contains no Candidate
                # rows — so every commit gets a synthesized placeholder
                # accepted candidate row here to satisfy the FK. The backup
                # itself only carries the accepted outcome, not the candidate.
                placeholder_id = str(uuid4())
                connection.execute(
                    """
                    INSERT INTO candidates
                        (id, chapter_id, instruction, content, source_revision,
                         status, created_at, accepted_at)
                    VALUES (?, ?, '', ?, ?, 'accepted', ?, ?)
                    """,
                    (
                        placeholder_id,
                        chapter_id,
                        commit["committed_text"],
                        commit["chapter_revision"] - 1,
                        commit["created_at"],
                        commit["created_at"],
                    ),
                )
                commit_id = str(uuid4())
                commit_ids[(commit["chapter_number"], commit["chapter_revision"])] = (
                    commit_id
                )
                connection.execute(
                    """
                    INSERT INTO commits
                        (id, chapter_id, candidate_id, chapter_revision,
                         rollback_text, committed_text, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        commit_id,
                        chapter_id,
                        placeholder_id,
                        commit["chapter_revision"],
                        commit["rollback_text"],
                        commit["committed_text"],
                        commit["created_at"],
                    ),
                )
            for snapshot in payload["narrative_state"]:
                connection.execute(
                    """
                    INSERT INTO narrative_state_snapshots
                        (id, project_id, chapter_id, chapter_revision, state_json, created_at)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (
                        str(uuid4()),
                        project_id,
                        chapter_ids[snapshot["chapter_number"]],
                        snapshot["chapter_revision"],
                        json.dumps(snapshot["state"], ensure_ascii=False),
                        snapshot["created_at"],
                    ),
                )
            if payload["blueprint"] is not None:
                blueprint = payload["blueprint"]
                # blueprints.candidate_id has no FK (NOT NULL only), so it gets
                # a fresh placeholder UUID — no Candidate is synthesized.
                connection.execute(
                    """
                    INSERT INTO blueprints
                        (id, project_id, revision, premise, characters_json,
                         world_rules_json, chapter_plans_json, source_text,
                         source_format, candidate_id, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        str(uuid4()),
                        project_id,
                        blueprint["revision"],
                        blueprint["premise"],
                        json.dumps(blueprint["characters"], ensure_ascii=False),
                        json.dumps(blueprint["world_rules"], ensure_ascii=False),
                        json.dumps(blueprint["chapter_plans"], ensure_ascii=False),
                        blueprint["source_text"],
                        blueprint["source_format"],
                        str(uuid4()),
                        blueprint["created_at"],
                        blueprint["updated_at"],
                    ),
                )
            if payload.get("applied_state") is not None:
                applied = payload["applied_state"]
                source_chapter_id = chapter_ids[applied["source_chapter_number"]]
                # The applied state's source_candidate_id is a NOT NULL FK to
                # the candidate that produced it, but candidates are never
                # exported — synthesize a fresh accepted placeholder for the
                # source chapter (mirroring the commit placeholders above).
                source_candidate_id = str(uuid4())
                connection.execute(
                    """
                    INSERT INTO candidates
                        (id, chapter_id, instruction, content, source_revision,
                         status, created_at, accepted_at)
                    VALUES (?, ?, '', ?, ?, 'accepted', ?, ?)
                    """,
                    (
                        source_candidate_id,
                        source_chapter_id,
                        applied["source_chapter_revision"],
                        applied["source_chapter_revision"] - 1,
                        applied["created_at"],
                        applied["created_at"],
                    ),
                )
                # source_commit_id has no FK; re-point it at the freshly
                # created commit for the same (chapter, revision) history when
                # one exists in this backup.
                source_commit_id = commit_ids.get(
                    (
                        applied["source_chapter_number"],
                        applied["source_chapter_revision"],
                    )
                )
                fingerprint = applied["canon_fingerprint"]
                fingerprint_json = None
                if fingerprint is not None:
                    fingerprint_json = json.dumps(
                        [
                            [chapter_ids[pair[0]], pair[1]]
                            for pair in fingerprint
                        ],
                        ensure_ascii=False,
                    )
                connection.execute(
                    """
                    INSERT INTO applied_states
                        (id, project_id, version, state_json, source_candidate_id,
                         source_chapter_id, source_chapter_revision, source_commit_id,
                         created_at, updated_at, canon_fingerprint_json)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        str(uuid4()),
                        project_id,
                        applied["version"],
                        json.dumps(applied["state"], ensure_ascii=False),
                        source_candidate_id,
                        source_chapter_id,
                        applied["source_chapter_revision"],
                        source_commit_id,
                        applied["created_at"],
                        applied["updated_at"],
                        fingerprint_json,
                    ),
                )
        project = self._repository.get_project(project_id)
        if project is None:
            raise RuntimeError("imported project could not be loaded")
        return ImportResult(
            project=project,
            imported={
                "schema_version": SCHEMA_VERSION,
                "title": project_data["title"],
                "chapters": len(payload["chapters"]),
                "commits": len(payload["commits"]),
                "narrative_state": len(payload["narrative_state"]),
                "blueprint": payload["blueprint"] is not None,
                "applied_state": payload.get("applied_state") is not None,
            },
        )