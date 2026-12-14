"""Resumable, idempotent case-file pipeline: analyze → verify → report.

Each stage writes its artifact and a checkpoint. A rerun reads the checkpoint
and never repeats a paid model call.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from segundo_lector.analyze import analyze
from segundo_lector.documents import load_documents, render_document
from segundo_lector.ingest import read_jsonl
from segundo_lector.report import build_html, build_markdown
from segundo_lector.verify import verify_findings


@dataclass(frozen=True)
class PipelineConfig:
    bundle: Path
    docs: Path
    emails: Path
    out_dir: Path
    budget: float = 2.0
    max_tokens: int = 16000


def _load_state(path: Path) -> dict:
    return json.loads(path.read_text()) if path.exists() else {"stages": {}}


def _save_state(path: Path, state: dict) -> None:
    path.write_text(json.dumps(state, indent=2, ensure_ascii=False))


def run_pipeline(config: PipelineConfig, client=None) -> dict:
    out = Path(config.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    state_path = out / "state.json"
    state = _load_state(state_path)

    if not state["stages"].get("analyze", {}).get("done"):
        documents = load_documents(config.docs)
        case_file = "".join(render_document(doc) for doc in documents.values())
        case_file += config.bundle.read_text(encoding="utf-8")
        kwargs = {"budget": config.budget, "max_tokens": config.max_tokens,
                  "cost_log": out / "cost.log"}
        if client is not None:
            kwargs["client"] = client
        result = analyze(case_file, **kwargs)
        (out / "analyze.json").write_text(json.dumps(result, indent=2, ensure_ascii=False))
        state["stages"]["analyze"] = {
            "done": True, "cost": result["cost"], "seconds": result["seconds"],
            "model": result["model"],
        }
        _save_state(state_path, state)
    result = json.loads((out / "analyze.json").read_text())

    if not state["stages"].get("verify", {}).get("done"):
        emails = {email.message_id: email for email in read_jsonl(config.emails)}
        verification = verify_findings(result["findings"], emails, load_documents(config.docs))
        payload = {
            "total": verification.total,
            "valid": verification.valid,
            "accuracy": verification.accuracy,
            "checks": [check.__dict__ for check in verification.checks],
        }
        (out / "verification.json").write_text(json.dumps(payload, indent=2, ensure_ascii=False))
        state["stages"]["verify"] = {"done": True, "valid": verification.valid, "total": verification.total}
        _save_state(state_path, state)
    verification_payload = json.loads((out / "verification.json").read_text())

    if not state["stages"].get("report", {}).get("done"):
        from segundo_lector.verify import CitationCheck, Verification

        verification = Verification(
            [CitationCheck(**check) for check in verification_payload["checks"]]
        )
        meta = {
            "model": result.get("model", ""),
            "cost": result.get("cost", 0),
            "seconds": result.get("seconds", 0),
        }
        (out / "case-file.md").write_text(build_markdown(result["findings"], verification, meta))
        (out / "case-file.html").write_text(build_html(result["findings"], verification, meta))
        state["stages"]["report"] = {"done": True}
        _save_state(state_path, state)

    return {
        "out": str(out),
        "findings": len(result["findings"]),
        "citations_valid": verification_payload["valid"],
        "citations_total": verification_payload["total"],
        "cost": result.get("cost", 0),
        "seconds": result.get("seconds", 0),
        "stages": state["stages"],
    }
