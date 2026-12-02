"""LLM adapter: one small interface, two implementations.

- `LuxiaClient` calls the LUXIA Platform API (OpenAI-compatible format, key in
  an `apikey` header). It is only used when LLM_PROVIDER=luxia.
- `MockLLM` (agent/mock_llm.py) answers offline with simple rules: no network,
  no credits. It is the default and is always used by the tests.

The agent only needs `complete(messages) -> str`; `complete_json` adds JSON
parsing with one retry.
"""

from __future__ import annotations

import json
import re
from typing import Protocol

from core import config

Message = dict[str, str]  # {"role": "system" | "user" | "assistant", "content": "..."}


class LLMError(Exception):
    """The model could not be reached or did not give a usable answer."""


class LLMClient(Protocol):
    name: str

    def complete(self, messages: list[Message], max_tokens: int = 1000, temperature: float = 0.2) -> str: ...


# --------------------------------------------------------------------------
# LUXIA
# --------------------------------------------------------------------------

def extract_text(raw: str) -> str:
    """Get the generated text out of a response body, whatever its shape.

    Accepts a single completion (`choices[0].message.content`), optionally
    wrapped in `data`, or a stream of chunks (`data: {...}` lines whose
    `choices[0].delta.content` pieces are joined).
    """
    raw = raw.strip()
    try:
        body = json.loads(raw)
    except json.JSONDecodeError:
        body = None

    if isinstance(body, dict):
        body = body.get("data", body) if "choices" not in body else body
        choices = body.get("choices") or []
        if choices:
            choice = choices[0]
            content = (choice.get("message") or {}).get("content") or (choice.get("delta") or {}).get("content")
            if content is not None:
                return content
        raise LLMError(f"Unexpected response format: {raw[:200]}")

    # Server-sent events: one "data: {...}" line per chunk.
    pieces = []
    for line in raw.splitlines():
        line = line.strip()
        if not line.startswith("data:"):
            continue
        payload = line[len("data:"):].strip()
        if payload == "[DONE]":
            break
        try:
            chunk = json.loads(payload)
        except json.JSONDecodeError:
            continue
        chunk = chunk.get("data", chunk) if "choices" not in chunk else chunk
        for choice in chunk.get("choices") or []:
            pieces.append((choice.get("delta") or {}).get("content") or "")
    if pieces:
        return "".join(pieces)
    raise LLMError(f"Unexpected response format: {raw[:200]}")


class LuxiaClient:
    """LUXIA Platform chat completions (course-provided credits)."""

    def __init__(self, api_key: str, model: str, endpoint: str, timeout: float = 60):
        if not api_key:
            raise LLMError("LLM_API_KEY is empty. Put your key in the .env file.")
        self.api_key, self.model, self.endpoint, self.timeout = api_key, model, endpoint, timeout
        self.name = f"LUXIA · {model}"

    def _post(self, body: dict) -> str:
        import requests

        try:
            response = requests.post(
                self.endpoint,
                headers={"apikey": self.api_key, "Content-Type": "application/json"},
                json=body,
                timeout=self.timeout,
            )
        except requests.RequestException as exc:
            raise LLMError(f"Could not reach the AI service: {exc.__class__.__name__}") from exc
        if response.status_code != 200:
            # Never echo the request: it contains the key in its headers.
            raise LLMError(f"The AI service answered with HTTP {response.status_code}: {response.text[:200]}")
        return response.text

    def complete(self, messages: list[Message], max_tokens: int = 1000, temperature: float = 0.2) -> str:
        body = {"model": self.model, "messages": messages, "stream": False,
                "max_tokens": max_tokens, "temperature": temperature}
        return extract_text(self._post(body))


# --------------------------------------------------------------------------
# JSON answers
# --------------------------------------------------------------------------

def parse_json(text: str) -> dict:
    """Read a JSON object from a model answer, tolerating ```json fences or extra text."""
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip())
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end <= start:
        raise ValueError("no JSON object found")
    value = json.loads(text[start:end + 1])
    if not isinstance(value, dict):
        raise ValueError("the JSON value is not an object")
    return value


def complete_json(llm: LLMClient, messages: list[Message], max_tokens: int = 1000,
                  temperature: float = 0.0) -> dict:
    """Ask for a JSON object; if the answer is not valid JSON, ask once more.

    Temperature 0 makes the answers as repeatable as possible.
    """
    answer = llm.complete(messages, max_tokens=max_tokens, temperature=temperature)
    try:
        return parse_json(answer)
    except (ValueError, json.JSONDecodeError) as exc:
        retry = messages + [
            {"role": "assistant", "content": answer},
            {"role": "user", "content": f"Your answer was not valid JSON ({exc}). "
                                        "Reply again with the JSON object only, nothing else."},
        ]
        try:
            return parse_json(llm.complete(retry, max_tokens=max_tokens, temperature=temperature))
        except (ValueError, json.JSONDecodeError) as exc2:
            raise LLMError("The AI answer could not be read as JSON.") from exc2


def get_client() -> LLMClient:
    """The client chosen in .env (LLM_PROVIDER), mock by default."""
    if config.LLM_PROVIDER == "luxia":
        return LuxiaClient(config.LLM_API_KEY, config.LLM_MODEL, config.LLM_ENDPOINT)
    if config.LLM_PROVIDER == "mock":
        from agent.mock_llm import MockLLM

        return MockLLM()
    # Never fall back silently: the student would believe the real model is being used.
    raise LLMError(f"LLM_PROVIDER in .env must be \"mock\" or \"luxia\" (found {config.LLM_PROVIDER[:30]!r}). "
                   "Keep only the value on that line, without any comment after it.")
