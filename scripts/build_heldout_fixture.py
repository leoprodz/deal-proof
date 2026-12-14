"""Build the held-out chain fixture: rooms, manifest and the frozen-hash file. No model.

    python3 scripts/build_heldout_fixture.py --contracts _data/contracts-room/docs \
        --out results/heldout-20261214

Writes synthetic chain documents (publishable), manifests (ground truth, never shown to a model),
room texts (large, git-ignored, rebuilt by this script) and freeze.json (hashes of every input,
prompts, budgets and pass thresholds). Run it before any scored run; the runners refuse to start
if the hashes no longer match.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from segundo_lector import heldout as h

FILES_USED = Path(__file__).resolve().parents[1] / "results/contracts-20261213/files-used.txt"
THRESHOLDS = {
    "whole_balanced_accuracy_min": 0.85,
    "whole_minus_rival_balanced_accuracy_min_points": 20,
    "whole_false_alarms_max_of_12_safe_per_run": 1,
    "oracle_resolved_min_of_24": 23,
    "counterfactual_chains_both_states_correct_min": 20,
    "counterfactual_advantage_over_rival_min_points": 15,
}
BUDGETS = {"workflow_input_tokens": 6_000_000, "workflow_output_tokens": 128_000,
           "workflow_minutes": 45, "max_concurrent_requests": 6, "retries_per_request": 2,
           "reply_max_tokens": 16_384, "rival_window_tokens": 96_000, "record_max_tokens": 4_000,
           "adjudication_packet_tokens": 96_000, "reducer_tokens": 96_000,
           "reasoning_effort": "high", "model": "subq-savant-1.4"}


def sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def write_set(out: Path, name: str, contracts, chains) -> dict:
    d = out / name
    (d / "chain-docs").mkdir(parents=True, exist_ok=True)
    for ch in chains:
        for doc in ch["docs"]:
            (d / "chain-docs" / doc["file"]).write_text(doc["text"] + "\n", encoding="utf-8")
    info = {"name": name, "chains": len(chains)}
    for layout in (1, 2):
        items = h.room_items(contracts, chains, layout)
        text = h.room_text(items)
        (d / f"room-layout{layout}.txt").write_text(text, encoding="utf-8")
        (d / f"manifest-layout{layout}.json").write_text(
            json.dumps(h.manifest(chains, items), indent=1), encoding="utf-8")
        info[f"layout{layout}_sha256"] = sha(text)
        info[f"layout{layout}_est_tokens"] = h.room_tokens(items)
        info[f"layout{layout}_items"] = len(items)
        # oracle: only the relevant documents of all chains, in room order
        keep = {doc["file"] for ch in chains for doc in ch["docs"]}
        otext = h.room_text([i for i in items if i["rel"] in keep])
        (d / f"oracle-layout{layout}.txt").write_text(otext, encoding="utf-8")
        info[f"oracle{layout}_sha256"] = sha(otext)
    # counterfactual: flip each chain's terminal notice, keep everything else (layout 1 order)
    flipped = [h.flip_chain(c) for c in chains]
    items = h.room_items(contracts, flipped, 1)
    text = h.room_text(items)
    (d / "room-flipped.txt").write_text(text, encoding="utf-8")
    (d / "manifest-flipped.json").write_text(json.dumps(h.manifest(flipped, items), indent=1),
                                             encoding="utf-8")
    keep = {doc["file"] for ch in flipped for doc in ch["docs"]}
    otext = h.room_text([i for i in items if i["rel"] in keep])
    (d / "oracle-flipped.txt").write_text(otext, encoding="utf-8")
    info.update({"flipped_sha256": sha(text), "oracle_flipped_sha256": sha(otext),
                 "flipped_est_tokens": h.room_tokens(items)})
    return info


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--contracts", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    out, folder = Path(a.out), Path(a.contracts)
    names = [n for n in FILES_USED.read_text().splitlines() if n]
    contracts = h.load_contracts(folder, names)
    main_chains = h.build_chains()
    dev_chains = h.build_chains(seed=h.SEED + 1, n_topics=4, instances=1)
    small = [(n, t) for n, t in contracts if len(t) < 60_000][:25]
    info = {"main": write_set(out, "main", contracts, main_chains),
            "dev": write_set(out, "dev", small, dev_chains)}
    from segundo_lector import rival as rv
    prompts = {"system": h.SYSTEM, "task": h.TASK, "template": h.TEMPLATE}
    rival_cfg = {"prompt_sha256": {"map": sha(rv.MAP_PROMPT), "packet": sha(rv.PACKET_TEMPLATE),
                                   "reduce": sha(rv.REDUCE_TEMPLATE)},
                 "efforts": {"map": "low", "adjudicate": "high", "reduce": "low"},
                 "window_tokens": rv.WINDOW_TOKENS, "map_budget_estimated_tokens": rv.MAP_BUDGET,
                 "chars_per_token_estimate": rv.CPT, "hops": 2,
                 "retry_rule": "first attempt reply cap 16,384 tokens; retries 32,000 (all arms)",
                 "note": "rival prompts and settings frozen after the whole-context and oracle layout-1 "
                         "runs were launched and before any rival run on the main room was scored"}
    freeze = {"seed": h.SEED, "sets": info, "thresholds": THRESHOLDS, "budgets": BUDGETS,
              "prompt_sha256": {k: sha(v) for k, v in prompts.items()},
              "manifest_sha256": {f"main/manifest-{k}.json": sha((out / f"main/manifest-{k}.json").read_text())
                                  for k in ("layout1", "layout2", "flipped")},
              "chain_split": {c["id"]: [c["split"], c["terminal"]] for c in main_chains},
              "rival": rival_cfg, "contracts_files": len(names)}
    (out / "freeze.json").write_text(json.dumps(freeze, indent=1), encoding="utf-8")
    print(json.dumps({k: info["main"][k] for k in info["main"] if "tokens" in k or "items" in k}))
    print("dev", json.dumps({k: info["dev"][k] for k in info["dev"] if "tokens" in k}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
