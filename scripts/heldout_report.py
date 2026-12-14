"""Build the results table and the static result card from saved runs. Offline, no model.

    python3 scripts/heldout_report.py --runs <runs dir> --fixture results/heldout-20261214 \
        --out results/heldout-20261214/table.json --card <result-card.html> --md <table.md>

The 12 workflows of the plan are always listed; one that has no saved run is shown as "not run".
Real results only: every cell comes from a saved reply scored by `heldout.score`.
"""

from __future__ import annotations

import argparse
import html
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from score_heldout import load_sources, run_record

from segundo_lector import heldout as h

PLAN = [("whole", "layout1", "r0"), ("whole", "layout1", "r1"), ("whole", "layout2", "r0"),
        ("whole", "layout2", "r1"), ("whole", "layout2", "r2"), ("rival", "layout1", "r0"), ("rival", "layout1", "r1"),
        ("rival", "layout2", "r0"), ("rival", "layout2", "r1"), ("oracle", "layout1", "r0"),
        ("whole", "flipped", "r0"), ("rival", "flipped", "r0"), ("oracle", "flipped", "r0"),
        ("rivalx", "layout1", "r0"), ("rivalx", "layout1", "r1"), ("rivalx", "layout2", "r0"),
        ("rivalx", "layout2", "r1"), ("rivalx", "flipped", "r0"),
        ("whole", "layout1", "r2"), ("whole", "layout2", "r3"),
        ("rival2", "layout1", "r0"), ("rival2", "layout2", "r0"), ("rival2", "layout1", "r1"), ("rival2", "layout2", "r1"),
        ("rival2b", "layout1", "r0"), ("rival2b", "layout2", "r0"), ("rival2b", "layout1", "r1"), ("rival2b", "layout2", "r1")]
SHORT = {"whole": "Whole", "rival": "Rival, frozen cap", "rivalx": "Rival, cap lifted", "oracle": "Oracle",
         "rival2": "Rival v2", "rival2b": "Rival v2b"}
ARM_LABEL = {"whole": "Whole context", "rival": "Exhaustive 96K rival", "oracle": "Oracle",
             "rivalx": "Rival, output cap lifted", "rival2": "Rival v2 (verifies and may drop)",
             "rival2b": "Rival v2b (v2 plus retry of cut replies)"}


def find(runs: Path, arm: str, layout: str, rep: str) -> Path | None:
    for cand in (runs / f"{arm}__{layout}__{rep}.json", runs / f"{arm}__{layout}__{rep}"):
        if cand.exists():
            return cand
    return None


def build(runs: Path, fixture: Path, setname: str = "main") -> dict:
    rows, cells = [], {}
    sources = {lay: load_sources(fixture, setname, lay) for lay in ("layout1", "layout2", "flipped")}
    mans = {lay: json.loads((fixture / setname / f"manifest-{lay}.json").read_text())
            for lay in ("layout1", "layout2", "flipped")}
    for arm, layout, rep in PLAN:
        path = find(runs / setname, arm, layout, rep)
        row = {"arm": arm, "layout": layout, "rep": rep, "status": "not run"}
        if path is not None:
            rec = run_record(path)
            row.update({"seconds": rec.get("seconds"), "calls": rec.get("calls"),
                        "operational_calls_lost": rec.get("operational_calls_lost"),
                        "all_documents_read": rec.get("all_documents_read"),
                        "prompt_tokens": (rec["usage"] or {}).get("prompt_tokens"),
                        "completion_tokens": (rec["usage"] or {}).get("completion_tokens")})
            if rec["ok"]:
                sc = h.score([rec["parsed"]], mans[layout], sources[layout])
                row.update({"status": "completed", "score": {k: sc[k] for k in
                            ("all", "canary", "heldout", "quotes_valid", "quotes_total",
                             "findings", "other_findings")}})
                cells[(arm, layout, rep)] = sc["per_chain"]
            else:
                row.update({"status": "operational failure", "failure": rec["failure"]})
        rows.append(row)
    return {"rows": rows, "cells": {"|".join(k): v for k, v in cells.items()},
            "chains": [{"id": c["id"], "topic": c["topic"], "split": c["split"],
                        "terminal": c["terminal"], "files": c["files"]}
                       for c in mans["layout1"]["chains"]]}


def thresholds(data: dict, fr: dict) -> list[dict]:
    t = fr["thresholds"]
    done = {(r["arm"], r["layout"], r["rep"]): r for r in data["rows"] if r["status"] == "completed"}
    out = []

    def bal(arm, lay, rep):
        r = done.get((arm, lay, rep))
        return None if r is None else r["score"]["all"]["balanced_accuracy"]

    for lay in ("layout1", "layout2"):
        for rep in ("r0", "r1"):
            w, v = bal("whole", lay, rep), bal("rivalx", lay, rep)
            fa = done.get(("whole", lay, rep), {}).get("score", {}).get("all", {}).get("false_alarms")
            ok = None if (w is None or v is None) else (
                w >= t["whole_balanced_accuracy_min"]
                and (w - v) * 100 >= t["whole_minus_rival_balanced_accuracy_min_points"]
                and fa <= t["whole_false_alarms_max_of_12_safe_per_run"])
            out.append({"check": f"whole vs rival, {lay} {rep}: whole balanced accuracy >= 85%, "
                                 "lead >= 20 points, <= 1 false alarm",
                        "whole": w, "rival": v, "whole_false_alarms": fa,
                        "result": "not run" if ok is None else ("pass" if ok else "fail")})
    for lay, arm2 in [(l, a) for a in ("rival2", "rival2b") for l in ("layout1", "layout2")]:
        v2 = [r for r in data["rows"] if r["arm"] == arm2 and r["layout"] == lay and r["status"] == "completed"]
        wh = [r for r in data["rows"] if r["arm"] == "whole" and r["layout"] == lay and r["status"] == "completed"]
        for r in v2:
            for w in wh:
                a, b = w["score"]["all"], r["score"]["all"]
                ok = (a["balanced_accuracy"] >= t["whole_balanced_accuracy_min"]
                      and (a["balanced_accuracy"] - b["balanced_accuracy"]) * 100 >= t["whole_minus_rival_balanced_accuracy_min_points"]
                      and a["false_alarms"] <= t["whole_false_alarms_max_of_12_safe_per_run"])
                out.append({"check": f"whole {lay} {w['rep']} vs {arm2} {lay} {r['rep']}: whole balanced accuracy >= 85%, "
                                     "lead >= 20 points, <= 1 false alarm",
                            "whole": a["balanced_accuracy"], "rival": b["balanced_accuracy"],
                            "result": "pass" if ok else "fail"})
    o = done.get(("oracle", "layout1", "r0"))
    out.append({"check": "oracle resolves >= 23 of 24 chains",
                "value": None if o is None else o["score"]["all"]["chains_resolved"],
                "result": "not run" if o is None else (
                    "pass" if o["score"]["all"]["chains_resolved"] >= t["oracle_resolved_min_of_24"] else "fail")})
    cells = data["cells"]
    for arm in ("whole", "rivalx"):
        a, b = cells.get(f"{arm}|layout1|r0"), cells.get(f"{arm}|flipped|r0")
        n = None if a is None or b is None else sum(a[k]["resolved"] and b[k]["resolved"] for k in a)
        data.setdefault("counterfactual", {})[arm] = n
    w, v = data["counterfactual"].get("whole"), data["counterfactual"].get("rivalx")
    out.append({"check": "counterfactual: whole resolves both states for >= 20 chains and leads rival by >= 15 points",
                "whole_chains_both_states": w, "rival_chains_both_states": v,
                "result": "not run" if w is None or v is None else (
                    "pass" if w >= t["counterfactual_chains_both_states_correct_min"]
                    and (w - v) / 24 * 100 >= t["counterfactual_advantage_over_rival_min_points"] else "fail")})
    return out


def md_table(data: dict, checks: list[dict]) -> str:
    header = ("| Arm | Layout | Repeat | Status | Risks caught (of 12) | False alarms (of 12 safe) | "
              "Balanced accuracy | Canary | Held-out | Chains resolved (of 24) | Valid quotes | "
              "Input tokens | Output tokens | Seconds |")
    lines = [header, "|" + "---|" * 14]
    for r in data["rows"]:
        s = r.get("score")
        if s:
            a = s["all"]
            lines.append(f"| {ARM_LABEL[r['arm']]} | {r['layout']} | {r['rep']} | completed | {a['caught']} | "
                         f"{a['false_alarms']} | {a['balanced_accuracy']:.3f} | {s['canary']['balanced_accuracy']:.3f} | "
                         f"{s['heldout']['balanced_accuracy']:.3f} | {a['chains_resolved']} | "
                         f"{s['quotes_valid']}/{s['quotes_total']} | {r.get('prompt_tokens')} | "
                         f"{r.get('completion_tokens')} | {r.get('seconds')} |")
        else:
            why = r.get("failure") or r["status"]
            lines.append(f"| {ARM_LABEL[r['arm']]} | {r['layout']} | {r['rep']} | {why} | - | - | - | - | - | - | - | "
                         f"{r.get('prompt_tokens') or '-'} | {r.get('completion_tokens') or '-'} | {r.get('seconds') or '-'} |")
    lines += ["", "Pre-fixed thresholds:", ""] + [f"- {c['check']}: {c['result']}" for c in checks]
    return "\n".join(lines) + "\n"


def card_html(data: dict, checks: list[dict]) -> str:
    cols = [(a, l, r) for a, l, r in PLAN]
    head = "".join(f'<th title="{ARM_LABEL[a]} {l} {r}">{html.escape(SHORT[a])}<br>{l.replace("layout", "L")} {r}</th>' for a, l, r in cols)

    def cell(arm, lay, rep, cid, terminal):
        row = next(r for r in data["rows"] if (r["arm"], r["layout"], r["rep"]) == (arm, lay, rep))
        if row["status"] == "not run":
            return '<td class="nr" title="not run">-</td>'
        if row["status"] != "completed":
            return '<td class="op" title="operational failure">F</td>'
        c = data["cells"][f"{arm}|{lay}|{rep}"].get(cid)
        if c is None:
            return '<td class="nr">-</td>'
        flag = "ok" if c["resolved"] else "bad"
        if terminal == "risk":
            txt = "caught" if c["resolved"] else "missed"
        else:
            txt = "no alarm" if c["resolved"] else "FALSE ALARM"
        return f'<td class="{flag}" title="{txt}">{"&#10003;" if c["resolved"] else "&#10007;"}</td>'

    body = []
    for split in ("canary", "heldout"):
        body.append(f'<tr class="grp"><td colspan="{len(cols) + 2}">{"Canary chains" if split == "canary" else "Held-out chains"}</td></tr>')
        for ch in [c for c in data["chains"] if c["split"] == split]:
            cells = "".join(cell(a, l, r, ch["id"], ch["terminal"]) for a, l, r in cols)
            docs = html.escape(" / ".join(ch["files"].values()))
            body.append(f'<tr><td class="id"><details><summary>{ch["id"]} {html.escape(ch["topic"])}</summary>'
                        f'<p>Source documents: {docs}</p></details></td><td>{ch["terminal"]}</td>{cells}</tr>')
    sched = "".join(
        f'<tr><td>{ARM_LABEL[r["arm"]]}</td><td>{r["layout"]}</td><td>{r["rep"]}</td><td>{r["status"]}</td>'
        f'<td>{r.get("prompt_tokens") or "-"}</td><td>{r.get("completion_tokens") or "-"}</td>'
        f'<td>{r.get("seconds") or "-"}</td><td>{r.get("calls") or "-"}</td></tr>' for r in data["rows"])
    chk = "".join(f'<li>{html.escape(c["check"])}: <b>{c["result"]}</b></li>' for c in checks)
    return f"""<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><title>Deal Proof result card</title>
<style>body{{font:14px/1.4 system-ui,sans-serif;margin:24px;color:#111}}table{{border-collapse:collapse;margin:12px 0}}
td,th{{border:1px solid #bbb;padding:3px 8px;text-align:center}}td.id{{text-align:left}}.ok{{background:#d9f2d9}}.bad{{background:#f6c9c9}}
.op{{background:#eee;color:#555}}.nr{{color:#999}}tr.grp td{{background:#222;color:#fff;text-align:left}}summary{{cursor:pointer}}</style></head><body>
<h1>Deal Proof: 24 synthetic chains, canary and held-out</h1>
<p>Every cell is a saved run scored by code. A tick on a safe chain means no false alarm, not proof of understanding. F = operational failure (no usable reply). Dash = not run.</p>
<table><tr><th>Chain</th><th>Ends</th>{head}</tr>{"".join(body)}</table>
<h2>Workflows</h2><table><tr><th>Arm</th><th>Layout</th><th>Rep</th><th>Status</th><th>Input tokens</th><th>Output tokens</th><th>Seconds</th><th>Calls</th></tr>{sched}</table>
<h2>Pre-fixed thresholds</h2><ul>{chk}</ul></body></html>"""


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--runs", required=True)
    ap.add_argument("--fixture", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--card")
    ap.add_argument("--md", help="write a markdown table of all workflows here")
    a = ap.parse_args()
    fixture = Path(a.fixture)
    data = build(Path(a.runs), fixture)
    fr = json.loads((fixture / "freeze.json").read_text())
    checks = thresholds(data, fr)
    data["threshold_checks"] = checks
    Path(a.out).write_text(json.dumps(data, indent=1), encoding="utf-8")
    if a.md:
        Path(a.md).write_text(md_table(data, checks), encoding="utf-8")
    if a.card:
        Path(a.card).write_text(card_html(data, checks), encoding="utf-8")
    for r in data["rows"]:
        s = r.get("score")
        print(r["arm"], r["layout"], r["rep"], r["status"],
              "" if not s else f'caught {s["all"]["caught"]}/12 false {s["all"]["false_alarms"]}/12 bal {s["all"]["balanced_accuracy"]}')
    for c in checks:
        print(c["result"], "|", c["check"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
