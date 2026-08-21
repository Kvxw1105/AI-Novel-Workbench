from __future__ import annotations

import copy
import io
import json
import sqlite3
import zipfile
from dataclasses import asdict
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import novel_workbench.backup as backup_module
from novel_workbench.api import create_app
from novel_workbench.backup import (
    FORMAT_NAME,
    MAX_IMPORT_BYTES,
    MAX_MEMBER_UNCOMPRESSED,
    BackupService,
    BackupValidationError,
    validate_archive,
)
from novel_workbench.database import Database
from novel_workbench.repository import NovelRepository
from novel_workbench.state_service import StateService

SAMPLE_OUTLINE = """# 烬海回声：书级大纲
前提：一艘失踪三年的科考船突然向港口发送只属于一名调查员的私人记忆。
- 角色：沈砚：调查员：追查船只失踪真相的港口调查员
- 规则：近未来科技设定，潮汐信号服从已知物理规律
## 第一章 陌生的呼叫
## 第二章 记忆错位
## 第三章 沉船坐标
"""

# Test-only secret: must never appear in archive bytes, member text, or DB.
FAKE_KEY = "sk-SMOKE-SECRET-7q"
# Unique marker living only inside pending/accepted candidate rows.
CAND_MARKER = "SMOKE-CAND-9f3"


@pytest.fixture
def client(tmp_path: Path):
    with TestClient(create_app(tmp_path / "api.db")) as test_client:
        yield test_client


def create_project(client: TestClient) -> dict:
    response = client.post(
        "/api/projects",
        json={
            "title": "烬海回声",
            "premise": "失踪科考船发送调查员的私人记忆",
            "genre": "近未来悬疑",
        },
    )
    assert response.status_code == 201
    return response.json()


def build_accepted_chapter(client: TestClient) -> dict:
    """Project with one chapter that has an accepted candidate."""
    project = create_project(client)
    chapter = project["chapters"][0]
    candidate = client.post(
        f"/api/chapters/{chapter['id']}/candidates",
        json={"instruction": "推进未知威胁"},
    ).json()
    accepted = client.post(f"/api/candidates/{candidate['id']}/accept")
    assert accepted.status_code == 200
    return project


def build_full_project(client: TestClient) -> dict:
    """Project with an applied blueprint plus two accepted chapters."""
    project = create_project(client)
    candidate = client.post(
        f"/api/projects/{project['id']}/blueprint-candidates",
        json={"source_text": SAMPLE_OUTLINE, "source_format": "markdown"},
    )
    assert candidate.status_code == 201
    accepted = client.post(f"/api/blueprint-candidates/{candidate.json()['id']}/accept")
    assert accepted.status_code == 200
    for number in (1, 2):
        if number == 1:
            chapter = project["chapters"][0]
        else:
            chapter = client.post(f"/api/projects/{project['id']}/chapters").json()
        chapter_candidate = client.post(
            f"/api/chapters/{chapter['id']}/candidates",
            json={"instruction": f"推进第{number}章"},
        ).json()
        assert (
            client.post(f"/api/candidates/{chapter_candidate['id']}/accept").status_code
            == 200
        )
    return project


def db_counts(db_path: Path) -> dict[str, int]:
    """Row counts for all 7 data tables (zero-write assertions)."""
    tables = [
        "projects",
        "chapters",
        "candidates",
        "commits",
        "narrative_state_snapshots",
        "blueprint_candidates",
        "blueprints",
    ]
    with sqlite3.connect(db_path) as connection:
        return {
            table: connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            for table in tables
        }


def dump_db_text(db_path: Path) -> str:
    """Concatenate every text value in every table (key-leak scan)."""
    chunks: list[str] = []
    with sqlite3.connect(db_path) as connection:
        tables = [
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
            ).fetchall()
        ]
        for table in tables:
            columns = [
                row[1]
                for row in connection.execute(f"PRAGMA table_info({table})").fetchall()
            ]
            for column in columns:
                values = connection.execute(
                    f'SELECT CAST("{column}" AS TEXT) FROM "{table}"'
                ).fetchall()
                chunks.extend(str(value[0]) for value in values if value[0] is not None)
    return "\n".join(chunks)


def project_snapshot(db_path: Path, project_id: str) -> dict:
    """Repository-level snapshot of a project, for before/after comparison."""
    repository = NovelRepository(db_path)
    project = repository.get_project(project_id)
    blueprint = repository.get_applied_blueprint(project_id)
    commits: list = []
    if project is not None:
        for chapter in project.chapters:
            commits.extend(repository.list_commits(chapter.id))
    state = repository.get_latest_state(project_id)
    return {
        "project": asdict(project) if project else None,
        "commits": [asdict(commit) for commit in commits],
        "state": asdict(state) if state else None,
        "blueprint": asdict(blueprint) if blueprint else None,
    }


def make_zip(
    entries: list[tuple[str, bytes]], compress_type: int = zipfile.ZIP_STORED
) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compress_type) as archive:
        for name, content in entries:
            archive.writestr(name, content)
    return buffer.getvalue()


def minimal_manifest() -> dict:
    return {
        "format": FORMAT_NAME,
        "schema_version": 1,
        "exported_at": "2026-01-01T00:00:00.000000+00:00",
        "source_project_id": "00000000-0000-0000-0000-000000000000",
        "source_project_title": "最小备份",
    }


def minimal_archive(schema_version: int = 1) -> bytes:
    return make_zip(
        [
            ("manifest.json", json.dumps(minimal_manifest(), ensure_ascii=False).encode()),
            ("project.json", json.dumps({"schema_version": schema_version}).encode()),
        ]
    )


# ---------------------------------------------------------------------------
# 1. Export / import roundtrip
# ---------------------------------------------------------------------------


def test_export_import_roundtrip(tmp_path: Path):
    db_path = tmp_path / "roundtrip.db"
    with TestClient(create_app(db_path)) as client:
        project = build_full_project(client)
        before = project_snapshot(db_path, project["id"])
    backup = BackupService(Database(db_path))

    archive = backup.export_project(project["id"])
    with zipfile.ZipFile(io.BytesIO(archive)) as archive_file:
        assert sorted(archive_file.namelist()) == ["manifest.json", "project.json"]
        manifest = json.loads(archive_file.read("manifest.json"))
        assert manifest["format"] == FORMAT_NAME
        assert manifest["schema_version"] == 1
        assert manifest["source_project_id"] == project["id"]
        assert manifest["source_project_title"] == project["title"]

    exported_manifest, payload = validate_archive(archive)
    assert exported_manifest == manifest
    result = backup.import_archive(archive)

    new_id = result.project.id
    assert new_id != project["id"]
    assert result.project.title == project["title"]

    # Chapters keep number / title / canon / revision exactly.
    assert [chapter.number for chapter in result.project.chapters] == [1, 2]
    for expected, actual in zip(payload["chapters"], result.project.chapters):
        assert actual.number == expected["number"]
        assert actual.title == expected["title"]
        assert actual.canon_text == expected["canon_text"]
        assert actual.revision == expected["revision"]

    # Blueprint content and revision survive.
    assert payload["blueprint"] is not None
    imported_blueprint = NovelRepository(db_path).get_applied_blueprint(new_id)
    assert imported_blueprint is not None
    assert imported_blueprint.revision == payload["blueprint"]["revision"]
    assert imported_blueprint.premise == payload["blueprint"]["premise"]
    assert [plan.number for plan in imported_blueprint.chapter_plans] == [1, 2, 3]

    # Commits and narrative state counts match the export.
    commit_count = sum(
        len(NovelRepository(db_path).list_commits(chapter.id))
        for chapter in result.project.chapters
    )
    assert commit_count == len(payload["commits"])
    imported_state = NovelRepository(db_path).get_latest_state(new_id)
    assert imported_state is not None
    assert (
        imported_state.chapter_revision
        == payload["narrative_state"][-1]["chapter_revision"]
    )
    assert imported_state.state == payload["narrative_state"][-1]["state"]

    assert result.imported == {
        "schema_version": 1,
        "title": project["title"],
        "chapters": 2,
        "commits": 2,
        "narrative_state": 2,
        "blueprint": True,
        "applied_state": False,
    }

    # The original project is byte-for-byte untouched by the import.
    assert project_snapshot(db_path, project["id"]) == before


# ---------------------------------------------------------------------------
# 2. Candidates and secrets are never exported
# ---------------------------------------------------------------------------


def test_export_excludes_candidates_and_secrets(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("NOVEL_WORKBENCH_OPENAI_API_KEY", FAKE_KEY)
    db_path = tmp_path / "leak.db"
    with TestClient(create_app(db_path)) as client:
        project = create_project(client)
        chapter = project["chapters"][0]
        # Pending candidate whose instruction holds a unique marker. It is
        # never accepted, so the marker exists only inside candidate rows —
        # never in canon/commits, which are the exportable outcome of accepts.
        pending = client.post(
            f"/api/chapters/{chapter['id']}/candidates",
            json={"instruction": CAND_MARKER},
        )
        assert pending.status_code == 201
        # Pending blueprint candidate whose source holds the marker too.
        blueprint_pending = client.post(
            f"/api/projects/{project['id']}/blueprint-candidates",
            json={"source_text": SAMPLE_OUTLINE + f"\n{CAND_MARKER}", "source_format": "markdown"},
        )
        assert blueprint_pending.status_code == 201
        # An accepted candidate (marker-free instruction, since the
        # deterministic adapter embeds the instruction into generated text):
        # its outcome (commit/snapshot) IS exported, its row is not.
        accepted = client.post(
            f"/api/chapters/{chapter['id']}/candidates",
            json={"instruction": "推进未知威胁"},
        )
        assert accepted.status_code == 201
        assert (
            client.post(f"/api/candidates/{accepted.json()['id']}/accept").status_code
            == 200
        )

    # The markers really are in the DB — the exclusion below is meaningful.
    assert CAND_MARKER in dump_db_text(db_path)
    assert FAKE_KEY not in dump_db_text(db_path)

    backup = BackupService(Database(db_path))
    archive = backup.export_project(project["id"])
    with zipfile.ZipFile(io.BytesIO(archive)) as archive_file:
        assert set(archive_file.namelist()) == {"manifest.json", "project.json"}
        member_text = "\n".join(
            archive_file.read(name).decode("utf-8")
            for name in archive_file.namelist()
        )

    assert CAND_MARKER not in member_text
    assert FAKE_KEY not in member_text
    assert CAND_MARKER.encode() not in archive
    assert FAKE_KEY.encode() not in archive


def test_export_import_covers_applied_state_with_fingerprint_remap(tmp_path: Path):
    """The applied narrative state is a formal asset: exported with version and
    fingerprint, re-keyed by chapter number, and imported fresh with the
    fingerprint remapped to the new chapter ids so the restored project's
    state stays fresh and generation can continue. State *candidates* and
    quality metrics remain excluded from the archive."""
    db_path = tmp_path / "applied.db"
    with TestClient(create_app(db_path)) as client:
        project = create_project(client)
        blueprint_candidate = client.post(
            f"/api/projects/{project['id']}/blueprint-candidates",
            json={"source_text": SAMPLE_OUTLINE, "source_format": "markdown"},
        ).json()
        assert (
            client.post(
                f"/api/blueprint-candidates/{blueprint_candidate['id']}/accept"
            ).status_code
            == 200
        )
        chapter = project["chapters"][0]
        accepted = client.post(
            f"/api/chapters/{chapter['id']}/candidates",
            json={"instruction": "推进未知威胁"},
        ).json()
        assert (
            client.post(f"/api/candidates/{accepted['id']}/accept").status_code == 200
        )
        state_candidate = client.post(
            f"/api/chapters/{chapter['id']}/state-candidates"
        )
        assert state_candidate.status_code == 201
        applied = client.post(
            f"/api/state-candidates/{state_candidate.json()['id']}/accept"
        )
        assert applied.status_code == 200

        # A second (pending) state candidate and an accepted batch (with
        # metrics) are created through the API; markers are injected after the
        # client is closed to avoid write-lock contention on the same DB.
        extra_state = client.post(f"/api/chapters/{chapter['id']}/state-candidates")
        assert extra_state.status_code == 201
        extra_state_id = extra_state.json()["id"]
        batch = client.post(
            f"/api/chapters/{chapter['id']}/candidates/batch",
            json={"instruction": "推进未知威胁", "count": 2},
        ).json()
        batch_candidate_id = batch["candidates"][0]["id"]

    state_marker = "STATE_CANDIDATE_MARKER_XYZ"
    metric_marker = "METRIC_MARKER_XYZ"
    with sqlite3.connect(db_path) as connection:
        connection.execute(
            "UPDATE state_candidates SET state_json = ? WHERE id = ?",
            (json.dumps({"characters": [{"name": state_marker, "knowledge": ""}]}), extra_state_id),
        )
        connection.execute(
            """
            UPDATE candidate_metrics
            SET issues_json = ?
            WHERE candidate_id = ?
            """,
            (json.dumps([metric_marker]), batch_candidate_id),
        )

    repository = NovelRepository(db_path)
    original_applied = repository.get_applied_state(project["id"])
    assert original_applied is not None
    assert original_applied.canon_fingerprint is not None
    # The fingerprint is keyed by the original chapter ids.
    assert original_applied.canon_fingerprint[0][0] == chapter["id"]
    assert state_marker in dump_db_text(db_path)
    assert metric_marker in dump_db_text(db_path)

    backup = BackupService(Database(db_path))
    archive = backup.export_project(project["id"])
    # State candidates and metrics markers never enter the archive.
    with zipfile.ZipFile(io.BytesIO(archive)) as archive_file:
        text = "\n".join(
            archive_file.read(name).decode("utf-8")
            for name in archive_file.namelist()
        )
    assert state_marker not in text
    assert metric_marker not in text

    exported_manifest, payload = validate_archive(archive)
    exported_state = payload["applied_state"]
    assert exported_state is not None
    assert exported_state["version"] == original_applied.version
    assert exported_state["state"] == original_applied.state
    assert exported_state["source_chapter_number"] == 1
    # The fingerprint is re-keyed by chapter number.
    assert exported_state["canon_fingerprint"][0] == [1, original_applied.canon_fingerprint[0][1]]

    result = backup.import_archive(archive)
    new_id = result.project.id
    assert new_id != project["id"]
    assert result.imported["applied_state"] is True

    imported_applied = repository.get_applied_state(new_id)
    assert imported_applied is not None
    assert imported_applied.version == original_applied.version
    assert imported_applied.state == original_applied.state
    assert imported_applied.source_chapter_revision == original_applied.source_chapter_revision
    # Fingerprint remapped to the fresh chapter id of the imported project.
    assert imported_applied.canon_fingerprint is not None
    imported_chapter_ids = {item.id for item in result.project.chapters}
    assert imported_applied.canon_fingerprint[0][0] in imported_chapter_ids
    assert imported_applied.canon_fingerprint[0][1] == original_applied.canon_fingerprint[0][1]
    assert imported_applied.source_commit_id is not None

    # The restored applied state is NOT stale against the imported Canon, so
    # continuity context keeps flowing on the restored project.
    state_service = StateService(repository)
    assert not state_service.applied_state_is_stale(imported_applied)

    # ...and generation can continue on the restored project immediately.
    with TestClient(create_app(db_path)) as client:
        restored_chapter = client.get(f"/api/projects/{new_id}").json()["chapters"][0]
        continuation = client.post(
            f"/api/chapters/{restored_chapter['id']}/candidates",
            json={"instruction": "续写下一章"},
        )
        assert continuation.status_code == 201


# ---------------------------------------------------------------------------
# 3. Validation failures are zero-write
# ---------------------------------------------------------------------------


def test_import_validation_failures_are_zero_write(tmp_path: Path):
    db_path = tmp_path / "validate.db"
    with TestClient(create_app(db_path)) as client:
        project = build_accepted_chapter(client)
    backup = BackupService(Database(db_path))

    base_archive = backup.export_project(project["id"])
    manifest, payload = validate_archive(base_archive)
    manifest_bytes = json.dumps(manifest, ensure_ascii=False).encode()
    good_project_bytes = json.dumps(payload, ensure_ascii=False).encode()

    cases: list[tuple[str, bytes]] = [
        # 非 zip 字节
        ("not_zip", b"definitely not a zip file"),
        # 缺成员：只有 manifest.json
        ("missing_member", make_zip([("manifest.json", manifest_bytes)])),
        # 成员名含路径穿越
        (
            "invalid_payload",
            make_zip(
                [
                    ("manifest.json", manifest_bytes),
                    ("project.json", good_project_bytes),
                    ("../evil", b"x"),
                ]
            ),
        ),
    ]

    bad_format = copy.deepcopy(manifest)
    bad_format["format"] = "some-other-format"
    cases.append(
        (
            "unsupported_schema",
            make_zip(
                [
                    ("manifest.json", json.dumps(bad_format, ensure_ascii=False).encode()),
                    ("project.json", good_project_bytes),
                ]
            ),
        )
    )

    bad_version = copy.deepcopy(manifest)
    bad_version["schema_version"] = 999
    bad_payload_version = copy.deepcopy(payload)
    bad_payload_version["schema_version"] = 999
    cases.append(
        (
            "unsupported_schema",
            make_zip(
                [
                    ("manifest.json", json.dumps(bad_version, ensure_ascii=False).encode()),
                    (
                        "project.json",
                        json.dumps(bad_payload_version, ensure_ascii=False).encode(),
                    ),
                ]
            ),
        )
    )

    cases.append(
        (
            "invalid_json",
            make_zip([("manifest.json", manifest_bytes), ("project.json", b"{not-json")]),
        )
    )

    duplicate_chapters = copy.deepcopy(payload)
    duplicate_chapters["chapters"] = [
        dict(payload["chapters"][0]),
        dict(payload["chapters"][0]),
    ]
    cases.append(
        (
            "invalid_payload",
            make_zip(
                [
                    ("manifest.json", manifest_bytes),
                    (
                        "project.json",
                        json.dumps(duplicate_chapters, ensure_ascii=False).encode(),
                    ),
                ]
            ),
        )
    )

    oversized_canon = copy.deepcopy(payload)
    oversized_canon["chapters"][0]["canon_text"] = "x" * (2_000_000 + 1)
    cases.append(
        (
            "invalid_payload",
            make_zip(
                [
                    ("manifest.json", manifest_bytes),
                    (
                        "project.json",
                        json.dumps(oversized_canon, ensure_ascii=False).encode(),
                    ),
                ]
            ),
        )
    )

    bad_commit_ref = copy.deepcopy(payload)
    bad_commit_ref["commits"][0]["chapter_number"] = 999
    cases.append(
        (
            "invalid_payload",
            make_zip(
                [
                    ("manifest.json", manifest_bytes),
                    (
                        "project.json",
                        json.dumps(bad_commit_ref, ensure_ascii=False).encode(),
                    ),
                ]
            ),
        )
    )

    bad_state_ref = copy.deepcopy(payload)
    bad_state_ref["narrative_state"][0]["chapter_number"] = 999
    cases.append(
        (
            "invalid_payload",
            make_zip(
                [
                    ("manifest.json", manifest_bytes),
                    (
                        "project.json",
                        json.dumps(bad_state_ref, ensure_ascii=False).encode(),
                    ),
                ]
            ),
        )
    )

    counts_before = db_counts(db_path)
    for expected_code, archive_bytes in cases:
        with pytest.raises(BackupValidationError) as exc_info:
            backup.import_archive(archive_bytes)
        assert exc_info.value.code == expected_code
        assert db_counts(db_path) == counts_before


# ---------------------------------------------------------------------------
# 4. Oversized archive
# ---------------------------------------------------------------------------


def test_import_too_large_is_rejected_with_zero_writes(tmp_path: Path):
    db_path = tmp_path / "oversize.db"
    with TestClient(create_app(db_path)) as client:
        build_accepted_chapter(client)
    backup = BackupService(Database(db_path))
    counts_before = db_counts(db_path)

    with pytest.raises(BackupValidationError) as exc_info:
        backup.import_archive(b"x" * (MAX_IMPORT_BYTES + 1))
    assert exc_info.value.code == "too_large"
    assert db_counts(db_path) == counts_before


# ---------------------------------------------------------------------------
# 5. Import always creates a fresh project
# ---------------------------------------------------------------------------


def test_import_always_creates_fresh_project(tmp_path: Path):
    db_path = tmp_path / "fresh.db"
    with TestClient(create_app(db_path)) as client:
        project = build_accepted_chapter(client)
        before = project_snapshot(db_path, project["id"])
    backup = BackupService(Database(db_path))
    archive = backup.export_project(project["id"])

    result = backup.import_archive(archive)

    assert result.project.id != project["id"]
    assert result.project.title == project["title"]
    # The imported chapter carries the same canon as the committed text.
    assert result.project.chapters[0].canon_text == before["commits"][0][
        "committed_text"
    ]
    # The pre-existing project (same title) is untouched.
    assert project_snapshot(db_path, project["id"]) == before


# ---------------------------------------------------------------------------
# 6. API layer
# ---------------------------------------------------------------------------


def test_export_missing_project_404(client):
    response = client.get("/api/backup/projects/no-such-project/export")

    assert response.status_code == 404
    assert response.json()["detail"] == {
        "code": "not_found",
        "resource": "project",
        "resource_id": "no-such-project",
    }


def test_import_error_mappings(client):
    # 400: not a zip
    not_zip = client.post(
        "/api/backup/import",
        files={"file": ("bad.zip", b"not a zip", "application/zip")},
    )
    assert not_zip.status_code == 400
    assert not_zip.json()["detail"]["code"] == "not_zip"

    # 413: oversized upload, rejected before parsing
    oversized = client.post(
        "/api/backup/import",
        files={"file": ("big.zip", b"x" * (MAX_IMPORT_BYTES + 1), "application/zip")},
    )
    assert oversized.status_code == 413
    assert oversized.json()["detail"]["code"] == "too_large"

    # 422: unsupported schema version
    unsupported = client.post(
        "/api/backup/import",
        files={"file": ("v999.zip", minimal_archive(schema_version=999), "application/zip")},
    )
    assert unsupported.status_code == 422
    assert unsupported.json()["detail"]["code"] == "unsupported_schema"


def test_export_content_type_and_import_201(client):
    project = build_accepted_chapter(client)
    exported = client.get(f"/api/backup/projects/{project['id']}/export")

    assert exported.status_code == 200
    assert exported.headers["content-type"].startswith("application/zip")
    assert exported.headers["content-disposition"].startswith("attachment;")
    assert f'ai-novel-backup-{project["id"][:8]}.zip' in exported.headers[
        "content-disposition"
    ]

    imported = client.post(
        "/api/backup/import",
        files={"file": ("backup.zip", exported.content, "application/zip")},
    )

    assert imported.status_code == 201
    body = imported.json()
    assert body["project"]["title"] == project["title"]
    assert body["project"]["id"] != project["id"]
    assert body["imported"]["schema_version"] == 1
    assert body["imported"]["title"] == project["title"]
    assert body["imported"]["chapters"] == 1
    assert body["imported"]["commits"] == 1
    assert body["imported"]["narrative_state"] == 1
    assert body["imported"]["blueprint"] is False


# ---------------------------------------------------------------------------
# 7. Imported commits stay linked to placeholder accepted candidates
# ---------------------------------------------------------------------------


def test_imported_commits_have_placeholder_candidates(tmp_path: Path):
    db_path = tmp_path / "fk.db"
    with TestClient(create_app(db_path)) as client:
        project = build_accepted_chapter(client)
    backup = BackupService(Database(db_path))
    archive = backup.export_project(project["id"])
    result = backup.import_archive(archive)
    _, payload = validate_archive(archive)

    with sqlite3.connect(db_path) as connection:
        connection.row_factory = sqlite3.Row
        rows = connection.execute(
            """
            SELECT c.chapter_revision, c.committed_text,
                   cand.status AS candidate_status,
                   cand.content AS candidate_content,
                   cand.source_revision AS candidate_source_revision
            FROM commits c
            JOIN candidates cand ON cand.id = c.candidate_id
            WHERE c.chapter_id IN (SELECT id FROM chapters WHERE project_id = ?)
            ORDER BY c.chapter_revision
            """,
            (result.project.id,),
        ).fetchall()

    assert len(rows) == 1
    # Commits exactly match the backup…
    assert rows[0]["chapter_revision"] == payload["commits"][0]["chapter_revision"]
    assert rows[0]["committed_text"] == payload["commits"][0]["committed_text"]
    # …and each one points at an accepted placeholder candidate with the same
    # committed text (content) and the pre-commit revision as its source.
    assert rows[0]["candidate_status"] == "accepted"
    assert rows[0]["candidate_content"] == rows[0]["committed_text"]
    assert rows[0]["candidate_source_revision"] == rows[0]["chapter_revision"] - 1


# ---------------------------------------------------------------------------
# Readiness (ops router)
# ---------------------------------------------------------------------------


def test_readiness_reports_local_runtime(client):
    response = client.get("/api/readiness")

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ready"
    assert body["api"] == {"app_version": "0.1.0", "api_version": "1"}
    assert body["storage"]["db_path"].endswith("api.db")
    assert body["storage"]["exists"] is True
    assert body["storage"]["writable"] is True
    assert body["storage"]["journal_mode"] == "wal"
    assert body["model"]["provider"] == "deterministic-local"
    assert body["model"]["configured"] is True
    assert body["model"]["config_required"] is False
    assert body["checks"]["database"] == "ok"
    assert body["checks"]["model_config"] == "ok"


def test_readiness_openai_missing_config_reports_missing(tmp_path: Path, monkeypatch):
    from fastapi import FastAPI

    from novel_workbench.ops_api import create_ops_router

    for name in (
        "NOVEL_WORKBENCH_OPENAI_BASE_URL",
        "NOVEL_WORKBENCH_OPENAI_MODEL",
        "NOVEL_WORKBENCH_OPENAI_API_KEY",
    ):
        monkeypatch.delenv(name, raising=False)

    class FakeAdapter:
        provider_name = "openai-compatible"

    db_path = tmp_path / "ops.db"
    app = FastAPI()
    app.include_router(create_ops_router(db_path, FakeAdapter()))

    with TestClient(app) as standalone_client:
        body = standalone_client.get("/api/readiness").json()

    assert body["model"]["provider"] == "openai-compatible"
    assert body["model"]["configured"] is False
    assert body["model"]["config_required"] is True
    assert body["checks"]["model_config"] == "missing_config"
    # A provider needing config that is absent is NOT ready.
    assert body["status"] == "not_ready"
    # Querying a never-opened database reports unknown without creating it.
    assert body["storage"]["journal_mode"] == "unknown"
    assert not db_path.exists()


# ---------------------------------------------------------------------------
# 8. ZIP bomb / oversized members (Pi review follow-up)
# ---------------------------------------------------------------------------


def test_import_rejects_declared_oversized_member_with_zero_writes(tmp_path: Path):
    """A member whose *declared* size exceeds the cap is rejected pre-read."""
    db_path = tmp_path / "bomb1.db"
    with TestClient(create_app(db_path)) as client:
        build_accepted_chapter(client)
    backup = BackupService(Database(db_path))
    counts_before = db_counts(db_path)

    # ~129 MiB of compressible data: the upload itself is tiny (≈130 KiB),
    # only the ZipInfo.file_size guard can catch it.
    payload = b"\x00" * (MAX_MEMBER_UNCOMPRESSED + 1)
    bomb = make_zip(
        [
            ("manifest.json", json.dumps(minimal_manifest(), ensure_ascii=False).encode()),
            ("project.json", payload),
        ],
        compress_type=zipfile.ZIP_DEFLATED,
    )
    assert len(bomb) < MAX_IMPORT_BYTES

    with pytest.raises(BackupValidationError) as exc_info:
        backup.import_archive(bomb)
    assert exc_info.value.code == "too_large"
    assert db_counts(db_path) == counts_before


def test_import_rejects_zip_bomb_compression_ratio_with_zero_writes(tmp_path: Path):
    """128 MiB of zeros deflates to ~130 KiB: ratio ≈1029 > 1000 → rejected."""
    db_path = tmp_path / "bomb2.db"
    with TestClient(create_app(db_path)) as client:
        build_accepted_chapter(client)
    backup = BackupService(Database(db_path))
    counts_before = db_counts(db_path)

    payload = b"\x00" * MAX_MEMBER_UNCOMPRESSED  # exactly at the size cap
    bomb = make_zip(
        [
            ("manifest.json", json.dumps(minimal_manifest(), ensure_ascii=False).encode()),
            ("project.json", payload),
        ],
        compress_type=zipfile.ZIP_DEFLATED,
    )
    assert len(bomb) < MAX_IMPORT_BYTES

    with pytest.raises(BackupValidationError) as exc_info:
        backup.import_archive(bomb)
    assert exc_info.value.code == "too_large"
    assert db_counts(db_path) == counts_before


def test_import_rejects_too_many_members_with_zero_writes(tmp_path: Path):
    db_path = tmp_path / "many.db"
    with TestClient(create_app(db_path)) as client:
        project = build_accepted_chapter(client)
    backup = BackupService(Database(db_path))
    counts_before = db_counts(db_path)
    archive = backup.export_project(project["id"])
    manifest, payload = validate_archive(archive)
    three_members = make_zip(
        [
            ("manifest.json", json.dumps(manifest, ensure_ascii=False).encode()),
            ("project.json", json.dumps(payload, ensure_ascii=False).encode()),
            ("extra.json", b"x"),
        ]
    )
    with pytest.raises(BackupValidationError) as exc_info:
        backup.import_archive(three_members)
    assert exc_info.value.code == "invalid_payload"
    assert db_counts(db_path) == counts_before


def test_bounded_member_read_guards_beyond_declared_limit():
    """The bounded read refuses data past its cap even when ZipInfo reports
    the member as small — the defence against lying metadata."""
    from novel_workbench.backup import _read_member_bounded

    blob = make_zip([("x", b"A" * 4000)], compress_type=zipfile.ZIP_DEFLATED)
    with zipfile.ZipFile(io.BytesIO(blob)) as archive:
        with pytest.raises(BackupValidationError) as exc_info:
            _read_member_bounded(archive, "x", limit=100)
    assert exc_info.value.code == "too_large"


def test_import_zip_bomb_is_413_with_zero_writes(client, monkeypatch):
    """API level: too_large maps to a stable 413 and writes nothing."""
    monkeypatch.setattr(backup_module, "MAX_MEMBER_UNCOMPRESSED", 64 * 1024)
    before = len(client.get("/api/projects").json())

    payload = b"\x00" * (64 * 1024 + 1)
    bomb = make_zip(
        [
            ("manifest.json", json.dumps(minimal_manifest(), ensure_ascii=False).encode()),
            ("project.json", payload),
        ],
        compress_type=zipfile.ZIP_DEFLATED,
    )
    response = client.post(
        "/api/backup/import", files={"file": ("bomb.zip", bomb, "application/zip")}
    )
    assert response.status_code == 413
    assert response.json()["detail"]["code"] == "too_large"
    assert len(client.get("/api/projects").json()) == before


# ---------------------------------------------------------------------------
# 9. Duplicate history is rejected in validation, not by IntegrityError
# ---------------------------------------------------------------------------


def test_import_rejects_duplicate_commits_and_states_with_zero_writes(tmp_path: Path):
    db_path = tmp_path / "dup.db"
    with TestClient(create_app(db_path)) as client:
        project = build_full_project(client)
    backup = BackupService(Database(db_path))
    counts_before = db_counts(db_path)
    archive = backup.export_project(project["id"])
    manifest, payload = validate_archive(archive)
    manifest_bytes = json.dumps(manifest, ensure_ascii=False).encode()

    dup_commits = copy.deepcopy(payload)
    dup_commits["commits"].append(dict(dup_commits["commits"][0]))
    dup_states = copy.deepcopy(payload)
    dup_states["narrative_state"].append(dict(dup_states["narrative_state"][0]))

    for mutated in (dup_commits, dup_states):
        with pytest.raises(BackupValidationError) as exc_info:
            backup.import_archive(
                make_zip(
                    [
                        ("manifest.json", manifest_bytes),
                        (
                            "project.json",
                            json.dumps(mutated, ensure_ascii=False).encode(),
                        ),
                    ]
                )
            )
        assert exc_info.value.code == "invalid_payload"
        assert db_counts(db_path) == counts_before


def test_import_duplicate_history_is_422_zero_partial_project(client):
    """HTTP layer: duplicate pairs yield a stable 422, no partial project."""
    project = build_full_project(client)
    archive = client.get(f"/api/backup/projects/{project['id']}/export").content
    manifest, payload = validate_archive(archive)
    dup_commits = copy.deepcopy(payload)
    dup_commits["commits"].append(dict(dup_commits["commits"][0]))
    manifest_bytes = json.dumps(manifest, ensure_ascii=False).encode()

    before = len(client.get("/api/projects").json())
    response = client.post(
        "/api/backup/import",
        files={
            "file": (
                "dup.zip",
                make_zip(
                    [
                        ("manifest.json", manifest_bytes),
                        (
                            "project.json",
                            json.dumps(dup_commits, ensure_ascii=False).encode(),
                        ),
                    ]
                ),
                "application/zip",
            )
        },
    )
    assert response.status_code == 422
    assert response.json()["detail"]["code"] == "invalid_payload"
    assert len(client.get("/api/projects").json()) == before


# ---------------------------------------------------------------------------
# 10. Readiness derives from real database state (Pi review follow-up)
# ---------------------------------------------------------------------------


def test_readiness_not_ready_when_database_unavailable(tmp_path: Path):
    from fastapi import FastAPI

    from novel_workbench.ops_api import create_ops_router

    blocker = tmp_path / "blocker"
    blocker.write_text("x", encoding="utf-8")
    db_path = blocker / "nested" / "ops.db"  # parent is a file → unwritable

    class FakeAdapter:
        provider_name = "deterministic-local"

    app = FastAPI()
    app.include_router(create_ops_router(db_path, FakeAdapter()))
    with TestClient(app) as test_client:
        body = test_client.get("/api/readiness").json()

    assert body["status"] == "not_ready"
    assert body["storage"]["exists"] is False
    assert body["storage"]["writable"] is False
    assert body["checks"]["database"] == "fail"


def test_readiness_not_ready_when_database_corrupt(tmp_path: Path):
    from fastapi import FastAPI

    from novel_workbench.ops_api import create_ops_router

    db_path = tmp_path / "corrupt.db"
    db_path.write_bytes(b"this is not a sqlite database")

    class FakeAdapter:
        provider_name = "deterministic-local"

    app = FastAPI()
    app.include_router(create_ops_router(db_path, FakeAdapter()))
    with TestClient(app) as test_client:
        body = test_client.get("/api/readiness").json()

    assert body["status"] == "not_ready"
    assert body["storage"]["exists"] is True
    assert body["storage"]["writable"] is True
    assert body["storage"]["journal_mode"] == "unknown"
    assert body["checks"]["database"] == "fail"