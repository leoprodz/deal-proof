"""Run one long-context analysis call with a hard budget guard."""

from __future__ import annotations

import time
from datetime import UTC, datetime
from pathlib import Path

from segundo_lector import api
from segundo_lector.prompts import build_messages
from segundo_lector.schema import parse_json, validate_findings
from segundo_lector.tokens import token_estimate

BUDGET_MARGIN = 1.3


class BudgetExceeded(RuntimeError):
    pass


def estimate_cost(tokens_in: int, max_tokens_out: int) -> float:
    return round(
        tokens_in * api.PRICE_IN_PER_M / 1_000_000
        + max_tokens_out * api.PRICE_OUT_PER_M / 1_000_000,
        6,
    )


def analyze(
    bundle: str,
    budget: float = 2.0,
    max_tokens: int = 4000,
    model: str = api.SAVANT,
    reasoning_effort: str | None = None,
    client=api.chat,
    cost_log: Path | None = None,
    retries: int = 3,
) -> dict:
    estimated_in = int(token_estimate(bundle) * BUDGET_MARGIN)
    estimate = estimate_cost(estimated_in, max_tokens)
    if estimate > budget:
        raise BudgetExceeded(
            f"estimated ${estimate:.4f} exceeds budget ${budget:.2f} "
            f"({estimated_in} input tokens + {max_tokens} output)"
        )
    messages = build_messages(bundle)
    last_error: Exception | None = None
    for attempt in range(retries):
        try:
            response = client(
                model, messages, max_tokens=max_tokens, reasoning_effort=reasoning_effort
            )
            if not response["text"].strip():
                raise RuntimeError(
                    "empty model output: reasoning likely consumed the whole max_tokens="
                    f"{max_tokens}; raise max_tokens or lower reasoning effort"
                )
            findings = validate_findings(parse_json(response["text"]))
            result = {
                "findings": findings,
                "usage": response.get("usage", {}),
                "cost": response.get("cost", api.cost(response.get("usage", {}))),
                "seconds": response.get("seconds", 0),
                "model": model,
                "estimated_input_tokens": estimated_in,
            }
            if cost_log is not None:
                cost_log.parent.mkdir(parents=True, exist_ok=True)
                with cost_log.open("a", encoding="utf-8") as handle:
                    handle.write(
                        f"{datetime.now(UTC).isoformat()} model={model} "
                        f"cost=${result['cost']:.4f} seconds={result['seconds']} "
                        f"findings={len(findings)}\n"
                    )
            return result
        except Exception as error:  # noqa: BLE001 - retried, then raised
            last_error = error
            if attempt < retries - 1:
                time.sleep(5 * (attempt + 1))
    raise RuntimeError(f"analysis failed after {retries} attempts: {last_error}")
