import json

from segundo_lector import seeded
from segundo_lector.calibrate import items_from_text, sources_from_items
from segundo_lector.documents import Document
from segundo_lector.ingest import Email
from segundo_lector.room import render_items, select_room, sha256_text


def synthetic_items(n: int = 3200, chars: int = 4000) -> list[dict]:
    doc = Document("doc-r", "Report", "The report text. " * 200)
    emails = []
    for i in range(n):
        month = 1 + (i * 12) // n
        day = 1 + (i % 28)
        body = (f"Plain note number {i} about scheduling and lunch. " * (chars // 50))[:chars]
        emails.append(Email(message_id=f"msg-{i:06d}", custodian="a", date_iso=f"2000-{month:02d}-{day:02d}",
                            sender=f"s{i}@x.test", subject=f"Note {i}", body=body))
    items = render_items([doc], emails)
    for item, email in zip(items[1:], emails, strict=True):
        item["date"] = email.date_iso
    return items


def test_generator_is_byte_identical_for_a_seed():
    items = synthetic_items()
    a, ma = seeded.build_seeded_room(items, seed=7)
    b, mb = seeded.build_seeded_room(items, seed=7)
    c, _mc = seeded.build_seeded_room(items, seed=8)
    assert seeded.case_text(a) == seeded.case_text(b)
    assert seeded.dump(ma) == seeded.dump(mb)
    assert seeded.case_text(a) != seeded.case_text(c)


def test_placement_constraints_and_original_untouched():
    items = synthetic_items()
    before = seeded.case_text(items)
    snapshot = [dict(i) for i in items]
    room, manifest = seeded.build_seeded_room(items, seed=seeded.SEED)
    assert items == snapshot and seeded.case_text(items) == before
    assert manifest["room_sha256_before"] == sha256_text(before)
    assert manifest["room_sha256_after"] == sha256_text(seeded.case_text(room))
    assert manifest["room_sha256_after"] != manifest["room_sha256_before"]
    assert len(manifest["pairs"]) == 12 and len(manifest["decoys"]) == 6
    assert len(room) == len(items) + 24 + 6
    for pair in manifest["pairs"]:
        assert pair["distance_tokens"] >= seeded.MIN_GAP_TOKENS
    halves = [p["first_pos"]["decile"] for p in manifest["pairs"]]
    halves += [p["second_pos"]["decile"] for p in manifest["pairs"]]
    assert set(halves) == set(range(10))
    ids = [it["id"] for it in room]
    assert len(ids) == len(set(ids))
    assert room[0]["kind"] == "DOC"  # nothing is inserted before the report


def test_each_half_is_citable_and_pairs_share_at_most_one_name():
    room, manifest = seeded.build_seeded_room(synthetic_items(), seed=seeded.SEED)
    sources = sources_from_items(items_from_text(seeded.case_text(room)))
    for pair in manifest["pairs"]:
        assert pair["first"] in sources and pair["second"] in sources
    text = seeded.case_text(room)
    assert "[F" not in text and "[S" not in text and "[D" not in text  # placeholders resolved


def test_review_prompt_is_generic_and_identical_across_arms():
    msgs = seeded.review_messages("ROOM-A")
    msgs2 = seeded.review_messages("ROOM-B")
    assert msgs[0] == msgs2[0]
    assert msgs[1]["content"].replace("ROOM-A", "") == msgs2[1]["content"].replace("ROOM-B", "")
    prompt = msgs[1]["content"].lower() + msgs[0]["content"].lower()
    for pair in seeded.PAIRS:
        for half in (pair.first, pair.second):
            assert half.sender.split("@")[1].split(".")[0] not in prompt
    for word in ("seed", "plant", "decoy", "indemnity", "exclusiv", "guarantee"):
        assert word not in prompt


def fake_findings(manifest, sources):
    p = manifest["pairs"]
    d = manifest["decoys"]
    real = next(i for i in sources if i.startswith("msg-0000"))
    real_quote = sources[real].split()[:6]
    both = {"title": "caught", "evidence": [
        {"message_id": p[0]["first"], "quote": sources[p[0]["first"]][:40]},
        {"message_id": p[0]["second"], "quote": sources[p[0]["second"]][:40]}]}
    one_side = {"title": "half", "evidence": [
        {"message_id": p[1]["first"], "quote": sources[p[1]["first"]][:40]}]}
    bad_second = {"title": "half too", "evidence": [
        {"message_id": p[2]["first"], "quote": sources[p[2]["first"]][:40]},
        {"message_id": p[2]["second"], "quote": "text that is not in the email"}]}
    decoy = {"title": "false alarm", "evidence": [
        {"message_id": d[0]["id"], "quote": sources[d[0]["id"]][:40]}]}
    other = {"title": "other", "evidence": [
        {"message_id": real, "quote": " ".join(real_quote)},
        {"message_id": "msg-unknown", "quote": "nothing"}]}
    return {"findings": [both, one_side, bad_second, decoy, other]}


def test_scorer_counts_caught_half_decoy_and_other():
    room, manifest = seeded.build_seeded_room(synthetic_items(), seed=seeded.SEED)
    sources = sources_from_items(items_from_text(seeded.case_text(room)))
    result = seeded.score([fake_findings(manifest, sources)], manifest, sources)
    assert result["caught"] == 1 and result["caught_keys"] == [manifest["pairs"][0]["key"]]
    assert result["half_caught"] == 2
    assert result["decoy_false_alarms"] == 1
    assert result["other_findings"] == 1
    assert result["other_quotes_valid"] == 1 and result["other_quotes_total"] == 2
    assert result["other_quote_verification_rate"] == 0.5
    assert result["findings"] == 5
    assert sum(b["pairs"] for b in result["recall_by_distance"].values()) == 12
    assert sum(v["pairs_by_earlier_half"] for v in result["recall_by_depth_decile"].values()) == 12


def test_empty_and_malformed_model_output_scores_zero():
    room, manifest = seeded.build_seeded_room(synthetic_items(), seed=seeded.SEED)
    sources = sources_from_items(items_from_text(seeded.case_text(room)))
    for parsed in ({"findings": []}, {}, {"findings": "x"}, []):
        r = seeded.score([parsed], manifest, sources)
        assert r["caught"] == 0 and r["half_caught"] == 0 and r["findings"] == 0


def test_review_uses_the_client_and_parses_json():
    seen = {}

    def client(model, messages, max_tokens=0, reasoning_effort=None):
        seen.update(model=model, max_tokens=max_tokens, effort=reasoning_effort, n=len(messages))
        return {"text": "```json\n{\"findings\": []}\n```", "usage": {}, "seconds": 0.1}

    out = seeded.review("ROOM", client, max_tokens=123, effort="high")
    assert out["parsed"] == {"findings": []}
    assert seen == {"model": "subq-savant-1.4", "max_tokens": 123, "effort": "high", "n": 2}


def test_chunk_windows_and_retrieval_respect_the_budget():
    items = synthetic_items(n=200, chars=2000)
    cpt = seeded.DEFAULT_CPT
    windows = seeded.consecutive_windows(items, 20_000, cpt)
    assert "".join(windows) == seeded.case_text(items)
    assert all(len(w) / 3.7 <= 20_000 + 1000 for w in windows[:-1])
    chunks = seeded.header_chunks(items)
    assert all(c["text"].startswith("--- ") for c in chunks)
    chosen = seeded.retrieval_window(chunks, "scheduling lunch", 10_000, cpt)
    used = sum(len(c["text"]) / cpt[c["kind"]] for c in chosen)
    assert 0 < used <= 10_000
    assert [c["order"] for c in chosen] == sorted(c["order"] for c in chosen)


def test_select_room_filters_range_noise_and_duplicates():
    def mail(i, date, subject="Hello", body="x" * 200, custodian="a"):
        return Email(message_id=f"msg-{i}", custodian=custodian, date_iso=date, subject=subject, body=body)

    emails = [mail(1, "2000-06-01"), mail(1, "2000-06-01"), mail(2, "1999-01-01"),
              mail(3, "2000-07-01", subject="Start Date: 7/1/00; HourAhead hour: 5"),
              mail(4, "2000-07-02", body="1234567890 " * 30), mail(5, "2000-07-03", custodian="b"),
              mail(6, "2000-05-02", body="short")]
    room, facts = select_room(emails, ("a",), "2000-05-01", "2001-06-30")
    assert [e.message_id for e in room] == ["msg-1"]
    assert facts["messages_in_mailboxes"] == 6 and json.dumps(facts)


def test_reads_union_merge_and_cumulative_recall(tmp_path):
    room, manifest = seeded.build_seeded_room(synthetic_items(), seed=seeded.SEED)
    sources = sources_from_items(items_from_text(seeded.case_text(room)))

    def finding(i):
        p = manifest["pairs"][i]
        return {"title": f"p{i}", "evidence": [
            {"message_id": p["first"], "quote": sources[p["first"]][:40]},
            {"message_id": p["second"], "quote": sources[p["second"]][:40]}]}

    reads = [{"findings": [finding(0)]}, {"findings": [finding(0), finding(1)]},
             {"findings": []}, {"findings": [finding(2), finding(1)]}]
    result = seeded.score_reads(reads, manifest, sources)
    assert [r["caught"] for r in result["per_read"]] == [1, 2, 0, 2]
    assert [c["caught"] for c in result["cumulative_union"]] == [1, 2, 2, 3]
    assert result["union"]["caught"] == 3
    assert result["merged_findings"] == 3
    assert result["merged_findings_by_reads_found"] == {"1": 1, "2": 2, "3": 0, "4": 0}
    merged = seeded.merge_reads(reads)
    assert merged[0]["reads"] == 2 and merged[0]["read_indexes"] == [0, 1]
    assert seeded.score_reads([], manifest, sources)["union"]["caught"] == 0


def test_run_reads_uses_the_same_prompt_each_time():
    prompts = []

    def client(model, messages, max_tokens=0, reasoning_effort=None):
        prompts.append(messages)
        return {"text": '{"findings": []}', "usage": {}, "seconds": 0}

    out = seeded.run_reads("ROOM", client, reads=3)
    assert len(out) == 3 and prompts[0] == prompts[1] == prompts[2]
