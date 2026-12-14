"""Minimal SubQ API client (stdlib only). Never prints the key."""

from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request
from pathlib import Path

API_URL = "https://api.subq.ai/v1/chat/completions"
SAVANT = "subq-savant-1.4"

PRICE_IN_PER_M = 0.10
PRICE_OUT_PER_M = 0.50


DOTENV = Path(__file__).resolve().parents[2] / ".env"


def load_key() -> str:
    """The key comes from SUBQ_API_KEY in the environment, or from a .env file in the repo root."""
    value = os.environ.get("SUBQ_API_KEY")
    if value:
        return value
    if DOTENV.is_file():
        for line in DOTENV.read_text(encoding="utf-8").splitlines():
            name, _, rest = line.partition("=")
            if name.strip() == "SUBQ_API_KEY" and rest.strip():
                return rest.strip().strip("\"'")
    raise RuntimeError(
        "No SubQ API key found. Set SUBQ_API_KEY in the environment, "
        "or put SUBQ_API_KEY=... in a .env file in the repository root."
    )


def _post(url: str, body: dict) -> dict:
    key = load_key()
    request = urllib.request.Request(
        url,
        data=json.dumps(body).encode(),
        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=1800) as response:
            return json.load(response)
    except urllib.error.HTTPError as error:
        detail = error.read().decode(errors="replace")
        raise RuntimeError(f"HTTP {error.code}: {detail[:500]}") from error


def cost(usage: dict) -> float:
    tokens_in = usage.get("prompt_tokens", usage.get("input_tokens", 0)) or 0
    tokens_out = usage.get("completion_tokens", usage.get("output_tokens", 0)) or 0
    return round(
        tokens_in * PRICE_IN_PER_M / 1_000_000 + tokens_out * PRICE_OUT_PER_M / 1_000_000, 6
    )


def chat(
    model: str, messages: list[dict], max_tokens: int = 4000, reasoning_effort: str | None = None
) -> dict:
    start = time.time()
    body: dict = {"model": model, "messages": messages, "max_tokens": max_tokens}
    if reasoning_effort:
        body["reasoning_effort"] = reasoning_effort
    data = _post(API_URL, body)
    usage = data.get("usage", {})
    return {
        "text": data["choices"][0]["message"]["content"] or "",
        "usage": usage,
        "cost": cost(usage),
        "seconds": round(time.time() - start, 2),
    }
