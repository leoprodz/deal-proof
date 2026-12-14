"""Run the whole-room arm or the oracle arm of the held-out experiment, one request per run.

    SUBQ_API_KEY=... python3 scripts/run_heldout.py ARM LAYOUT REP [--set main]
      ARM    whole | oracle        LAYOUT layout1 | layout2 | flipped        REP 0, 1, 2 ...

Checks the room against the hashes in results/heldout-20261214/freeze.json first, and the prompts
against their frozen hashes. First attempt reply cap 16,384 tokens, retries 32,000, at most 2
attempts for the whole room (3 for the oracle). A reply that used its whole cap is a truncated
reply (an operational failure) and is retried. Output: results/heldout-20261214/runs/<set>/.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "scripts"))

import subq_client as sc

from segundo_lector import heldout as h

FIX = ROOT / "results" / "heldout-20261214"
KEYS = {"whole": {"layout1": "layout1_sha256", "layout2": "layout2_sha256", "flipped": "flipped_sha256"},
        "oracle": {"layout1": "oracle1_sha256", "layout2": "oracle2_sha256", "flipped": "oracle_flipped_sha256"}}


def check_frozen(setname: str, fname: str, key: str) -> None:
    freeze = json.loads((FIX / "freeze.json").read_text())
    assert hashlib.sha256((FIX / setname / fname).read_bytes()).hexdigest() == freeze["sets"][setname][key], \
        f"hash mismatch for {fname}"
    for name, text in (("system", h.SYSTEM), ("task", h.TASK), ("template", h.TEMPLATE)):
        assert hashlib.sha256(text.encode()).hexdigest() == freeze["prompt_sha256"][name], f"prompt {name} changed"


def truncated(rec: dict) -> bool:
    cap = rec.get("max_tokens") or 16384
    return ((rec.get("usage") or {}).get("completion_tokens") or 0) >= cap


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("arm", choices=["whole", "oracle"])
    ap.add_argument("layout", choices=["layout1", "layout2", "flipped"])
    ap.add_argument("rep", type=int)
    ap.add_argument("--set", default="main", dest="setname")
    a = ap.parse_args()
    fname = f"room-{a.layout}.txt" if a.arm == "whole" else f"oracle-{a.layout}.txt"
    check_frozen(a.setname, fname, KEYS[a.arm][a.layout])
    text = (FIX / a.setname / fname).read_text()
    out = FIX / "runs" / a.setname
    out.mkdir(parents=True, exist_ok=True)
    path = out / f"{a.arm}__{a.layout}__r{a.rep}.json"
    attempts: list[dict] = []
    if path.exists():
        prev = json.loads(path.read_text())
        if prev.get("text", "").strip() and not truncated(prev):
            print("skip", path.name)
            return 0
        attempts = prev.get("attempts") or []
    messages = h.review_messages(text)
    for k in range(len(attempts), 2 if a.arm == "whole" else 3):
        events: list[str] = []
        cap = 16384 if k == 0 else 32000
        started = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        print(f"call {a.arm} {a.layout} r{a.rep} attempt {k + 1} cap {cap}", flush=True)
        try:
            rec = sc.call(messages, events, cap)
        except Exception as error:  # noqa: BLE001
            rec = {"error": str(error)[:300]}
        rec.update({"events": events, "max_tokens": cap, "started_utc": started})
        attempts.append({k2: rec.get(k2) for k2 in ("usage", "seconds", "error", "events", "max_tokens", "started_utc")})
        print("  ", {k2: rec.get(k2) for k2 in ("seconds", "usage", "error")}, flush=True)
        path.write_text(json.dumps({**rec, "attempts": attempts, "arm": a.arm, "set": a.setname,
                                    "layout": a.layout, "repeat": a.rep, "chars": len(text),
                                    "effort": sc.EFFORT}, indent=2), encoding="utf-8")
        if rec.get("text", "").strip() and not truncated(rec):
            break
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
