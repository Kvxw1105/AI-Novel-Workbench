from __future__ import annotations

import json
import sqlite3
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

# Test-only secret. It is never a real credential and must never appear in
# error output, logs, responses, or any DB row.
FAKE_KEY = "sk-test-please-never-leak-0123456789"

SAMPLE_OUTLINE = """# 烬海回声：书级大纲
前提：一艘失踪三年的科考船突然向港口发送只属于一名调查员的私人记忆。
- 角色：沈砚：调查员：追查船只失踪真相的港口调查员
- 角色：林见鹿：生物学家：科考船幸存成员
- 规则：近未来科技设定，潮汐信号服从已知物理规律
- 规则：悬疑节奏，每章结尾保留一个未解钩子
## 第一章 陌生的呼叫
## 第二章 记忆错位
## 第三章 沉船坐标
"""

VALID_OUTLINE = {
    "premise": "模型解析出的前提",
    "characters": [{"name": "沈砚", "role": "调查员", "summary": "港口调查员"}],
    "world_rules": ["近未来科技设定"],
    "chapter_plans": [
        {"number": 1, "title": "陌生的呼叫", "summary": ""},
        {"number": 2, "title": "记忆错位", "summary": ""},
    ],
}


class BlueprintMockHandler(BaseHTTPRequestHandler):
    """Records the request and responds according to `behavior`.

    The default success mode returns a chat-completions body whose content is
    the outline JSON text; `behavior["content"]` overrides that text.
    """

    behavior: dict = {}
    captured: dict = {}

    def log_message(self, *args) -> None:  # silence request logging
        pass

    def _capture(self) -> None:
        content_length = int(self.headers.get("Content-Length", 0) or 0)
        body = self.rfile.read(content_length).decode("utf-8") if content_length else ""
        self.__class__.captured["body"] = body
        self.__class__.captured["authorization"] = self.headers.get(
            "Authorization"
        )
        self.__class__.captured["path"] = self.path

    def do_POST(self) -> None:  # noqa: N802
        self._capture()
        behavior = self.__class__.behavior
        if behavior.get("mode") == "http_error":
            self.send_response(behavior.get("status", 500))
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(
                json.dumps(behavior.get("body", {"error": "boom"})).encode("utf-8")
            )
            return
        content = behavior.get("content")
        if content is None:
            content = json.dumps(VALID_OUTLINE, ensure_ascii=False)
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(
            json.dumps({"choices": [{"message": {"content": content}}]}).encode("utf-8")
        )


@pytest.fixture
def mock_server():
    server = ThreadingHTTPServer(("127.0.0.1", 0), BlueprintMockHandler)
    BlueprintMockHandler.captured = {}
    BlueprintMockHandler.behavior = {}
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server
    finally:
        server.shutdown()
        server.server_close()


@pytest.fixture
def base_url(mock_server):
    host, port = mock_server.server_address
    return f"http://{host}:{port}"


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


def create_blueprint_candidate(
    client: TestClient, project_id: str, source_text: str | None = None
) -> dict:
    response = client.post(
        f"/api/projects/{project_id}/blueprint-candidates",
        json={
            "source_text": source_text if source_text is not None else SAMPLE_OUTLINE,
            "source_format": "markdown",
        },
    )
    assert response.status_code == 201
    return response.json()


def db_counts(db_path: Path) -> dict[str, int]:
    with sqlite3.connect(db_path) as connection:
        return {
            "blueprint_candidates": connection.execute(
                "SELECT COUNT(*) FROM blueprint_candidates"
            ).fetchone()[0],
            "blueprints": connection.execute(
                "SELECT COUNT(*) FROM blueprints"
            ).fetchone()[0],
            "chapters": connection.execute("SELECT COUNT(*) FROM chapters").fetchone()[
                0
            ],
            "candidates": connection.execute("SELECT COUNT(*) FROM candidates").fetchone()[
                0
            ],
            "commits": connection.execute("SELECT COUNT(*) FROM commits").fetchone()[0],
            "snapshots": connection.execute(
                "SELECT COUNT(*) FROM narrative_state_snapshots"
            ).fetchone()[0],
        }


def dump_db_text(db_path: Path) -> str:
    """Concatenate every text value in every data table (key-leak scan)."""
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


def create_real_app(tmp_path: Path, base_url: str):
    import os

    import novel_workbench.api as api_module

    old = os.environ.copy()
    os.environ["NOVEL_WORKBENCH_MODEL_PROVIDER"] = "openai-compatible"
    os.environ["NOVEL_WORKBENCH_OPENAI_BASE_URL"] = base_url
    os.environ["NOVEL_WORKBENCH_OPENAI_MODEL"] = "fake-model"
    os.environ["NOVEL_WORKBENCH_OPENAI_API_KEY"] = FAKE_KEY
    try:
        app = api_module.create_app(tmp_path / "blueprint_api.db")
    finally:
        os.environ.clear()
        os.environ.update(old)
    return app


# ---------------------------------------------------------------------------
# Candidate creation + listing
# ---------------------------------------------------------------------------


def test_create_and_list_blueprint_candidates(client, tmp_path: Path):
    project = create_project(client)
    first = create_blueprint_candidate(client, project["id"])
    second = create_blueprint_candidate(
        client,
        project["id"],
        source_text="前提：换了一个前提。\n## 第一章 新章",
    )

    assert first["status"] == "pending"
    assert first["accepted_at"] is None
    assert (
        first["premise"]
        == "一艘失踪三年的科考船突然向港口发送只属于一名调查员的私人记忆。"
    )
    assert first["characters"][0]["name"] == "沈砚"
    assert [plan["number"] for plan in first["chapter_plans"]] == [1, 2, 3]
    assert first["world_rules"]

    listed = client.get(f"/api/projects/{project['id']}/blueprint-candidates")
    assert listed.status_code == 200
    assert [item["id"] for item in listed.json()] == [second["id"], first["id"]]
    assert listed.json()[0]["premise"] == "换了一个前提。"

    # Creating the drafts touched neither the chapters nor the pipeline.
    counts = db_counts(tmp_path / "api.db")
    assert counts["chapters"] == 1
    assert counts["candidates"] == 0
    assert counts["commits"] == 0
    assert counts["snapshots"] == 0
    assert counts["blueprints"] == 0


def test_generate_blueprint_candidate_missing_project_404(client):
    response = client.post(
        "/api/projects/no-such-project/blueprint-candidates",
        json={"source_text": SAMPLE_OUTLINE, "source_format": "markdown"},
    )

    assert response.status_code == 404
    assert response.json()["detail"]["code"] == "not_found"
    assert response.json()["detail"]["resource"] == "project"


def test_list_blueprint_candidates_missing_project_404(client):
    response = client.get("/api/projects/no-such-project/blueprint-candidates")

    assert response.status_code == 404
    assert response.json()["detail"]["code"] == "not_found"


# ---------------------------------------------------------------------------
# Accept / applied blueprint / restart persistence
# ---------------------------------------------------------------------------


def test_accept_blueprint_readable_and_survives_restart(tmp_path: Path):
    from novel_workbench.api import create_app

    database_path = tmp_path / "restart-blueprint.db"
    with TestClient(create_app(database_path)) as first_client:
        project = create_project(first_client)
        candidate = create_blueprint_candidate(first_client, project["id"])
        accepted = first_client.post(
            f"/api/blueprint-candidates/{candidate['id']}/accept"
        )
        readable = first_client.get(f"/api/projects/{project['id']}/blueprint")

    assert accepted.status_code == 200
    assert accepted.json()["blueprint"]["revision"] == 1
    assert accepted.json()["candidate"]["status"] == "accepted"
    assert (
        accepted.json()["blueprint"]["premise"]
        == "一艘失踪三年的科考船突然向港口发送只属于一名调查员的私人记忆。"
    )
    assert readable.status_code == 200
    assert readable.json()["id"] == accepted.json()["blueprint"]["id"]

    with TestClient(create_app(database_path)) as restarted_client:
        reloaded = restarted_client.get(f"/api/projects/{project['id']}/blueprint")

    assert reloaded.status_code == 200
    assert reloaded.json()["revision"] == 1
    assert reloaded.json()["premise"] == accepted.json()["blueprint"]["premise"]


def test_apply_twice_bumps_revision_and_same_candidate_conflicts(client):
    project = create_project(client)
    first = create_blueprint_candidate(client, project["id"])
    accepted = client.post(f"/api/blueprint-candidates/{first['id']}/accept")
    assert accepted.status_code == 200
    assert accepted.json()["blueprint"]["revision"] == 1

    conflict = client.post(f"/api/blueprint-candidates/{first['id']}/accept")
    assert conflict.status_code == 409
    assert conflict.json()["detail"] == {
        "code": "blueprint_candidate_not_pending",
        "candidate_id": first["id"],
        "status": "accepted",
    }

    second = create_blueprint_candidate(
        client, project["id"], source_text="前提：换了新前提。\n## 第一章 新章"
    )
    second_accept = client.post(f"/api/blueprint-candidates/{second['id']}/accept")
    assert second_accept.status_code == 200
    assert second_accept.json()["blueprint"]["revision"] == 2
    assert second_accept.json()["blueprint"]["premise"] == "换了新前提。"

    reloaded = client.get(f"/api/projects/{project['id']}/blueprint")
    assert reloaded.status_code == 200
    assert reloaded.json()["revision"] == 2
    assert reloaded.json()["premise"] == "换了新前提。"


def test_accept_blueprint_does_not_create_chapters_or_candidates(client, tmp_path):
    project = create_project(client)
    candidate = create_blueprint_candidate(client, project["id"])
    response = client.post(f"/api/blueprint-candidates/{candidate['id']}/accept")
    assert response.status_code == 200

    counts = db_counts(tmp_path / "api.db")
    assert counts["blueprints"] == 1
    assert counts["blueprint_candidates"] == 1
    assert counts["chapters"] == 1
    assert counts["candidates"] == 0
    assert counts["commits"] == 0
    assert counts["snapshots"] == 0

    project_detail = client.get(f"/api/projects/{project['id']}").json()
    assert project_detail["chapters"][0]["canon_text"] == ""
    assert project_detail["chapters"][0]["revision"] == 0


def test_accept_missing_blueprint_candidate_404(client):
    response = client.post("/api/blueprint-candidates/no-such-candidate/accept")

    assert response.status_code == 404
    assert response.json()["detail"]["resource"] == "blueprint_candidate"


# ---------------------------------------------------------------------------
# Reject
# ---------------------------------------------------------------------------


def test_reject_blueprint_candidate_and_blueprint_stays_absent(client):
    project = create_project(client)
    candidate = create_blueprint_candidate(client, project["id"])

    rejected = client.post(f"/api/blueprint-candidates/{candidate['id']}/reject")

    assert rejected.status_code == 200
    assert rejected.json()["status"] == "rejected"
    blueprint = client.get(f"/api/projects/{project['id']}/blueprint")
    assert blueprint.status_code == 404
    assert blueprint.json()["detail"] == {"code": "not_found", "resource": "blueprint"}

    again = client.post(f"/api/blueprint-candidates/{candidate['id']}/reject")
    assert again.status_code == 409
    assert again.json()["detail"]["code"] == "blueprint_candidate_not_pending"
    assert again.json()["detail"]["status"] == "rejected"

    accept_after_reject = client.post(
        f"/api/blueprint-candidates/{candidate['id']}/accept"
    )
    assert accept_after_reject.status_code == 409
    assert accept_after_reject.json()["detail"]["status"] == "rejected"


def test_blueprint_candidates_listed_after_accept_and_reject(client):
    project = create_project(client)
    kept = create_blueprint_candidate(client, project["id"])
    dropped = create_blueprint_candidate(
        client, project["id"], source_text="前提：备胎方案。\n## 第一章 备胎"
    )
    client.post(f"/api/blueprint-candidates/{kept['id']}/accept")
    client.post(f"/api/blueprint-candidates/{dropped['id']}/reject")

    listed = client.get(f"/api/projects/{project['id']}/blueprint-candidates").json()

    by_id = {item["id"]: item["status"] for item in listed}
    assert by_id[kept["id"]] == "accepted"
    assert by_id[dropped["id"]] == "rejected"


# ---------------------------------------------------------------------------
# Schema failures from the provider -> 422 with zero writes
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "content",
    [
        "not-json{",  # malformed JSON text
        json.dumps({"premise": "只有前提"}),  # missing chapter_plans
        json.dumps({"premise": "前提", "chapter_plans": []}),  # empty plans
    ],
)
def test_schema_failure_is_422_with_zero_writes(
    content, base_url, mock_server, tmp_path: Path
):
    BlueprintMockHandler.behavior = {"content": content}
    app = create_real_app(tmp_path, base_url)
    db_path = tmp_path / "blueprint_api.db"

    with TestClient(app) as client:
        project = create_project(client)
        response = client.post(
            f"/api/projects/{project['id']}/blueprint-candidates",
            json={"source_text": SAMPLE_OUTLINE, "source_format": "markdown"},
        )

    assert response.status_code == 422
    assert response.json()["detail"]["code"] == "invalid_blueprint"
    assert FAKE_KEY not in response.text
    counts = db_counts(db_path)
    assert counts["blueprint_candidates"] == 0
    assert counts["blueprints"] == 0
    assert counts["chapters"] == 1


def test_deterministic_empty_plans_is_422_with_zero_writes(tmp_path: Path):
    from novel_workbench.api import create_app

    db_path = tmp_path / "schema.db"
    with TestClient(create_app(db_path)) as client:
        project = create_project(client)
        response = client.post(
            f"/api/projects/{project['id']}/blueprint-candidates",
            json={"source_text": "前提：只有前提，没有章节计划。", "source_format": "markdown"},
        )

    assert response.status_code == 422
    assert response.json()["detail"]["code"] == "invalid_blueprint"
    counts = db_counts(db_path)
    assert counts["blueprint_candidates"] == 0
    assert counts["blueprints"] == 0
    assert counts["chapters"] == 1


# ---------------------------------------------------------------------------
# Provider failures -> 502 / 503 with zero writes, key never leaks
# ---------------------------------------------------------------------------


def test_openai_outline_success_creates_candidate_and_key_stays_out_of_db(
    base_url, mock_server, tmp_path: Path
):
    app = create_real_app(tmp_path, base_url)
    db_path = tmp_path / "blueprint_api.db"

    with TestClient(app) as client:
        project = create_project(client)
        response = client.post(
            f"/api/projects/{project['id']}/blueprint-candidates",
            json={"source_text": SAMPLE_OUTLINE, "source_format": "markdown"},
        )
        assert response.status_code == 201
        candidate = response.json()
        assert candidate["premise"] == "模型解析出的前提"
        assert [plan["number"] for plan in candidate["chapter_plans"]] == [1, 2]

    assert BlueprintMockHandler.captured["authorization"] == f"Bearer {FAKE_KEY}"
    assert BlueprintMockHandler.captured["path"] == "/chat/completions"
    sent = json.loads(BlueprintMockHandler.captured["body"])
    assert sent["messages"][0]["role"] == "system"
    assert sent["messages"][1]["content"].startswith("大纲（markdown）：")
    assert "前提：一艘失踪三年" in sent["messages"][1]["content"]
    # The key only ever travels in the Authorization header.
    assert FAKE_KEY not in sent["messages"][1]["content"]
    assert FAKE_KEY not in dump_db_text(db_path)


def test_openai_outline_http_error_is_502_with_zero_writes(
    base_url, mock_server, tmp_path: Path
):
    BlueprintMockHandler.behavior = {
        "mode": "http_error",
        "status": 503,
        "body": {"error": "upstream down"},
    }
    app = create_real_app(tmp_path, base_url)
    db_path = tmp_path / "blueprint_api.db"

    with TestClient(app) as client:
        project = create_project(client)
        response = client.post(
            f"/api/projects/{project['id']}/blueprint-candidates",
            json={"source_text": SAMPLE_OUTLINE, "source_format": "markdown"},
        )

    assert response.status_code == 502
    assert response.json()["detail"]["code"] == "model_unavailable"
    assert "upstream down" not in response.text
    assert FAKE_KEY not in response.text
    counts = db_counts(db_path)
    assert counts["blueprint_candidates"] == 0
    assert counts["blueprints"] == 0
    assert FAKE_KEY not in dump_db_text(db_path)


def test_openai_outline_configuration_error_is_503_with_zero_writes(
    base_url, mock_server, tmp_path: Path
):
    from novel_workbench.adapters import ModelConfigurationError

    app = create_real_app(tmp_path, base_url)
    db_path = tmp_path / "blueprint_api.db"

    class ExplodingOutlineAdapter:
        provider_name = "openai-compatible"

        def generate(self, *, chapter, instruction):  # pragma: no cover
            raise AssertionError("generate must not be called")

        def normalize_outline(self, *, source_text, source_format):
            raise ModelConfigurationError("provider config missing")

    app.state.blueprint_service.model_adapter = ExplodingOutlineAdapter()

    with TestClient(app) as client:
        project = create_project(client)
        response = client.post(
            f"/api/projects/{project['id']}/blueprint-candidates",
            json={"source_text": SAMPLE_OUTLINE, "source_format": "markdown"},
        )

    assert response.status_code == 503
    assert response.json()["detail"]["code"] == "model_configuration"
    counts = db_counts(db_path)
    assert counts["blueprint_candidates"] == 0
    assert counts["blueprints"] == 0
    assert counts["candidates"] == 0
    assert counts["chapters"] == 1


# ---------------------------------------------------------------------------
# Applied blueprint feeds chapter-candidate context
# ---------------------------------------------------------------------------


def test_chapter_candidates_use_blueprint_context_and_baseline_without_it(client):
    project = create_project(client)
    chapter_one = project["chapters"][0]
    expected_baseline = (
        "【AI 续写 · 开局】\n"
        "雾里的广播再次响起，短促的杂音之后，有人准确叫出了他的名字。"
        "沈砚没有回头，只把那串陌生坐标记进了腕表。"
    )

    # No blueprint: the output is byte-identical with the deterministic
    # baseline and the instruction is passed through unchanged.
    baseline = client.post(
        f"/api/chapters/{chapter_one['id']}/candidates",
        json={"instruction": "开局"},
    ).json()
    assert baseline["instruction"] == "开局"
    assert baseline["content"] == expected_baseline

    other_project = create_project(client)
    other_plain = client.post(
        f"/api/chapters/{other_project['chapters'][0]['id']}/candidates",
        json={"instruction": "开局"},
    ).json()
    assert other_plain["content"] == expected_baseline

    # Apply a blueprint with a chapter-1 plan, then generate on chapter one.
    candidate = create_blueprint_candidate(client, project["id"])
    accepted = client.post(f"/api/blueprint-candidates/{candidate['id']}/accept")
    assert accepted.status_code == 200

    with_context = client.post(
        f"/api/chapters/{chapter_one['id']}/candidates",
        json={"instruction": "开局"},
    ).json()
    assert (
        "一艘失踪三年的科考船突然向港口发送只属于一名调查员的私人记忆。"
        in with_context["content"]
    )
    assert "第1章 陌生的呼叫" in with_context["content"]
    assert "【蓝图】前提：" in with_context["instruction"]
    assert "角色：沈砚(调查员)" in with_context["instruction"]
    assert with_context["instruction"].endswith("\n开局")

    # Chapter two only sees its own plan, never chapter one's.
    chapter_two = client.post(f"/api/projects/{project['id']}/chapters").json()
    assert chapter_two["number"] == 2
    chapter_two_candidate = client.post(
        f"/api/chapters/{chapter_two['id']}/candidates",
        json={"instruction": "推进"},
    ).json()
    assert "第2章 记忆错位" in chapter_two_candidate["instruction"]
    assert "第1章 陌生的呼叫" not in chapter_two_candidate["instruction"]


def test_chapter_candidate_with_blueprint_missing_plan_omits_plan_segment(client):
    project = create_project(client)
    chapter_one = project["chapters"][0]
    candidate = create_blueprint_candidate(
        client,
        project["id"],
        source_text="前提：深海回声。\n- 角色：沈砚：调查员\n## 第一章 唯一一章",
    )
    client.post(f"/api/blueprint-candidates/{candidate['id']}/accept")

    response = client.post(
        f"/api/chapters/{chapter_one['id']}/candidates",
        json={"instruction": "开局"},
    ).json()

    # Chapter one has a matching plan, so it is injected…
    assert "本章计划：第1章 唯一一章" in response["instruction"]

    # …while chapter two has no plan: the 本章计划 segment is omitted entirely.
    chapter_two = client.post(f"/api/projects/{project['id']}/chapters").json()
    chapter_two_candidate = client.post(
        f"/api/chapters/{chapter_two['id']}/candidates",
        json={"instruction": "推进"},
    ).json()
    assert "本章计划" not in chapter_two_candidate["instruction"]
    assert "深海回声" in chapter_two_candidate["instruction"]