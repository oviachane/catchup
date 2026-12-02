import json

import pytest

from agent.llm import LLMError, LuxiaClient, complete_json, extract_text, parse_json


def completion(text):
    return {"id": "x", "object": "chat.completion", "choices": [{"index": 0, "message": {"role": "assistant", "content": text}}]}


def test_extract_plain_completion():
    assert extract_text(json.dumps(completion("hello"))) == "hello"


def test_extract_wrapped_in_data():
    assert extract_text(json.dumps({"data": completion("hi")})) == "hi"


def test_extract_stream_chunks():
    chunks = [{"object": "chat.completion.chunk", "choices": [{"delta": {"content": piece}}]} for piece in ("Hel", "lo")]
    raw = "\n\n".join(f"data: {json.dumps(c)}" for c in chunks) + "\n\ndata: [DONE]\n"
    assert extract_text(raw) == "Hello"


def test_extract_stream_chunks_wrapped_in_data():
    raw = "data: " + json.dumps({"data": {"choices": [{"delta": {"content": "ok"}}]}})
    assert extract_text(raw) == "ok"


def test_extract_unknown_format():
    with pytest.raises(LLMError):
        extract_text('{"error": "quota exceeded"}')


def test_parse_json_tolerates_fences_and_text():
    assert parse_json('```json\n{"a": 1}\n```') == {"a": 1}
    assert parse_json('Sure! {"a": {"b": 2}} Hope it helps') == {"a": {"b": 2}}
    with pytest.raises(ValueError):
        parse_json("no json here")


class Scripted:
    name = "scripted"

    def __init__(self, *answers):
        self.answers, self.calls = list(answers), []

    def complete(self, messages, max_tokens=1000, temperature=0.2):
        self.calls.append(messages)
        return self.answers.pop(0)


def test_complete_json_retries_once():
    llm = Scripted("not json", '{"ok": true}')
    assert complete_json(llm, [{"role": "user", "content": "x"}]) == {"ok": True}
    assert len(llm.calls) == 2


def test_complete_json_gives_up_after_retry():
    with pytest.raises(LLMError):
        complete_json(Scripted("nope", "still nope"), [{"role": "user", "content": "x"}])


def test_luxia_requires_key():
    with pytest.raises(LLMError):
        LuxiaClient("", "gpt-4.1-mini", "https://example.invalid")


def test_luxia_request_format(monkeypatch):
    client = LuxiaClient("secret", "gpt-4.1-mini", "https://example.invalid")
    sent = {}

    def fake_post(body):
        sent.update(body)
        return json.dumps(completion("pong"))

    monkeypatch.setattr(client, "_post", fake_post)
    assert client.complete([{"role": "user", "content": "ping"}], max_tokens=50) == "pong"
    assert sent["model"] == "gpt-4.1-mini" and sent["stream"] is False and sent["max_tokens"] == 50


def test_tests_cannot_reach_the_real_api():
    client = LuxiaClient("secret", "gpt-4.1-mini", "https://example.invalid")
    with pytest.raises(AssertionError):
        client.complete([{"role": "user", "content": "x"}])


def test_unknown_provider_is_an_error_not_a_silent_mock(monkeypatch):
    from agent.llm import get_client
    from core import config

    monkeypatch.setattr(config, "LLM_PROVIDER", 'luxia   <- some comment')
    with pytest.raises(LLMError, match="must be"):
        get_client()
