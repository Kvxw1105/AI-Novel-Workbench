from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from typing import Any

from .models import Chapter

DEFAULT_PROVIDER = "deterministic-local"
OPENAI_COMPATIBLE_PROVIDER = "openai-compatible"


class ModelConfigurationError(RuntimeError):
    """Raised when a real provider is selected but required config is missing."""


class ModelRequestError(RuntimeError):
    """Raised when an OpenAI-compatible request fails (status, network, timeout)."""


def _env(name: str, default: str | None = None) -> str | None:
    value = os.environ.get(name)
    if value is None:
        return default
    value = value.strip()
    return value if value else default


class OpenAICompatibleModelAdapter:
    """OpenAI-compatible Chat Completions adapter.

    Reads nothing silently: every real request requires a base URL, a model
    name and an API key. Configuration errors surface as
    ``ModelConfigurationError``; request/parse failures surface as
    ``ModelRequestError``. The API key is only ever sent inside the
    Authorization header and is never embedded in raised messages.
    """

    provider_name = OPENAI_COMPATIBLE_PROVIDER

    def __init__(
        self,
        *,
        base_url: str,
        model: str,
        api_key: str,
        timeout_seconds: float = 60.0,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.api_key = api_key
        self.timeout_seconds = float(timeout_seconds)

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
        return cls(base_url=base_url, model=model, api_key=api_key)  # type: ignore[arg-type]

    def generate(self, *, chapter: Chapter, instruction: str) -> str:
        payload = self._build_payload(chapter, instruction)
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
            with urllib.request.urlopen(request, timeout=self.timeout_seconds) as response:
                raw = response.read().decode("utf-8")
        except urllib.error.HTTPError as error:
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
        return self._parse_content(raw)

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
        return {
            "model": self.model,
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
            choices = data["choices"]
            content = choices[0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as error:
            raise ModelRequestError(
                self._sanitize(
                    "openai-compatible provider response missing choices/message/content"
                )
            ) from error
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
    a real provider with missing config raises :class:`ModelConfigurationError`
    so the failure is loud rather than an implicit fallback to the local stub.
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
