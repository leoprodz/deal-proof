"""Ingest the Enron maildir into a stable JSONL of messages.

The unit is `Email`. `message_id` is derived from content, not from file order,
so the same message in two folders collapses to one record with two folders and
every downstream citation survives a re-ingest.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import asdict, dataclass, field
from email import policy
from email.parser import BytesParser
from email.utils import parsedate_to_datetime
from pathlib import Path

# System folders whose contents are copies or noise, not correspondence.

_BLANK = re.compile(r"\n{3,}")


@dataclass(frozen=True)
class Email:
    message_id: str
    custodian: str
    folders: list[str] = field(default_factory=list)
    date_raw: str = ""
    date_iso: str | None = None
    sender: str = ""
    recipients: list[str] = field(default_factory=list)
    subject: str = ""
    body: str = ""
    source_path: str = ""
    body_line_start: int | None = None


def stable_id(sender: str, date_raw: str, subject: str, body: str) -> str:
    digest = hashlib.sha1()
    for part in (sender, date_raw, subject, body):
        digest.update(part.strip().encode("utf-8", "replace"))
        digest.update(b"\x00")
    return "msg-" + digest.hexdigest()[:16]


def _text_body(message) -> str:
    if message.is_multipart():
        for part in message.walk():
            if part.get_content_type() == "text/plain":
                try:
                    return part.get_content()
                except (LookupError, UnicodeDecodeError):
                    return part.get_payload(decode=True).decode("utf-8", "replace")
        return ""
    if message.get_content_type() != "text/plain":
        return ""
    try:
        return message.get_content()
    except (LookupError, UnicodeDecodeError):
        payload = message.get_payload(decode=True)
        return payload.decode("utf-8", "replace") if payload else ""


def _body_line_start(raw_text: str) -> int | None:
    head, sep, _ = raw_text.replace("\r\n", "\n").partition("\n\n")
    if not sep:
        return None
    return head.count("\n") + 3  # 1-based line of the first body line


def parse_message(raw: bytes, custodian: str, folder: str, source_path: Path) -> Email | None:
    message = BytesParser(policy=policy.default).parsebytes(raw)
    date_raw = str(message.get("Date", "") or "")
    try:
        date_iso = parsedate_to_datetime(date_raw).date().isoformat() if date_raw else None
    except (TypeError, ValueError):
        date_iso = None
    body = _BLANK.sub("\n\n", _text_body(message)).strip()
    if not body:
        return None
    sender = str(message.get("From", "") or "")
    subject = str(message.get("Subject", "") or "")
    recipients = [str(value) for value in (message.get_all("To") or [])]
    raw_text = raw.decode("utf-8", "replace")
    return Email(
        message_id=stable_id(sender, date_raw, subject, body),
        custodian=custodian,
        folders=[folder],
        date_raw=date_raw,
        date_iso=date_iso,
        sender=sender,
        recipients=recipients,
        subject=subject,
        body=body,
        source_path=str(source_path),
        body_line_start=_body_line_start(raw_text),
    )


def ingest_maildir(maildir: Path) -> dict[str, Email]:
    """Read every message under `maildir/<custodian>/<folder>/...`, deduplicated."""
    records: dict[str, Email] = {}
    files = 0
    for path in sorted(maildir.rglob("*")):
        if not path.is_file():
            continue
        files += 1
        relative = path.relative_to(maildir)
        custodian, folder = relative.parts[0], relative.parts[1]
        try:
            raw = path.read_bytes()
            parsed = parse_message(raw, custodian, folder, path)
        except (OSError, ValueError):
            continue
        if parsed is None:
            continue
        existing = records.get(parsed.message_id)
        if existing is None:
            records[parsed.message_id] = parsed
        elif folder not in existing.folders:
            merged = asdict(existing)
            merged["folders"] = sorted([*existing.folders, folder])
            records[parsed.message_id] = Email(**merged)
    return {"files": files, "messages": records}


def write_jsonl(records: dict[str, Email], out: Path) -> int:
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", encoding="utf-8") as handle:
        for email in sorted(records.values(), key=lambda item: item.message_id):
            handle.write(json.dumps(asdict(email), ensure_ascii=False) + "\n")
    return len(records)


def read_jsonl(path: Path) -> list[Email]:
    with path.open(encoding="utf-8") as handle:
        return [Email(**json.loads(line)) for line in handle]
