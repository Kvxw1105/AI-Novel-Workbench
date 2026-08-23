from __future__ import annotations

import json
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from test_director_step import PASS, eval_result, install_evaluator


def create_driver_client(tmp_path: Path, *, driver: bool = True, **env) -> TestClient:
    """Client against a driver-enabled (or legacy) app; env vars are applied
    before create_app so the built adapters read them (e.g. stream delay)."""
    import os

    from novel_workbench.api import create_app

    for key, value in env.items():
        os.environ[key] = value
    return TestClient(create_app(tmp_path / "driver.db", enable_director_driver=driver))


def create_project(client: TestClient) -> dict:
    response = client.post(
        "/api/projects",
        json={"title": "驱动验收", "premise": "信号", "genre": "悬疑"},
    )
    assert response.status_code == 201
    return response.json()


def start_run(client: TestClient, project_id: str, **overrides) -> dict:
    payload = {
        "chapter_count": 2,
        "instruction": "推进",
        "candidate_count": 2,
        "max_provider_calls_per_chapter": 2,
        "mode": "auto",
    }
    payload.update(overrides)
    response = client.post(f"/api/projects/{project_id}/director-runs", json=payload)
    assert response.status_code == 201
    return response.json()


def wait_for(
    client: TestClient, predicate, *, timeout: float = 20.0, interval: float = 0.1
) -> dict:
    deadline = time.monotonic() + timeout
    last = None
    while time.monotonic() < deadline:
        last = predicate()
        if last:
            return last
        time.sleep(interval)
    raise AssertionError(f"condition not reached within {timeout}s; last={last!r}")


def wait_run_status(client: TestClient, run_id: str, status: str) -> dict:
    def check() -> dict | None:
        run = client.get(f"/api/director-runs/{run_id}").json()
        return run if run["status"] == status else None

    return wait_for(client, check, timeout=30.0)


def fetch_events(client: TestClient, run_id: str, after: int = 0) -> list[dict]:
    response = client.get(
        f"/api/director-runs/{run_id}/events",
        params={"after": after, "tail": 0},
    )
    assert response.status_code == 200
    events = []
    for line in list(response.iter_lines()):
        if line.startswith("data: "):
            events.append(json.loads(line[len("data: "):]))
    return events


# ---------------------------------------------------------------------------


def test_driver_auto_run_completes_two_chapters_with_live_events(
    tmp_path: Path,
):
    with create_driver_client(tmp_path) as client:
        project = create_project(client)
        install_evaluator(client, [eval_result(PASS, 0.9)] * 100)
        run = start_run(client, project["id"], chapter_count=2)

        completed = wait_run_status(client, run["id"], "completed")
        assert completed["completed_chapters"] == 2
        assert completed["next_chapter_number"] == 3

        chapters = client.get(f"/api/projects/{project['id']}").json()["chapters"]
        assert [chapter["number"] for chapter in chapters] == [1, 2]
        assert [chapter["revision"] for chapter in chapters] == [1, 1]

        events = fetch_events(client, run["id"], after=0)
        types = [event["event_type"] for event in events]
        assert types[0] == "run_started"
        assert types.count("chapter_started") == 2
        assert types.count("token") >= 1
        assert types.count("candidate_ready") >= 2
        assert types.count("quality_checked") == 2
        assert types.count("committed") == 2
        assert types.count("state_updated") == 2
        assert types.count("completed") == 1
        # Sequences are per-run monotonic and contiguous.
        assert [event["sequence"] for event in events] == list(
            range(1, len(events) + 1)
        )
        assert completed["last_event_sequence"] == len(events)

        # Events never leak secrets or the user's instruction as a field.
        raw_lower = json.dumps(events).lower()
        assert all("instruction" not in event["payload"] for event in events)
        assert "api_key" not in raw_lower
        assert "base_url" not in raw_lower
        assert "bearer" not in raw_lower
        assert "authorization" not in raw_lower


def test_driver_event_cursor_catch_up_after_disconnect(tmp_path: Path):
    with create_driver_client(tmp_path) as client:
        project = create_project(client)
        install_evaluator(client, [eval_result(PASS, 0.9)] * 100)
        run = start_run(client, project["id"], chapter_count=1)
        wait_run_status(client, run["id"], "completed")

        all_events = fetch_events(client, run["id"], after=0)
        partial = fetch_events(client, run["id"], after=all_events[2]["sequence"])
        assert [e["sequence"] for e in partial] == [
            e["sequence"] for e in all_events[3:]
        ]
        tail = fetch_events(client, run["id"], after=all_events[-1]["sequence"])
        assert tail == []


def test_driver_manual_run_parks_and_author_accept_commits_once(tmp_path: Path):
    with create_driver_client(tmp_path) as client:
        project = create_project(client)
        install_evaluator(client, [eval_result(PASS, 0.9)] * 100)
        run = start_run(client, project["id"], chapter_count=2, mode="manual")

        parked = wait_run_status(client, run["id"], "awaiting_approval")
        assert parked["pending_approval"] is not None
        first_candidate_id = parked["pending_approval"]["candidate_id"]
        # Manual mode must not touch Canon until the author accepts.
        chapter1 = client.get(f"/api/projects/{project['id']}").json()["chapters"][0]
        assert chapter1["canon_text"] == ""
        candidates1 = client.get(f"/api/chapters/{chapter1['id']}/candidates").json()
        assert len(candidates1) == 2  # the batch exists…
        assert all(
            item["candidate"]["status"] == "pending" for item in candidates1
        )  # …but nothing is committed

        accepted = client.post(f"/api/candidates/{first_candidate_id}/accept")
        assert accepted.status_code == 200
        assert accepted.json()["candidate"]["status"] == "accepted"
        # The accept releases the run: chapter 2 is generated and parked.
        second = wait_run_status(client, run["id"], "awaiting_approval")
        assert second["completed_chapters"] == 1
        second_candidate_id = second["pending_approval"]["candidate_id"]
        assert second_candidate_id != first_candidate_id

        chapter1_after = client.get(
            f"/api/projects/{project['id']}"
        ).json()["chapters"][0]
        content = chapter1_after["canon_text"]
        assert content  # is not empty
        assert chapter1_after["revision"] == 1
        # Exactly one of chapter 1's two candidates was committed.
        accepted = [
            item
            for item in client.get(
                f"/api/chapters/{chapter1['id']}/candidates"
            ).json()
            if item["candidate"]["status"] == "accepted"
        ]
        assert len(accepted) == 1

        # Author accepts the second candidate → run completes.
        client.post(f"/api/candidates/{second_candidate_id}/accept")
        final = wait_run_status(client, run["id"], "completed")
        assert final["completed_chapters"] == 2

        events = fetch_events(client, run["id"], after=0)
        sequences = [event["sequence"] for event in events]
        assert sequences == list(range(1, len(events) + 1))
        types = [event["event_type"] for event in events]
        assert types.count("awaiting_approval") == 2
        assert types.count("committed") == 2
        assert types.count("completed") == 1


def test_driver_manual_reject_regenerates_same_chapter(tmp_path: Path):
    with create_driver_client(tmp_path) as client:
        project = create_project(client)
        install_evaluator(client, [eval_result(PASS, 0.9)] * 100)
        run = start_run(client, project["id"], chapter_count=1, mode="manual")

        parked = wait_run_status(client, run["id"], "awaiting_approval")
        rejected_id = parked["pending_approval"]["candidate_id"]

        response = client.post(f"/api/candidates/{rejected_id}/reject")
        assert response.status_code == 200

        regenerated = wait_run_status(client, run["id"], "awaiting_approval")
        new_candidate_id = regenerated["pending_approval"]["candidate_id"]
        assert new_candidate_id != rejected_id
        assert regenerated["completed_chapters"] == 0
        chapter1 = client.get(f"/api/projects/{project['id']}").json()["chapters"][0]
        assert chapter1["canon_text"] == ""

        events = fetch_events(client, run["id"], after=0)
        assert "candidate_rejected" in [event["event_type"] for event in events]


def test_driver_pause_resume_repark_keeps_same_candidate(tmp_path: Path):
    with create_driver_client(tmp_path) as client:
        project = create_project(client)
        install_evaluator(client, [eval_result(PASS, 0.9)] * 100)
        run = start_run(client, project["id"], chapter_count=2, mode="manual")

        parked = wait_run_status(client, run["id"], "awaiting_approval")
        candidate_id = parked["pending_approval"]["candidate_id"]

        paused = client.post(f"/api/director-runs/{run['id']}/pause")
        assert paused.status_code == 200
        assert paused.json()["status"] == "paused"

        resumed = client.post(f"/api/director-runs/{run['id']}/resume")
        assert resumed.status_code == 200
        assert resumed.json()["status"] == "running"

        reparked = wait_run_status(client, run["id"], "awaiting_approval")
        assert reparked["pending_approval"]["candidate_id"] == candidate_id
        # No regeneration happened for the parked chapter: still exactly the
        # original batch, nothing committed.
        chapter1 = client.get(f"/api/projects/{project['id']}").json()["chapters"][0]
        candidates1 = client.get(f"/api/chapters/{chapter1['id']}/candidates").json()
        assert len(candidates1) == 2
        assert all(
            item["candidate"]["status"] == "pending" for item in candidates1
        )


def test_driver_live_pause_lands_at_safe_chapter_boundary(tmp_path: Path, monkeypatch):
    import os

    monkeypatch.setenv("NOVEL_WORKBENCH_STREAM_DELAY", "0.15")
    with create_driver_client(
        tmp_path, driver=True
    ) as client:
        project = create_project(client)
        install_evaluator(client, [eval_result(PASS, 0.9)] * 100)
        run = start_run(client, project["id"], chapter_count=3)

        # The driver is live: pause is a boundary request, not immediate.
        paused = client.post(f"/api/director-runs/{run['id']}/pause")
        assert paused.status_code == 200
        assert paused.json()["status"] == "running"
        assert paused.json()["stop_request"] == "pause"

        final = wait_run_status(client, run["id"], "paused")
        assert final["completed_chapters"] < 3
        events = fetch_events(client, run["id"], after=0)
        types = [event["event_type"] for event in events]
        assert "pause_requested" in types
        assert types.count("paused") == 1

        # Every committed chapter is complete (all-or-nothing per chapter):
        # nothing ends mid-sentence from the deterministic continuation.
        chapters = client.get(f"/api/projects/{project['id']}").json()["chapters"]
        for chapter in chapters:
            if chapter["canon_text"]:
                assert chapter["canon_text"].endswith("记进了腕表。")


def test_driver_quality_pause_leaves_canon_intact(tmp_path: Path):
    from test_director_step import PASS

    fail_statuses = {dimension: "fail" for dimension in PASS}

    with create_driver_client(tmp_path) as client:
        project = create_project(client)
        # No eligible candidate: every verdict fails the gate.
        install_evaluator(client, [eval_result(fail_statuses, 0.2)] * 100)
        run = start_run(client, project["id"], chapter_count=1)

        paused = wait_run_status(client, run["id"], "paused")
        assert paused["stop_reason"] == "no_eligible_candidate"
        assert paused["completed_chapters"] == 0
        chapter1 = client.get(f"/api/projects/{project['id']}").json()["chapters"][0]
        assert chapter1["canon_text"] == ""
        assert client.get(f"/api/chapters/{chapter1['id']}/candidates").json() != []


def test_driver_restart_recovery_rearms_stranded_run(tmp_path: Path):
    """A run stranded in 'advancing' (crash mid-step) or left 'running' is
    re-armed by a fresh driver from its persisted cursor — and never
    duplicates or skips a chapter."""
    from novel_workbench.director_driver import DirectorDriver
    from novel_workbench.director_run_service import DirectorRunService
    from novel_workbench.director_service import DirectorService
    from novel_workbench.repository import NovelRepository
    from novel_workbench.service import CreationService, DeterministicModelAdapter
    from novel_workbench.state_service import StateService

    database = tmp_path / "recover.db"
    repository = NovelRepository(database)
    model_adapter = DeterministicModelAdapter()
    state_service = StateService(repository)
    creation = CreationService(repository, model_adapter, state_service=state_service)
    director = DirectorService(creation_service=creation, state_service=state_service)
    run_service = DirectorRunService(repository, director)

    project = repository.create_project(
        title="恢复", premise="信号", genre="悬疑"
    )
    run = run_service.create_run(
        project_id=project.id,
        chapter_count=2,
        instruction="推进",
        mode="auto",
        candidate_count=2,
        min_overall_score=0.6,
        max_provider_calls_per_chapter=2,
        reject_on_warn=False,
    )
    run_id = run["id"]
    # Simulate a mid-step crash: the claim flipped the run to 'advancing'.
    with repository.database.transaction() as connection:
        connection.execute(
            "UPDATE director_runs SET status = 'advancing' WHERE id = ?", (run_id,)
        )

    # A second process starts: a fresh driver instance reconciles on boot.
    driver = DirectorDriver(
        repository=repository,
        creation_service=creation,
        state_service=state_service,
        run_service=run_service,
        director_service=director,
    )
    creation.evaluator = _scripted_pass_evaluator()
    driver.start()

    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        current = run_service.get_run(run_id)
        if current["status"] == "completed":
            break
        time.sleep(0.1)
    else:
        raise AssertionError("recovered run did not complete")

    assert current["completed_chapters"] == 2
    assert current["next_chapter_number"] == 3
    events = run_service.events.list_after(
        run_id, after_sequence=0, limit=10_000
    )
    sequences = [event["sequence"] for event in events]
    assert sequences == list(range(1, len(events) + 1))
    assert sum(1 for e in events if e["event_type"] == "committed") == 2


def test_driver_cancel_terminal_event_is_atomic_with_status(tmp_path, monkeypatch):
    """A live-run cancel lands at a safe chapter boundary and the terminal
    status is never observable without its event: the moment a poller sees
    ``cancelled``, the ledger already carries the ``cancelled`` event (same
    immediate transaction) and ``last_event_sequence`` agrees with the ledger.
    No sleeps: everything is reached by polling to the true condition."""
    import os

    monkeypatch.setenv("NOVEL_WORKBENCH_STREAM_DELAY", "0.15")
    with create_driver_client(tmp_path) as client:
        project = create_project(client)
        install_evaluator(client, [eval_result(PASS, 0.9)] * 100)
        run = start_run(client, project["id"], chapter_count=3)

        response = client.post(f"/api/director-runs/{run['id']}/cancel")
        assert response.status_code == 200
        body = response.json()
        if body["status"] == "running":
            # Live driver: cancel is a boundary request applied between
            # chapters; the terminal flip happens later, at the boundary.
            assert body["stop_request"] == "cancel"
            final = wait_run_status(client, run["id"], "cancelled")
        else:
            assert body["status"] == "cancelled"
            final = body

        events = fetch_events(client, run["id"], after=0)
        types = [event["event_type"] for event in events]
        assert types[-1] == "cancelled"  # terminal event closes the ledger
        assert "pause_requested" in types  # the boundary request was recorded
        assert types.count("cancelled") == 1
        # Terminal visibility implies the full, contiguous ledger and cursor
        # agreement — a poller can never observe cancelled without its event.
        assert final["last_event_sequence"] == len(events)
        assert [event["sequence"] for event in events] == list(
            range(1, len(events) + 1)
        )
        assert (
            events[-1]["payload"]["completed_chapters"]
            == final["completed_chapters"]
        )


def test_driver_carry_forward_after_crash_window_is_idempotent(tmp_path):
    """Crash in the accept→finish window: Canon was committed (candidate
    accepted) and the pre-accept step placeholder was recorded, but the
    ledger/cursor work never ran. A fresh driver on boot must carry the run
    forward exactly once from that state — same chapter, no regeneration,
    no duplicate commit events, contiguous ledger."""
    from novel_workbench.director_driver import DirectorDriver
    from novel_workbench.director_run_service import DirectorRunService
    from novel_workbench.director_service import DirectorService
    from novel_workbench.repository import NovelRepository
    from novel_workbench.service import CreationService, DeterministicModelAdapter
    from novel_workbench.state_service import StateService

    database = tmp_path / "carry.db"
    repository = NovelRepository(database)
    model_adapter = DeterministicModelAdapter()
    state_service = StateService(repository)
    creation = CreationService(repository, model_adapter, state_service=state_service)
    creation.evaluator = _scripted_pass_evaluator()
    director = DirectorService(creation_service=creation, state_service=state_service)
    run_service = DirectorRunService(repository, director)

    project = repository.create_project(title="结转", premise="信号", genre="悬疑")
    run = run_service.create_run(
        project_id=project.id,
        chapter_count=1,
        instruction="推进",
        mode="auto",
        candidate_count=2,
        min_overall_score=0.6,
        max_provider_calls_per_chapter=2,
        reject_on_warn=False,
    )
    run_id = run["id"]
    chapter = project.chapters[0]

    # Mirror driver._loop's accept window (generate + judge → pre-record the
    # committed step placeholder → accept the winner), then crash before the
    # ledger/cursor work: Canon committed, events still only run_started.
    result = director.manual_step(
        chapter_id=chapter.id,
        instruction=run["instruction"],
        mode="auto",
        candidate_count=2,
        min_overall_score=0.6,
        max_provider_calls=2,
        reject_on_warn=False,
    )
    assert result.selected_candidate_id is not None
    step_number = run_service._next_step_number(run_service.get_run(run_id))
    run_service._record_step(
        run_id=run_id,
        step_number=step_number,
        chapter_id=chapter.id,
        status="committed",
        reason_code="winner_selected",
        selected_candidate_id=result.selected_candidate_id,
        calls_made=result.calls_made,
    )
    accept, _applied, _note = director._accept_winner(result.selected_candidate_id)
    assert accept.chapter.revision == 1

    # Fail the process here: the run is stranded 'advancing' with the cursor
    # still at run_started, but Canon is already committed.
    with repository.database.transaction() as connection:
        connection.execute(
            "UPDATE director_runs SET status = 'advancing' WHERE id = ?", (run_id,)
        )
    assert run_service.has_committed_step(run_id, chapter.id) is not None
    assert run_service.chapter_has_accepted_candidate(chapter.id)
    assert not run_service.has_committed_event(run_id, chapter.id)

    # A fresh process boots: the supervisor re-arms the zombie and the driver
    # picks the committed step + accepted candidate up via carry-forward.
    driver = DirectorDriver(
        repository=repository,
        creation_service=creation,
        state_service=state_service,
        run_service=run_service,
        director_service=director,
    )
    driver.start()

    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        current = run_service.get_run(run_id)
        if current["status"] == "completed":
            break
        time.sleep(0.1)
    else:
        raise AssertionError("carried-forward run did not complete")

    assert current["completed_chapters"] == 1
    assert current["next_chapter_number"] == 2
    events = run_service.events.list_after(run_id, after_sequence=0, limit=10_000)
    sequences = [event["sequence"] for event in events]
    assert sequences == list(range(1, len(events) + 1))
    assert current["last_event_sequence"] == len(events)
    committed = [e for e in events if e["event_type"] == "committed"]
    assert len(committed) == 1  # exactly once — carry-forward is idempotent
    assert committed[0]["chapter_id"] == chapter.id
    assert run_service.has_committed_event(run_id, chapter.id)
    # Canon was not regenerated or re-accepted: the original 2-candidate
    # batch is untouched and exactly one of them is accepted.
    items = repository.list_candidates(chapter.id)
    assert len(items) == 2
    accepted = [item for item in items if item.candidate.status == "accepted"]
    assert len(accepted) == 1
    current_chapter = repository.get_chapter(chapter.id)
    assert current_chapter.revision == 1
    assert current_chapter.canon_text.endswith("记进了腕表。")


def _scripted_pass_evaluator():
    from test_director_step import ScriptedEvaluator

    return ScriptedEvaluator([eval_result(PASS, 0.9)] * 1000)