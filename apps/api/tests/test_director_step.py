from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from novel_workbench.evaluation import EvaluationDimension, EvaluationResult
from novel_workbench.models import CandidateMetrics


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


def first_chapter_id(client: TestClient) -> str:
    return create_project(client)["chapters"][0]["id"]


def director_step(client: TestClient, chapter_id: str, **overrides) -> dict:
    """Run one director step; defaults mirror the schema defaults."""
    payload = {"instruction": "沈砚 广播 腕表"}
    payload.update(overrides)
    return client.post(f"/api/chapters/{chapter_id}/director-step", json=payload)


# ---------------------------------------------------------------------------
# Scripted evaluation results
# ---------------------------------------------------------------------------

PASS = {
    "length": "pass",
    "repetition": "pass",
    "paragraph_rhythm": "pass",
    "instruction_adherence": "pass",
}


def eval_result(statuses: dict[str, str], overall: float) -> EvaluationResult:
    """Deterministic EvaluationResult: statuses per dimension + overall score."""
    dimensions = tuple(
        EvaluationDimension(
            name=name, score=1.0, status=status, detail=status, evidence={}
        )
        for name, status in statuses.items()
    )
    issues = tuple(
        f"{name}: {status}"
        for name, status in statuses.items()
        if status in ("fail", "warn")
    )
    return EvaluationResult(
        evaluator_version="1.0.0",
        is_heuristic=True,
        disclaimer="test",
        dimensions=dimensions,
        overall_score=overall,
        issues=issues,
        sampled=False,
        sampled_input_chars=100,
        evaluated_at="2024-01-01T00:00:00+00:00",
    )


class ScriptedEvaluator:
    """Yields one pre-arranged EvaluationResult per candidate, in batch order."""

    def __init__(self, results: list[EvaluationResult]) -> None:
        self.results = list(results)
        self.calls = 0

    def evaluate(self, *, continuation: str, instruction: str) -> EvaluationResult:
        self.calls += 1
        assert self.results, "evaluator called more times than scripted"
        return self.results.pop(0)


def install_evaluator(
    client: TestClient, results: list[EvaluationResult]
) -> ScriptedEvaluator:
    scripted = ScriptedEvaluator(results)
    client.app.state.creation_service.evaluator = scripted
    return scripted


def count_provider_calls(client: TestClient) -> dict[str, int]:
    adapter = client.app.state.creation_service.model_adapter
    original = adapter.generate
    calls = {"made": 0}

    def counting(*, chapter, instruction) -> str:
        calls["made"] += 1
        return original(chapter=chapter, instruction=instruction)

    adapter.generate = counting
    return calls


def chapter_from(client: TestClient, project_id: str) -> dict:
    return client.get(f"/api/projects/{project_id}").json()["chapters"][0]


# ---------------------------------------------------------------------------
# Acceptance: highest score wins
# ---------------------------------------------------------------------------


def test_step_accepts_highest_scoring_eligible_candidate(client):
    chapter_id = first_chapter_id(client)
    project = create_project(client)
    chapter_id = project["chapters"][0]["id"]
    install_evaluator(
        client,
        [
            eval_result(PASS, 0.80),  # index 0
            eval_result(PASS, 0.95),  # index 1
        ],
    )

    response = director_step(client, chapter_id)

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "committed"
    assert body["reason"]["code"] == "winner_selected"
    candidates = body["candidate_evidence"]
    winners = [item for item in candidates if item["eligible"]]
    assert [item["overall_score"] for item in winners] == [0.80, 0.95]
    expected = candidates[1]["candidate"]["id"]
    assert body["selected_candidate_id"] == expected
    assert body["accept"]["candidate"]["id"] == expected
    assert body["accept"]["candidate"]["status"] == "accepted"
    assert body["accept"]["commit"] is not None
    assert body["chapter_id"] == chapter_id
    assert body["requested_count"] == 2
    assert body["calls_made"] == 2


def test_step_accepts_exactly_once_and_applies_state(client):
    project = create_project(client)
    chapter_id = project["chapters"][0]["id"]
    install_evaluator(client, [eval_result(PASS, 0.9), eval_result(PASS, 0.9)])

    response = director_step(client, chapter_id)

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "committed"
    selected = body["selected_candidate_id"]
    assert body["accept"]["candidate"]["id"] == selected

    # Exactly one commit; Canon advanced exactly once.
    commits = client.app.state.repository.list_commits(chapter_id)
    assert len(commits) == 1
    assert commits[0].candidate_id == selected
    reloaded = chapter_from(client, project["id"])
    assert reloaded["revision"] == 1
    assert reloaded["canon_text"] == body["accept"]["candidate"]["content"]

    # The returned state candidate was auto-applied exactly once.
    assert body["state"] is not None
    assert body["state"]["version"] == 1
    assert body["state"]["stale"] is False
    assert body["state"]["source_candidate_id"] == body["accept"]["state_candidate"]["id"]
    applied = client.get(f"/api/projects/{project['id']}/applied-state")
    assert applied.status_code == 200
    assert applied.json()["version"] == 1
    assert applied.json()["stale"] is False
    assert set(applied.json()["state"].keys()) == {
        "characters",
        "world_facts",
        "plot_threads",
        "foreshadows",
    }


# ---------------------------------------------------------------------------
# Tie-break: equal scores → batch generation order (earlier index wins)
# ---------------------------------------------------------------------------


def test_step_tie_breaks_by_batch_order(client):
    project = create_project(client)
    chapter_id = project["chapters"][0]["id"]
    install_evaluator(
        client,
        [
            eval_result(PASS, 0.90),  # index 0
            eval_result(PASS, 0.90),  # index 1
            eval_result(PASS, 0.90),  # index 2
        ],
    )

    response = director_step(client, chapter_id, candidate_count=3)

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "committed"
    evidence = body["candidate_evidence"]
    assert [item["index_in_batch"] for item in evidence] == [0, 1, 2]
    winner = evidence[0]
    assert body["selected_candidate_id"] == winner["candidate"]["id"]
    assert body["accept"]["candidate"]["id"] == winner["candidate"]["id"]


# ---------------------------------------------------------------------------
# Paused: below threshold
# ---------------------------------------------------------------------------


def test_step_pauses_when_all_below_threshold(client):
    project = create_project(client)
    chapter_id = project["chapters"][0]["id"]
    install_evaluator(
        client,
        [
            eval_result(PASS, 0.80),  # below 0.9
            eval_result(PASS, 0.85),  # below 0.9
        ],
    )

    response = director_step(client, chapter_id, min_overall_score=0.9)

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "paused"
    assert body["reason"]["code"] == "no_eligible_candidate"
    assert "below_threshold" in body["reason"]["detail"]
    assert body["selected_candidate_id"] is None
    assert body["accept"] is None
    assert body["state"] is None
    assert all(
        item["rejection_codes"] == ["below_threshold"]
        for item in body["candidate_evidence"]
    )
    assert all(item["eligible"] is False for item in body["candidate_evidence"])

    # Candidates stay pending and Canon is untouched.
    listed = client.get(f"/api/chapters/{chapter_id}/candidates").json()
    assert [item["candidate"]["status"] for item in listed] == ["pending", "pending"]
    reloaded = chapter_from(client, project["id"])
    assert reloaded["revision"] == 0
    assert reloaded["canon_text"] == ""
    assert client.get(f"/api/projects/{project['id']}/applied-state").status_code == 404


# ---------------------------------------------------------------------------
# Paused: fail dimension / warn handling
# ---------------------------------------------------------------------------


def test_fail_dimension_is_never_eligible_and_warn_is_tolerated(client):
    project = create_project(client)
    chapter_id = project["chapters"][0]["id"]
    fail_statuses = dict(PASS, repetition="fail")
    install_evaluator(
        client,
        [
            eval_result(fail_statuses, 0.60),  # has a fail dimension
            eval_result(PASS, 0.70),           # warns are tolerated by default
        ],
    )

    response = director_step(client, chapter_id)

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "committed"
    evidence = body["candidate_evidence"]
    assert evidence[0]["eligible"] is False
    assert evidence[0]["fail_dimensions"] == ["repetition"]
    assert evidence[0]["rejection_codes"] == ["dimension_fail"]
    assert evidence[1]["eligible"] is True
    assert body["selected_candidate_id"] == evidence[1]["candidate"]["id"]


def test_reject_on_warn_makes_warn_candidates_ineligible(client):
    project = create_project(client)
    chapter_id = project["chapters"][0]["id"]
    warn_statuses = dict(PASS, length="warn")
    install_evaluator(
        client,
        [
            eval_result(warn_statuses, 0.55),  # warn dimension
            eval_result(PASS, 0.60),           # clean
        ],
    )

    response = director_step(client, chapter_id, reject_on_warn=True)

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "committed"
    evidence = body["candidate_evidence"]
    assert evidence[0]["eligible"] is False
    assert evidence[0]["warn_dimensions"] == ["length"]
    assert evidence[0]["rejection_codes"] == ["warn_rejected"]
    assert body["selected_candidate_id"] == evidence[1]["candidate"]["id"]

    # Without reject_on_warn the same warn candidate is eligible and wins.
    project_two = create_project(client)
    chapter_two = project_two["chapters"][0]["id"]
    install_evaluator(
        client,
        [
            eval_result(warn_statuses, 0.95),
            eval_result(PASS, 0.80),
        ],
    )
    permissive = director_step(client, chapter_two)
    assert permissive.status_code == 200
    permissive_body = permissive.json()
    assert permissive_body["status"] == "committed"
    assert permissive_body["candidate_evidence"][0]["eligible"] is True
    assert permissive_body["selected_candidate_id"] == permissive_body["candidate_evidence"][0]["candidate"]["id"]


def test_step_pauses_when_all_fail_for_any_reason(client):
    project = create_project(client)
    chapter_id = project["chapters"][0]["id"]
    mixed_statuses = dict(PASS, paragraph_rhythm="fail")
    install_evaluator(
        client,
        [
            eval_result(mixed_statuses, 0.90),  # high score but a fail dimension
            eval_result(mixed_statuses, 0.95),
        ],
    )

    response = director_step(client, chapter_id, min_overall_score=0.5)

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "paused"
    assert body["reason"]["code"] == "no_eligible_candidate"
    assert body["selected_candidate_id"] is None
    assert all("dimension_fail" in item["rejection_codes"] for item in body["candidate_evidence"])
    assert chapter_from(client, project["id"])["revision"] == 0


# ---------------------------------------------------------------------------
# Paused: no metrics at all
# ---------------------------------------------------------------------------


def test_step_pauses_when_no_candidate_has_metrics(client):
    project = create_project(client)
    chapter_id = project["chapters"][0]["id"]

    def exploding_evaluate(*, continuation, instruction):
        raise RuntimeError("evaluator boom")

    client.app.state.creation_service.evaluator.evaluate = exploding_evaluate

    response = director_step(client, chapter_id, candidate_count=2)

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "paused"
    assert body["reason"]["code"] == "no_eligible_candidate"
    assert "no_metrics" in body["reason"]["detail"]
    evidence = body["candidate_evidence"]
    assert len(evidence) == 2
    assert all(item["metrics"] is None for item in evidence)
    assert all(item["rejection_codes"] == ["no_metrics"] for item in evidence)
    assert all(item["eligible"] is False for item in evidence)
    assert body["accept"] is None
    assert body["state"] is None
    # Candidates were generated (and kept pending), Canon untouched.
    listed = client.get(f"/api/chapters/{chapter_id}/candidates").json()
    assert len(listed) == 2
    assert listed[0]["candidate"]["status"] == "pending"
    assert chapter_from(client, project["id"])["revision"] == 0


def test_step_pauses_when_dimensions_json_is_corrupted(client):
    project = create_project(client)
    chapter_id = project["chapters"][0]["id"]
    install_evaluator(
        client,
        [
            eval_result(PASS, 0.90),
            eval_result(PASS, 0.95),
        ],
    )

    # Corrupt the persisted payload: metrics_to_dict cannot parse it, so the
    # verdict must fail closed with invalid_metrics instead of guessing.
    repo = client.app.state.repository
    original = repo.create_candidate_metrics

    def corrupt_metrics(*, candidate_id, result):
        original(candidate_id=candidate_id, result=result)
        return CandidateMetrics(
            candidate_id=candidate_id,
            evaluator_version="1.0.0",
            dimensions_json="{",
            issues_json="[]",
            overall_score=0.9,
            is_heuristic=True,
            disclaimer="test",
            sampled=False,
            sampled_input_chars=0,
            evaluated_at="2024-01-01T00:00:00+00:00",
        )

    repo.create_candidate_metrics = corrupt_metrics

    response = director_step(client, chapter_id)

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "paused"
    assert body["reason"]["code"] == "no_eligible_candidate"
    assert "invalid_metrics" in body["reason"]["detail"]
    evidence = body["candidate_evidence"]
    assert len(evidence) == 2
    assert all(item["metrics"] is None for item in evidence)
    assert all(item["rejection_codes"] == ["invalid_metrics"] for item in evidence)
    assert all(item["eligible"] is False for item in evidence)
    assert body["accept"] is None
    assert body["state"] is None

    # Candidates stay pending and Canon is untouched.
    listed = client.get(f"/api/chapters/{chapter_id}/candidates").json()
    assert [item["candidate"]["status"] for item in listed] == ["pending", "pending"]
    reloaded = chapter_from(client, project["id"])
    assert reloaded["revision"] == 0
    assert reloaded["canon_text"] == ""


# ---------------------------------------------------------------------------
# Budget: rejected before any model call
# ---------------------------------------------------------------------------


def test_step_rejects_before_model_calls_when_count_exceeds_budget(client):
    project = create_project(client)
    chapter_id = project["chapters"][0]["id"]
    calls = count_provider_calls(client)

    response = director_step(
        client, chapter_id, candidate_count=2, max_provider_calls=1
    )

    assert response.status_code == 400
    detail = response.json()["detail"]
    assert detail["code"] == "budget_exceeded"
    assert detail["candidate_count"] == 2
    assert detail["max_provider_calls"] == 1
    assert "未发起任何模型调用" in detail["message"]
    # No provider call, no persisted candidate rows, Canon untouched.
    assert calls["made"] == 0
    assert client.get(f"/api/chapters/{chapter_id}/candidates").json() == []
    reloaded = chapter_from(client, project["id"])
    assert reloaded["revision"] == 0
    assert reloaded["canon_text"] == ""


def test_step_budget_is_boundary_inclusive(client):
    project = create_project(client)
    chapter_id = project["chapters"][0]["id"]
    install_evaluator(
        client,
        [
            eval_result(PASS, 0.7),
            eval_result(PASS, 0.7),
            eval_result(PASS, 0.7),
        ],
    )

    # count == budget is allowed; count > budget is not.
    ok = director_step(client, chapter_id, candidate_count=3, max_provider_calls=3)
    assert ok.status_code == 200
    assert ok.json()["status"] == "committed"

    refused = director_step(
        client, chapter_id, candidate_count=3, max_provider_calls=2
    )
    assert refused.status_code == 400
    assert refused.json()["detail"]["code"] == "budget_exceeded"


# ---------------------------------------------------------------------------
# API: happy path, schema validation, missing chapter
# ---------------------------------------------------------------------------


def test_step_happy_path_with_real_evaluator_and_mode_passthrough(client):
    project = create_project(client)
    chapter_id = project["chapters"][0]["id"]

    response = director_step(client, chapter_id, mode="auto")

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "committed"
    assert body["mode"] == "auto"
    assert body["selected_candidate_id"] is not None
    assert len(body["candidate_evidence"]) == 2
    # Every candidate carries persisted mechanical metrics as audit evidence.
    assert all(item["metrics"] is not None for item in body["candidate_evidence"])
    assert body["accept"] is not None
    assert body["state"] is not None
    assert body["calls_made"] == 2

    default_mode = director_step(client, chapter_id)
    assert default_mode.status_code == 200
    assert default_mode.json()["mode"] == "rules"


@pytest.mark.parametrize(
    "payload",
    [
        {"candidate_count": 1},
        {"candidate_count": 4},
        {"min_overall_score": -0.1},
        {"min_overall_score": 1.1},
        {"max_provider_calls": 0},
        {"max_provider_calls": 4},
        {"instruction": ""},
        {"mode": "manual"},
    ],
)
def test_step_schema_validation_422(client, payload):
    chapter_id = first_chapter_id(client)
    response = director_step(client, chapter_id, **payload)
    assert response.status_code == 422


def test_step_missing_chapter_is_404(client):
    response = director_step(client, "no-such-chapter")
    assert response.status_code == 404
    assert response.json()["detail"] == {
        "code": "not_found",
        "resource": "chapter",
        "resource_id": "no-such-chapter",
    }