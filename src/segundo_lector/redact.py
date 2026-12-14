"""Redact personal data before anything leaves the case file."""

from __future__ import annotations

import re

_PATTERNS = (
    ("SSN", re.compile(r"\b\d{3}-\d{2}-\d{4}\b")),
    ("PHONE", re.compile(r"(?<![\d-])(?:\+?1[-. ]?)?\(?\d{3}\)?[-. ]\d{3}[-. ]\d{4}(?![\d-])")),
    ("ACCOUNT", re.compile(r"\b(?:\d[ -]?){13,16}\b")),
)


def redact(text: str) -> str:
    for label, pattern in _PATTERNS:
        text = pattern.sub(f"[REDACTED-{label}]", text)
    return text
