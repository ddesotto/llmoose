import json
from io import BytesIO

import pytest

from llmoose.agents.providers import (
    ChatCompletionProvider,
    ModelIdentityMismatch,
    ProviderError,
)


def test_pinned_request_omits_temperature_and_keeps_schema_routing():
    provider = ChatCompletionProvider(
        "openai/x", api_key="k", provider_order="openai", temperature=None,
    )
    body = provider.request_payload([], response_format={"type": "json_object"})
    assert "temperature" not in body
    assert body["provider"] == {
        "order": ["openai"], "allow_fallbacks": False, "require_parameters": True,
    }
    with pytest.raises(ValueError, match="OpenRouter"):
        ChatCompletionProvider("m", base_url="http://localhost:8000/v1", provider_order="x")


def _reply(model, provider):
    payload = {"model": model, "choices": [{"message": {"content": "1"}}]}
    if provider is not None:
        payload["provider"] = provider
    return payload


@pytest.mark.parametrize("model,served_by,ok", [
    ("v/m-2026", "Together", True),
    ("v/m-2027", "Together", False),
    ("v/m-2026", "Fireworks", False),
    ("v/m-2026", None, True),
])
def test_identity_check_refuses_unpinned_responses(monkeypatch, model, served_by, ok):
    class FakeOpener:
        def open(self, request, timeout):
            return BytesIO(json.dumps(_reply(model, served_by)).encode())

    monkeypatch.setattr("llmoose.agents.providers.build_opener", lambda *_: FakeOpener())
    provider = ChatCompletionProvider(
        "v/m", api_key="k", provider_order="together", expected_models=("v/m-2026",),
    )
    if ok:
        assert provider([]).provider == served_by
    else:
        with pytest.raises(ModelIdentityMismatch) as caught:
            provider([])
        assert caught.value.failure_kind == "model_mismatch"
        assert caught.value.completion.model == model
        assert caught.value.completion.provider == served_by


def test_http_errors_keep_the_endpoint_message_but_no_headers(monkeypatch):
    from urllib.error import HTTPError

    body = json.dumps({"error": {"message": "No endpoints found matching your data policy\n" + "x" * 500}})

    class FakeOpener:
        def open(self, request, timeout):
            raise HTTPError(request.full_url, 404, "Not Found", {"Authorization": "secret"},
                            BytesIO(body.encode()))

    monkeypatch.setattr("llmoose.agents.providers.build_opener", lambda *_: FakeOpener())
    provider = ChatCompletionProvider("v/m", api_key="test-secret", provider_order="deepseek")
    with pytest.raises(ProviderError) as caught:
        provider([])
    message = str(caught.value)
    assert "HTTP 404" in message and "No endpoints found matching your data policy x" in message
    assert "secret" not in message and len(message) < 400
