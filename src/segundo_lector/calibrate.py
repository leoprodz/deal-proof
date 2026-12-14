"""File-level glue for the calibration run: build the room, seed it, score saved responses."""

from __future__ import annotations

import json
import re
from pathlib import Path

from segundo_lector.documents import load_documents
from segundo_lector.ingest import read_jsonl
from segundo_lector.room import render_items, select_room, sha256_text
from segundo_lector.schema import SchemaError, parse_json
from segundo_lector.seeded import (
    DEFAULT_CPT,
    SEED,
    build_seeded_room,
    case_text,
    dump,
    score,
    seeded_ids,
)

DEFAULT_MAILBOXES = ["williams-w3", "forney-j", "badeer-r", "motley-m", "crandell-s", "salisbury-h", "guzman-m", "semperger-c", "scholtes-d", "platter-p", "symes-k", "solberg-g", "slinger-r", "meyers-a", "linder-e", "dean-c", "stokley-c", "richter-j", "belden-t", "alonso-t", "swerzbin-m"]
_HEADER = re.compile(r"^--- (MSG|DOC) (\S+) ", re.MULTILINE)


def items_from_text(text: str) -> list[dict]:
    """Re-split a rendered room into items (kind, id, text, date)."""
    starts = [m.start() for m in _HEADER.finditer(text)]
    items = []
    for i, start in enumerate(starts):
        block = text[start : starts[i + 1] if i + 1 < len(starts) else len(text)]
        m = _HEADER.match(block)
        item = {"kind": m.group(1), "id": m.group(2), "text": block}
        if m.group(1) == "MSG":
            d = re.match(r"--- MSG \S+ (\S+) ", block)
            item["date"] = d.group(1) if d else ""
        items.append(item)
    return items


def sources_from_items(items: list[dict]) -> dict[str, str]:
    """id -> text a quote is verified against (mail: subject + body; doc: its text)."""
    out = {}
    for item in items:
        _, _, body = item["text"].partition("\n")
        if item["kind"] == "MSG" and body.startswith("Subject: "):
            body = body[len("Subject: "):]
        out[item["id"]] = body
    return out


def build(
    emails_path: Path,
    docs_path: Path,
    out_dir: Path,
    mailboxes: list[str] | None = None,
    date_from: str = "2000-05-01",
    date_to: str = "2001-06-30",
    seed: int = SEED,
    cpt: dict[str, float] | None = None,
) -> dict:
    cpt = cpt or DEFAULT_CPT
    mailboxes = mailboxes or DEFAULT_MAILBOXES
    emails = read_jsonl(emails_path)
    room, facts = select_room(emails, tuple(mailboxes), date_from, date_to)
    docs = list(load_documents(docs_path).values())
    items = render_items(docs, room)
    for item, email in zip(items[len(docs):], room, strict=True):
        item["date"] = email.date_iso
    seeded, manifest = build_seeded_room(items, seed, cpt)
    out_dir.mkdir(parents=True, exist_ok=True)
    before, after = case_text(items), case_text(seeded)
    (out_dir / "room-before.txt").write_text(before, encoding="utf-8")
    (out_dir / "room-after.txt").write_text(after, encoding="utf-8")
    seeds = {it["id"]: {"sender": it["sender"], "date": it["date"], "subject": it["subject"],
                        "body": it["body"]} for it in seeded if it.get("seeded")}
    (out_dir / "seeded-emails.json").write_text(dump(seeds), encoding="utf-8")
    manifest = {"room": {**facts, "documents": [d.doc_id for d in docs],
                         "room_chars_before": len(before), "room_chars_after": len(after),
                         "room_sha256_before_file": sha256_text(before)}, **manifest}
    (out_dir / "manifest.json").write_text(dump(manifest), encoding="utf-8")
    return manifest


def build_from_folder(docs_dir: Path, out_dir: Path, seed: int = SEED, pairs: int = 12,
                      decoys: int = 6) -> dict:
    """`calibrate build --docs DIR`: one file = one item, then plant. Same outputs as `build`."""
    from segundo_lector import folder_room as fr
    from segundo_lector.seeded import MIN_GAP_TOKENS

    items, records = fr.folder_items(docs_dir)
    tokens = fr.room_tokens(items)
    if tokens < fr.MIN_ROOM_TOKENS:
        raise fr.RoomTooSmall(
            f"this folder is about {tokens:,} tokens; a room under {fr.MIN_ROOM_TOKENS:,} tokens "
            "is too small for Deal Proof to mean anything. Add more documents.")
    cpt = fr.FOLDER_CPT
    gap = fr.min_gap_for(items, MIN_GAP_TOKENS)
    seeded, manifest = build_seeded_room(items, seed, cpt, min_gap=gap, n_pairs=pairs,
                                         n_decoys=decoys)
    out_dir.mkdir(parents=True, exist_ok=True)
    before, after = case_text(items), case_text(seeded)
    (out_dir / "room-before.txt").write_text(before, encoding="utf-8")
    (out_dir / "room-after.txt").write_text(after, encoding="utf-8")
    seeds = {it["id"]: {"sender": it["sender"], "date": it["date"], "subject": it["subject"],
                        "body": it["body"]} for it in seeded if it.get("seeded")}
    (out_dir / "seeded-emails.json").write_text(dump(seeds), encoding="utf-8")
    manifest = {"room": {"source": "folder", "files": len(records), "gap_fraction": fr.GAP_FRACTION,
                         "items": records, "room_chars_before": len(before),
                         "room_chars_after": len(after),
                         "room_sha256_before_file": sha256_text(before)}, **manifest}
    (out_dir / "manifest.json").write_text(dump(manifest), encoding="utf-8")
    (out_dir / "pairs.md").write_text(fr.pairs_markdown(manifest, seeds), encoding="utf-8")
    return manifest


def response_text(path: Path) -> str:
    raw = path.read_text(encoding="utf-8")
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return raw
    return data.get("text", raw) if isinstance(data, dict) else raw


def score_files(manifest_path: Path, room_path: Path, responses: list[Path]) -> dict:
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    sources = sources_from_items(items_from_text(room_path.read_text(encoding="utf-8")))
    parsed, failures = [], []
    for path in responses:
        try:
            parsed.append(parse_json(response_text(path)))
        except SchemaError as error:
            failures.append(f"{path.name}: {error}")
    result = score(parsed, manifest, sources)
    result["unparseable_responses"] = failures
    assert set(seeded_ids(manifest)) <= set(sources), "seeded ids missing from the room file"
    return result


def score_reads_files(manifest_path: Path, room_path: Path, responses: list[Path]) -> dict:
    from segundo_lector.seeded import score_reads

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    sources = sources_from_items(items_from_text(room_path.read_text(encoding="utf-8")))
    reads = [parse_json(response_text(p)) for p in responses]
    return score_reads(reads, manifest, sources)


def run_reads_command(room_dir: Path, out_dir: Path, reads: int, client=None) -> dict:
    """`calibrate run --reads N`: N identical full-room reads, saved, merged and scored."""
    from segundo_lector import api
    from segundo_lector.seeded import REVIEW_TASK, review_messages, score_reads  # noqa: F401

    client = client or api.chat
    room_text = (room_dir / "room-after.txt").read_text(encoding="utf-8")
    manifest = json.loads((room_dir / "manifest.json").read_text(encoding="utf-8"))
    out_dir.mkdir(parents=True, exist_ok=True)
    parsed = []
    for n in range(reads):
        response = client(api.SAVANT, review_messages(room_text), max_tokens=32000,
                          reasoning_effort="high")
        (out_dir / f"read-{n}.json").write_text(json.dumps(response, indent=2), encoding="utf-8")
        parsed.append(parse_json(response["text"]))
    sources = sources_from_items(items_from_text(room_text))
    return score_reads(parsed, manifest, sources)
