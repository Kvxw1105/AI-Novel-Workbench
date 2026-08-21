from __future__ import annotations

import json
import socket
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

# Test-only secret. It is never a real credential and must never appear in
# error output, logs, responses, or any committed artifact.
FAKE_KEY = "sk-test-please-never-leak-0123456789"


class MockOpenAIHandler(BaseHTTPRequestHandler):
    """Records the request and responds according to `behavior`."""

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
        self.__class__.captured["content_type"] = self.headers.get("Content-Type")

    def do_POST(self) -> None:  # noqa: N802
        self._capture()
        behavior = self.__class__.behavior
        mode = behavior.get("mode", "ok")
        if mode == "http_error":
            self.send_response(behavior.get("status", 500))
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(
                json.dumps(behavior.get("body", {"error": "boom"})).encode("utf-8")
            )
            return
        if mode == "malformed":
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(b"not-json{")
            return
        if mode == "bad_shape":
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps({"unexpected": True}).encode("utf-8"))
            return
        if mode == "empty_content":
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(
                json.dumps(
                    {"choices": [{"message": {"content": "   "}}]}
                ).encode("utf-8")
            )
            return
        if mode == "finish_length":
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(
                json.dumps(
                    {
                        "choices": [
                            {
                                "message": {
                                    "role": "assistant",
                                    "content": "前半段（被截断）",
                                },
                                "finish_reason": "length",
                            }
                        ]
                    }
                ).encode("utf-8")
            )
            return
        if mode == "oversized":
            size = behavior.get("size", 2_000_000)
            self.send_response(200)
            self.send_header("Content-Type", "text/plain")
            self.send_header("Content-Length", str(size))
            self.end_headers()
            self.wfile.write(b"x" * size)
            return
        # default: valid success
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(
            json.dumps(
                {
                    "id": "chatcmpl-test",
                    "model": "fake-model",
                    "choices": [
                        {
                            "message": {
                                "role": "assistant",
                                "content": "沈砚望向雾海，听见了坐标尽头的回应。",
                            }
                        }
                    ],
                }
            ).encode("utf-8")
        )


@pytest.fixture
def mock_server():
    server = ThreadingHTTPServer(("127.0.0.1", 0), MockOpenAIHandler)
    # Reset captured state for each fixture use.
    MockOpenAIHandler.captured = {}
    MockOpenAIHandler.behavior = {}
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
def chapter(repository):
    project = repository.create_project(
        title="烬海回声",
        premise="失踪科考船发送调查员的私人记忆",
        genre="近未来悬疑",
    )
    return project.chapters[0]


def make_adapter(base_url, **overrides):
    from novel_workbench.adapters import OpenAICompatibleModelAdapter

    options = {
        "base_url": base_url,
        "model": "fake-model",
        "api_key": FAKE_KEY,
    }
    options.update(overrides)
    return OpenAICompatibleModelAdapter(**options)


def set_behavior(**kwargs):
    MockOpenAIHandler.behavior = kwargs


# ---------------------------------------------------------------------------
# Successful parsing + Authorization header
# ---------------------------------------------------------------------------


def test_generates_from_valid_openai_response(base_url, mock_server, chapter):
    set_behavior(mode="ok")
    adapter = make_adapter(base_url)

    content = adapter.generate(chapter=chapter, instruction="推进未知威胁")

    assert "坐标尽头的回应" in content
    assert MockOpenAIHandler.captured["authorization"] == f"Bearer {FAKE_KEY}"
    assert MockOpenAIHandler.captured["path"] == "/chat/completions"
    sent = json.loads(MockOpenAIHandler.captured["body"])
    assert sent["model"] == "fake-model"
    assert sent["messages"][-1]["content"].startswith("章节标题：")
    assert "推进未知威胁" in sent["messages"][-1]["content"]


def test_request_only_sends_json_and_core_headers(base_url, mock_server, chapter):
    set_behavior(mode="ok")
    adapter = make_adapter(base_url)
    adapter.generate(chapter=chapter, instruction="续写")
    assert (
        MockOpenAIHandler.captured["content_type"] == "application/json"
    )


# ---------------------------------------------------------------------------
# Missing configuration fails loudly (no silent fallback)
# ---------------------------------------------------------------------------


def test_from_env_raises_when_each_field_missing(monkeypatch, base_url):
    from novel_workbench.adapters import (
        ModelConfigurationError,
        OpenAICompatibleModelAdapter,
    )

    monkeypatch.delenv("NOVEL_WORKBENCH_OPENAI_BASE_URL", raising=False)
    monkeypatch.delenv("NOVEL_WORKBENCH_OPENAI_MODEL", raising=False)
    monkeypatch.delenv("NOVEL_WORKBENCH_OPENAI_API_KEY", raising=False)

    with pytest.raises(ModelConfigurationError) as missing_all:
        OpenAICompatibleModelAdapter.from_env()
    for name in (
        "NOVEL_WORKBENCH_OPENAI_BASE_URL",
        "NOVEL_WORKBENCH_OPENAI_MODEL",
        "NOVEL_WORKBENCH_OPENAI_API_KEY",
    ):
        assert name in str(missing_all.value)

    monkeypatch.setenv("NOVEL_WORKBENCH_OPENAI_BASE_URL", base_url)
    monkeypatch.setenv("NOVEL_WORKBENCH_OPENAI_MODEL", "fake-model")
    with pytest.raises(ModelConfigurationError) as missing_key:
        OpenAICompatibleModelAdapter.from_env()
    assert "NOVEL_WORKBENCH_OPENAI_API_KEY" in str(missing_key.value)
    assert FAKE_KEY not in str(missing_key.value)


def test_build_model_adapter_raises_for_unknown_provider(monkeypatch):
    from novel_workbench.adapters import ModelConfigurationError, build_model_adapter

    monkeypatch.setenv("NOVEL_WORKBENCH_MODEL_PROVIDER", "no-such-provider")
    with pytest.raises(ModelConfigurationError):
        build_model_adapter()


def test_build_model_adapter_raises_when_real_provider_missing_config(monkeypatch):
    from novel_workbench.adapters import ModelConfigurationError, build_model_adapter

    monkeypatch.setenv("NOVEL_WORKBENCH_MODEL_PROVIDER", "openai-compatible")
    monkeypatch.delenv("NOVEL_WORKBENCH_OPENAI_BASE_URL", raising=False)
    monkeypatch.delenv("NOVEL_WORKBENCH_OPENAI_MODEL", raising=False)
    monkeypatch.delenv("NOVEL_WORKBENCH_OPENAI_API_KEY", raising=False)

    with pytest.raises(ModelConfigurationError):
        build_model_adapter()


# ---------------------------------------------------------------------------
# Non-2xx
# ---------------------------------------------------------------------------


def test_non_2xx_raises_without_leaking_key(base_url, mock_server, chapter):
    from novel_workbench.adapters import ModelRequestError

    set_behavior(mode="http_error", status=502, body={"error": "bad gateway"})
    adapter = make_adapter(base_url)

    with pytest.raises(ModelRequestError) as caught:
        adapter.generate(chapter=chapter, instruction="续写")

    assert "502" in str(caught.value)
    assert FAKE_KEY not in str(caught.value)
    assert FAKE_KEY not in json.dumps(caught.value.args)


# ---------------------------------------------------------------------------
# Malformed responses
# ---------------------------------------------------------------------------


def test_malformed_json_raises_without_leaking_key(base_url, mock_server, chapter):
    from novel_workbench.adapters import ModelRequestError

    set_behavior(mode="malformed")
    adapter = make_adapter(base_url)

    with pytest.raises(ModelRequestError) as caught:
        adapter.generate(chapter=chapter, instruction="续写")

    assert "malformed" in str(caught.value).lower()
    assert FAKE_KEY not in str(caught.value)


def test_response_missing_choices_raises(base_url, mock_server, chapter):
    from novel_workbench.adapters import ModelRequestError

    set_behavior(mode="bad_shape")
    adapter = make_adapter(base_url)

    with pytest.raises(ModelRequestError) as caught:
        adapter.generate(chapter=chapter, instruction="续写")

    assert "choices" in str(caught.value)
    assert FAKE_KEY not in str(caught.value)


def test_empty_content_raises(base_url, mock_server, chapter):
    from novel_workbench.adapters import ModelRequestError

    set_behavior(mode="empty_content")
    adapter = make_adapter(base_url)

    with pytest.raises(ModelRequestError) as caught:
        adapter.generate(chapter=chapter, instruction="续写")

    assert "empty" in str(caught.value).lower()
    assert FAKE_KEY not in str(caught.value)


# ---------------------------------------------------------------------------
# Timeout / network errors
# ---------------------------------------------------------------------------


def test_timeout_raises_without_leaking_key(chapter):
    from novel_workbench.adapters import ModelRequestError

    # Connect to a port that accepts connections but never responds: use a
    # raw listening socket that reads nothing, forcing the client timeout.
    board = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    board.bind(("127.0.0.1", 0))
    board.listen(1)

    def _hold() -> None:
        try:
            conn, _ = board.accept()
            conn.recv(4096)  # never reply
        except OSError:
            pass

    threading.Thread(target=_hold, daemon=True).start()
    host, port = board.getsockname()
    try:
        adapter = make_adapter(
            f"http://{host}:{port}", timeout_seconds=0.2
        )
        with pytest.raises(ModelRequestError) as caught:
            adapter.generate(chapter=chapter, instruction="续写")
    finally:
        board.close()

    assert FAKE_KEY not in str(caught.value)


def test_connection_refused_raises_without_leaking_key(chapter):
    from novel_workbench.adapters import ModelRequestError

    # A port that is guaranteed to be closed: bind then release.
    probe = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    probe.bind(("127.0.0.1", 0))
    _, port = probe.getsockname()
    probe.close()

    adapter = make_adapter(f"http://127.0.0.1:{port}")
    with pytest.raises(ModelRequestError) as caught:
        adapter.generate(chapter=chapter, instruction="续写")

    assert FAKE_KEY not in str(caught.value)


# ---------------------------------------------------------------------------
# /api/health reports the real provider
# ---------------------------------------------------------------------------


def test_health_reports_real_provider(monkeypatch, tmp_path: Path):
    import novel_workbench.api as api_module

    monkeypatch.setenv("NOVEL_WORKBENCH_MODEL_PROVIDER", "openai-compatible")
    monkeypatch.setenv("NOVEL_WORKBENCH_OPENAI_BASE_URL", "http://127.0.0.1:0")
    monkeypatch.setenv("NOVEL_WORKBENCH_OPENAI_MODEL", "fake-model")
    monkeypatch.setenv("NOVEL_WORKBENCH_OPENAI_API_KEY", FAKE_KEY)

    from fastapi.testclient import TestClient

    with TestClient(api_module.create_app(tmp_path / "real.db")) as client:
        response = client.get("/api/health")

    assert response.status_code == 200
    assert response.json() == {
        "status": "ok",
        "storage": "sqlite",
        "model_provider": "openai-compatible",
    }


def test_health_reports_local_provider_by_default(tmp_path: Path):
    import novel_workbench.api as api_module

    from fastapi.testclient import TestClient

    with TestClient(api_module.create_app(tmp_path / "local.db")) as client:
        response = client.get("/api/health")

    assert response.status_code == 200
    assert response.json()["model_provider"] == "deterministic-local"


# ---------------------------------------------------------------------------
# max_tokens is always sent and bounded
# ---------------------------------------------------------------------------


def test_max_tokens_sent_in_payload(base_url, mock_server, chapter):
    from novel_workbench.adapters import OpenAICompatibleModelAdapter

    set_behavior(mode="ok")
    adapter = OpenAICompatibleModelAdapter(
        base_url=base_url, model="fake-model", api_key=FAKE_KEY, max_tokens=2048
    )

    adapter.generate(chapter=chapter, instruction="续写")

    sent = json.loads(MockOpenAIHandler.captured["body"])
    assert sent["max_tokens"] == 2048


def test_max_tokens_default_and_env(monkeypatch):
    from novel_workbench.adapters import (
        DEFAULT_MAX_TOKENS,
        ModelConfigurationError,
        OpenAICompatibleModelAdapter,
    )

    monkeypatch.setenv("NOVEL_WORKBENCH_OPENAI_BASE_URL", "http://127.0.0.1:0")
    monkeypatch.setenv("NOVEL_WORKBENCH_OPENAI_MODEL", "fake-model")
    monkeypatch.setenv("NOVEL_WORKBENCH_OPENAI_API_KEY", FAKE_KEY)

    adapter = OpenAICompatibleModelAdapter.from_env()
    assert adapter.max_tokens == DEFAULT_MAX_TOKENS

    monkeypatch.setenv("NOVEL_WORKBENCH_OPENAI_MAX_TOKENS", "777")
    assert OpenAICompatibleModelAdapter.from_env().max_tokens == 777

    monkeypatch.setenv("NOVEL_WORKBENCH_OPENAI_MAX_TOKENS", "not-a-number")
    with pytest.raises(ModelConfigurationError):
        OpenAICompatibleModelAdapter.from_env()

    monkeypatch.setenv("NOVEL_WORKBENCH_OPENAI_MAX_TOKENS", "0")
    with pytest.raises(ModelConfigurationError):
        OpenAICompatibleModelAdapter.from_env()


# ---------------------------------------------------------------------------
# Input cost gate: refusing an oversized context, not silently sending it
# ---------------------------------------------------------------------------


def test_input_context_over_limit_raises_and_never_hits_server(
    base_url, mock_server, chapter
):
    from novel_workbench.adapters import ModelRequestError

    set_behavior(mode="ok")
    chapter = chapter.__class__(
        id=chapter.id,
        project_id=chapter.project_id,
        number=chapter.number,
        title=chapter.title,
        canon_text="王" * 10_000,
        revision=chapter.revision,
        created_at=chapter.created_at,
        updated_at=chapter.updated_at,
    )
    adapter = make_adapter(base_url, max_input_chars=5_000)

    with pytest.raises(ModelRequestError) as caught:
        adapter.generate(chapter=chapter, instruction="续写")

    assert "limit" in str(caught.value).lower()
    assert MockOpenAIHandler.captured == {}  # server was never contacted
    assert FAKE_KEY not in str(caught.value)


def test_input_context_within_limit_succeeds(base_url, mock_server, chapter):
    set_behavior(mode="ok")
    adapter = make_adapter(base_url, max_input_chars=5_000)

    content = adapter.generate(chapter=chapter, instruction="续写")

    assert "坐标尽头的回应" in content


# ---------------------------------------------------------------------------
# response size limit
# ---------------------------------------------------------------------------


def test_oversized_response_raises(base_url, mock_server, chapter):
    from novel_workbench.adapters import ModelRequestError

    set_behavior(mode="oversized", size=2_000_000)
    adapter = make_adapter(base_url, max_response_bytes=1_000_000)

    with pytest.raises(ModelRequestError) as caught:
        adapter.generate(chapter=chapter, instruction="续写")

    assert "byte limit" in str(caught.value).lower() or "size" in str(
        caught.value
    ).lower()
    assert FAKE_KEY not in str(caught.value)


# ---------------------------------------------------------------------------
# finish_reason == length: reject truncated output, never create a candidate
# ---------------------------------------------------------------------------


def test_finish_reason_length_raises(base_url, mock_server, chapter):
    from novel_workbench.adapters import ModelRequestError

    set_behavior(mode="finish_length")
    adapter = make_adapter(base_url)

    with pytest.raises(ModelRequestError) as caught:
        adapter.generate(chapter=chapter, instruction="续写")

    assert "truncated" in str(caught.value).lower()
    assert FAKE_KEY not in str(caught.value)


def test_truncated_candidate_is_never_persisted(base_url, mock_server, repository):
    import sqlite3

    from novel_workbench.adapters import ModelRequestError
    from novel_workbench.service import CreationService

    project = repository.create_project(
        title="烬海回声", premise="", genre="悬疑"
    )
    chapter = project.chapters[0]
    set_behavior(mode="finish_length")
    adapter = make_adapter(base_url)
    service = CreationService(repository, adapter)

    with pytest.raises(ModelRequestError):
        service.generate_candidate(chapter.id, "推进未知威胁")

    # No candidate was persisted and the chapter Canon is untouched.
    with sqlite3.connect(repository.database.path) as connection:
        count = connection.execute(
            "SELECT COUNT(*) FROM candidates"
        ).fetchone()[0]
    assert count == 0
    assert repository.get_chapter(chapter.id).canon_text == ""
    assert repository.get_chapter(chapter.id).revision == 0


# ---------------------------------------------------------------------------
# Proxy safety: no system proxy by default; explicit opt-in only
# ---------------------------------------------------------------------------


def _build_opener_spy(monkeypatch):
    """Patch urllib.request.build_opener to record the ProxyHandler urllib

    is asked to construct, then delegate to the real implementation. This
    pins the proxy decision without depending on opener.handlers (an
    implementation detail) or opening any connection.
    """
    import urllib.request
    from urllib.request import ProxyHandler

    captured: list[dict] = []
    real_build_opener = urllib.request.build_opener

    def spy_build_opener(*handlers):
        for handler in handlers:
            if isinstance(handler, ProxyHandler):
                captured.append(dict(handler.proxies))
        return real_build_opener(*handlers)

    monkeypatch.setattr("urllib.request.build_opener", spy_build_opener)
    return captured


def test_default_opener_ignores_environment_proxy(monkeypatch):
    from novel_workbench.adapters import build_opener

    # A hostile environment proxy must never be inherited by default.
    monkeypatch.setattr(
        "urllib.request.getproxies",
        lambda: {"http": "http://bad-proxy:3128", "https": "http://bad-proxy:3128"},
    )
    captured = _build_opener_spy(monkeypatch)

    build_opener(None)  # default: must request an explicit empty proxy set
    build_opener("http://my-proxy:8080")  # opt-in: explicit proxy URL

    assert captured == [
        {},  # default -> no proxy at all, env proxy ignored
        {"http": "http://my-proxy:8080", "https": "http://my-proxy:8080"},
    ]


def test_from_env_forwards_optional_proxy(monkeypatch):
    from novel_workbench.adapters import OpenAICompatibleModelAdapter

    captured = _build_opener_spy(monkeypatch)
    monkeypatch.setenv("NOVEL_WORKBENCH_OPENAI_BASE_URL", "http://127.0.0.1:0")
    monkeypatch.setenv("NOVEL_WORKBENCH_OPENAI_MODEL", "fake-model")
    monkeypatch.setenv("NOVEL_WORKBENCH_OPENAI_API_KEY", FAKE_KEY)

    OpenAICompatibleModelAdapter.from_env()  # no proxy env var
    monkeypatch.setenv("NOVEL_WORKBENCH_OPENAI_PROXY", "http://p:8080")
    OpenAICompatibleModelAdapter.from_env()  # explicit proxy

    assert captured == [
        {},
        {"http": "http://p:8080", "https": "http://p:8080"},
    ]


# ---------------------------------------------------------------------------
# base_url validation
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "bad",
    [
        "ftp://host/v1",
        "http://",
        "://nohost",
        "host-without-scheme/v1",
        "https:///v1",
    ],
)
def test_base_url_rejects_invalid_scheme_or_missing_host(bad):
    from novel_workbench.adapters import ModelConfigurationError

    with pytest.raises(ModelConfigurationError):
        make_adapter(bad)


@pytest.mark.parametrize(
    "ok",
    ["http://127.0.0.1:8000", "https://api.example.com/v1", "https://host"],
)
def test_base_url_accepts_valid_versioned_root(ok):
    from novel_workbench.adapters import OpenAICompatibleModelAdapter

    adapter = OpenAICompatibleModelAdapter(
        base_url=ok, model="m", api_key=FAKE_KEY
    )
    assert adapter.base_url == ok.rstrip("/")


# ---------------------------------------------------------------------------
# API layer: structured 502 / 503 mapping (no upstream detail, no key)
# ---------------------------------------------------------------------------


def create_real_app(tmp_path, base_url):
    import os

    import novel_workbench.api as api_module

    old = os.environ.copy()
    os.environ["NOVEL_WORKBENCH_MODEL_PROVIDER"] = "openai-compatible"
    os.environ["NOVEL_WORKBENCH_OPENAI_BASE_URL"] = base_url
    os.environ["NOVEL_WORKBENCH_OPENAI_MODEL"] = "fake-model"
    os.environ["NOVEL_WORKBENCH_OPENAI_API_KEY"] = FAKE_KEY
    try:
        app = api_module.create_app(tmp_path / "real_api.db")
    finally:
        os.environ.clear()
        os.environ.update(old)
    return app


def assert_no_candidate_and_canon_unchanged(db_path: Path) -> None:
    """After a provider failure the API must leave zero candidates and the
    chapter Canon exactly as it was (empty, revision 0)."""
    import sqlite3

    with sqlite3.connect(db_path) as connection:
        connection.row_factory = sqlite3.Row
        candidate_count = connection.execute(
            "SELECT COUNT(*) FROM candidates"
        ).fetchone()[0]
        row = connection.execute(
            "SELECT canon_text, revision FROM chapters"
        ).fetchone()
    assert candidate_count == 0
    assert (row["canon_text"], row["revision"]) == ("", 0)


def test_api_maps_provider_error_to_502(base_url, mock_server, tmp_path: Path):
    from fastapi.testclient import TestClient

    set_behavior(mode="http_error", status=503, body={"error": "upstream down"})
    app = create_real_app(tmp_path, base_url)
    db_path = tmp_path / "real_api.db"

    with TestClient(app) as client:
        project = client.post(
            "/api/projects",
            json={"title": "烬海回声", "premise": "", "genre": "悬疑"},
        ).json()
        chapter_id = project["chapters"][0]["id"]
        response = client.post(
            f"/api/chapters/{chapter_id}/candidates",
            json={"instruction": "续写"},
        )

    assert response.status_code == 502
    assert response.json()["detail"]["code"] == "model_unavailable"
    # Upstream detail and the key must not leak into the response.
    assert "upstream down" not in response.text
    assert FAKE_KEY not in response.text
    assert_no_candidate_and_canon_unchanged(db_path)


def test_api_maps_truncation_to_502(base_url, mock_server, tmp_path: Path):
    from fastapi.testclient import TestClient

    set_behavior(mode="finish_length")
    app = create_real_app(tmp_path, base_url)
    db_path = tmp_path / "real_api.db"

    with TestClient(app) as client:
        project = client.post(
            "/api/projects",
            json={"title": "烬海回声", "premise": "", "genre": "悬疑"},
        ).json()
        chapter_id = project["chapters"][0]["id"]
        response = client.post(
            f"/api/chapters/{chapter_id}/candidates",
            json={"instruction": "续写"},
        )

    assert response.status_code == 502
    assert response.json()["detail"]["code"] == "model_unavailable"
    assert FAKE_KEY not in response.text
    assert_no_candidate_and_canon_unchanged(db_path)
