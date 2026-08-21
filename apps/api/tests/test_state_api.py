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


def patch_chapter(
    client: TestClient, chapter_id: str, canon_text: str, expected_revision: int
) -> dict:
    response = client.patch(
        f"/api/chapters/{chapter_id}",
        json={
            "title": "雾港来信",
            "canon_text": canon_text,
            "expected_revision": expected_revision,
        },
    )
    assert response.status_code == 200
    return response.json()


def accept_chapter_candidate(client: TestClient, chapter_id: str) -> dict:
    candidate = client.post(
        f"/api/chapters/{chapter_id}/candidates",
        json={"instruction": "推进未知威胁"},
    )
    assert candidate.status_code == 201
    accepted = client.post(f"/api/candidates/{candidate.json()['id']}/accept")
    assert accepted.status_code == 200
    return accepted.json()


# ---------------------------------------------------------------------------
# Full lifecycle
# ---------------------------------------------------------------------------


def test_state_continuity_lifecycle(client):
    project = create_project(client)
    chapter = project["chapters"][0]

    edited = patch_chapter(client, chapter["id"], "第一章的正文。", 0)
    assert edited["revision"] == 1

    accepted = accept_chapter_candidate(client, chapter["id"])
    assert accepted["chapter"]["revision"] == 2
    state_candidate = accepted["state_candidate"]
    assert state_candidate["status"] == "pending"
    assert state_candidate["chapter_revision"] == 2
    assert state_candidate["source_commit_id"] == accepted["commit"]["id"]
    # The candidate carries its canonical dependency fingerprint.
    assert state_candidate["canon_fingerprint"] == [[chapter["id"], 2]]

    # Nothing applied yet.
    missing = client.get(f"/api/projects/{project['id']}/applied-state")
    assert missing.status_code == 404
    assert missing.json()["detail"] == {
        "code": "not_found",
        "resource": "applied_state",
    }

    listed = client.get(f"/api/projects/{project['id']}/state-candidates")
    assert listed.status_code == 200
    assert [item["id"] for item in listed.json()] == [state_candidate["id"]]

    applied_response = client.post(
        f"/api/state-candidates/{state_candidate['id']}/accept"
    )
    assert applied_response.status_code == 200
    payload = applied_response.json()
    applied = payload["applied_state"]
    assert applied["version"] == 1
    assert applied["stale"] is False
    assert applied["source_candidate_id"] == state_candidate["id"]
    assert applied["source_chapter_id"] == chapter["id"]
    assert applied["source_commit_id"] == state_candidate["source_commit_id"]
    assert payload["candidate"]["status"] == "accepted"
    assert applied["canon_fingerprint"] == [[chapter["id"], 2]]

    # Editing the source chapter makes the applied state stale.
    patch_chapter(client, chapter["id"], "新正文内容。", 2)
    read = client.get(f"/api/projects/{project['id']}/applied-state")
    assert read.status_code == 200
    assert read.json()["version"] == 1
    assert read.json()["stale"] is True

    # The already-accepted candidate cannot be accepted again.
    conflict = client.post(f"/api/state-candidates/{state_candidate['id']}/accept")
    assert conflict.status_code == 409
    assert conflict.json()["detail"] == {
        "code": "state_candidate_not_pending",
        "candidate_id": state_candidate["id"],
        "status": "accepted",
    }

    # Manual regeneration creates a fresh pending candidate for the chapter…
    regenerated = client.post(f"/api/chapters/{chapter['id']}/state-candidates")
    assert regenerated.status_code == 201
    assert regenerated.json()["status"] == "pending"
    assert regenerated.json()["chapter_revision"] == 3
    assert set(regenerated.json()["state"].keys()) == {
        "characters",
        "world_facts",
        "plot_threads",
        "foreshadows",
    }
    # …whose commit reference no longer matches the edited chapter.
    assert regenerated.json()["source_commit_id"] is None

    # Rejecting leaves the applied state untouched.
    rejected = client.post(
        f"/api/state-candidates/{regenerated.json()['id']}/reject"
    )
    assert rejected.status_code == 200
    assert rejected.json()["status"] == "rejected"
    still = client.get(f"/api/projects/{project['id']}/applied-state")
    assert still.status_code == 200
    assert still.json()["version"] == 1
    assert still.json()["stale"] is True


def test_applied_state_and_candidates_survive_restart(tmp_path: Path):
    from novel_workbench.api import create_app

    database_path = tmp_path / "restart-state.db"
    with TestClient(create_app(database_path)) as first_client:
        project = create_project(first_client)
        chapter = project["chapters"][0]
        patch_chapter(first_client, chapter["id"], "第一章。", 0)
        accepted = accept_chapter_candidate(first_client, chapter["id"])
        state_candidate = accepted["state_candidate"]
        first_client.post(f"/api/state-candidates/{state_candidate['id']}/accept")

    with TestClient(create_app(database_path)) as restarted_client:
        reloaded = restarted_client.get(f"/api/projects/{project['id']}/applied-state")
        reloaded_list = restarted_client.get(
            f"/api/projects/{project['id']}/state-candidates"
        )

    assert reloaded.status_code == 200
    assert reloaded.json()["version"] == 1
    assert reloaded.json()["stale"] is False
    assert reloaded.json()["canon_fingerprint"] is not None
    assert reloaded_list.status_code == 200
    assert [item["id"] for item in reloaded_list.json()] == [state_candidate["id"]]

    # Editing the source chapter after the restart still marks it stale.
    edited_after_restart = patch_chapter(
        restarted_client,
        project["chapters"][0]["id"],
        "重启后的改写。",
        2,
    )
    assert edited_after_restart["revision"] == 3
    read = restarted_client.get(f"/api/projects/{project['id']}/applied-state")
    assert read.status_code == 200
    assert read.json()["stale"] is True


# ---------------------------------------------------------------------------
# Isolation / 404s / zero pollution
# ---------------------------------------------------------------------------


def test_state_data_is_isolated_between_projects(client):
    project_a = create_project(client)

    generated = client.post(
        f"/api/chapters/{project_a['chapters'][0]['id']}/state-candidates"
    )
    assert generated.status_code == 201

    other = create_project(client)
    listed_other = client.get(f"/api/projects/{other['id']}/state-candidates")
    assert listed_other.status_code == 200
    assert listed_other.json() == []

    applied_other = client.get(f"/api/projects/{other['id']}/applied-state")
    assert applied_other.status_code == 404
    assert applied_other.json()["detail"]["resource"] == "applied_state"


def test_state_endpoints_missing_resources_404(client):
    missing_chapter = client.post("/api/chapters/no-such-chapter/state-candidates")
    assert missing_chapter.status_code == 404
    assert missing_chapter.json()["detail"]["resource"] == "chapter"

    missing_project_list = client.get("/api/projects/no-such-project/state-candidates")
    assert missing_project_list.status_code == 404
    assert missing_project_list.json()["detail"]["resource"] == "project"

    missing_project_applied = client.get(
        "/api/projects/no-such-project/applied-state"
    )
    assert missing_project_applied.status_code == 404
    assert missing_project_applied.json()["detail"]["resource"] == "project"

    missing_accept = client.post("/api/state-candidates/no-such-candidate/accept")
    assert missing_accept.status_code == 404
    assert missing_accept.json()["detail"]["resource"] == "state_candidate"

    missing_reject = client.post("/api/state-candidates/no-such-candidate/reject")
    assert missing_reject.status_code == 404
    assert missing_reject.json()["detail"]["resource"] == "state_candidate"


def test_reject_state_candidate_leaves_applied_absent(client):
    project = create_project(client)
    chapter = project["chapters"][0]
    patch_chapter(client, chapter["id"], "第一章正文。", 0)
    accepted = accept_chapter_candidate(client, chapter["id"])
    state_candidate = accepted["state_candidate"]

    rejected = client.post(f"/api/state-candidates/{state_candidate['id']}/reject")
    assert rejected.status_code == 200
    assert rejected.json()["status"] == "rejected"
    assert rejected.json()["accepted_at"] is None

    applied = client.get(f"/api/projects/{project['id']}/applied-state")
    assert applied.status_code == 404
    # The chapter accept itself is untouched by the reject (PATCH 0→1, accept 1→2).
    reloaded = client.get(f"/api/projects/{project['id']}").json()
    assert reloaded["chapters"][0]["revision"] == 2
    assert reloaded["chapters"][0]["canon_text"] == accepted["chapter"]["canon_text"]

    again = client.post(f"/api/state-candidates/{state_candidate['id']}/reject")
    assert again.status_code == 409
    assert again.json()["detail"]["code"] == "state_candidate_not_pending"
    assert again.json()["detail"]["status"] == "rejected"


# ---------------------------------------------------------------------------
# Transitive staleness across chapters（编辑更早章节）
# ---------------------------------------------------------------------------


def test_transitive_stale_blocks_apply_and_context(client):
    project = create_project(client)
    chapter_one = project["chapters"][0]

    # Chapter one: canon → accept → apply its state.
    patch_chapter(client, chapter_one["id"], "第一章的正文。", 0)
    first = accept_chapter_candidate(client, chapter_one["id"])
    accepted_one = client.post(
        f"/api/state-candidates/{first['state_candidate']['id']}/accept"
    )
    assert accepted_one.status_code == 200

    # Chapter two: canon → accept → apply its state (depends on chapter one).
    chapter_two = client.post(
        f"/api/projects/{project['id']}/chapters"
    ).json()
    patch_chapter(client, chapter_two["id"], "第二章的正文。", 0)
    second = accept_chapter_candidate(client, chapter_two["id"])
    applied_two = client.post(
        f"/api/state-candidates/{second['state_candidate']['id']}/accept"
    )
    assert applied_two.status_code == 200
    fresh = client.get(f"/api/projects/{project['id']}/applied-state").json()
    assert fresh["stale"] is False
    assert fresh["canon_fingerprint"] == [
        [chapter_one["id"], 2],
        [chapter_two["id"], 2],
    ]

    # Snapshot a pending candidate for chapter two while Canon is unchanged.
    pending = client.post(f"/api/chapters/{chapter_two['id']}/state-candidates")
    assert pending.status_code == 201
    pending_id = pending.json()["id"]

    # Editing chapter one — earlier than the source chapter — transitively
    # invalidates the applied state and the pending candidate.
    patch_chapter(client, chapter_one["id"], "改写第一章。", 2)
    read = client.get(f"/api/projects/{project['id']}/applied-state").json()
    assert read["stale"] is True

    refused = client.post(f"/api/state-candidates/{pending_id}/accept")
    assert refused.status_code == 409
    assert refused.json()["detail"]["code"] == "state_candidate_stale"
    assert refused.json()["detail"]["candidate_id"] == pending_id
    candidates = client.get(f"/api/projects/{project['id']}/state-candidates").json()
    assert candidates[0]["status"] == "pending"

    # The stale state must not leak into the next chapter's context, while the
    # raw previous-chapter excerpt (current Canon) still does.
    chapter_three = client.post(
        f"/api/projects/{project['id']}/chapters"
    ).json()
    generated = client.post(
        f"/api/chapters/{chapter_three['id']}/candidates",
        json={"instruction": "推进未知威胁"},
    )
    assert generated.status_code == 201
    instruction = generated.json()["instruction"]
    # Chapter two's canon embeds an older 叙事状态 v1 header from its own
    # generation prompt, so the assertion targets the current applied version
    # (v2): if the stale state were injected, its v2 header would appear.
    assert "【叙事状态】v2" not in instruction
    assert "【前章摘要】第2章：" in instruction

    # Regenerating against the edited Canon then applies cleanly.
    regenerated = client.post(f"/api/chapters/{chapter_two['id']}/state-candidates")
    assert regenerated.status_code == 201
    applied = client.post(
        f"/api/state-candidates/{regenerated.json()['id']}/accept"
    )
    assert applied.status_code == 200
    assert applied.json()["applied_state"]["version"] == 3
    assert applied.json()["applied_state"]["stale"] is False