"""Scope a corpus by custodian, dates and keywords, then render a capped bundle.

The bundle is the artifact the model reads. Every message carries a provenance
header, the order is deterministic, and the hard cap is enforced in one place.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass

from segundo_lector.ingest import Email
from segundo_lector.tokens import token_estimate

DEFAULT_CAP = 3_500_000


@dataclass(frozen=True)
class Scope:
    name: str
    custodians: tuple[str, ...] | None = None
    date_from: str | None = None
    date_to: str | None = None
    keywords: tuple[str, ...] = ()

    def matches(self, email: Email) -> bool:
        if self.custodians is not None and email.custodian not in self.custodians:
            return False
        if self.date_from and (email.date_iso is None or email.date_iso < self.date_from):
            return False
        if self.date_to and (email.date_iso is None or email.date_iso > self.date_to):
            return False
        if self.keywords:
            haystack = f"{email.subject}\n{email.body}".lower()
            if not any(word.lower() in haystack for word in self.keywords):
                return False
        return True


def select(emails: list[Email], scope: Scope) -> list[Email]:
    return [email for email in emails if scope.matches(email)]


def keyword_hits(email: Email, keywords: tuple[str, ...]) -> int:
    haystack = f"{email.subject}\n{email.body}".lower()
    return sum(1 for word in keywords if word.lower() in haystack)


def render_message(email: Email) -> str:
    date = email.date_iso or email.date_raw or "unknown-date"
    return (
        f"--- MSG {email.message_id} {date} {email.sender} ---\n"
        f"Subject: {email.subject}\n\n"
        f"{email.body}\n\n"
    )


def build_bundle(
    emails: list[Email], cap: int = DEFAULT_CAP, keywords: tuple[str, ...] = ()
) -> tuple[str, dict]:
    """Render a deterministic, capped bundle plus its manifest."""
    ranked = sorted(
        emails,
        key=lambda email: (
            -keyword_hits(email, keywords),
            email.date_iso or "9999-12-31",
            email.message_id,
        ),
    )
    chunks: list[str] = []
    included: list[Email] = []
    total = 0
    for email in ranked:
        chunk = render_message(email)
        cost = token_estimate(chunk)
        if total + cost > cap:
            continue
        chunks.append(chunk)
        included.append(email)
        total += cost
    bundle = "".join(chunks)
    manifest = {
        "cap": cap,
        "total_tokens": total,
        "messages_selected": len(emails),
        "messages_included": len(included),
        "messages_dropped": len(emails) - len(included),
        "per_custodian": _counts(included),
        "sources": [
            {
                "message_id": email.message_id,
                "source_path": email.source_path,
                "body_line_start": email.body_line_start,
            }
            for email in included
        ],
        "sha256": hashlib.sha256(bundle.encode("utf-8")).hexdigest(),
    }
    return bundle, manifest


def _counts(emails: list[Email]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for email in emails:
        counts[email.custodian] = counts.get(email.custodian, 0) + 1
    return dict(sorted(counts.items()))


def write_manifest(scope: Scope, manifest: dict, out) -> None:
    payload = {"scope": asdict(scope), **manifest}
    out.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
