from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient
from test_director_step import PASS, eval_result, install_evaluator


def create_project(client: TestClient) -> dict:
    response = client.post(
        "/api/projects",
        json={"title": "连续创作", "premise": "失踪信号", "genre": "悬疑"},
    )
    assert response.status_code == 201
    return response.json()


def start_run(client: TestClient, project_id: str, **overrides) -> dict:
    payload = {
        "chapter_count": 2,
        "instruction": "保持悬念并推进主线",
        "candidate_count": 2,
        "max_provider_calls_per_chapter": 2,
    }
    payload.update(overrides)
    response = client.post(f"/api/projects/{project_id}/director-runs", json=payload)
    assert response.status_code == 201
    return response.json()


def test_bounded_run_commits_two_chapters_and_survives_restart(tmp_path: Path):
    from novel_workbench.api import create_app

    database = tmp_path / "runs.db"
    with TestClient(create_app(database)) as client:
        project = create_project(client)
        run = start_run(client, project["id"])
        assert run["status"] == "running"
        assert run["requested_chapters"] == 2
        assert run["completed_chapters"] == 0
        install_evaluator(client, [eval_result(PASS, 0.9)] * 4)

        first = client.post(f"/api/director-runs/{run['id']}/advance")
        assert first.status_code == 200
        assert first.json()["run"]["status"] == "running"
        assert first.json()["run"]["completed_chapters"] == 1
        assert first.json()["step"]["status"] == "committed"

        second = client.post(f"/api/director-runs/{run['id']}/advance")
        assert second.status_code == 200
        assert second.json()["run"]["status"] == "completed"
        assert second.json()["run"]["completed_chapters"] == 2
        assert second.json()["step"]["status"] == "committed"

        chapters = client.get(f"/api/projects/{project['id']}").json()["chapters"]
        assert [chapter["number"] for chapter in chapters] == [1, 2]
        assert [chapter["revision"] for chapter in chapters] == [1, 1]
        assert client.get(f"/api/projects/{project['id']}/applied-state").json()["version"] == 2

    with TestClient(create_app(database)) as restarted:
        restored = restarted.get(f"/api/director-runs/{run['id']}")
        assert restored.status_code == 200
        assert restored.json()["status"] == "completed"
        assert restored.json()["completed_chapters"] == 2
        assert len(restored.json()["steps"]) == 2


def test_run_can_pause_resume_and_cancel(tmp_path: Path):
    from novel_workbench.api import create_app

    with TestClient(create_app(tmp_path / "control.db")) as client:
        project = create_project(client)
        run = start_run(client, project["id"])

        paused = client.post(f"/api/director-runs/{run['id']}/pause")
        assert paused.status_code == 200
        assert paused.json()["status"] == "paused"
        blocked = client.post(f"/api/director-runs/{run['id']}/advance")
        assert blocked.status_code == 409
        assert blocked.json()["detail"]["code"] == "director_run_not_running"

        resumed = client.post(f"/api/director-runs/{run['id']}/resume")
        assert resumed.status_code == 200
        assert resumed.json()["status"] == "running"
        cancelled = client.post(f"/api/director-runs/{run['id']}/cancel")
        assert cancelled.status_code == 200
        assert cancelled.json()["status"] == "cancelled"
        assert client.post(f"/api/director-runs/{run['id']}/resume").status_code == 409


def test_quality_pause_keeps_canon_and_records_reason(tmp_path: Path):
    from novel_workbench.api import create_app

    with TestClient(create_app(tmp_path / "quality.db")) as client:
        project = create_project(client)
        run = start_run(client, project["id"], min_overall_score=0.95)
        install_evaluator(client, [eval_result(PASS, 0.4), eval_result(PASS, 0.5)])

        advanced = client.post(f"/api/director-runs/{run['id']}/advance")
        assert advanced.status_code == 200
        body = advanced.json()
        assert body["step"]["status"] == "paused"
        assert body["run"]["status"] == "paused"
        assert body["run"]["completed_chapters"] == 0
        assert body["run"]["stop_reason"] == "no_eligible_candidate"
        chapter = client.get(f"/api/projects/{project['id']}").json()["chapters"][0]
        assert chapter["revision"] == 0
        assert chapter["canon_text"] == ""


def test_run_schema_limits_chapter_count_to_one_through_five(tmp_path: Path):
    from novel_workbench.api import create_app

    with TestClient(create_app(tmp_path / "limits.db")) as client:
        project = create_project(client)
        for count in (0, 6):
            response = client.post(
                f"/api/projects/{project['id']}/director-runs",
                json={"chapter_count": count, "instruction": "推进"},
            )
            assert response.status_code == 422
