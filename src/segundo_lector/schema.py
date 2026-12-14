"""Finding schema and tolerant JSON parsing for model output."""

from __future__ import annotations

import json
import re

_FENCE = re.compile(r"^```(?:json)?\s*|\s*```$", re.MULTILINE)


class SchemaError(ValueError):
    pass


def parse_json(text: str) -> dict:
    cleaned = _FENCE.sub("", text).strip()
    try:
        return json.loads(cleaned)
    except json.JSONDecodeError:
        start, end = cleaned.find("{"), cleaned.rfind("}")
        if start == -1 or end <= start:
            raise SchemaError("no JSON object in model output") from None
        try:
            return json.loads(cleaned[start : end + 1])
        except json.JSONDecodeError as error:
            raise SchemaError(f"invalid JSON: {error}") from error


def validate_findings(data: dict) -> list[dict]:
    """Return normalized findings or raise SchemaError listing every problem."""
    errors: list[str] = []
    findings = data.get("findings")
    if not isinstance(findings, list):
        raise SchemaError("missing findings list")
    normalized = []
    for index, item in enumerate(findings):
        if not isinstance(item, dict):
            errors.append(f"findings[{index}] is not an object")
            continue
        strategy = item.get("strategy")
        confidence = item.get("confidence")
        evidence = item.get("evidence")
        if not isinstance(strategy, str) or not strategy.strip():
            errors.append(f"findings[{index}].strategy missing")
        if not isinstance(confidence, (int, float)) or not 0 <= confidence <= 1:
            errors.append(f"findings[{index}].confidence must be 0..1")
        if not isinstance(evidence, list):
            errors.append(f"findings[{index}].evidence must be a list")
            evidence = []
        clean_evidence = []
        for j, citation in enumerate(evidence):
            if not isinstance(citation, dict):
                errors.append(f"findings[{index}].evidence[{j}] is not an object")
                continue
            message_id = citation.get("message_id")
            quote = citation.get("quote")
            if not isinstance(message_id, str) or not message_id:
                errors.append(f"findings[{index}].evidence[{j}].message_id missing")
            if not isinstance(quote, str) or not quote.strip():
                errors.append(f"findings[{index}].evidence[{j}].quote missing")
            clean_evidence.append(
                {"message_id": message_id, "quote": quote, "why": str(citation.get("why", ""))}
            )
        normalized.append(
            {"strategy": strategy, "confidence": confidence, "evidence": clean_evidence}
        )
    if errors:
        raise SchemaError("; ".join(errors))
    return normalized
