"""One normalization contract for every citation check.

A quote is valid when its normalized form is a substring of the normalized
source. Normalization folds line breaks, de-hyphenates PDF line wraps,
straightens quotes and dashes, and collapses whitespace. Never loosen this
without a test that a real citation still passes and a fake one still fails.
"""

from __future__ import annotations

import re
import unicodedata

_TRANSLATE = str.maketrans(
    {
        "\u201c": '"', "\u201d": '"', "\u2018": "'", "\u2019": "'",
        "\u2013": "-", "\u2014": "-", "\u2212": "-",
        "\xa0": " ",
    }
)


def normalize(text: str) -> str:
    text = text.replace("\r\n", "\n")
    text = re.sub(r"-\s*\n\s*", "-", text)  # join PDF/email hyphenated line wraps
    text = unicodedata.normalize("NFKC", text).translate(_TRANSLATE)
    return re.sub(r"\s+", " ", text).strip()


def quote_in(quote: str, source: str) -> bool:
    return normalize(quote) in normalize(source)
