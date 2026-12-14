"""Offline audit of the saved rival runs: did the packets the rival read hold the four documents of each chain?

    python3 scripts/rival_audit.py [--runs results/heldout-20261214/runs] [--fixture results/heldout-20261214]
                                   [--set main] [--out-md results/heldout-20261214/rival-audit.md]
                                   [--out-json results/heldout-20261214/rival-audit.json]

No model and no network. It reads only saved run folders and the fixture (room text and the manifest, which
is allowed here because this is scoring, not a model call). For every completed rival run and every chain:

  (a) how many of the chain's four documents have a record from a map window (records.json);
  (b) how many of the chain's documents each answered adjudication packet held. Round 0 of a packet is
      the saved group (groups.json). Round 1 (the extra search) is rebuilt by code from the saved round-0
      reply with the same BM25 search the run used; the rebuild is checked against the saved files;
  (c) the outcome, scored as in score_heldout.py from final.json.

A group whose adjudication call was lost (error, budget, time) has no saved reply. It is listed as unanswered
and is not counted as a packet the reader saw. Packets of the verify stage are not rebuilt here.
"""

# ruff: noqa: ISC004  (report text is built from adjacent string literals)

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from segundo_lector import heldout as h
from segundo_lector.baseline import BM25
from segundo_lector.calibrate import items_from_text
from segundo_lector.rival import PACKET_TOKENS, est_tokens

FIX = ROOT / "results" / "heldout-20261214"
ARMS = {"rival": "first rival", "rivalx": "first rival, output cap lifted",
        "rival2": "rival v2 (verify step)", "rival2b": "rival v2b (verify step, retry of cut replies)"}
ROLES = ("rule", "amendment", "exception", "notice")
BUDGET_KEYS = ("calls", "calls_failed", "calls_skipped_budget", "calls_empty", "input_tokens",
               "output_tokens", "seconds", "map_seconds", "windows", "documents_in_records", "groups",
               "calls_by_stage")
OUTCOMES = ("false alarm", "left alone", "caught", "missed")
KEY_A = "by_availability (some answered packet of the run held all four documents of the chain)"
KEY_B = "by_producing_packet (the adjudication packet whose reply contained the alarm or the catch)"


def _load(path: Path) -> object:
    return json.loads(path.read_text(encoding="utf-8"))


def completed_runs(runs: Path) -> tuple[list[Path], list[dict]]:
    """Runs scored by score_heldout.py as completed, and the others with the reason they are left out."""
    done, skipped = [], []
    for p in sorted(runs.glob("rival*__*__r*")):
        if not p.is_dir():
            continue
        summ = _load(p / "summary.json") if (p / "summary.json").exists() else {}
        if not (p / "final.json").exists():
            reason = "no final answer"
        elif summ.get("all_documents_read") is False and not p.name.startswith(("rivalx", "rival2")):
            reason = (f"incomplete: {summ.get('documents_in_records')} of {summ.get('documents')} "
                      f"documents read, {summ.get('calls_skipped_budget')} calls skipped (budget)")
        else:
            done.append(p)
            continue
        skipped.append({"run": p.name, "reason": reason})
    return done, skipped


def saved_reply(folder: Path, stage: str, name: str) -> dict | None:
    """The reply the run used for one call: the latest saved attempt that was not cut and not empty."""
    files = [f for f in [folder / f"{stage}-{name}.json"] if f.exists()]
    files += sorted(folder.glob(f"{stage}-{name}.a*.json"), key=lambda f: f.name)
    for f in reversed(files):
        rec = _load(f)
        if rec.get("text", "").strip() and not rec.get("truncated"):
            return rec
    return None


class Searcher:
    """The run's own search over the original documents (BM25, same tie-break)."""

    def __init__(self, items: list[dict]) -> None:
        self.order = [i["id"] for i in items]
        self.bm25 = BM25([i["text"] for i in items])

    def search(self, query: str, exclude: set[str], k: int) -> list[str]:
        scores = self.bm25.scores(query)
        ranked = sorted(range(len(self.order)), key=lambda i: (-scores[i], i))
        return [self.order[i] for i in ranked if scores[i] > 0 and self.order[i] not in exclude][:k]


def packets_of_run(folder: Path, items: list[dict], searcher: Searcher) -> tuple[list[dict], dict]:
    """Every answered adjudication packet: {group, round, ids, reply}. Plus what could be checked."""
    groups = _load(folder / "groups.json")
    est = {i["id"]: est_tokens(i["text"]) for i in items}
    packets, check = [], {"groups": len(groups), "groups_unanswered": 0, "round1_expected": 0,
                          "round1_saved": 0, "round1_match": 0, "round1_mismatch": []}
    for n, g in enumerate(groups):
        r0 = saved_reply(folder, "adjudicate", f"g{n:03d}r0")
        if r0 is None:
            check["groups_unanswered"] += 1
            continue
        ids = list(g["ids"])
        packets.append({"group": n, "round": 0, "ids": list(ids), "reply": r0["text"]})
        parsed = h.parse(r0["text"])
        more = parsed.get("need_more") if isinstance(parsed, dict) else None
        more = [str(x) for x in more if isinstance(x, (str, int, float))] if isinstance(more, list) else []
        replay_ids = list(ids)
        if more:
            extra: list[str] = []
            for q in more[:3]:
                extra += searcher.search(q, set(replay_ids) | set(extra), 3)
            room = sum(est[i] for i in replay_ids)
            for e in extra:
                if room + est[e] <= PACKET_TOKENS:
                    replay_ids.append(e)
                    room += est[e]
        expected = len(replay_ids) > len(ids)
        r1 = saved_reply(folder, "adjudicate", f"g{n:03d}r1")
        has_file = bool(list(folder.glob(f"adjudicate-g{n:03d}r1*.json")))
        check["round1_expected"] += int(expected)
        check["round1_saved"] += int(has_file)
        if expected == has_file:
            check["round1_match"] += 1
        else:
            check["round1_mismatch"].append(f"g{n:03d}")
        if expected and r1 is not None:
            packets.append({"group": n, "round": 1, "ids": replay_ids, "reply": r1["text"]})
    return packets, check


def chain_row(c: dict, rec_ids: set[str], packets: list[dict], groups: list[dict],
              sources: dict[str, str], scored: dict) -> dict:
    docs = c["docs"]
    mine = set(docs.values())
    risk = c["terminal"] == "risk"
    need = c["sufficient"] if risk else []
    produced, best = [], 0
    for p in packets:
        k = len(mine & set(p["ids"]))
        best = max(best, k)
        sets, _, _ = h.verified_sets(h.parse(p["reply"]), sources)
        hit = (any(all(docs[r] in s for r in n) for n in need for s in sets) if risk
               else any(len(s & mine) >= 2 for s in sets))
        if hit:
            produced.append({"group": p["group"], "round": p["round"], "chain_docs_in_packet": k})
    s = scored["per_chain"][c["id"]]
    outcome = ("caught" if s["detected"] else "missed") if risk else ("false alarm" if s["detected"] else "left alone")
    return {
        "chain": c["id"], "topic": c["topic"], "split": c["split"], "kind": "live" if risk else "safe",
        "docs_with_map_record": sum(1 for d in mine if d in rec_ids),
        "roles_with_map_record": [r for r in ROLES if docs[r] in rec_ids],
        "groups_holding_all_four": sum(1 for g in groups if mine <= set(g["ids"])),
        "best_answered_packet_docs": best,
        "answered_packet_held_all_four": best == 4,
        "answered_packets_with_at_least_one_chain_doc": sum(1 for p in packets if mine & set(p["ids"])),
        "outcome": outcome,
        "positive": s["detected"],
        "positive_from_adjudication": bool(produced) if s["detected"] else None,
        "producing_packets": produced if s["detected"] else [],
        "producing_packet_held_all_four": (any(x["chain_docs_in_packet"] == 4 for x in produced)
                                           if s["detected"] and produced else None),
    }


def audit_run(folder: Path, fixture: Path, setname: str) -> dict:
    arm, layout, rep = folder.name.split("__")
    man = _load(fixture / setname / f"manifest-{layout}.json")
    items = items_from_text((fixture / setname / f"room-{layout}.txt").read_text(encoding="utf-8"))
    sources = {i["id"]: i["text"] for i in items}
    final = _load(folder / "final.json")
    scored = h.score([final], man, sources)
    records = _load(folder / "records.json") if (folder / "records.json").exists() else {}
    groups = _load(folder / "groups.json")
    packets, check = packets_of_run(folder, items, Searcher(items))
    rows = [chain_row(c, set(records), packets, groups, sources, scored) for c in man["chains"]]
    summ = _load(folder / "summary.json")
    return {"run": folder.name, "arm": arm, "arm_label": ARMS.get(arm, arm), "layout": layout, "repeat": rep,
            "score": {k: scored["all"][k] for k in ("caught", "risk_chains", "false_alarms", "safe_chains",
                                                    "balanced_accuracy")},
            "budget_used": {k: summ.get(k) for k in BUDGET_KEYS}, "reconstruction": check,
            "all_documents_read": summ.get("all_documents_read"), "chains": rows}


def _cross(rows: list[dict], outcome: str, key: str) -> dict:
    sel = [r for r in rows if r["outcome"] == outcome and r[key] is not None]
    return {"all_four": sum(1 for r in sel if r[key]), "fewer_than_four": sum(1 for r in sel if not r[key])}


def crosstab(runs: list[dict]) -> dict:
    rows = [r for run in runs for r in run["chains"]]
    out: dict = {"chain_runs": len(rows), KEY_A: {}, KEY_B: {}}
    for o in OUTCOMES:
        out[KEY_A][o] = _cross(rows, o, "answered_packet_held_all_four")
    for o in ("false alarm", "caught"):
        out[KEY_B][o] = _cross(rows, o, "producing_packet_held_all_four")
        out[KEY_B][o]["not_from_an_adjudication_reply"] = sum(
            1 for r in rows if r["outcome"] == o and r["positive_from_adjudication"] is False)
    out["documents_with_map_record"] = {
        "chain_runs_with_all_four_read": sum(1 for r in rows if r["docs_with_map_record"] == 4),
        "chain_runs_with_fewer": sum(1 for r in rows if r["docs_with_map_record"] < 4)}
    per_run = {}
    for run in runs:
        d = {}
        for o in OUTCOMES:
            sel = [r for r in run["chains"] if r["outcome"] == o]
            d[o] = {"all_four": sum(1 for r in sel if r["answered_packet_held_all_four"]),
                    "fewer_than_four": sum(1 for r in sel if not r["answered_packet_held_all_four"])}
        per_run[run["run"]] = d
    out["per_run_by_availability"] = per_run
    return out


def render_md(runs: list[dict], skipped: list[dict], cross: dict) -> str:
    L = ["# Rival audit: what the 96K reader saw", "",
         "Generated by `scripts/rival_audit.py` from the saved run folders and the fixture. No model call. "
         "Design and frozen prompts: `docs/rival.md`.", "",
         "A chain is the four documents rule, amendment, exception, notice. A packet is the set of original "
         "documents given to one adjudication call (up to 96K tokens). \"Answered\" means the call returned a "
         "saved reply.", "", "## Runs included", "",
         "| Run | Reading | Caught of 12 | False alarms of 12 | Docs with a map record | Groups | Groups unanswered |",
         "|---|---|---|---|---|---|---|"]
    for r in runs:
        b, s, c = r["budget_used"], r["score"], r["reconstruction"]
        L.append(f"| {r['run']} | {r['arm_label']} | {s['caught']} | {s['false_alarms']} | "
                 f"{b['documents_in_records']} of 262 | {c['groups']} | {c['groups_unanswered']} |")
    if skipped:
        L += ["", "Left out (not completed, as in table.md): "
              + "; ".join(f"{x['run']} ({x['reason']})" for x in skipped)]
    L += ["", "## Budgets actually used (from each run's summary.json)", "",
          "| Run | Calls | Failed | Skipped (budget or time) | Empty | Input tokens | Output tokens | Seconds | "
          "Map seconds | Map / adjudicate / verify / reduce calls |",
          "|---|---|---|---|---|---|---|---|---|---|"]
    for r in runs:
        b = r["budget_used"]
        st = b["calls_by_stage"] or {}
        L.append(f"| {r['run']} | {b['calls']} | {b['calls_failed']} | {b['calls_skipped_budget']} | "
                 f"{b['calls_empty']} | {b['input_tokens']:,} | {b['output_tokens']:,} | {b['seconds']} | "
                 f"{b['map_seconds']} | {st.get('map', 0)} / {st.get('adjudicate', 0)} / "
                 f"{st.get('verify', 0)} / {st.get('reduce', 0)} |")
    L += ["", "## Cross-tab: outcome by whether a packet held all four documents", "",
          f"Over all completed runs and all 24 chains ({cross['chain_runs']} chain-runs).", "",
          "### A. Availability: did any answered adjudication packet of the run hold all four documents of the chain?",
          "", "| Outcome | Some packet held all four | No packet held all four |", "|---|---|---|"]
    for o, d in cross[KEY_A].items():
        L.append(f"| {o} | {d['all_four']} | {d['fewer_than_four']} |")
    L += ["", "### B. Producing packet: for an alarm or a catch, did the packet whose reply contained it hold all four?",
          "", "| Outcome | Producing packet held all four | Producing packet held fewer | Not from an adjudication reply |",
          "|---|---|---|---|"]
    for o, d in cross[KEY_B].items():
        L.append(f"| {o} | {d['all_four']} | {d['fewer_than_four']} | {d['not_from_an_adjudication_reply']} |")
    a, b = cross[KEY_A], cross[KEY_B]

    def tot(o: str) -> int:
        return a[o]["all_four"] + a[o]["fewer_than_four"]

    L += ["", "### Summary", "",
          f"- Chain-runs: {cross['chain_runs']} ({len(runs)} completed runs, 24 chains each).",
          f"- False alarms ({tot('false alarm')}): {a['false alarm']['all_four']} on chains where some answered packet held "
          f"all four documents, {a['false alarm']['fewer_than_four']} where none did.",
          f"- Safe chains left alone ({tot('left alone')}): {a['left alone']['all_four']} where some answered packet held "
          f"all four documents, {a['left alone']['fewer_than_four']} where none did.",
          f"- Live chains caught ({tot('caught')}): {a['caught']['all_four']} where some answered packet held all four "
          f"documents, {a['caught']['fewer_than_four']} where none did.",
          f"- Live chains missed ({tot('missed')}): {a['missed']['all_four']} where some answered packet held all four "
          f"documents, {a['missed']['fewer_than_four']} where none did.",
          f"- Producing packet of a false alarm: {b['false alarm']['all_four']} of {tot('false alarm')} held all four "
          f"documents, {b['false alarm']['fewer_than_four']} of {tot('false alarm')} held fewer.",
          f"- Producing packet of a catch: {b['caught']['all_four']} of {tot('caught')} held all four documents, "
          f"{b['caught']['fewer_than_four']} of {tot('caught')} held fewer."]
    m = cross["documents_with_map_record"]
    L += ["", f"Map coverage: in {m['chain_runs_with_all_four_read']} chain-runs all four documents had a map record; "
              f"in {m['chain_runs_with_fewer']} at least one did not.", "", "### Per run (availability)", "",
          "| Run | False alarm: all four / fewer | Left alone: all four / fewer | Caught: all four / fewer | "
          "Missed: all four / fewer |", "|---|---|---|---|---|"]
    for run, d in cross["per_run_by_availability"].items():
        L.append(f"| {run} | " + " | ".join(f"{d[o]['all_four']} / {d[o]['fewer_than_four']}" for o in OUTCOMES) + " |")
    L += ["", "## What can and cannot be reconstructed", "",
          "- Exact: which documents had a map record (records.json); the round-0 packet of every group (groups.json); "
          "every saved adjudication reply and the findings in it; the outcome (final.json scored against the manifest).",
          "- Rebuilt by code, then checked: the round-1 packet (round 0 plus the documents the extra search adds). "
          "The rebuild uses the run's own BM25 search on the saved round-0 reply; the check is whether a round-1 "
          "file exists exactly when the rebuild adds documents. A disagreement can also be a lost round-1 call, which "
          "leaves no file; the saved files cannot tell the two apart.",
          "- Not saved: the prompt text of each call (it is the frozen template plus the packet, see docs/rival.md). "
          "A group whose call was lost has no reply, so it counts as unanswered, not as a packet the reader saw.",
          "- Not rebuilt: packets of the verify stage (rival v2 and v2b). Their size per finding is in "
          "verification-log.json (`packet_docs`).",
          "- A positive outcome that no adjudication reply contains came from a later stage; the cross-tab counts it apart.",
          "", "### Reconstruction checks", "",
          "| Run | Groups | Unanswered | Round 1 rebuilt | Round 1 files saved | Agree | Disagree |",
          "|---|---|---|---|---|---|---|"]
    for r in runs:
        c = r["reconstruction"]
        L.append(f"| {r['run']} | {c['groups']} | {c['groups_unanswered']} | {c['round1_expected']} | "
                 f"{c['round1_saved']} | {c['round1_match']} | {', '.join(c['round1_mismatch']) or 0} |")
    L += ["", "## Per run, per chain", "",
          "Columns: kind (live = planted risk, safe = no risk), documents with a map record (of 4), round-0 groups that held "
          "all four, most chain documents in one answered packet, chain documents in the producing packet, outcome.", ""]
    for r in runs:
        L += [f"### {r['run']}", "",
              "| Chain | Kind | Read (of 4) | Round-0 groups with all 4 | Best answered packet | Producing packet | Outcome |",
              "|---|---|---|---|---|---|---|"]
        for c in r["chains"]:
            prod = ", ".join(str(x["chain_docs_in_packet"]) for x in c["producing_packets"]) or "-"
            if c["positive"] and not c["producing_packets"]:
                prod = "later stage"
            L.append(f"| {c['chain']} | {c['kind']} | {c['docs_with_map_record']} | {c['groups_holding_all_four']} | "
                     f"{c['best_answered_packet_docs']} | {prod} | {c['outcome']} |")
        L.append("")
    return "\n".join(L) + "\n"


def run_audit(runs_dir: Path, fixture: Path, setname: str) -> tuple[list[dict], list[dict], dict]:
    done, skipped = completed_runs(runs_dir / setname)
    runs = [audit_run(p, fixture, setname) for p in done]
    return runs, skipped, crosstab(runs)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--runs", default=str(FIX / "runs"))
    ap.add_argument("--fixture", default=str(FIX))
    ap.add_argument("--set", default="main")
    ap.add_argument("--out-md", default=str(FIX / "rival-audit.md"))
    ap.add_argument("--out-json", default=str(FIX / "rival-audit.json"))
    a = ap.parse_args()
    runs, skipped, cross = run_audit(Path(a.runs), Path(a.fixture), a.set)
    Path(a.out_json).write_text(json.dumps({"runs": runs, "left_out": skipped, "crosstab": cross}, indent=1) + "\n",
                                encoding="utf-8")
    Path(a.out_md).write_text(render_md(runs, skipped, cross), encoding="utf-8")
    print(re.sub(r"\n+", "\n", json.dumps(cross, indent=1)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
