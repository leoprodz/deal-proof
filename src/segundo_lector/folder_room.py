"""Build a room from any folder of .txt, .md and .eml files, then plant risks in it.

Deterministic. No model. One file is one item. The id comes from the relative path and the
content hash, the title is the file name, the order is the sorted relative path (no mtimes).
"""

from __future__ import annotations

import hashlib
import re
from datetime import date, timedelta
from email import policy
from email.parser import BytesParser
from pathlib import Path

from segundo_lector.ingest import Email
from segundo_lector.room import sha256_text
from segundo_lector.scope import render_message
from segundo_lector.tokens import token_estimate

EXTENSIONS = (".txt", ".md", ".eml")
MIN_ROOM_TOKENS = 30_000
GAP_FRACTION = 0.15
FOLDER_CPT = {"DOC": 4.0, "MSG": 4.0}  # chars per token: the repo's own chars/4 estimate
BASE_DATE = date(2020, 1, 1)
SPAN_DAYS = 700
SENDER = "files@dataroom.example"
_HEADER_LIKE = re.compile(r"^(--- (?:MSG|DOC) )", re.MULTILINE)


class RoomTooSmall(ValueError):
    pass


def _eml_text(raw: bytes) -> str:
    msg = BytesParser(policy=policy.default).parsebytes(raw)
    body_part = msg.get_body(preferencelist=("plain", "html"))
    body = body_part.get_content() if body_part is not None else ""
    head = "".join(f"{k}: {msg[k]}\n" for k in ("From", "To", "Date", "Subject") if msg[k])
    return f"{head}\n{body}"


def read_text_file(path: Path) -> str:
    raw = path.read_bytes()
    text = _eml_text(raw) if path.suffix.lower() == ".eml" else raw.decode("utf-8", "replace")
    text = text.replace("\r\n", "\n").replace("\r", "\n").strip()
    # a line that looks like a room header would break item splitting: indent it
    return _HEADER_LIKE.sub(r" \1", text)


def list_files(folder: Path) -> list[Path]:
    files = [p for p in folder.rglob("*") if p.is_file() and p.suffix.lower() in EXTENSIONS]
    return sorted(files, key=lambda p: p.relative_to(folder).as_posix())


def folder_items(folder: Path) -> tuple[list[dict], list[dict]]:
    """Return (room items, per-file records). Raises if the folder has no usable files."""
    files = list_files(folder)
    texts = []
    for path in files:
        rel = path.relative_to(folder).as_posix()
        text = read_text_file(path)
        if text:
            texts.append((rel, path.name, text))
    if not texts:
        raise RoomTooSmall(f"no .txt, .md or .eml files with text found under {folder}")
    items, records = [], []
    n = len(texts)
    for i, (rel, name, text) in enumerate(texts):
        digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
        item_id = "doc-" + hashlib.sha256(f"{rel}\0{digest}".encode()).hexdigest()[:16]
        day = (BASE_DATE + timedelta(days=i * SPAN_DAYS // n)).isoformat()
        email = Email(message_id=item_id, custodian="folder", date_iso=day, sender=SENDER,
                      subject=name, body=text)
        items.append({"kind": "MSG", "id": item_id, "text": render_message(email), "date": day})
        records.append({"id": item_id, "path": rel, "sha256": digest, "chars": len(text)})
    return items, records


def room_tokens(items: list[dict]) -> int:
    return token_estimate("".join(i["text"] for i in items))


def min_gap_for(items: list[dict], builtin_gap: int) -> int:
    """15 percent of the room, but never more than the built-in minimum distance."""
    return min(builtin_gap, int(GAP_FRACTION * room_tokens(items)))


def pairs_markdown(manifest: dict, seeded: dict[str, dict]) -> str:
    lines = ["# Planted pairs and decoys", "",
             (f"Seed {manifest['seed']}. Minimum distance between the two halves: "
              f"{manifest['min_gap_tokens']:,} estimated tokens."), "",
             "| Pair | Distance (tokens) | First half at | Second half at |", "|---|---|---|---|"]
    for p in manifest["pairs"]:
        lines.append(f"| {p['key']} | {p['distance_tokens']:,} | {p['first_pos']['token_offset']:,} "
                     f"| {p['second_pos']['token_offset']:,} |")
    lines += ["", "| Decoy | At (tokens) |", "|---|---|"]
    for d in manifest["decoys"]:
        lines.append(f"| {d['key']} | {d['pos']['token_offset']:,} |")
    lines += ["", "## Planted emails (fictional)", ""]
    for key, mail in seeded.items():
        lines += [f"### {key}", f"From: {mail['sender']}  Date: {mail['date']}",
                  f"Subject: {mail['subject']}", "", mail["body"], ""]
    return "\n".join(lines)


def digest_of(text: str) -> str:
    return sha256_text(text)
