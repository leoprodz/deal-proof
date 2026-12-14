"""Score every saved run offline and print one table row per arm and repeat (no model calls).

Usage: python scripts/calibration_table.py [results-folder-name]   (default calibrate-20261213)
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from segundo_lector import calibrate

BASE = ROOT / "results" / (sys.argv[1] if len(sys.argv) > 1 else "calibrate-20261213")


def main() -> None:
    runs = sorted((BASE / "runs").glob("*.json"))
    manifest, room = BASE / "room" / "manifest.json", BASE / "room" / "room-after.txt"
    groups: dict[str, list[Path]] = {}
    for path in runs:
        rec = json.loads(path.read_text())
        label = "chunked-120k__r0" if rec.get("arm") == "chunked-120k" else path.stem
        groups.setdefault(label, []).append(path)
    rows = []
    for label, paths in sorted(groups.items()):
        recs = [json.loads(p.read_text()) for p in paths]
        good = [p for p, r in zip(paths, recs, strict=True) if "error" not in r]
        res = calibrate.score_files(manifest, room, good) if good else {}
        tok = sum(r.get("usage", {}).get("prompt_tokens", 0) for r in recs)
        sec = sum(r.get("seconds", 0) for r in recs)
        rows.append({"run": label, "calls": len(recs), "failed_calls": len(recs) - len(good),
                     "prompt_tokens": tok, "seconds": round(sec, 1),
                     **{k: res.get(k) for k in ("caught", "half_caught", "decoy_false_alarms",
                        "other_findings", "quotes_valid", "quotes_total", "findings")},
                     "caught_keys": res.get("caught_keys"), "half_keys": res.get("half_keys"),
                     "by_distance": res.get("recall_by_distance"),
                     "events": [e for r in recs for e in r.get("events", [])]})
    (BASE / "table.json").write_text(json.dumps(rows, indent=2))
    print("| run | calls | prompt tokens | seconds | caught/12 | half | decoy/6 | other | quotes valid/total |")
    print("|---|---|---|---|---|---|---|---|---|")
    for r in rows:
        print(f"| {r['run']} | {r['calls']}({r['failed_calls']} failed) | {r['prompt_tokens']:,} | "
              f"{r['seconds']} | {r['caught']} | {r['half_caught']} | {r['decoy_false_alarms']} | "
              f"{r['other_findings']} | {r['quotes_valid']}/{r['quotes_total']} |")


main()


def order_check(prefix: str = "full__r") -> None:
    """Cumulative union over EVERY ordering of the reads: min / mean / max caught for k reads."""
    from itertools import permutations
    from statistics import mean

    from segundo_lector.schema import parse_json
    from segundo_lector.seeded import score

    manifest = json.loads((BASE / "room" / "manifest.json").read_text())
    sources = calibrate.sources_from_items(
        calibrate.items_from_text((BASE / "room" / "room-after.txt").read_text()))
    reads = [parse_json(json.loads(p.read_text())["text"])
             for p in sorted((BASE / "runs").glob(f"{prefix}*.json"))]
    if len(reads) < 2:
        return
    print(f"\nUnion over all {len(reads)}! orderings of {prefix}* reads (min/mean/max caught of 12)")
    for k in range(1, len(reads) + 1):
        vals = [score(list(p[:k]), manifest, sources)["caught"] for p in permutations(reads)]
        print(f"- {k} reads: {min(vals)} / {mean(vals):.2f} / {max(vals)}")
    every = [score([r], manifest, sources)["caught_keys"] for r in reads]
    print("per-read caught keys:", every)
    union = score(reads, manifest, sources)["caught_keys"]
    print("never caught by any read:", [p["key"] for p in manifest["pairs"] if p["key"] not in union])


order_check()
