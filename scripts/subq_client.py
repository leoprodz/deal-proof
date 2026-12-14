"""Shared client for the held-out runners. Stdlib only.

The API key comes from SUBQ_API_KEY in the environment and nowhere else; it is never printed or
written. Before EVERY request the client checks that Savant text input is still free
(docs.subq.ai models page contains "Text input (Free)"); if not, it stops and makes no call.
Limits we kept: 10 concurrent requests, 5.5M input tokens per minute (not reached), a 75 s wait
after HTTP 429, timeouts 300-450 s, reply cap 16,384 tokens on a first attempt and 32,000 on a retry.
"""

from __future__ import annotations

import json
import os
import threading
import time
import urllib.error
import urllib.request

API_URL = "https://api.subq.ai/v1/chat/completions"
MODEL = "subq-savant-1.4"
PRICING_URL = "https://docs.subq.ai/markdown/using-the-api/models.md"
TIMEOUT = int(os.environ.get("CAL_TIMEOUT", "450"))
RETRY_WAIT = int(os.environ.get("CAL_RETRY_WAIT", "75"))
MAX_ATTEMPTS = int(os.environ.get("CAL_MAX_ATTEMPTS", "3"))
EFFORT = os.environ.get("CAL_EFFORT", "high")
SLOTS = threading.BoundedSemaphore(int(os.environ.get("SUBQ_MAX_CONCURRENT", "10")))
_LOCAL = threading.local()


def pricing_is_free() -> tuple[bool, str]:
    req = urllib.request.Request(PRICING_URL, headers={"User-Agent": "curl/8"})
    text = urllib.request.urlopen(req, timeout=60).read().decode()
    return "Text input (Free)" in text, "Text input (Free) " + ("present" if "Text input (Free)" in text else "ABSENT")


def key() -> str:
    value = os.environ.get("SUBQ_API_KEY", "")
    if not value:
        raise SystemExit("Set SUBQ_API_KEY in the environment (it is read from nowhere else).")
    return value


def chat_once(messages: list[dict], max_tokens: int, effort: str) -> dict:
    body = {"model": MODEL, "messages": messages, "max_tokens": max_tokens, "reasoning_effort": effort}
    req = urllib.request.Request(API_URL, data=json.dumps(body).encode(), method="POST",
                                 headers={"Authorization": f"Bearer {key()}", "Content-Type": "application/json"})
    start = time.time()
    with SLOTS, urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
        data = json.load(resp)
    return {"text": data["choices"][0]["message"]["content"] or "", "usage": data.get("usage", {}),
            "seconds": round(time.time() - start, 2)}


def call(messages: list[dict], events: list[str], max_tokens: int, effort: str | None = None) -> dict:
    """One request with the pricing guard before every attempt; 429 and 5xx wait RETRY_WAIT seconds."""
    effort = effort or getattr(_LOCAL, "effort", EFFORT)
    timeouts = 0
    for attempt in range(MAX_ATTEMPTS):
        ok, line = pricing_is_free()
        if not ok:
            raise SystemExit(f"PRICING NOT FREE, stopping without a call: {line}")
        try:
            return chat_once(messages, max_tokens, effort)
        except urllib.error.HTTPError as error:
            events.append(f"HTTP {error.code} attempt {attempt + 1}: {error.read().decode(errors='replace')[:160]}")
            if error.code != 429 and error.code < 500:
                raise
        except (TimeoutError, urllib.error.URLError, OSError) as error:
            timeouts += 1
            events.append(f"hang/timeout {timeouts} ({type(error).__name__}) attempt {attempt + 1}")
            if timeouts >= 2:
                raise
        print(f"  retry in {RETRY_WAIT}s: {events[-1]}", flush=True)
        time.sleep(RETRY_WAIT)
    raise RuntimeError(f"gave up after {MAX_ATTEMPTS} attempts")


def rival_call(messages: list[dict], effort: str, attempt: int = 0) -> dict:
    """The signature the rival expects: effort per stage, 16,384 first attempt, 32,000 on retries."""
    return call(messages, [], 16384 if attempt == 0 else 32000, effort)
