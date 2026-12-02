"""One-off check of the LUXIA connection. Uses a few tokens of the course credits.

Run it yourself, once, after putting your key in .env:

    python -m scripts.check_llm

It sends a tiny request (answer capped at 5 tokens) and shows the raw response
shape, so the adapter can be adjusted if needed. The key is never printed.
"""

from agent.llm import LLMError, LuxiaClient, extract_text
from core import config


def main() -> None:
    if not config.LLM_API_KEY:
        raise SystemExit("LLM_API_KEY is empty: put your key in the .env file first.")
    client = LuxiaClient(config.LLM_API_KEY, config.LLM_MODEL, config.LLM_ENDPOINT)
    print(f"Endpoint: {config.LLM_ENDPOINT}\nModel:    {config.LLM_MODEL}")
    raw = client._post({"model": config.LLM_MODEL, "stream": False, "max_tokens": 5, "temperature": 0,
                        "messages": [{"role": "user", "content": "Reply with the single word OK."}]})
    print(f"\nRaw response (first 600 characters):\n{raw[:600]}\n")
    try:
        print(f"Extracted answer: {extract_text(raw)!r}  ->  the adapter works.")
    except LLMError as exc:
        print(f"Could not extract the answer ({exc}). Send the raw response above (it contains no key).")


if __name__ == "__main__":
    main()
