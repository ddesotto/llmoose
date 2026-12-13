"""Small OpenAI-compatible HTTP transport, defaulting to OpenRouter."""

from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass, field
from typing import Mapping, Sequence
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1"


class ProviderError(RuntimeError):
    """An inference request failed; this is not an invalid model action."""

    failure_kind = "provider_error"


class ModelIdentityMismatch(ProviderError):
    """The response came from a model or provider other than the pinned one."""

    failure_kind = "model_mismatch"

    def __init__(self, message: str, *, completion: "Completion | None" = None) -> None:
        super().__init__(message)
        self.completion = completion


@dataclass(frozen=True)
class Completion:
    text: str
    model: str = ""
    finish_reason: str | None = None
    usage: Mapping[str, object] = field(default_factory=dict)
    reasoning: str | None = None
    reasoning_details: tuple[Mapping[str, object], ...] = ()
    request_id: str | None = None
    provider: str | None = None


def _provider_key(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", name.split("/", 1)[0].lower())


def _error_message(exc: HTTPError, limit: int = 300) -> str:
    """The endpoint's JSON error.message, flattened and truncated; never headers."""
    try:
        message = json.loads(exc.read(64_000))["error"]["message"]
    except Exception:
        return ""
    if not isinstance(message, str):
        return ""
    message = " ".join(message.split())
    return message if len(message) <= limit else message[: limit - 1] + "…"


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


@dataclass(frozen=True)
class ChatCompletionProvider:
    model: str
    api_key: str = field(default="", repr=False)
    base_url: str = OPENROUTER_BASE_URL
    timeout: float = 60.0
    max_tokens: int = 1024
    temperature: float | None = 0.0
    include_reasoning: bool = False
    reasoning_max_tokens: int | None = None
    provider_order: str | None = None
    expected_models: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        url = urlsplit(self.base_url)
        if url.scheme not in {"http", "https"} or not url.netloc:
            raise ValueError("Base URL must be an HTTP(S) API base URL")
        if url.username or url.password or url.query or url.fragment:
            raise ValueError(
                "Base URL must not contain credentials, a query, or a fragment"
            )
        if not self.model.strip():
            raise ValueError("A model ID is required")
        if url.hostname == "openrouter.ai" and not self.api_key:
            raise ValueError("Set OPENROUTER_API_KEY before using OpenRouter")
        if not math.isfinite(self.timeout) or self.timeout <= 0:
            raise ValueError("Timeout must be finite and positive")
        if self.max_tokens < 1:
            raise ValueError("max_tokens must be positive")
        if self.reasoning_max_tokens is not None and not 0 < self.reasoning_max_tokens < self.max_tokens:
            raise ValueError("The reasoning budget must be positive and below max_tokens")
        if self.temperature is not None and (
            not math.isfinite(self.temperature) or not 0 <= self.temperature <= 2
        ):
            raise ValueError("Temperature must be between 0 and 2")
        if self.provider_order is not None:
            if url.hostname != "openrouter.ai":
                raise ValueError("Provider pinning requires the OpenRouter endpoint")
            if not _provider_key(self.provider_order):
                raise ValueError("Provider pin must be an OpenRouter provider slug")
        if any(not model.strip() for model in self.expected_models):
            raise ValueError("Expected model IDs must be nonempty")

    def __call__(
        self,
        messages: Sequence[Mapping[str, str]],
        *,
        response_format: Mapping[str, object] | None = None,
    ) -> Completion:
        headers = {"Content-Type": "application/json", "Accept": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        body = self.request_payload(messages, response_format=response_format)
        request = Request(
            self.base_url.rstrip("/") + "/chat/completions",
            data=json.dumps(body).encode("utf-8"),
            headers=headers,
            method="POST",
        )
        try:
            with build_opener(_NoRedirect()).open(
                request, timeout=self.timeout
            ) as response:
                payload = json.load(response)
        except HTTPError as exc:
            detail = _error_message(exc)
            hints = {
                401: "check the API key",
                402: "check account credits",
                403: "check model access",
                404: "check the model ID and base URL",
                429: "rate limited; retry later",
            }
            raise ProviderError(
                f"Inference HTTP {exc.code}: {hints.get(exc.code, 'check provider status and request settings')}"
                + (f" ({detail})" if detail else "")
            ) from None
        except (URLError, TimeoutError, OSError):
            raise ProviderError(
                "Inference connection failed or timed out; check the endpoint"
            ) from None
        except (ValueError, UnicodeError):
            raise ProviderError("Inference endpoint returned invalid JSON") from None
        try:
            if payload.get("error"):
                raise ProviderError("Inference endpoint returned an API error")
            choice = payload["choices"][0]
            if choice.get("error") or choice.get("finish_reason") == "error":
                raise ProviderError("Inference provider failed to generate a response")
            content = choice["message"]["content"]
            # A refusal or exhausted reasoning budget may have no text. Let the
            # policy count this as an invalid output, with the finish reason logged.
            if content is None:
                content = ""
            if not isinstance(content, str):
                raise TypeError
            usage = payload.get("usage") or {}
            if not isinstance(usage, dict):
                raise TypeError
            reasoning = choice["message"].get("reasoning")
            details = choice["message"].get("reasoning_details") or []
            if reasoning is not None and not isinstance(reasoning, str):
                raise TypeError
            if not isinstance(details, list) or any(
                not isinstance(d, dict) for d in details
            ):
                raise TypeError
            request_id = payload.get("id")
            if request_id is not None and not isinstance(request_id, str):
                raise TypeError
            served_by = payload.get("provider")
            if served_by is not None and not isinstance(served_by, str):
                raise TypeError
            completion = Completion(
                content,
                payload.get("model", self.model),
                choice.get("finish_reason"),
                usage,
                reasoning,
                tuple(details),
                request_id,
                served_by,
            )
        except (KeyError, IndexError, TypeError, AttributeError):
            raise ProviderError(
                "Inference response has no valid chat completion"
            ) from None
        self._check_identity(completion)
        return completion

    def _check_identity(self, completion: Completion) -> None:
        """Refuse output from anything other than the frozen model and provider."""
        if self.expected_models and completion.model not in self.expected_models:
            raise ModelIdentityMismatch(
                f"Returned model {completion.model!r} is not one of {list(self.expected_models)}",
                completion=completion,
            )
        # Routing (order=[pin], no fallbacks) guarantees the provider; an absent
        # provider field is recorded as unobserved, only a different one is refused.
        if (
            self.provider_order is not None
            and completion.provider is not None
            and _provider_key(completion.provider) != _provider_key(self.provider_order)
        ):
            raise ModelIdentityMismatch(
                f"Returned provider {completion.provider!r} does not match pin {self.provider_order!r}",
                completion=completion,
            )

    def request_payload(
        self,
        messages: Sequence[Mapping[str, str]],
        *,
        response_format: Mapping[str, object] | None = None,
    ) -> dict[str, object]:
        """The exact JSON body sent by this transport, without authorization headers."""
        body: dict[str, object] = {
            "model": self.model,
            "messages": list(messages),
            "stream": False,
            "max_tokens": self.max_tokens,
        }
        if self.temperature is not None:
            body["temperature"] = self.temperature
        reasoning: dict[str, object] = {}
        if self.include_reasoning:
            reasoning.update(enabled=True, exclude=False)
        if self.reasoning_max_tokens is not None:
            reasoning["max_tokens"] = self.reasoning_max_tokens
        if reasoning:
            body["reasoning"] = reasoning
        routing: dict[str, object] = {}
        if self.provider_order is not None:
            routing.update(order=[self.provider_order], allow_fallbacks=False)
        if response_format is not None:
            body["response_format"] = dict(response_format)
            if urlsplit(self.base_url).hostname == "openrouter.ai":
                routing["require_parameters"] = True
        if routing:
            body["provider"] = routing
        return body
