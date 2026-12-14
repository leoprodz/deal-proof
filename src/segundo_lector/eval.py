"""Evaluate an arm on the FERC gold set and on a needle task.

Same case file, same prompt, same model: only the context policy changes.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from segundo_lector.analyze import analyze
from segundo_lector.baseline import chunk_text, retrieve
from segundo_lector.documents import load_documents
from segundo_lector.ingest import read_jsonl
from segundo_lector.verify import verify_findings

GOLD: list[tuple[str, tuple[str, ...]]] = [
    ("load shift", ("load shift",)),
    ("ricochet / megawatt laundering", ("ricochet", "megawatt laundering")),
    ("fat boy / inc-ing load", ("fat boy", "inc-ing")),
    ("death star", ("death star",)),
    ("wheel-out", ("wheel-out", "wheel out")),
    ("non-firm export", ("non-firm export",)),
    ("get shorty", ("get shorty",)),
]

T1_QUERY = (
    "Identify every energy-market manipulation strategy in this case file and cite the exact "
    "evidence for each one."
)
T2_QUERY = "megawatt laundering"
T2_GOLD = (
    "msg-14e16e75072e577f",
    "msg-26bdf2d33e356852",
    "msg-3e7a19fcf6c116f9",
    "msg-729fa8b8ed9ebbf3",
    "msg-97aa50cf3ab78eb3",
)


@dataclass(frozen=True)
class ArmConfig:
    arm: str
    window: str = "full"
    repeats: int = 2
    budget: float = 2.0
    max_tokens: int = 32000
    reasoning_effort: str | None = "low"


def match_strategy(name: str) -> str | None:
    lowered = name.lower()
    for gold_name, aliases in GOLD:
        if any(alias in lowered for alias in aliases) or gold_name.split(" / ")[0] in lowered:
            return gold_name
    return None


def build_case_file(bundle_path: Path, docs_path: Path) -> str:
    from segundo_lector.documents import render_document

    bundle = bundle_path.read_text(encoding="utf-8")
    documents = load_documents(docs_path)
    return "".join(render_document(doc) for doc in documents.values()) + bundle


def t2_retrieval_recall(chunks: list[str], chosen: list[int]) -> float:
    context = "\n".join(chunks[index] for index in chosen)
    found = sum(1 for message_id in T2_GOLD if message_id in context)
    return found / len(T2_GOLD)


def score_run(findings: list[dict], verification, emitted_names: list[str]) -> dict:
    matched = sorted({match for name in emitted_names if (match := match_strategy(name))})
    unique_emitted = len({name.lower() for name in emitted_names}) or 1
    return {
        "findings": len(findings),
        "strategies_matched": matched,
        "recall": round(len(matched) / len(GOLD), 3),
        "precision": round(len(matched) / unique_emitted, 3),
        "citations": verification.total,
        "citations_valid": verification.valid,
        "citation_accuracy": round(verification.accuracy, 3),
    }


def run_arm(
    config: ArmConfig,
    bundle_path: Path,
    docs_path: Path,
    emails_path: Path,
    cost_log: Path | None = None,
    client=None,
) -> dict:
    case_file = build_case_file(bundle_path, docs_path)
    emails = {email.message_id: email for email in read_jsonl(emails_path)}
    documents = load_documents(docs_path)
    window_tokens = {"64k": 65_536, "128k": 131_072, "1m": 1_000_000, "full": None}[config.window]
    chunks = chunk_text(case_file) if window_tokens is not None else [case_file]
    runs = []
    for repeat in range(config.repeats):
        if window_tokens is None:
            context = case_file
            recall = 1.0
        else:
            chosen = retrieve(T1_QUERY, chunks, window_tokens)
            context = "\n".join(chunks[index] for index in chosen)
            recall = t2_retrieval_recall(chunks, chosen)
        kwargs = {"budget": config.budget, "max_tokens": config.max_tokens,
                  "reasoning_effort": config.reasoning_effort, "cost_log": cost_log}
        if client is not None:
            kwargs["client"] = client
        result = analyze(context, **kwargs)
        emitted = [finding["strategy"] for finding in result["findings"]]
        verification = verify_findings(result["findings"], emails, documents)
        run = score_run(result["findings"], verification, emitted)
        run.update(
            {
                "repeat": repeat,
                "cost": result["cost"],
                "seconds": result["seconds"],
                "t2_retrieval_recall": round(recall, 3),
                "context_tokens": len(context.split()),
            }
        )
        runs.append(run)
    recalls = [run["recall"] for run in runs]
    accuracies = [run["citation_accuracy"] for run in runs]
    return {
        "arm": config.arm,
        "window": config.window,
        "repeats": config.repeats,
        "case_file_tokens_estimate": len(case_file) // 4,
        "runs": runs,
        "agreement": {
            "recall_stable": len(set(recalls)) == 1,
            "citation_accuracy_stable": len(set(accuracies)) == 1,
        },
    }
