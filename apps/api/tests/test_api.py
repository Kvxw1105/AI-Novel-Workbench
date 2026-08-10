from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient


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


def test_health_reports_local_runtime(client):
    response = client.get("/api/health")

    assert response.status_code == 200
    assert response.json() == {
        "status": "ok",
        "storage": "sqlite",
        "model_provider": "deterministic-local",
    }


def test_real_creation_flow(client):
    project = create_project(client)
    chapter_id = project["chapters"][0]["id"]

    listed = client.get("/api/projects")
    candidate = client.post(
        f"/api/chapters/{chapter_id}/candidates",
        json={"instruction": "推进未知威胁"},
    )

    assert listed.status_code == 200
    assert listed.json()[0]["id"] == project["id"]
    assert candidate.status_code == 201
    assert candidate.json()["status"] == "pending"
    assert client.get(f"/api/projects/{project['id']}").json()["chapters"][0][
        "canon_text"
    ] == ""

    accepted = client.post(f"/api/candidates/{candidate.json()['id']}/accept")

    assert accepted.status_code == 200
    assert accepted.json()["chapter"]["revision"] == 1
    assert accepted.json()["chapter"]["canon_text"] == candidate.json()["content"]
    assert accepted.json()["candidate"]["status"] == "accepted"
    assert accepted.json()["state_snapshot"]["chapter_revision"] == 1


def test_patch_chapter_uses_optimistic_revision(client):
    project = create_project(client)
    chapter = project["chapters"][0]

    first = client.patch(
        f"/api/chapters/{chapter['id']}",
        json={
            "title": "雾港来信",
            "canon_text": "作者正文",
            "expected_revision": 0,
        },
    )
    stale = client.patch(
        f"/api/chapters/{chapter['id']}",
        json={
            "title": "过期标题",
            "canon_text": "覆盖正文",
            "expected_revision": 0,
        },
    )

    assert first.status_code == 200
    assert first.json()["revision"] == 1
    assert stale.status_code == 409
    assert stale.json()["detail"] == {
        "code": "stale_revision",
        "expected_revision": 0,
        "actual_revision": 1,
    }


def test_missing_resources_return_404(client):
    response = client.get("/api/projects/not-found")

    assert response.status_code == 404
    assert response.json()["detail"]["code"] == "not_found"


def test_committed_canon_and_state_survive_api_restart(tmp_path: Path):
    from novel_workbench.api import create_app

    database_path = tmp_path / "restart.db"
    with TestClient(create_app(database_path)) as first_client:
        project = create_project(first_client)
        chapter_id = project["chapters"][0]["id"]
        candidate = first_client.post(
            f"/api/chapters/{chapter_id}/candidates",
            json={"instruction": "推进未知威胁"},
        ).json()
        accepted = first_client.post(
            f"/api/candidates/{candidate['id']}/accept"
        ).json()

    with TestClient(create_app(database_path)) as restarted_client:
        reloaded = restarted_client.get(f"/api/projects/{project['id']}")
        state = restarted_client.get(f"/api/projects/{project['id']}/state")

    assert reloaded.status_code == 200
    assert reloaded.json()["chapters"][0]["canon_text"] == accepted["chapter"][
        "canon_text"
    ]
    assert reloaded.json()["chapters"][0]["revision"] == 1
    assert state.status_code == 200
    assert state.json()["chapter_revision"] == 1
    assert state.json()["state"]["word_count"] > 0
