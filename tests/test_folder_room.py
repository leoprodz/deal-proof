import json
from pathlib import Path

import pytest

from segundo_lector import calibrate, cli, seeded
from segundo_lector.folder_room import MIN_ROOM_TOKENS, RoomTooSmall


def make_folder(root: Path, n: int = 60, chars: int = 6000) -> Path:
    for i in range(n):
        sub = root / f"part{i % 3}"
        sub.mkdir(parents=True, exist_ok=True)
        (sub / f"note-{i:03d}.txt").write_text(
            (f"Memo {i}. We discussed supply schedules and the office lunch rota. " * 200)[:chars],
            encoding="utf-8")
    (root / "ignored.pdf").write_bytes(b"%PDF")
    (root / "mail.eml").write_text(
        "From: a@x.example\nTo: b@x.example\nSubject: Hello\nDate: Mon, 1 Jan 2001 10:00:00 +0000\n\n"
        "Body of the mail. " * 50, encoding="utf-8")
    return root


def test_same_folder_and_seed_give_same_hash(tmp_path):
    docs = make_folder(tmp_path / "docs")
    a = calibrate.build_from_folder(docs, tmp_path / "a", seed=5)
    b = calibrate.build_from_folder(docs, tmp_path / "b", seed=5)
    c = calibrate.build_from_folder(docs, tmp_path / "c", seed=6)
    assert a["room_sha256_after"] == b["room_sha256_after"]
    assert a["room_sha256_after"] != c["room_sha256_after"]
    assert a["room"]["files"] == 61  # 60 txt + 1 eml, the pdf is skipped
    paths = [i["path"] for i in a["room"]["items"]]
    assert paths == sorted(paths)


def test_every_pair_respects_the_scaled_distance_rule(tmp_path):
    docs = make_folder(tmp_path / "docs")
    m = calibrate.build_from_folder(docs, tmp_path / "out", seed=seeded.SEED)
    assert m["min_gap_tokens"] == int(0.15 * m["room_est_tokens_before"]) or m["min_gap_tokens"] <= 400_000
    assert m["min_gap_tokens"] < 400_000
    assert len(m["pairs"]) == 12 and len(m["decoys"]) == 6
    for pair in m["pairs"]:
        assert pair["distance_tokens"] >= m["min_gap_tokens"]
    assert (tmp_path / "out" / "pairs.md").read_text().startswith("# Planted pairs")


def test_pairs_and_decoys_options(tmp_path):
    docs = make_folder(tmp_path / "docs")
    m = calibrate.build_from_folder(docs, tmp_path / "out", pairs=4, decoys=2)
    assert len(m["pairs"]) == 4 and len(m["decoys"]) == 2


def test_small_room_is_refused(tmp_path):
    docs = make_folder(tmp_path / "docs", n=3, chars=2000)
    with pytest.raises(RoomTooSmall):
        calibrate.build_from_folder(docs, tmp_path / "out")
    assert MIN_ROOM_TOKENS == 30_000
    assert cli.main(["calibrate", "build", "--docs", str(docs), "--out-dir", str(tmp_path / "o2")]) == 2


def test_scoring_and_reads_work_on_a_folder_room(tmp_path):
    docs = make_folder(tmp_path / "docs")
    out = tmp_path / "out"
    assert cli.main(["calibrate", "build", "--docs", str(docs), "--out-dir", str(out)]) == 0
    manifest = json.loads((out / "manifest.json").read_text())
    room = (out / "room-after.txt").read_text()
    sources = calibrate.sources_from_items(calibrate.items_from_text(room))
    p = manifest["pairs"][0]
    response = {"findings": [{"title": "both halves", "evidence": [
        {"message_id": p["first"], "quote": sources[p["first"]][:40]},
        {"message_id": p["second"], "quote": sources[p["second"]][:40]}]}]}
    resp_file = tmp_path / "read-0.json"
    resp_file.write_text(json.dumps({"text": json.dumps(response)}), encoding="utf-8")
    scored = calibrate.score_files(out / "manifest.json", out / "room-after.txt", [resp_file])
    assert scored["caught"] == 1 and scored["caught_keys"] == [p["key"]]
    merged = calibrate.score_reads_files(out / "manifest.json", out / "room-after.txt", [resp_file])
    assert merged["union"]["caught"] == 1

    calls = []

    def fake_client(model, messages, max_tokens=0, reasoning_effort=None):
        calls.append(model)
        return {"text": json.dumps(response), "usage": {}, "seconds": 0}

    live = calibrate.run_reads_command(out, tmp_path / "reads", 2, client=fake_client)
    assert len(calls) == 2 and live["union"]["caught"] == 1


def test_memo_offline_on_saved_contracts_room():
    root = Path(__file__).resolve().parents[1] / "results" / "contracts-20261213"
    room = root / "room" / "room-after.txt"
    if not room.exists():
        pytest.skip("rebuild the room with `calibrate build` to run this test")
    from segundo_lector.memo import ONE_LINE, build_memo
    from segundo_lector.schema import parse_json

    manifest = json.loads((root / "room" / "manifest.json").read_text())
    sources = calibrate.sources_from_items(calibrate.items_from_text(room.read_text()))
    reads = [parse_json(calibrate.response_text(p)) for p in sorted((root / "reads").glob("read-*.json"))]
    memo = build_memo(manifest, sources, reads)
    assert ONE_LINE in memo
    assert "| 4 | 11 of 12 | 12 of 12 | 0 of 6 |" in memo
    assert "No read returned a finding with a verified quote on a real document." in memo


def test_memo_lists_real_findings_with_file_names_and_uncaught_kinds(tmp_path):
    from segundo_lector.memo import build_memo

    docs = make_folder(tmp_path / "docs")
    m = calibrate.build_from_folder(docs, tmp_path / "out", seed=5)
    sources = calibrate.sources_from_items(
        calibrate.items_from_text((tmp_path / "out" / "room-after.txt").read_text()))
    real = next(i for i in m["room"]["items"] if i["path"].startswith("part0"))
    quote = "We discussed supply schedules"
    read = {"findings": [{"title": "Schedules", "risk": "x", "evidence": [
        {"message_id": real["id"], "quote": quote, "why": "w"},
        {"message_id": real["id"], "quote": "this text is not in the room", "why": "w"}]}]}
    memo = build_memo(m, sources, [read])
    assert f'{real["path"]}: "{quote}"' in memo
    assert "not in the room" not in memo
    assert "## Planted risks no read caught" in memo and "- liability cap" in memo
