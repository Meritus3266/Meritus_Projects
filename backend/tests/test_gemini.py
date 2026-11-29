import asyncio
import json

import httpx
import pytest

from app.core.config import Settings
from app.services.gemini import (
    GeminiClassifier,
    ProviderBlocked,
    ProviderMisconfigured,
    ProviderRejected,
    ProviderRetryable,
)


def settings():
    return Settings(
        _env_file=None,
        supabase_url="http://x",
        supabase_anon_key="a",
        supabase_service_role_key="b",
        gemini_api_key="test-gemini-key",
        gemini_model="test-model",
    )


def answer(text, finish="STOP"):
    return {"candidates": [{"content": {"parts": [{"text": text}]}, "finishReason": finish}]}


def run(handler, description="great service"):
    async def go():
        transport = httpx.MockTransport(handler)
        async with httpx.AsyncClient(transport=transport) as http:
            ai = GeminiClassifier(settings(), http)
            return await ai.classify(description)

    return asyncio.run(go())


def test_success_returns_the_model_text():
    assert run(lambda r: httpx.Response(200, json=answer('{"a": 1}'))) == '{"a": 1}'


def test_request_shape():
    seen = {}

    def handler(request):
        seen["url"] = str(request.url)
        seen["key"] = request.headers["x-goog-api-key"]
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json=answer("{}"))

    run(handler, "customer said thanks")
    assert seen["url"] == "https://generativelanguage.googleapis.com/v1beta/models/test-model:generateContent"
    assert seen["key"] == "test-gemini-key"
    body = seen["body"]
    assert body["generationConfig"]["responseMimeType"] == "application/json"
    assert body["generationConfig"]["temperature"] == 0
    assert body["generationConfig"]["responseJsonSchema"]["required"] == ["sentiment", "confidence", "ambiguous"]
    assert "systemInstruction" in body
    sent_text = body["contents"][0]["parts"][0]["text"]
    assert "customer said thanks" in sent_text


def test_the_key_is_sent_in_a_header_not_the_url():
    seen = {}

    def handler(request):
        seen["url"] = str(request.url)
        return httpx.Response(200, json=answer("{}"))

    run(handler)
    assert "test-gemini-key" not in seen["url"]


def test_thinking_parts_are_ignored():
    data = {
        "candidates": [
            {
                "content": {"parts": [{"text": "private reasoning", "thought": True}, {"text": '{"ok": true}'}]},
                "finishReason": "STOP",
            }
        ]
    }
    assert run(lambda r: httpx.Response(200, json=data)) == '{"ok": true}'


@pytest.mark.parametrize("status", [429, 500, 503, 504, 408])
def test_temporary_statuses_are_retryable(status):
    with pytest.raises(ProviderRetryable):
        run(lambda r: httpx.Response(status, json={"error": {}}))


def test_retry_after_header_is_respected():
    with pytest.raises(ProviderRetryable) as info:
        run(lambda r: httpx.Response(429, headers={"retry-after": "42"}, json={}))
    assert info.value.retry_after == 42.0


@pytest.mark.parametrize("status", [401, 403, 404])
def test_key_or_model_problems_are_misconfiguration(status):
    with pytest.raises(ProviderMisconfigured):
        run(lambda r: httpx.Response(status, json={"error": {}}))


def test_bad_key_reported_as_http_400_is_misconfiguration():
    body = {"error": {"code": 400, "message": "API key not valid. Please pass a valid API key.", "status": "INVALID_ARGUMENT"}}
    with pytest.raises(ProviderMisconfigured):
        run(lambda r: httpx.Response(400, json=body))


def test_other_400_is_a_rejection_of_this_request():
    with pytest.raises(ProviderRejected):
        run(lambda r: httpx.Response(400, json={"error": {"message": "Request contains an invalid argument."}}))


def test_prompt_block_is_blocked():
    with pytest.raises(ProviderBlocked):
        run(lambda r: httpx.Response(200, json={"promptFeedback": {"blockReason": "SAFETY"}}))


@pytest.mark.parametrize("finish", ["SAFETY", "PROHIBITED_CONTENT", "BLOCKLIST", "SPII"])
def test_answer_blocks_are_blocked(finish):
    with pytest.raises(ProviderBlocked):
        run(lambda r: httpx.Response(200, json=answer("{}", finish)))


@pytest.mark.parametrize("finish", ["MAX_TOKENS", "OTHER"])
def test_truncated_or_odd_endings_are_retryable(finish):
    with pytest.raises(ProviderRetryable):
        run(lambda r: httpx.Response(200, json=answer("{", finish)))


@pytest.mark.parametrize("data", [{}, {"candidates": []}, answer("   ")])
def test_empty_answers_are_retryable(data):
    with pytest.raises(ProviderRetryable):
        run(lambda r: httpx.Response(200, json=data))


def test_network_errors_are_retryable():
    def handler(request):
        raise httpx.ConnectTimeout("slow")

    with pytest.raises(ProviderRetryable):
        run(handler)


def test_model_label_records_model_and_prompt_version():
    async def go():
        async with httpx.AsyncClient() as http:
            return GeminiClassifier(settings(), http).model_label

    assert asyncio.run(go()) == "test-model|sentiment-v1"
