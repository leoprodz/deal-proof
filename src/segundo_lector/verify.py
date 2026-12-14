"""Resolve every citation a finding makes against the real artifacts.

A citation is valid only when its id exists in the case file and its quote is a
substring of that item after normalization. Anything else is reported, never
silently dropped.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from segundo_lector.documents import Document
from segundo_lector.ingest import Email
from segundo_lector.textnorm import quote_in


@dataclass
class CitationCheck:
    finding_index: int
    evidence_index: int
    message_id: str
    valid: bool
    reason: str = ""


@dataclass
class Verification:
    checks: list[CitationCheck] = field(default_factory=list)

    @property
    def total(self) -> int:
        return len(self.checks)

    @property
    def valid(self) -> int:
        return sum(1 for check in self.checks if check.valid)

    @property
    def invalid(self) -> list[CitationCheck]:
        return [check for check in self.checks if not check.valid]

    @property
    def accuracy(self) -> float:
        return self.valid / self.total if self.total else 1.0


def verify_findings(
    findings: list[dict],
    emails: dict[str, Email],
    documents: dict[str, Document] | None = None,
) -> Verification:
    documents = documents or {}
    verification = Verification()
    for finding_index, finding in enumerate(findings):
        for evidence_index, evidence in enumerate(finding.get("evidence", [])):
            message_id = evidence.get("message_id", "")
            quote = evidence.get("quote", "")
            email = emails.get(message_id)
            document = documents.get(message_id)
            if email is not None:
                source = f"{email.subject}\n{email.body}"
            elif document is not None:
                source = document.text
            else:
                verification.checks.append(
                    CitationCheck(finding_index, evidence_index, message_id, False, "unknown id")
                )
                continue
            if quote_in(quote, source):
                verification.checks.append(
                    CitationCheck(finding_index, evidence_index, message_id, True)
                )
            else:
                verification.checks.append(
                    CitationCheck(
                        finding_index, evidence_index, message_id, False, "quote not in source"
                    )
                )
    return verification
