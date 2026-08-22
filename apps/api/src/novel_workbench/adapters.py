from __future__ import annotations

import collections.abc
import json
import os
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

from .models import Chapter

DEFAULT_PROVIDER = "deterministic-local"
OPENAI_COMPATIBLE_PROVIDER = "openai-compatible"

# Hard safety ceiling for a single provider response body, in bytes.
MAX_RESPONSE_BYTES = 1_000_000

# Default generation budget. Explicit `max_tokens` is always sent; the value
# is bounded in case an operator misconfigures the env var.
DEFAULT_MAX_TOKENS = 1024
MIN_MAX_TOKENS = 1
MAX_MAX_TOKENS = 1_000_000

# Default ceiling for the assembled user-context payload (whole chapter +
# instruction). Sending an unbounded chapter could be very expensive, so the
# adapter refuses to send anything above this instead of silently spending.
DEFAULT_MAX_INPUT_CHARS = 30_000
MIN_MAX_INPUT_CHARS = 1000


class ModelConfigurationError(RuntimeError):
    """Raised when a real provider is selected but required config is missing
    or invalid."""


class ModelRequestError(RuntimeError):
    """Raised when an OpenAI-compatible request fails.

    Covers HTTP status errors, network/timeout failures, oversized or
    malformed responses, truncated generations, and input above the
    configured context ceiling. Never carries upstream details or the API key.
    """


def _env(name: str, default: str | None = None) -> str | None:
    value = os.environ.get(name)
    if value is None:
        return default
    value = value.strip()
    return value if value else default


def _env_int(name: str, default: int) -> int:
    value = _env(name)
    if value is None:
        return default
    try:
        return int(value)
    except ValueError as error:
        raise ModelConfigurationError(f"{name} must be an integer, got {value!r}") from error


def _validate_base_url(url: str) -> str:
    """Validate and normalize a provider base URL.

    Only http(s) with a host is accepted and callers are expected to point it
    at the versioned API root (e.g. ``https://host/v1``), not at a specific
    endpoint such as ``/chat/completions`` (the adapter appends that itself).
    """
    stripped = url.rstrip("/")
    try:
        parsed = urllib.parse.urlsplit(stripped)
    except ValueError as error:
        raise ModelConfigurationError("openai-compatible base url is invalid") from error
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise ModelConfigurationError(
            "openai-compatible base url must use http(s) and include a host; "
            "fill it to the API version root (e.g. https://host/v1), not "
            "/chat/completions"
        )
    return stripped


def build_opener(proxy: str | None = None) -> urllib.request.OpenerDirector:
    """Return an opener with explicit proxy handling.

    By default the opener carries an explicit empty ``ProxyHandler`` so it
    never inherits the system/environment proxy. System proxies are only used
    when a proxy URL is passed explicitly (an opt-in via
    ``NOVEL_WORKBENCH_OPENAI_PROXY``).
    """
    if proxy:
        handler = urllib.request.ProxyHandler({"http": proxy, "https": proxy})
    else:
        handler = urllib.request.ProxyHandler({})
    return urllib.request.build_opener(handler)


class OpenAICompatibleModelAdapter:
    """OpenAI-compatible Chat Completions adapter.

    Reads nothing silently: every real request requires a base URL, a model
    name and an API key. Configuration errors surface as
    :class:`ModelConfigurationError`; request/parse failures surface as
    :class:`ModelRequestError`. The API key is only ever sent inside the
    Authorization header and is never embedded in raised messages.

    There is no automatic retry here: a single request is attempted once so a
    provider or network hiccup is not billed repeatedly. Whether to retry is
    an upper-layer decision.
    """

    provider_name = OPENAI_COMPATIBLE_PROVIDER

    def __init__(
        self,
        *,
        base_url: str,
        model: str,
        api_key: str,
        timeout_seconds: float = 60.0,
        max_tokens: int = DEFAULT_MAX_TOKENS,
        max_input_chars: int = DEFAULT_MAX_INPUT_CHARS,
        max_response_bytes: int = MAX_RESPONSE_BYTES,
        proxy: str | None = None,
    ) -> None:
        self.base_url = _validate_base_url(base_url)
        self.model = model
        self.api_key = api_key
        self.timeout_seconds = float(timeout_seconds)

        if not isinstance(max_tokens, int) or not (
            MIN_MAX_TOKENS <= max_tokens <= MAX_MAX_TOKENS
        ):
            raise ModelConfigurationError(
                f"max_tokens must be an int in [{MIN_MAX_TOKENS}, {MAX_MAX_TOKENS}]"
            )
        self.max_tokens = max_tokens

        if not isinstance(max_input_chars, int) or max_input_chars < MIN_MAX_INPUT_CHARS:
            raise ModelConfigurationError(
                f"max_input_chars must be an int >= {MIN_MAX_INPUT_CHARS}"
            )
        self.max_input_chars = max_input_chars

        if not isinstance(max_response_bytes, int) or max_response_bytes <= 0:
            raise ModelConfigurationError("max_response_bytes must be a positive int")
        self.max_response_bytes = max_response_bytes

        self._opener = build_opener(proxy)

    @classmethod
    def from_env(cls) -> "OpenAICompatibleModelAdapter":
        base_url = _env("NOVEL_WORKBENCH_OPENAI_BASE_URL")
        model = _env("NOVEL_WORKBENCH_OPENAI_MODEL")
        api_key = _env("NOVEL_WORKBENCH_OPENAI_API_KEY")
        missing = [
            name
            for name, value in (
                ("NOVEL_WORKBENCH_OPENAI_BASE_URL", base_url),
                ("NOVEL_WORKBENCH_OPENAI_MODEL", model),
                ("NOVEL_WORKBENCH_OPENAI_API_KEY", api_key),
            )
            if value in (None, "")
        ]
        if missing:
            raise ModelConfigurationError(
                "provider 'openai-compatible' selected but required config is "
                f"missing: {', '.join(missing)}"
            )
        max_tokens = _env_int("NOVEL_WORKBENCH_OPENAI_MAX_TOKENS", DEFAULT_MAX_TOKENS)
        max_input_chars = _env_int(
            "NOVEL_WORKBENCH_OPENAI_MAX_INPUT_CHARS", DEFAULT_MAX_INPUT_CHARS
        )
        proxy = _env("NOVEL_WORKBENCH_OPENAI_PROXY")
        return cls(
            base_url=base_url,
            model=model,
            api_key=api_key,
            max_tokens=max_tokens,
            max_input_chars=max_input_chars,
            proxy=proxy,
        )

    def generate(self, *, chapter: Chapter, instruction: str) -> str:
        payload = self._build_payload(chapter, instruction)
        raw = self._request(payload)
        return self._parse_content(raw)

    def stream_generate(
        self, *, chapter: Chapter, instruction: str
    ) -> collections.abc.Iterator[str]:
        """Generate with ``stream: true`` and yield content deltas as they
        arrive from the provider's SSE stream.

        Safety mirrors ``generate``: input context is bounded before sending,
        the accumulated output is capped at ``max_response_bytes``, a
        ``finish_reason=length`` truncation is refused (raising
        :class:`ModelRequestError`), and the API key never reaches error text.
        """
        payload = self._build_payload(chapter, instruction)
        payload["stream"] = True
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        url = f"{self.base_url}/chat/completions"
        request = urllib.request.Request(
            url,
            data=body,
            method="POST",
            headers={
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json",
            },
        )
        try:
            response = self._opener.open(request, timeout=self.timeout_seconds)
        except urllib.error.HTTPError as error:
            with error:
                pass
            raise ModelRequestError(
                self._sanitize(
                    f"openai-compatible provider returned HTTP {error.code}"
                )
            ) from error
        except (urllib.error.URLError, TimeoutError, OSError) as error:
            raise ModelRequestError(
                self._sanitize(
                    f"openai-compatible provider request failed: "
                    f"{error.__class__.__name__}"
                )
            ) from error

        total_bytes = 0
        truncated_finish_reason = False
        try:
            with response:
                for raw_line in response:
                    line = raw_line.decode("utf-8", errors="replace").strip()
                    if not line.startswith("data:"):
                        continue
                    data_text = line[len("data:"):].strip()
                    if data_text == "[DONE]":
                        break
                    try:
                        data = json.loads(data_text)
                    except json.JSONDecodeError:
                        continue
                    if not isinstance(data, dict):
                        continue
                    try:
                        choice = data["choices"][0]
                    except (KeyError, IndexError, TypeError):
                        continue
                    if not isinstance(choice, dict):
                        continue
                    finish = choice.get("finish_reason")
                    if finish == "length":
                        truncated_finish_reason = True
                    try:
                        delta = choice["delta"]
                        content = delta.get("content") if isinstance(delta, dict) else None
                    except (AttributeError, TypeError):
                        content = None
                    if not isinstance(content, str) or not content:
                        continue
                    total_bytes += len(content.encode("utf-8"))
                    if total_bytes > self.max_response_bytes:
                        raise ModelRequestError(
                            self._sanitize(
                                "openai-compatible provider stream exceeded the "
                                f"{self.max_response_bytes} byte limit"
                            )
                        )
                    yield content
        except (urllib.error.URLError, TimeoutError, OSError) as error:
            raise ModelRequestError(
                self._sanitize(
                    f"openai-compatible provider stream failed: "
                    f"{error.__class__.__name__}"
                )
            ) from error
        if truncated_finish_reason:
            raise ModelRequestError(
                self._sanitize(
                    "openai-compatible provider stream was truncated "
                    "(finish_reason=length); refusing truncated output"
                )
            )

    def normalize_outline(self, *, source_text: str, source_format: str) -> str:
        """Ask the provider to normalize a raw outline into schema-valid JSON.

        The system prompt instructs the model to output only JSON; the user
        payload wraps the source text. The returned string is the model's JSON
        text — schema validation happens in the service layer.
        """
        payload = self._build_outline_payload(source_text, source_format)
        raw = self._request(payload)
        return self._parse_content(raw)

    def _build_outline_payload(
        self, source_text: str, source_format: str
    ) -> dict[str, Any]:
        system = (
            "你是小说大纲解析引擎。只输出符合 JSON Schema 的 JSON，"
            "不输出任何解释。"
        )
        user = f"大纲（{source_format}）：\n{source_text}"
        if len(user) > self.max_input_chars:
            raise ModelRequestError(
                self._sanitize(
                    "input context exceeds the configured limit of "
                    f"{self.max_input_chars} characters; refusing to send the "
                    "full outline rather than silently spending on a huge prompt"
                )
            )
        return {
            "model": self.model,
            "max_tokens": self.max_tokens,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
        }

    def _request(self, payload: dict[str, Any]) -> str:
        """Send a chat-completions payload and return the decoded body.

        Centralizes the HTTP round trip shared by ``generate`` and
        ``normalize_outline``: request construction with the API key confined
        to the Authorization header, error mapping/sanitization, the response
        size gate, and UTF-8 decoding.
        """
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        url = f"{self.base_url}/chat/completions"
        request = urllib.request.Request(
            url,
            data=body,
            method="POST",
            headers={
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json",
            },
        )
        try:
            response = self._opener.open(request, timeout=self.timeout_seconds)
        except urllib.error.HTTPError as error:
            with error:
                pass  # ensure the error body is released
            raise ModelRequestError(
                self._sanitize(
                    f"openai-compatible provider returned HTTP {error.code}"
                )
            ) from error
        except (urllib.error.URLError, TimeoutError, OSError) as error:
            raise ModelRequestError(
                self._sanitize(
                    f"openai-compatible provider request failed: "
                    f"{error.__class__.__name__}"
                )
            ) from error

        with response:
            try:
                data = response.read(self.max_response_bytes + 1)
            except (urllib.error.URLError, TimeoutError, OSError, UnicodeError) as error:
                raise ModelRequestError(
                    self._sanitize(
                        f"openai-compatible provider response read failed: "
                        f"{error.__class__.__name__}"
                    )
                ) from error
            if len(data) > self.max_response_bytes:
                raise ModelRequestError(
                    self._sanitize(
                        "openai-compatible provider response exceeded the "
                        f"{self.max_response_bytes} byte limit"
                    )
                )
        try:
            return data.decode("utf-8")
        except UnicodeDecodeError as error:
            raise ModelRequestError(
                self._sanitize(
                    "openai-compatible provider returned an undecodable response"
                )
            ) from error

    def _build_payload(self, chapter: Chapter, instruction: str) -> dict[str, Any]:
        canon = chapter.canon_text or "（尚未有任何正文）"
        system = (
            "你是小说创作辅助引擎。基于给定章节正文续写，保持文风与设定一致，"
            "只输出续写正文，不输出解释。"
        )
        user = (
            f"章节标题：{chapter.title}\n"
            f"当前正文：\n{canon}\n\n"
            f"创作要求：{instruction}"
        )
        if len(user) > self.max_input_chars:
            raise ModelRequestError(
                self._sanitize(
                    "input context exceeds the configured limit of "
                    f"{self.max_input_chars} characters; refusing to send the "
                    "full chapter rather than silently spending on a huge prompt"
                )
            )
        return {
            "model": self.model,
            "max_tokens": self.max_tokens,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
        }

    def _parse_content(self, raw: str) -> str:
        try:
            data = json.loads(raw)
        except json.JSONDecodeError as error:
            raise ModelRequestError(
                self._sanitize("openai-compatible provider returned malformed JSON")
            ) from error
        if not isinstance(data, dict):
            raise ModelRequestError(
                self._sanitize("openai-compatible provider returned malformed response")
            )
        try:
            choice = data["choices"][0]
            content = choice["message"]["content"]
            finish_reason = choice.get("finish_reason")
        except (KeyError, IndexError, TypeError) as error:
            raise ModelRequestError(
                self._sanitize(
                    "openai-compatible provider response missing choices/message/content"
                )
            ) from error
        if finish_reason == "length":
            # The provider hit its token budget and stopped early. Treating
            # truncated text as a complete candidate would corrupt Canon, so
            # reject it instead.
            raise ModelRequestError(
                self._sanitize(
                    "openai-compatible provider response was truncated "
                    "(finish_reason=length); refusing truncated output"
                )
            )
        if not isinstance(content, str) or not content.strip():
            raise ModelRequestError(
                self._sanitize("openai-compatible provider returned empty content")
            )
        return content

    def _sanitize(self, message: str) -> str:
        # Defensive redaction: never let the key surface in any error text.
        if self.api_key and self.api_key in message:
            return message.replace(self.api_key, "[REDACTED]")
        return message


def basic_openai_adapter_from_env() -> OpenAICompatibleModelAdapter:
    return OpenAICompatibleModelAdapter.from_env()


def build_model_adapter() -> Any:
    """Build the configured model adapter, reading provider selection from env.

    The default is ``deterministic-local`` and needs no credentials. Selecting
    a real provider with missing config raises :class:`ModelConfigurationError`.

    Note: configuration is read once when this runs (at ``create_app`` /
    module import), so changing these env vars requires restarting the process.
    """
    provider = _env("NOVEL_WORKBENCH_MODEL_PROVIDER", DEFAULT_PROVIDER).lower()
    if provider == DEFAULT_PROVIDER:
        from .service import DeterministicModelAdapter

        return DeterministicModelAdapter()
    if provider == OPENAI_COMPATIBLE_PROVIDER:
        return OpenAICompatibleModelAdapter.from_env()
    raise ModelConfigurationError(
        f"unknown model provider {provider!r}; expected "
        f"'{DEFAULT_PROVIDER}' or '{OPENAI_COMPATIBLE_PROVIDER}'"
    )
