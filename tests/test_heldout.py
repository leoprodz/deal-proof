import json

from segundo_lector import heldout as h
from segundo_lector.memo import build_memo
from segundo_lector.rival import Budget, Rival, groups_for, make_windows


def chains():
    return h.build_chains()


def test_fixture_split_and_determinism():
    a, b = h.build_chains(), h.build_chains()
    assert [c["id"] for c in a] == [c["id"] for c in b]
    assert [d["text"] for c in a for d in c["docs"]] == [d["text"] for c in b for d in c["docs"]]
    for split in ("canary", "heldout"):
        sel = [c for c in a if c["split"] == split]
        assert len(sel) == 12
        assert sum(c["terminal"] == "risk" for c in sel) == 6
    assert sum(c["terminal"] == "risk" for c in a) == 12
    assert all(len(c["docs"]) == 4 for c in a)
    assert len({d["file"] for c in a for d in c["docs"]}) == 96


def test_no_marker_in_documents():
    for c in chains():
        for d in c["docs"]:
            assert ".example" not in d["text"] and "canary" not in d["text"].lower()
            assert "held-out" not in d["text"].lower()


def test_flip_changes_only_the_terminal_notice():
    c = chains()[0]
    f = h.flip_chain(c)
    assert f["terminal"] != c["terminal"]
    for old, new in zip(c["docs"], f["docs"], strict=True):
        if old["role"] == "notice":
            assert old["text"] != new["text"] and old["file"] == new["file"]
        else:
            assert old["text"] == new["text"]


def _room(layout=1):
    cs = chains()
    contracts = [(f"Filler{i}.txt", "Plain agreement text. " * 200) for i in range(5)]
    items = h.room_items(contracts, cs, layout)
    return cs, items, h.manifest(cs, items)


def _finding(items, man, chain_id, roles):
    ids = man["chains"][[c["id"] for c in man["chains"]].index(chain_id)]["docs"]
    by_id = {i["id"]: i for i in items}
    ev = []
    for r in roles:
        body = by_id[ids[r]]["body"]
        ev.append({"message_id": ids[r], "quote": body.split("\n")[0], "why": "x"})
    return {"title": "t", "conclusion": "c", "evidence": ev}


def test_scorer_counts_risk_hits_and_false_alarms():
    cs, items, man = _room()
    src = h.sources_of(items)
    risk = next(c["id"] for c in cs if c["terminal"] == "risk")
    safe = next(c["id"] for c in cs if c["terminal"] == "safe")
    parsed = {"findings": [_finding(items, man, risk, ["exception", "notice"]),
                           _finding(items, man, safe, ["rule", "exception"])]}
    s = h.score([parsed], man, src)
    assert s["per_chain"][risk]["resolved"] and s["per_chain"][safe]["detected"]
    assert s["all"]["caught"] == 1 and s["all"]["false_alarms"] == 1
    # a quote that is not in the document does not count
    bad = {"findings": [{"title": "t", "evidence": [
        {"message_id": man["chains"][0]["docs"]["exception"], "quote": "invented text", "why": ""},
        {"message_id": man["chains"][0]["docs"]["notice"], "quote": "invented text", "why": ""}]}]}
    assert h.score([bad], man, src)["all"]["caught"] == 0


def test_layouts_keep_ids_and_change_order():
    _, i1, m1 = _room(1)
    _, i2, m2 = _room(2)
    assert m1 == m2 and [i["id"] for i in i1] == [i["id"] for i in i2][::-1]


def test_memo_shows_canary_next_to_heldout():
    cs, items, man = _room()
    src = h.sources_of(items)
    good = [c["id"] for c in cs if c["terminal"] == "risk" and c["split"] == "canary"]
    parsed = {"findings": [_finding(items, man, cid, ["exception", "notice"]) for cid in good]}
    text = build_memo(man, src, [parsed])
    assert "Canary: risks caught" in text and "| 1 | 6 of 6 | 0 of 6 | 0 of 6 | 0 of 6 |" in text
    assert "looks good on canaries, fails held-out" in text


class FakeModel:
    """Returns a record for every doc id it sees in the window, and a finding if asked to adjudicate."""

    def __init__(self, items):
        self.items = items

    def __call__(self, messages, effort, attempt=0):
        text = messages[-1]["content"]
        import re
        ids = re.findall(r"^--- MSG (\S+) ", text, re.MULTILINE)
        if "return one compact JSON record" in text.lower() or '"records"' in text:
            recs = []
            for i in ids:
                body = next(it for it in self.items if it["id"] == i)["body"]
                ents = re.findall(r"between ([A-Z][\w .,]+?) and ([A-Z][\w .,]+?)[ .(]", body)
                names = [n for pair in ents[:1] for n in pair]
                kind = "amendment" if body.startswith("AMENDMENT") else "side letter" if "SIDE LETTER" in body else "notice" if body.startswith("NOTICE") else "agreement"
                recs.append({"doc_id": i, "doc_type": kind, "entities": names, "references": [],
                             "modifications": ["x"] if kind != "agreement" else []})
            return {"text": json.dumps({"records": recs}), "usage": {"prompt_tokens": 100, "completion_tokens": 10}, "seconds": 0}
        if "TASK" in text and "GROUP" in text:
            return {"text": json.dumps({"findings": []}), "usage": {"prompt_tokens": 100, "completion_tokens": 5}, "seconds": 0}
        return {"text": json.dumps({"findings": []}), "usage": {"prompt_tokens": 10, "completion_tokens": 5}, "seconds": 0}


def test_windows_cover_every_document_and_respect_budget():
    _, items, _ = _room()
    ws = make_windows(items, budget=1500)
    seen = [i for w in ws for i in w["ids"]]
    assert set(seen) == {i["id"] for i in items}
    big = [{"kind": "MSG", "id": "doc-big", "text": "--- MSG doc-big d s ---\nSubject: big\n\n" + "word " * 20000}]
    parts = make_windows(big, budget=5000, overlap=100)
    assert len(parts) > 1 and all(p["continued"] == ["doc-big"] for p in parts)


def test_rival_reads_everything_and_groups_the_chains(tmp_path):
    cs, items, _man = _room()
    from segundo_lector.calibrate import items_from_text
    items = items_from_text(h.room_text(items)) and h.room_items(
        [(f"Filler{i}.txt", "Plain agreement text. " * 200) for i in range(5)], cs, 1)
    for it in items:
        it["body"] = it.get("body", "")
    rv = Rival(items, FakeModel(items), tmp_path, Budget(6_000_000, 128_000, 60), workers=2)
    records, _windows = rv.map()
    assert set(records) == {i["id"] for i in items}
    from segundo_lector.rival import Index
    groups = groups_for(Index(items, records))
    assert groups, "chains share party names, so seeds must produce groups"
    summary = rv.run()
    assert summary["all_documents_read"] and summary["calls_failed"] == 0
    assert (tmp_path / "final.json").exists() and (tmp_path / "records.json").exists()
