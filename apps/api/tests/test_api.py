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


def test_create_next_chapter_returns_404_for_missing_project(client):
    response = client.post("/api/projects/missing-project/chapters")

    assert response.status_code == 404
    assert response.json()["detail"]["code"] == "not_found"
    assert response.json()["detail"]["resource"] == "project"


def test_create_next_chapter_advances_number_and_is_isolated(client):
    project = create_project(client)
    chapter_one = project["chapters"][0]

    created = client.post(f"/api/projects/{project['id']}/chapters")

    assert created.status_code == 201
    assert created.json()["number"] == 2
    assert created.json()["canon_text"] == ""
    assert created.json()["revision"] == 0

    reloaded = client.get(f"/api/projects/{project['id']}").json()
    assert [item["number"] for item in reloaded["chapters"]] == [1, 2]

    # The original chapter's content is untouched by creating a sibling.
    original = client.patch(
        f"/api/chapters/{chapter_one['id']}",
        json={
            "title": "雾港来信",
            "canon_text": "第一章正文",
            "expected_revision": 0,
        },
    ).json()
    assert original["revision"] == 1
    assert original["canon_text"] == "第一章正文"
    chapter_two = reloaded["chapters"][1]
    chapter_two_detail = client.patch(
        f"/api/chapters/{chapter_two['id']}",
        json={
            "title": "第二章",
            "canon_text": "",
            "expected_revision": 0,
        },
    )
    assert chapter_two_detail.status_code == 200
    assert chapter_two_detail.json()["canon_text"] == ""


def test_chapter_numbers_and_candidates_survive_api_restart(tmp_path):
    from novel_workbench.api import create_app

    database_path = tmp_path / "restart-chapters.db"
    with TestClient(create_app(database_path)) as first_client:
        project = create_project(first_client)
        chapter_one = project["chapters"][0]
        first_client.post(f"/api/projects/{project['id']}/chapters")

        candidate = first_client.post(
            f"/api/chapters/{chapter_one['id']}/candidates",
            json={"instruction": "推进未知威胁"},
        ).json()
        accepted = first_client.post(
            f"/api/candidates/{candidate['id']}/accept"
        ).json()

    with TestClient(create_app(database_path)) as restarted_client:
        reloaded = restarted_client.get(f"/api/projects/{project['id']}").json()
        created_third = restarted_client.post(
            f"/api/projects/{project['id']}/chapters"
        ).json()

    assert [item["number"] for item in reloaded["chapters"]] == [1, 2]
    # Chapter one keeps its accepted canon after restart; chapter two stays empty.
    chapter_order = reloaded["chapters"]
    assert chapter_order[0]["canon_text"] == accepted["chapter"]["canon_text"]
    assert chapter_order[0]["revision"] == 1
    assert chapter_order[1]["canon_text"] == ""
    # Persisted numbering means the next chapter continues at 3.
    assert created_third["number"] == 3


def test_candidate_is_bound_to_its_chapter(client):
    project = create_project(client)
    chapter_one = project["chapters"][0]
    chapter_two = client.post(
        f"/api/projects/{project['id']}/chapters"
    ).json()

    candidate_on_two = client.post(
        f"/api/chapters/{chapter_two['id']}/candidates",
        json={"instruction": "推进未知威胁"},
    )
    assert candidate_on_two.status_code == 201
    assert candidate_on_two.json()["chapter_id"] == chapter_two["id"]
    assert candidate_on_two.json()["source_revision"] == 0

    accepted = client.post(
        f"/api/candidates/{candidate_on_two.json()['id']}/accept"
    )
    assert accepted.status_code == 200
    assert accepted.json()["chapter"]["id"] == chapter_two["id"]
    assert accepted.json()["chapter"]["revision"] == 1

    # Chapter one's canon is untouched by the chapter-two accept.
    chapter_one_detail = client.get(
        f"/api/projects/{project['id']}"
    ).json()["chapters"][0]
    assert chapter_one_detail["canon_text"] == ""
    assert chapter_one_detail["revision"] == 0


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
