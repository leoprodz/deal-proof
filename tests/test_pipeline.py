import json
from pathlib import Path

from segundo_lector.documents import Document, save_documents
from segundo_lector.ingest import Email, write_jsonl
from segundo_lector.pipeline import PipelineConfig, run_pipeline


def client_returning(text: str):
    calls = []

    def call(model, messages, max_tokens=4000, reasoning_effort=None):
        calls.append(1)
        return {"text": text, "usage": {"prompt_tokens": 100, "completion_tokens": 20},
                "cost": 0.00002, "seconds": 0.1}

    call.calls = calls
    return call


def setup_case(tmp_path: Path, model_text: str) -> tuple[PipelineConfig, object]:
    emails = {
        "msg-1": Email(message_id="msg-1", custodian="jdoe", subject="Deal",
                       body="We deliberately created congestion in the south zone.",
                       sender="trader@example.com", source_path="/maildir/jdoe/inbox/1."),
    }
    write_jsonl(emails, tmp_path / "emails.jsonl")
    save_documents([Document("doc-1", "Report", "Load shift involves creating congestion.")],
                   tmp_path / "docs.json")
    (tmp_path / "bundle.txt").write_text(
        "--- MSG msg-1 2001-05-14 trader@example.com ---\nSubject: Deal\n\n"
        "We deliberately created congestion in the south zone.\n\n"
    )
    config = PipelineConfig(
        bundle=tmp_path / "bundle.txt",
        docs=tmp_path / "docs.json",
        emails=tmp_path / "emails.jsonl",
        out_dir=tmp_path / "run",
    )
    return config, client_returning(model_text)


VALID = json.dumps({"findings": [{"strategy": "load shift", "confidence": 0.9, "evidence": [
    {"message_id": "msg-1", "quote": "deliberately created congestion", "why": "admits it"},
    {"message_id": "doc-1", "quote": "involves creating congestion", "why": "report defines it"},
]}]})


def test_pipeline_end_to_end_and_idempotent(tmp_path):
    config, client = setup_case(tmp_path, VALID)
    first = run_pipeline(config, client=client)
    assert first["citations_valid"] == 2 and first["citations_total"] == 2
    assert (config.out_dir / "case-file.html").exists()
    assert (config.out_dir / "case-file.md").exists()

    def must_not_call(*args, **kwargs):
        raise AssertionError("model called again on a completed pipeline")

    second = run_pipeline(config, client=must_not_call)
    assert second["citations_valid"] == first["citations_valid"]
    assert len(client.calls) == 1


def test_invalid_citation_is_rejected_not_shown(tmp_path):
    bad = json.dumps({"findings": [{"strategy": "load shift", "confidence": 0.9, "evidence": [
        {"message_id": "msg-1", "quote": "we never did anything wrong", "why": "invented"},
    ]}]})
    config, client = setup_case(tmp_path, bad)
    result = run_pipeline(config, client=client)
    assert result["citations_valid"] == 0 and result["citations_total"] == 1
    markdown = (config.out_dir / "case-file.md").read_text()
    assert "Descartado" in markdown
    assert "> we never did anything wrong" not in markdown
