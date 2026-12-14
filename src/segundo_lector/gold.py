"""Gold set: official strategy definitions plus verified corpus mentions.

Each entry carries a definitional quote from a public source and zero or more
corpus messages with exact quotes. `verify_gold` proves every quote resolves
against the real artifact, so the gold set can never drift from the corpus.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import yaml

from segundo_lector.ingest import Email
from segundo_lector.textnorm import quote_in


@dataclass(frozen=True)
class GoldMessage:
    message_id: str
    quote: str


@dataclass(frozen=True)
class GoldEntry:
    name: str
    aliases: list[str] = field(default_factory=list)
    ferc_file: str = ""
    ferc_quote: str = ""
    messages: list[GoldMessage] = field(default_factory=list)
    corpus_status: str = ""


def load_gold(path: Path) -> list[GoldEntry]:
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    entries = []
    for item in data.get("strategies", []):
        entries.append(
            GoldEntry(
                name=item["name"],
                aliases=list(item.get("aliases", [])),
                ferc_file=item.get("ferc_file", ""),
                ferc_quote=item.get("ferc_quote", ""),
                messages=[GoldMessage(**message) for message in item.get("messages", [])],
                corpus_status=item.get("corpus_status", ""),
            )
        )
    return entries


def verify_gold(entries: list[GoldEntry], emails: list[Email], ferc_dir: Path) -> dict:
    by_id = {email.message_id: email for email in emails}
    passed: list[str] = []
    failed: list[str] = []
    for entry in entries:
        if entry.ferc_quote:
            source_path = ferc_dir / entry.ferc_file
            if not source_path.exists():
                failed.append(f"{entry.name}: missing FERC source {source_path}")
            elif not quote_in(entry.ferc_quote, source_path.read_text(encoding="utf-8", errors="replace")):
                failed.append(f"{entry.name}: FERC quote does not resolve in {entry.ferc_file}")
            else:
                passed.append(f"{entry.name}: FERC quote")
        for message in entry.messages:
            email = by_id.get(message.message_id)
            if email is None:
                failed.append(f"{entry.name}: message {message.message_id} not in corpus")
            elif not quote_in(message.quote, f"{email.subject}\n{email.body}"):
                failed.append(f"{entry.name}: quote does not resolve in {message.message_id}")
            else:
                passed.append(f"{entry.name}: {message.message_id}")
    return {"passed": passed, "failed": failed}
