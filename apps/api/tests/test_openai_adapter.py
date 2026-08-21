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
    set_behavior(mode="http_error", status=502, body={"error": "bad gateway"})
    adapter = make_adapter(base_url)

    with pytest.raises(Exception) as caught:
        adapter.generate(chapter=chapter, instruction="续写")

    assert "502" in str(caught.value)
    assert FAKE_KEY not in str(caught.value)
    assert FAKE_KEY not in json.dumps(caught.value.args)


# ---------------------------------------------------------------------------
# Malformed responses
# ---------------------------------------------------------------------------


def test_malformed_json_raises_without_leaking_key(base_url, mock_server, chapter):
    set_behavior(mode="malformed")
    adapter = make_adapter(base_url)

    with pytest.raises(Exception) as caught:
        adapter.generate(chapter=chapter, instruction="续写")

    assert "malformed" in str(caught.value).lower()
    assert FAKE_KEY not in str(caught.value)


def test_response_missing_choices_raises(base_url, mock_server, chapter):
    set_behavior(mode="bad_shape")
    adapter = make_adapter(base_url)

    with pytest.raises(Exception) as caught:
        adapter.generate(chapter=chapter, instruction="续写")

    assert "choices" in str(caught.value)
    assert FAKE_KEY not in str(caught.value)


def test_empty_content_raises(base_url, mock_server, chapter):
    set_behavior(mode="empty_content")
    adapter = make_adapter(base_url)

    with pytest.raises(Exception) as caught:
        adapter.generate(chapter=chapter, instruction="续写")

    assert "empty" in str(caught.value).lower()
    assert FAKE_KEY not in str(caught.value)


# ---------------------------------------------------------------------------
# Timeout / network errors
# ---------------------------------------------------------------------------


def test_timeout_raises_without_leaking_key(chapter):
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
        with pytest.raises(Exception) as caught:
            adapter.generate(chapter=chapter, instruction="续写")
    finally:
        board.close()

    assert FAKE_KEY not in str(caught.value)


def test_connection_refused_raises_without_leaking_key(chapter):
    # A port that is guaranteed to be closed: bind then release.
    probe = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    probe.bind(("127.0.0.1", 0))
    _, port = probe.getsockname()
    probe.close()

    adapter = make_adapter(f"http://127.0.0.1:{port}")
    with pytest.raises(Exception) as caught:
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
