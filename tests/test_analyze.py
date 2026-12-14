import pytest

from segundo_lector.analyze import BudgetExceeded, analyze, estimate_cost
from segundo_lector.schema import SchemaError, parse_json, validate_findings


def fake_client(text: str):
    calls = []

    def call(model, messages, max_tokens=4000, reasoning_effort=None):
        calls.append((model, messages, max_tokens))
        return {"text": text, "usage": {"prompt_tokens": 1000, "completion_tokens": 100},
                "cost": 0.0002, "seconds": 1.5}

    call.calls = calls
    return call


VALID = '{"findings": [{"strategy": "load shift", "confidence": 0.8, "evidence": [{"message_id": "msg-1", "quote": "q", "why": "w"}]}]}'


def test_parse_json_tolerates_fences_and_prose():
    assert parse_json("```json\n" + VALID + "\n```")["findings"]
    assert parse_json("Here it is: " + VALID + " done")["findings"]


def test_parse_json_rejects_garbage():
    with pytest.raises(SchemaError):
        parse_json("no json here")


def test_validate_reports_every_problem():
    with pytest.raises(SchemaError) as error:
        validate_findings({"findings": [{"strategy": "", "confidence": 2, "evidence": [{}]}]})
    assert "strategy" in str(error.value) and "confidence" in str(error.value)


def test_budget_guard_stops_before_calling():
    client = fake_client(VALID)
    with pytest.raises(BudgetExceeded):
        analyze("x " * 1_000_000, budget=0.01, client=client)
    assert client.calls == []


def test_analyze_parses_and_logs(tmp_path):
    log = tmp_path / "cost.log"
    result = analyze("small bundle", budget=1.0, client=fake_client(VALID), cost_log=log)
    assert result["findings"][0]["strategy"] == "load shift"
    assert result["cost"] == 0.0002
    assert "cost=$0.0002" in log.read_text()


def test_empty_output_fails_with_root_cause():
    client = fake_client("")
    with pytest.raises(RuntimeError) as error:
        analyze("small bundle", budget=1.0, client=client)
    assert "empty model output" in str(error.value)


def test_estimate_cost_scales():
    assert estimate_cost(1_000_000, 0) == pytest.approx(0.10)
    assert estimate_cost(0, 1_000_000) == pytest.approx(0.50)
