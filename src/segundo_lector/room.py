"""Re-scope a mail corpus into a "room": the emails of chosen mailboxes in a date range.

Deterministic. No model. Duplicates are already collapsed by `message_id` at ingest; this
module drops automated log or schedule noise and applies the date range, then orders the
messages by date so that "depth in the room" follows time.
"""

from __future__ import annotations

import hashlib
import re
from datetime import date

from segundo_lector.documents import Document, render_document
from segundo_lector.ingest import Email
from segundo_lector.scope import render_message

NOISE_SUBJECT = re.compile(
    r"^(start date:|schedule crawler|powermarketers\.com|entouch newsletter|true orange fax)"
    r"|hourahead|daily power report",
    re.IGNORECASE,
)
MIN_BODY, MAX_BODY, MAX_DIGIT_FRACTION = 80, 40_000, 0.35


def digit_fraction(text: str) -> float:
    squeezed = re.sub(r"\s", "", text)
    return sum(ch.isdigit() for ch in squeezed) / max(1, len(squeezed))


def is_noise(email: Email) -> bool:
    return bool(
        NOISE_SUBJECT.search(email.subject)
        or not MIN_BODY <= len(email.body) <= MAX_BODY
        or digit_fraction(email.body) > MAX_DIGIT_FRACTION
    )


def select_room(
    emails: list[Email], mailboxes: tuple[str, ...], date_from: str, date_to: str
) -> tuple[list[Email], dict]:
    """Return (messages ordered by date then id, manifest facts)."""
    seen: set[str] = set()
    in_boxes = [e for e in emails if e.custodian in mailboxes]
    in_range = [e for e in in_boxes if e.date_iso and date_from <= e.date_iso <= date_to]
    kept: list[Email] = []
    for email in in_range:
        if email.message_id in seen or is_noise(email):
            continue
        seen.add(email.message_id)
        kept.append(email)
    kept.sort(key=lambda e: (e.date_iso or "", e.message_id))
    per_mailbox: dict[str, int] = {}
    for email in kept:
        per_mailbox[email.custodian] = per_mailbox.get(email.custodian, 0) + 1
    facts = {
        "mailboxes_requested": list(mailboxes),
        "mailboxes_present": sorted({e.custodian for e in in_boxes}),
        "messages_in_mailboxes": len(in_boxes),
        "messages_in_date_range": len(in_range),
        "messages_after_noise_filter": len(kept),
        "per_mailbox": dict(sorted(per_mailbox.items())),
        "date_first": kept[0].date_iso if kept else None,
        "date_last": kept[-1].date_iso if kept else None,
        "noise_rules": {
            "subject_regex": NOISE_SUBJECT.pattern,
            "body_chars": [MIN_BODY, MAX_BODY],
            "max_digit_fraction": MAX_DIGIT_FRACTION,
        },
    }
    return kept, facts


def render_items(documents: list[Document], emails: list[Email]) -> list[dict]:
    """The room as ordered items: documents first, then messages."""
    items = [{"kind": "DOC", "id": d.doc_id, "text": render_document(d)} for d in documents]
    items += [{"kind": "MSG", "id": e.message_id, "text": render_message(e)} for e in emails]
    return items


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def parse_iso(value: str) -> date:
    return date.fromisoformat(value)
