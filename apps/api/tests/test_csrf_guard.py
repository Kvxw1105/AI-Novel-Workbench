from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

EVIL_ORIGIN = "http://evil.example"


@pytest.fixture
def client(tmp_path: Path):
    from novel_workbench.api import create_app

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


def create_candidate(client: TestClient, chapter_id: str) -> dict:
    response = client.post(
        f"/api/chapters/{chapter_id}/candidates", json={"instruction": "开局"}
    )
    assert response.status_code == 201
    return response.json()


def test_mutating_endpoints_reject_foreign_origin_with_zero_writes(tmp_path: Path):
    from novel_workbench.api import create_app

    database_path = tmp_path / "csrf.db"
    with TestClient(create_app(database_path)) as client:
        # Baseline: create a project (auto-seeds chapter 1) and a pending
        # candidate without an Origin (plain local client), so we can attack
        # the mutating routes.
        project = create_project(client)
        chapter = project["chapters"][0]
        candidate = create_candidate(client, chapter["id"])
        canon_before = chapter["canon_text"]
        headers = {"Origin": EVIL_ORIGIN}

        attacks = [
            # create
            (
                "POST",
                "/api/projects",
                {"json": {"title": "入侵", "premise": "", "genre": ""}},
            ),
            (
                "POST",
                f"/api/projects/{project['id']}/chapters",
                None,
            ),
            (
                "POST",
                f"/api/chapters/{chapter['id']}/candidates",
                {"json": {"instruction": "入侵续写"}},
            ),
            (
                "POST",
                f"/api/chapters/{chapter['id']}/candidates/batch",
                {"json": {"instruction": "入侵续写", "count": 2}},
            ),
            # flip a candidate
            (
                "POST",
                f"/api/candidates/{candidate['id']}/accept",
                None,
            ),
            (
                "POST",
                f"/api/candidates/{candidate['id']}/reject",
                None,
            ),
            # edit canon
            (
                "PATCH",
                f"/api/chapters/{chapter['id']}",
                {
                    "json": {
                        "title": chapter["title"],
                        "canon_text": "被入侵改写",
                        "expected_revision": 0,
                    }
                },
            ),
            # blueprint write
            (
                "POST",
                f"/api/projects/{project['id']}/blueprint-candidates",
                {"json": {"source_text": "# 入侵\n第一章 雾", "source_format": "markdown"}},
            ),
            # narrative-state writes (state continuity, branch A)
            (
                "POST",
                f"/api/chapters/{chapter['id']}/state-candidates",
                None,
            ),
            (
                "POST",
                f"/api/state-candidates/{candidate['id']}/accept",
                None,
            ),
            (
                "POST",
                f"/api/state-candidates/{candidate['id']}/reject",
                None,
            ),
            # backup import (delivery safety, branch C)
            (
                "POST",
                "/api/backup/import",
                None,
            ),
        ]
        for method, path, payload in attacks:
            kwargs = dict(payload or {})
            response = client.request(method, path, headers=headers, **kwargs)
            assert response.status_code == 403, (method, path)
            assert response.json()["detail"]["code"] == "origin_not_allowed"
            # Never echoes request material back.
            assert EVIL_ORIGIN not in response.text

        with sqlite3.connect(database_path) as connection:
            projects = connection.execute("SELECT COUNT(*) FROM projects").fetchone()[0]
            chapters = connection.execute("SELECT COUNT(*) FROM chapters").fetchone()[0]
            candidates = connection.execute("SELECT COUNT(*) FROM candidates").fetchone()[0]
            blueprints = connection.execute(
                "SELECT COUNT(*) FROM blueprint_candidates"
            ).fetchone()[0]
        # Zero writes on every rejected mutating request.
        assert projects == 1
        assert chapters == 1
        assert candidates == 1
        assert blueprints == 0
        with sqlite3.connect(database_path) as connection:
            assert (
                connection.execute(
                    "SELECT COUNT(*) FROM state_candidates"
                ).fetchone()[0]
                == 0
            )
            assert (
                connection.execute(
                    "SELECT COUNT(*) FROM applied_states"
                ).fetchone()[0]
                == 0
            )
        listed_canon = client.get(
            f"/api/projects/{project['id']}"
        ).json()["chapters"][0]["canon_text"]
        assert listed_canon == canon_before
        listed = client.get(f"/api/chapters/{chapter['id']}/candidates").json()
        assert listed[0]["candidate"]["status"] == "pending"


@pytest.mark.parametrize(
    "origin",
    [
        "http://127.0.0.1:5173",
        "http://localhost:5173",
        "http://127.0.0.1:4174",
        "http://localhost:4174",
    ],
)
def test_allowed_dev_origins_can_write(client, origin):
    project = create_project(client)
    response = client.post(
        f"/api/projects/{project['id']}/chapters",
        headers={"Origin": origin},
    )
    assert response.status_code == 201


def test_requests_without_origin_are_unaffected(client):
    # curl / TestClient / desktop tooling send no Origin header and never hit
    # the guard, so every existing flow keeps working.
    response = client.get("/api/health")
    assert response.status_code == 200
    project = create_project(client)
    chapter_id = project["chapters"][0]["id"]
    response = client.post(
        f"/api/chapters/{chapter_id}/candidates/batch",
        json={"instruction": "推进未知威胁", "count": 2},
    )
    assert response.status_code == 200


def test_intent_header_trusts_local_first_party_client(client):
    # The desktop client attaches X-Requested-With; a browser page cannot add
    # that header cross-origin without passing the CORS preflight, which is
    # already restricted to the allowed dev origins.
    project = create_project(client)
    response = client.post(
        f"/api/projects/{project['id']}/chapters",
        headers={
            "Origin": EVIL_ORIGIN,
            "X-Requested-With": "ai-novel-workbench",
        },
    )
    assert response.status_code == 201


def test_read_requests_are_not_blocked_by_foreign_origin(client):
    project = create_project(client)
    headers = {"Origin": EVIL_ORIGIN}
    assert client.get("/api/health", headers=headers).status_code == 200
    assert (
        client.get(
            f"/api/projects/{project['id']}", headers=headers
        ).status_code
        == 200
    )