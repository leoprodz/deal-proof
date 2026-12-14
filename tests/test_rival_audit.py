import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import rival_audit as ra

from segundo_lector import heldout as h


def _fixture(tmp_path):
    allc = h.build_chains()
    chains = [next(c for c in allc if c["terminal"] == "safe"), next(c for c in allc if c["terminal"] == "risk")]
    filler = [(f"Filler{i}.txt", "Plain agreement text. " * 50) for i in range(3)]
    items = h.room_items(filler, chains, 1)
    fx = tmp_path / "fx" / "main"
    fx.mkdir(parents=True)
    (fx / "room-layout1.txt").write_text(h.room_text(items), encoding="utf-8")
    man = h.manifest(chains, items)
    (fx / "manifest-layout1.json").write_text(json.dumps(man), encoding="utf-8")
    return items, man, tmp_path / "fx"


def _quote(item):
    return " ".join(item["body"].split())[:40]


def _reply(items_by_id, ids):
    ev = [{"message_id": i, "quote": _quote(items_by_id[i]), "why": "x"} for i in ids]
    return json.dumps({"findings": [{"title": "t", "conclusion": "c", "entities": [], "evidence": ev}]})


def _run(tmp_path, items, man, group_ids, reply_ids):
    """One saved rival run: one group, answered, with a finding quoting reply_ids."""
    runs = tmp_path / "runs" / "main"
    d = runs / "rivalx__layout1__r0"
    d.mkdir(parents=True)
    by_id = {i["id"]: i for i in items}
    (d / "groups.json").write_text(json.dumps([{"seed": group_ids[0], "ids": group_ids, "truncated": 0}]))
    (d / "records.json").write_text(json.dumps({i: {"doc_id": i} for i in group_ids}))
    (d / "adjudicate-g000r0.json").write_text(json.dumps({"text": _reply(by_id, reply_ids)}))
    (d / "final.json").write_text(_reply(by_id, reply_ids))
    (d / "summary.json").write_text(json.dumps({
        "calls": 1, "calls_failed": 0, "calls_skipped_budget": 0, "calls_empty": 0, "input_tokens": 5,
        "output_tokens": 6, "seconds": 7.0, "map_seconds": 1.0, "windows": 1, "documents_in_records": len(group_ids),
        "groups": 1, "all_documents_read": True, "calls_by_stage": {"map": 0, "adjudicate": 1, "reduce": 0}}))
    return runs


def test_false_alarm_with_all_four_in_packet_and_budget_fields(tmp_path):
    items, man, fixture = _fixture(tmp_path)
    safe = next(c for c in man["chains"] if c["terminal"] == "safe")
    ids = list(safe["docs"].values())
    runs = _run(tmp_path, items, man, ids, ids[:2])
    out, skipped, cross = ra.run_audit(runs.parent, fixture, "main")
    assert skipped == [] and len(out) == 1
    row = next(r for r in out[0]["chains"] if r["chain"] == safe["id"])
    assert row["outcome"] == "false alarm" and row["docs_with_map_record"] == 4
    assert row["answered_packet_held_all_four"] and row["producing_packet_held_all_four"]
    assert out[0]["budget_used"]["input_tokens"] == 5 and out[0]["budget_used"]["calls"] == 1
    assert cross[ra.KEY_A]["false alarm"] == {"all_four": 1, "fewer_than_four": 0}
    assert cross[ra.KEY_B]["false alarm"]["all_four"] == 1


def test_packet_missing_a_document_and_unanswered_group(tmp_path):
    items, man, fixture = _fixture(tmp_path)
    live = next(c for c in man["chains"] if c["terminal"] == "risk")
    ids = list(live["docs"].values())
    runs = _run(tmp_path, items, man, ids[:3], ids[:3])  # packet holds three, finding quotes three
    out, _, cross = ra.run_audit(runs.parent, fixture, "main")
    row = next(r for r in out[0]["chains"] if r["chain"] == live["id"])
    assert row["best_answered_packet_docs"] == 3 and not row["answered_packet_held_all_four"]
    assert row["docs_with_map_record"] == 3
    assert row["outcome"] == "missed"  # the notice (fourth document) was never in the packet
    assert cross["chain_runs"] == len(man["chains"])
    # a lost call leaves no reply: the group counts as unanswered
    (runs / "rivalx__layout1__r0" / "adjudicate-g000r0.json").unlink()
    out, _, _ = ra.run_audit(runs.parent, fixture, "main")
    assert out[0]["reconstruction"]["groups_unanswered"] == 1
    assert all(r["best_answered_packet_docs"] == 0 for r in out[0]["chains"])


def test_runs_without_final_answer_are_left_out(tmp_path):
    runs = tmp_path / "runs" / "main"
    (runs / "rival2b__layout1__r0").mkdir(parents=True)
    done, skipped = ra.completed_runs(runs)
    assert done == [] and skipped[0]["reason"] == "no final answer"
