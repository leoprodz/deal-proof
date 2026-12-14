"""Offline scorer for the held-out chain experiment. No model, no network.

    python3 scripts/score_heldout.py --runs <runs dir> --fixture results/heldout-20261214 [--set main]

Reads saved model replies (`<arm>__<layout>__r<k>.json` for whole and oracle; `rival__<layout>__r<k>/final.json`
for the rival), scores them against the ground-truth manifest by code, and prints one line per run.
Operational failures (error, empty reply) are listed apart from wrong answers.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from segundo_lector import heldout as h


def load_sources(fixture: Path, setname: str, layout: str) -> dict[str, str]:
    text = (fixture / setname / f"room-{layout}.txt").read_text(encoding="utf-8")
    from segundo_lector.calibrate import items_from_text
    return {i["id"]: i["text"] for i in items_from_text(text)}


def run_record(path: Path) -> dict:
    """Return {parsed, ok, failure, usage, seconds} for one saved run."""
    if path.is_dir():
        summ = json.loads((path / "summary.json").read_text()) if (path / "summary.json").exists() else {}
        final = path / "final.json"
        parsed = json.loads(final.read_text()) if final.exists() else None
        if (parsed is not None and summ.get("all_documents_read") is False
                and not path.name.startswith(("rivalx", "rival2"))):
            return {"parsed": None, "ok": False,
                    "failure": (f"incomplete: {summ.get('documents_in_records')} of {summ.get('documents')} "
                                f"documents read, {summ.get('calls_skipped_budget')} calls skipped (budget)"),
                    "usage": {"prompt_tokens": summ.get("input_tokens"),
                              "completion_tokens": summ.get("output_tokens")},
                    "seconds": summ.get("seconds"), "calls": summ.get("calls"),
                    "operational_calls_lost": summ.get("calls_skipped_budget"),
                    "all_documents_read": False}
        failed = summ.get("calls_failed", 0) + summ.get("calls_skipped_budget", 0) + summ.get("calls_empty", 0)
        return {"parsed": parsed, "ok": parsed is not None,
                "failure": None if parsed is not None else "no final answer",
                "usage": {"prompt_tokens": summ.get("input_tokens"), "completion_tokens": summ.get("output_tokens")},
                "seconds": summ.get("seconds"), "calls": summ.get("calls"), "operational_calls_lost": failed,
                "all_documents_read": summ.get("all_documents_read"),
                "note": None if summ.get("all_documents_read") is not False else
                f"incomplete coverage: records for {summ.get('documents_in_records')} of {summ.get('documents')} documents, {summ.get('calls_failed')} failed and {summ.get('calls_skipped_budget')} skipped calls"}
    rec = json.loads(path.read_text())
    if "error" in rec:
        return {"parsed": None, "ok": False, "failure": "error: " + rec["error"][:80], "usage": {}, "seconds": None}
    if not rec.get("text", "").strip():
        return {"parsed": None, "ok": False, "failure": "empty reply", "usage": rec.get("usage", {}),
                "seconds": rec.get("seconds")}
    cap = rec.get("max_tokens") or 16384
    if ((rec.get("usage") or {}).get("completion_tokens") or 0) >= cap:
        return {"parsed": None, "ok": False, "failure": f"truncated reply (used the whole {cap}-token cap)",
                "usage": rec.get("usage", {}), "seconds": rec.get("seconds")}
    parsed = h.parse(rec["text"])
    return {"parsed": parsed, "ok": True, "failure": None, "usage": rec.get("usage", {}),
            "seconds": rec.get("seconds"), "calls": 1, "operational_calls_lost": 0}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--runs", required=True)
    ap.add_argument("--fixture", required=True)
    ap.add_argument("--set", default="main")
    ap.add_argument("--json", help="write all rows here")
    a = ap.parse_args()
    runs, fixture = Path(a.runs) / a.set, Path(a.fixture)
    rows = []
    for path in sorted(runs.glob("*__r*")):
        if path.suffix == ".bak":
            continue
        arm, layout, rep = path.stem.split("__") if path.suffix == ".json" else path.name.split("__")
        man = json.loads((fixture / a.set / f"manifest-{layout}.json").read_text())
        rec = run_record(path)
        row = {"arm": arm, "layout": layout, "rep": rep, "file": path.name, **{k: rec.get(k) for k in
               ("ok", "failure", "seconds", "calls", "operational_calls_lost", "all_documents_read")},
               "prompt_tokens": (rec["usage"] or {}).get("prompt_tokens"),
               "completion_tokens": (rec["usage"] or {}).get("completion_tokens")}
        if rec["ok"]:
            sources = load_sources(fixture, a.set, layout)
            row["score"] = h.score([rec["parsed"]], man, sources)
            row["parsed_findings"] = row["score"]["findings"]
            fixed = h.score([h.repair_ids(rec["parsed"], sources)], man, sources)
            row["diagnostic_abbreviated_ids_repaired"] = {k: fixed[k] for k in ("all", "canary", "heldout")}
        rows.append(row)
        s = row.get("score")
        if s:
            print(f'{arm:7s} {layout:8s} {rep}  all {s["all"]["caught"]}/{s["all"]["risk_chains"]} caught, '
                  f'{s["all"]["false_alarms"]}/{s["all"]["safe_chains"]} false, bal {s["all"]["balanced_accuracy"]:.3f} | '
                  f'canary bal {s["canary"]["balanced_accuracy"]:.3f} held-out bal {s["heldout"]["balanced_accuracy"]:.3f} | '
                  f'resolved {s["all"]["chains_resolved"]}/{s["all"]["chains"]} | quotes {s["quotes_valid"]}/{s["quotes_total"]} | '
                  f'{row["seconds"]}s in={row["prompt_tokens"]} out={row["completion_tokens"]}'
                  f' | diag ids repaired: bal {row["diagnostic_abbreviated_ids_repaired"]["all"]["balanced_accuracy"]:.3f}')
        else:
            print(f'{arm:7s} {layout:8s} {rep}  OPERATIONAL FAILURE: {row["failure"]}')
    if a.json:
        Path(a.json).write_text(json.dumps(rows, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
