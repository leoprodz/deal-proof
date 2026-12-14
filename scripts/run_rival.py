"""Run the short-window rival (every document read in windows of at most 96K tokens) on one room.

    SUBQ_API_KEY=... python3 scripts/run_rival.py VERSION LAYOUT REP [--set main] [--workers 4]
      VERSION  v1  the first rival: its reducer may not drop a finding (arm name "rival", or "rivalx"
                   when the output cap is lifted with --output-cap)
               v2b rival v2 plus one rule: a reply that used its whole reply cap is retried at 32,000 tokens
                   (arm name "rival2b"; frozen in rival2b-freeze.json)
               v2  rival v2: a verification stage and a reducer that may drop or correct a finding
                   (arm name "rival2"); its prompts and settings are in results/heldout-20261214/rival2-freeze.json
      LAYOUT   layout1 | layout2 | flipped

The manifest (ground truth) is never read here. Output: results/heldout-20261214/runs/<set>/<arm>__<layout>__r<rep>/.
`--prep` only prints the number of windows and makes no call.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "scripts"))

import subq_client as sc

from segundo_lector import rival, rival2
from segundo_lector.calibrate import items_from_text

FIX = ROOT / "results" / "heldout-20261214"
KEYS = {"layout1": "layout1_sha256", "layout2": "layout2_sha256", "flipped": "flipped_sha256"}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("version", choices=["v1", "v2", "v2b"])
    ap.add_argument("layout", choices=list(KEYS))
    ap.add_argument("rep", type=int)
    ap.add_argument("--set", default="main", dest="setname")
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--output-cap", type=int, default=0, help="v1 only: lift the 128K workflow output budget (deviation)")
    ap.add_argument("--input-budget", type=int, default=0)
    ap.add_argument("--minutes", type=int, default=0)
    ap.add_argument("--prep", action="store_true")
    a = ap.parse_args()
    freeze = json.loads((FIX / "freeze.json").read_text())
    path = FIX / a.setname / f"room-{a.layout}.txt"
    assert hashlib.sha256(path.read_bytes()).hexdigest() == freeze["sets"][a.setname][KEYS[a.layout]], "room hash changed"
    items = items_from_text(path.read_text())
    if a.prep:
        print(len(rival.make_windows(items)), "windows")
        return 0
    b = freeze["budgets"]
    if a.version in ("v2", "v2b"):
        arm = "rival2" if a.version == "v2" else "rival2b"
        frozen = json.loads((FIX / f"{arm}-freeze.json").read_text())
        assert frozen["sha256"] == rival2.freeze_prompts(arm)["sha256"], "rival v2 prompts or settings changed after the freeze"
        cls = rival2.Rival2 if a.version == "v2" else rival2.Rival2b
        f = frozen["run_budget"]
        budget = rival.Budget(a.input_budget or f["input_tokens"], f["output_tokens"], (a.minutes or f["minutes"]) * 60)
    else:
        arm, cls = ("rivalx" if a.output_cap else "rival"), rival.Rival
        budget = rival.Budget(a.input_budget or b["workflow_input_tokens"], a.output_cap or b["workflow_output_tokens"],
                              (a.minutes or b["workflow_minutes"]) * 60)
    out = FIX / "runs" / a.setname / f"{arm}__{a.layout}__r{a.rep}"
    summary = cls(items, sc.rival_call, out, budget, workers=a.workers).run()
    print(json.dumps(summary, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
