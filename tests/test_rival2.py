import json
import re

from segundo_lector import heldout as h
from segundo_lector.rival import Budget
from segundo_lector.rival2 import Rival2, freeze_prompts


def _items():
    cs = h.build_chains()[:2]
    filler = [(f"Filler{i}.txt", "Plain agreement text. " * 200) for i in range(3)]
    return h.room_items(filler, cs, 1)


def _quote(item):
    body = item["text"].partition("\n")[2]
    return " ".join(body.split())[:40]


class Fake:
    """Map: a record per document. Adjudicate: one finding on the first two documents of the packet.
    Verify: contradicted, citing the last document of the packet, and it records what it saw."""

    def __init__(self, items, verdict="contradicted"):
        self.by_id = {i["id"]: i for i in items}
        self.verdict, self.verify_packets = verdict, []

    def __call__(self, messages, effort, attempt=0):
        text = messages[-1]["content"]
        ids = re.findall(r"^--- MSG (\S+) ", text, re.MULTILINE)
        ok = {"usage": {"prompt_tokens": 100, "completion_tokens": 10}, "seconds": 0}
        if '"records"' in text:
            recs = []
            for i in ids:
                body = self.by_id[i]["body"]
                pair = re.findall(r"between ([A-Z][\w .,]+?) and ([A-Z][\w .,]+?)[ .(]", body)
                kind = ("amendment" if body.startswith("AMENDMENT") else "side letter" if "SIDE LETTER" in body
                        else "notice" if body.startswith("NOTICE") else "agreement")
                recs.append({"doc_id": i, "doc_type": kind, "entities": [n for p in pair[:1] for n in p],
                             "references": [], "modifications": ["x"] if kind != "agreement" else []})
            return {"text": json.dumps({"records": recs}), **ok}
        if text.startswith("A reader proposed"):
            self.verify_packets.append(ids)
            last = self.by_id[ids[-1]]
            ev = [{"message_id": ids[-1], "quote": _quote(last), "why": "later notice"}]
            return {"text": json.dumps({"verdict": self.verdict, "reason": "later notice", "evidence": ev}), **ok}
        if "Below are findings" in text:
            return {"text": text.split("FINDINGS\n", 1)[1] and json.dumps({"findings": json.loads(text.split("FINDINGS\n", 1)[1])}), **ok}
        if "GROUP" in text:
            if len(ids) < 2:
                return {"text": json.dumps({"findings": []}), **ok}
            ev = [{"message_id": i, "quote": _quote(self.by_id[i]), "why": "x"} for i in ids[:2]]
            return {"text": json.dumps({"findings": [{"title": "t " + ids[0], "conclusion": "c", "evidence": ev}]}), **ok}
        return {"text": json.dumps({"findings": []}), **ok}


def test_contradicted_finding_is_dropped_and_not_restored(tmp_path):
    items = _items()
    rv = Rival2(items, Fake(items), tmp_path, Budget(60_000_000, 10_000_000, 600), workers=2)
    summary = rv.run()
    assert summary["findings_verified"] > 0
    assert summary["verification_actions"].get("dropped") == summary["findings_verified"]
    assert json.loads((tmp_path / "final.json").read_text())["findings"] == []


def test_confirmed_finding_survives_and_verification_packet_pulls_linked_documents(tmp_path):
    items = _items()
    fake = Fake(items, verdict="confirmed")
    rv = Rival2(items, fake, tmp_path, Budget(60_000_000, 10_000_000, 600), workers=2)
    summary = rv.run()
    final = json.loads((tmp_path / "final.json").read_text())["findings"]
    assert summary["verification_actions"].get("confirmed") and final
    assert all("_verification" not in f for f in final)
    # the packet holds the cited documents plus linked ones, more than the two the finding cites
    assert max(len(p) for p in fake.verify_packets) > 2


def test_freeze_hash_is_stable_and_covers_prompts():
    a, b = freeze_prompts(), freeze_prompts()
    assert a["sha256"] == b["sha256"] and "verify_template" in a and a["settings"]["reducer_may_drop"] is True


def test_v2b_retries_a_reply_that_used_its_whole_cap(tmp_path):
    from segundo_lector.rival2 import Rival2b
    calls = []

    def call(messages, effort, attempt=0):
        calls.append(attempt)
        used = 16384 if attempt == 0 else 900
        return {"text": '{"records": []}', "usage": {"prompt_tokens": 1, "completion_tokens": used}, "seconds": 0}

    rv = Rival2b([], call, tmp_path, Budget(10**9, 10**9, 600), workers=1)
    assert rv._call("map", "w000", [{"role": "user", "content": "x"}]) is not None
    assert calls == [0, 1]
    base = Rival2([], call, tmp_path / "b", Budget(10**9, 10**9, 600), workers=1)
    calls.clear()
    assert base._call("map", "w000", [{"role": "user", "content": "x"}]) is not None and calls == [0]
