from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient


@pytest.fixture
def client(tmp_path: Path):
    from novel_workbench.api import create_app

    with TestClient(create_app(tmp_path / "stream.db")) as test_client:
        yield test_client


def create_project(client: TestClient) -> dict:
    response = client.post(
        "/api/projects",
        json={
            "title": "流式生成",
            "premise": "失踪信号连续逼近",
            "genre": "悬疑",
        },
    )
    assert response.status_code == 201
    return response.json()


def parse_sse(lines: list[str]) -> list[dict]:
    events = []
    for line in lines:
        if line.startswith("data: "):
            events.append(json.loads(line[len("data: "):]))
    return events


# ---------------------------------------------------------------------------
# Streaming candidate generation
# ---------------------------------------------------------------------------


def test_stream_yields_tokens_then_done_and_persists(client: TestClient):
    project = create_project(client)
    chapter_id = project["chapters"][0]["id"]

    response = client.post(
        f"/api/chapters/{chapter_id}/candidates/stream",
        json={"instruction": "推进未知威胁"},
    )

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    events = parse_sse(list(response.iter_lines()))
    token_events = [event for event in events if event["event"] == "token"]
    done_events = [event for event in events if event["event"] == "done"]

    assert len(token_events) >= 2
    assert len(done_events) == 1
    streamed_text = "".join(event["text"] for event in token_events)
    candidate = done_events[0]["candidate"]
    assert candidate["status"] == "pending"
    assert candidate["source_revision"] == 0
    # The persisted candidate content is the streamed text prefixed by canon
    # (empty here) — identical to the non-streaming path.
    assert candidate["content"] == f"{project['chapters'][0]['canon_text']}{streamed_text}"

    listed = client.get(f"/api/chapters/{chapter_id}/candidates")
    assert listed.status_code == 200
    assert [item["candidate"]["id"] for item in listed.json()] == [candidate["id"]]
    assert [item["candidate"]["status"] for item in listed.json()] == ["pending"]


def test_stream_abort_midway_persists_no_candidate(tmp_path: Path):
    """A client that disconnects before the done event must leave the
    candidate table (and Canon) untouched."""
    from novel_workbench.api import create_app
    from novel_workbench.repository import NovelRepository
    from novel_workbench.service import CreationService, DeterministicModelAdapter

    database = tmp_path / "abort.db"
    with TestClient(create_app(database)) as client:
        project = create_project(client)
        chapter_id = project["chapters"][0]["id"]

        repository = NovelRepository(database)
        service = CreationService(repository, DeterministicModelAdapter())
        stream = service.stream_candidate(chapter_id, "中断的生成")
        # Consume only the first token, then simulate a disconnect.
        next(stream)
        stream.close()

        listed = client.get(f"/api/chapters/{chapter_id}/candidates")
        assert listed.status_code == 200
        assert listed.json() == []
        chapter = client.get(f"/api/projects/{project['id']}").json()["chapters"][0]
        assert chapter["canon_text"] == ""


def test_stream_missing_chapter_is_404(client: TestClient):
    response = client.post(
        "/api/chapters/missing/candidates/stream",
        json={"instruction": "推进"},
    )
    assert response.status_code == 404


# ---------------------------------------------------------------------------
# Run discovery & crash recovery
# ---------------------------------------------------------------------------


def _start_run(client: TestClient, project_id: str) -> dict:
    response = client.post(
        f"/api/projects/{project_id}/director-runs",
        json={
            "chapter_count": 2,
            "instruction": "保持悬念并推进主线",
            "candidate_count": 2,
            "max_provider_calls_per_chapter": 2,
        },
    )
    assert response.status_code == 201
    return response.json()


def test_active_run_discovery_lifecycle(client: TestClient):
    project = create_project(client)

    none_before = client.get(
        f"/api/projects/{project['id']}/director-runs/active"
    )
    assert none_before.status_code == 200
    assert none_before.json() == {"run": None}

    run = _start_run(client, project["id"])
    active = client.get(f"/api/projects/{project['id']}/director-runs/active")
    assert active.status_code == 200
    assert active.json()["run"]["id"] == run["id"]
    assert active.json()["run"]["status"] == "running"
    assert active.json()["run"]["steps"] == []

    paused = client.post(f"/api/director-runs/{run['id']}/pause")
    assert paused.status_code == 200
    active_after_pause = client.get(
        f"/api/projects/{project['id']}/director-runs/active"
    )
    assert active_after_pause.json()["run"]["status"] == "paused"

    cancelled = client.post(f"/api/director-runs/{run['id']}/cancel")
    assert cancelled.status_code == 200
    none_after_cancel = client.get(
        f"/api/projects/{project['id']}/director-runs/active"
    )
    assert none_after_cancel.json() == {"run": None}


def test_active_run_survives_api_restart(tmp_path: Path):
    """A running run is still discoverable after the API process restarts —
    the core of the refresh/restart recovery path."""
    from novel_workbench.api import create_app

    database = tmp_path / "restart.db"
    with TestClient(create_app(database)) as client:
        project = create_project(client)
        run = _start_run(client, project["id"])

    with TestClient(create_app(database)) as restarted:
        active = restarted.get(
            f"/api/projects/{project['id']}/director-runs/active"
        )
        assert active.status_code == 200
        assert active.json()["run"]["id"] == run["id"]
        assert active.json()["run"]["status"] == "running"
        # The recovered run can be advanced again after restart.
        advanced = restarted.post(f"/api/director-runs/{run['id']}/advance")
        assert advanced.status_code == 200


def test_resume_accepts_advancing_stranded_run(tmp_path: Path):
    """A run stranded in 'advancing' (process died mid-step) can be resumed
    after restart instead of being permanently stuck."""
    from novel_workbench.api import create_app
    from novel_workbench.repository import NovelRepository

    database = tmp_path / "stranded.db"
    with TestClient(create_app(database)) as client:
        project = create_project(client)
        run = _start_run(client, project["id"])

        # Simulate the crash: the claim flipped the run to 'advancing' and the
        # process died before the step finished (no other state was written).
        repository = NovelRepository(database)
        with repository.database.transaction() as connection:
            connection.execute(
                "UPDATE director_runs SET status = 'advancing', updated_at = ? "
                "WHERE id = ?",
                ("2026-08-22T00:00:00+00:00", run["id"]),
            )

        resumed = client.post(f"/api/director-runs/{run['id']}/resume")
        assert resumed.status_code == 200
        assert resumed.json()["status"] == "running"

        # The recovered run is now discoverable and driveable again.
        active = client.get(
            f"/api/projects/{project['id']}/director-runs/active"
        )
        assert active.json()["run"]["status"] == "running"
        advanced = client.post(f"/api/director-runs/{run['id']}/advance")
        assert advanced.status_code == 200