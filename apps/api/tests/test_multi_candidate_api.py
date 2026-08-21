from __future__ import annotations

import json
import sqlite3
import threading
from concurrent.futures import ThreadPoolExecutor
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


def create_chapter(client: TestClient, project_id: str) -> dict:
    response = client.post(f"/api/projects/{project_id}/chapters")
    assert response.status_code == 201
    return response.json()


def batch_candidates(client: TestClient, chapter_id: str, **overrides) -> dict:
    payload = {"instruction": "推进未知威胁"}
    payload.update(overrides)
    response = client.post(f"/api/chapters/{chapter_id}/candidates/batch", json=payload)
    return response


def db_counts(db_path: Path) -> dict[str, int]:
    with sqlite3.connect(db_path) as connection:
        return {
            "candidates": connection.execute(
                "SELECT COUNT(*) FROM candidates"
            ).fetchone()[0],
            "candidate_contexts": connection.execute(
                "SELECT COUNT(*) FROM candidate_contexts"
            ).fetchone()[0],
            "candidate_metrics": connection.execute(
                "SELECT COUNT(*) FROM candidate_metrics"
            ).fetchone()[0],
        }


# ---------------------------------------------------------------------------
# Batch generation: shape, counts, persistence
# ---------------------------------------------------------------------------


def test_batch_default_count_returns_two_persisted_candidates(client, tmp_path):
    project = create_project(client)
    chapter_id = project["chapters"][0]["id"]

    response = batch_candidates(client, chapter_id)

    assert response.status_code == 200
    body = response.json()
    assert body["chapter_id"] == chapter_id
    assert body["source_revision"] == 0
    assert body["requested_count"] == 2
    assert body["calls_made"] == 2
    assert body["provider_name"] == "deterministic-local"
    assert len(body["batch_fingerprint"]) == 16
    assert body["warnings"] == []
    candidates = body["candidates"]
    assert len(candidates) == 2
    assert [item["index_in_batch"] for item in candidates] == [0, 1]
    assert len({item["id"] for item in candidates}) == 2
    for item in candidates:
        assert item["chapter_id"] == chapter_id
        assert item["status"] == "pending"
        assert item["source_revision"] == 0
        assert item["accepted_at"] is None
        assert item["metrics"] is not None
        assert item["metrics"]["evaluator_version"] == "1.0.0"

    assert db_counts(tmp_path / "api.db") == {
        "candidates": 2,
        "candidate_contexts": 2,
        "candidate_metrics": 2,
    }
    repository = client.app.state.repository
    for item in candidates:
        context = repository.get_candidate_context(item["id"])
        assert context is not None
        assert context.batch_fingerprint == body["batch_fingerprint"]
        assert context.index_in_batch in (0, 1)
        assert context.requested_count == 2
        assert context.provider_name == "deterministic-local"
        assert context.calls_made == 2
        assert context.instruction == "推进未知威胁"
        metrics = repository.get_candidate_metrics(item["id"])
        assert metrics is not None
        assert metrics.evaluator_version == "1.0.0"
        dimensions = json.loads(metrics.dimensions_json)
        assert len(dimensions) == 4
        assert {dimension["name"] for dimension in dimensions} == {
            "length",
            "repetition",
            "paragraph_rhythm",
            "instruction_adherence",
        }
        assert isinstance(metrics.overall_score, float)
        assert 0.0 <= metrics.overall_score <= 1.0
        assert metrics.disclaimer
    fingerprints = {
        repository.get_candidate_context(item["id"]).batch_fingerprint
        for item in candidates
    }
    assert fingerprints == {body["batch_fingerprint"]}


@pytest.mark.parametrize("count", [1, 3])
def test_batch_respects_requested_count(client, tmp_path, count):
    project = create_project(client)
    chapter_id = project["chapters"][0]["id"]

    response = batch_candidates(client, chapter_id, count=count)

    assert response.status_code == 200
    body = response.json()
    assert body["requested_count"] == count
    assert body["calls_made"] == count
    assert len(body["candidates"]) == count
    assert [item["index_in_batch"] for item in body["candidates"]] == list(range(count))
    assert db_counts(tmp_path / "api.db") == {
        "candidates": count,
        "candidate_contexts": count,
        "candidate_metrics": count,
    }


@pytest.mark.parametrize("count", [0, 4, -1])
def test_batch_rejects_out_of_range_count(client, tmp_path, count):
    project = create_project(client)
    chapter_id = project["chapters"][0]["id"]

    response = batch_candidates(client, chapter_id, count=count)

    assert response.status_code == 422
    assert db_counts(tmp_path / "api.db") == {
        "candidates": 0,
        "candidate_contexts": 0,
        "candidate_metrics": 0,
    }


def test_batch_fingerprint_depends_on_instruction(client):
    project = create_project(client)
    chapter_id = project["chapters"][0]["id"]

    first = batch_candidates(client, chapter_id, instruction="推进未知威胁").json()
    again = batch_candidates(client, chapter_id, instruction="推进未知威胁").json()
    other = batch_candidates(client, chapter_id, instruction="渲染氛围").json()

    assert first["batch_fingerprint"] == again["batch_fingerprint"]
    assert first["batch_fingerprint"] != other["batch_fingerprint"]


def test_batch_missing_chapter_is_404(client):
    response = batch_candidates(client, "no-such-chapter")

    assert response.status_code == 404
    assert response.json()["detail"]["code"] == "not_found"
    assert response.json()["detail"]["resource"] == "chapter"


# ---------------------------------------------------------------------------
# Provider failures: purge + error mapping
# ---------------------------------------------------------------------------


def test_provider_failure_mid_batch_purges_and_reports_calls_attempted(client, tmp_path):
    from novel_workbench.adapters import ModelRequestError

    chapter_id = create_project(client)["chapters"][0]["id"]
    calls = {"made": 0}

    def flaky_generate(*, chapter, instruction):
        calls["made"] += 1
        if calls["made"] == 2:
            raise ModelRequestError("upstream exploded")
        return "第一段候选的续写内容。"

    client.app.state.creation_service.model_adapter.generate = flaky_generate

    response = batch_candidates(client, chapter_id, count=3)

    assert response.status_code == 502
    detail = response.json()["detail"]
    assert detail["code"] == "model_unavailable"
    assert detail["calls_attempted"] == 2
    assert detail["requested_count"] == 3
    assert "upstream exploded" not in response.text
    assert db_counts(tmp_path / "api.db") == {
        "candidates": 0,
        "candidate_contexts": 0,
        "candidate_metrics": 0,
    }


def test_provider_configuration_failure_at_first_call_is_503(client, tmp_path):
    from novel_workbench.adapters import ModelConfigurationError

    chapter_id = create_project(client)["chapters"][0]["id"]

    class BrokenConfiguredAdapter:
        provider_name = "deterministic-local"

        def generate(self, *, chapter, instruction):
            raise ModelConfigurationError("provider config missing")

    client.app.state.creation_service.model_adapter = BrokenConfiguredAdapter()

    response = batch_candidates(client, chapter_id, count=2)

    assert response.status_code == 503
    assert response.json()["detail"]["code"] == "model_configuration"
    assert db_counts(tmp_path / "api.db") == {
        "candidates": 0,
        "candidate_contexts": 0,
        "candidate_metrics": 0,
    }


def test_evaluator_failure_is_warned_not_fatal(client, tmp_path):
    chapter_id = create_project(client)["chapters"][0]["id"]

    def exploding_evaluate(*, continuation, instruction):
        raise RuntimeError("evaluator boom")

    client.app.state.creation_service.evaluator.evaluate = exploding_evaluate

    response = batch_candidates(client, chapter_id, count=2)

    assert response.status_code == 200
    body = response.json()
    assert body["warnings"] == [
        "评价器运行失败：RuntimeError",
        "评价器运行失败：RuntimeError",
    ]
    assert all(item["metrics"] is None for item in body["candidates"])
    counts = db_counts(tmp_path / "api.db")
    assert counts["candidates"] == 2
    assert counts["candidate_contexts"] == 2
    assert counts["candidate_metrics"] == 0


# ---------------------------------------------------------------------------
# Listing
# ---------------------------------------------------------------------------


def test_list_candidates_newest_first_with_legacy_and_batch(client):
    project = create_project(client)
    chapter_id = project["chapters"][0]["id"]

    legacy = client.post(
        f"/api/chapters/{chapter_id}/candidates", json={"instruction": "开局"}
    ).json()
    batch = batch_candidates(client, chapter_id).json()

    response = client.get(f"/api/chapters/{chapter_id}/candidates")

    assert response.status_code == 200
    items = response.json()
    assert len(items) == 3
    # The batch response already carries its candidates in generation order;
    # never sort by random candidate ids to build the expectation here.
    first, second = batch["candidates"]
    assert [candidate["index_in_batch"] for candidate in batch["candidates"]] == [0, 1]
    # Ordering contract, newest first:
    #   batch candidates in generation order, then the legacy single one.
    assert [item["candidate"]["id"] for item in items] == [
        first["id"],
        second["id"],
        legacy["id"],
    ]
    # Within the same batch, the list preserves generation order (index
    # ascending), so the card order never depends on random ids or timestamps.
    assert [item["context"]["index_in_batch"] for item in items[:2]] == [0, 1]
    # Legacy candidate has no batch context/metrics; batch ones do.
    assert items[2]["context"] is None
    assert items[2]["metrics"] is None
    for item in items[:2]:
        assert item["context"] is not None
        assert item["context"]["batch_fingerprint"] == batch["batch_fingerprint"]
        assert item["context"]["index_in_batch"] in (0, 1)
        assert item["metrics"] is not None
        assert item["metrics"]["evaluator_version"] == "1.0.0"


def test_list_candidates_missing_chapter_is_404(client):
    response = client.get("/api/chapters/no-such-chapter/candidates")

    assert response.status_code == 404
    assert response.json()["detail"]["resource"] == "chapter"


def test_list_candidates_cross_chapter_isolation(client):
    project = create_project(client)
    chapter_one = project["chapters"][0]["id"]
    chapter_two = create_chapter(client, project["id"])["id"]

    batch_candidates(client, chapter_one, instruction="推进未知威胁")
    batch_candidates(client, chapter_two, instruction="渲染氛围")

    one = client.get(f"/api/chapters/{chapter_one}/candidates").json()
    two = client.get(f"/api/chapters/{chapter_two}/candidates").json()
    assert len(one) == 2
    assert len(two) == 2
    assert {item["candidate"]["chapter_id"] for item in one} == {chapter_one}
    assert {item["candidate"]["chapter_id"] for item in two} == {chapter_two}


# ---------------------------------------------------------------------------
# Reject
# ---------------------------------------------------------------------------


def test_reject_candidate_flow(client):
    chapter_id = create_project(client)["chapters"][0]["id"]
    candidate = batch_candidates(client, chapter_id, count=1).json()["candidates"][0]

    rejected = client.post(f"/api/candidates/{candidate['id']}/reject")

    assert rejected.status_code == 200
    assert rejected.json()["status"] == "rejected"
    listed = client.get(f"/api/chapters/{chapter_id}/candidates").json()
    assert listed[0]["candidate"]["status"] == "rejected"

    again = client.post(f"/api/candidates/{candidate['id']}/reject")
    assert again.status_code == 409
    assert again.json()["detail"] == {
        "code": "candidate_not_pending",
        "candidate_id": candidate["id"],
        "status": "rejected",
    }

    missing = client.post("/api/candidates/no-such-candidate/reject")
    assert missing.status_code == 404
    assert missing.json()["detail"]["resource"] == "candidate"

    accept_after_reject = client.post(f"/api/candidates/{candidate['id']}/accept")
    assert accept_after_reject.status_code == 409


# ---------------------------------------------------------------------------
# Accept through the batch pipeline
# ---------------------------------------------------------------------------


def test_accept_batch_candidate_commits_exactly_selected(client):
    project = create_project(client)
    chapter_id = project["chapters"][0]["id"]
    body = batch_candidates(client, chapter_id, count=2).json()
    zero, one = body["candidates"]

    accepted = client.post(f"/api/candidates/{zero['id']}/accept")

    assert accepted.status_code == 200
    payload = accepted.json()
    assert payload["chapter"]["revision"] == 1
    assert payload["candidate"]["status"] == "accepted"
    assert payload["chapter"]["canon_text"] == zero["content"]
    assert len(client.app.state.repository.list_commits(chapter_id)) == 1

    stale = client.post(f"/api/candidates/{one['id']}/accept")
    assert stale.status_code == 409
    assert stale.json()["detail"]["code"] == "stale_candidate"
    # The unselected candidate never entered Canon.
    chapter = client.get(f"/api/projects/{project['id']}").json()["chapters"][0]
    assert chapter["canon_text"] == zero["content"]


# ---------------------------------------------------------------------------
# Restart persistence
# ---------------------------------------------------------------------------


def test_batch_candidates_survive_api_restart(tmp_path: Path):
    from novel_workbench.api import create_app

    database_path = tmp_path / "restart-batch.db"
    with TestClient(create_app(database_path)) as first_client:
        project = create_project(first_client)
        chapter_id = project["chapters"][0]["id"]
        batch = batch_candidates(first_client, chapter_id, count=2).json()

    with TestClient(create_app(database_path)) as restarted_client:
        response = restarted_client.get(f"/api/chapters/{chapter_id}/candidates")

    assert response.status_code == 200
    items = response.json()
    assert len(items) == 2
    for item in items:
        assert item["context"] is not None
        assert item["context"]["batch_fingerprint"] == batch["batch_fingerprint"]
        assert item["context"]["calls_made"] == 2
        assert item["metrics"] is not None
        assert item["metrics"]["evaluator_version"] == "1.0.0"
        assert "dimensions" in item["metrics"]


# ---------------------------------------------------------------------------
# Concurrency
# ---------------------------------------------------------------------------


def test_concurrent_batches_on_same_chapter(client):
    chapter_id = create_project(client)["chapters"][0]["id"]
    instructions = ["推进未知威胁", "渲染氛围"]

    def run(instruction: str):
        return batch_candidates(client, chapter_id, instruction=instruction, count=2)

    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(pool.map(run, instructions))

    bodies = [response.json() for response in responses]
    assert all(response.status_code == 200 for response in responses)
    candidates = [item for body in bodies for item in body["candidates"]]
    assert len(candidates) == 4
    assert len({item["id"] for item in candidates}) == 4
    assert len({body["batch_fingerprint"] for body in bodies}) == 2
    assert len(client.get(f"/api/chapters/{chapter_id}/candidates").json()) == 4


def test_concurrent_reject_accept_single_winner(tmp_path: Path):
    from novel_workbench.api import create_app

    database_path = tmp_path / "race.db"
    app = create_app(database_path)
    with TestClient(app) as client:
        project = create_project(client)
        chapter_id = project["chapters"][0]["id"]
        candidate = batch_candidates(client, chapter_id, count=1).json()["candidates"][0]

        barrier = threading.Barrier(2)
        accepted: list = []
        rejected: list = []
        errors: list = []

        def accept_worker() -> None:
            try:
                barrier.wait()
                accepted.append(client.post(f"/api/candidates/{candidate['id']}/accept"))
            except Exception as error:  # noqa: BLE001 - loser path is expected
                errors.append(error)

        def reject_worker() -> None:
            try:
                barrier.wait()
                rejected.append(client.post(f"/api/candidates/{candidate['id']}/reject"))
            except Exception as error:  # noqa: BLE001 - loser path is expected
                errors.append(error)

        threads = [threading.Thread(target=accept_worker), threading.Thread(target=reject_worker)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()

        assert errors == []
        all_responses = accepted + rejected
        # Only the winner gets 200; the loser always gets a 409 conflict.
        assert len(all_responses) == 2
        winners = [response for response in all_responses if response.status_code == 200]
        losers = [response for response in all_responses if response.status_code == 409]
        assert len(winners) == 1
        assert len(losers) == 1

        final_candidate = client.get(
            f"/api/chapters/{chapter_id}/candidates"
        ).json()[0]["candidate"]
        chapter = client.get(f"/api/projects/{project['id']}").json()["chapters"][0]
        if final_candidate["status"] == "accepted":
            assert chapter["revision"] == 1
        else:
            assert final_candidate["status"] == "rejected"
            assert chapter["revision"] == 0

# ---------------------------------------------------------------------------
# Batch identity: run id is unique per request, fingerprint is content-scoped
# ---------------------------------------------------------------------------


def test_two_identical_batches_are_separate_batches(client):
    chapter_id = create_project(client)["chapters"][0]["id"]

    first = batch_candidates(client, chapter_id, count=2).json()
    second = batch_candidates(client, chapter_id, count=2).json()

    # Same content-addressed fingerprint (identical chapter revision +
    # instruction + provider + count)…
    assert first["batch_fingerprint"] == second["batch_fingerprint"]
    # …but a unique run id per request: the two batches never merge.
    assert first["batch_id"] != second["batch_id"]

    items = client.get(f"/api/chapters/{chapter_id}/candidates").json()
    assert len(items) == 4
    first_run, second_run = first["batch_id"], second["batch_id"]

    # Newest batch first, each batch in generation order:
    # [second 0, second 1] then [first 0, first 1].
    assert [item["context"]["batch_id"] for item in items] == [
        second_run, second_run, first_run, first_run,
    ]
    assert [item["context"]["index_in_batch"] for item in items] == [0, 1, 0, 1]


def test_identical_batches_stay_separate_after_restart(tmp_path: Path):
    from novel_workbench.api import create_app

    database_path = tmp_path / "restart-identity.db"
    with TestClient(create_app(database_path)) as first_client:
        chapter_id = create_project(first_client)["chapters"][0]["id"]
        first = batch_candidates(first_client, chapter_id).json()
        second = batch_candidates(first_client, chapter_id).json()
        first_run = first["batch_id"]
        second_run = second["batch_id"]

    with TestClient(create_app(database_path)) as restarted_client:
        items = restarted_client.get(f"/api/chapters/{chapter_id}/candidates").json()

    assert len(items) == 4
    # The persisted run ids survive the restart unchanged: still two batches,
    # still newest first, still in generation order.
    assert [item["context"]["batch_id"] for item in items] == [
        second_run, second_run, first_run, first_run,
    ]
    assert [item["context"]["index_in_batch"] for item in items] == [0, 1, 0, 1]
    assert all(item["metrics"] is not None for item in items)
