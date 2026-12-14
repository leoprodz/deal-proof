"""A fair short-window rival: chunk the case file, rank chunks with BM25.

The window is the only difference from the full-context arm: the model, the
prompt and the case file stay the same.
"""

from __future__ import annotations

import math
import re

_TOKEN = re.compile(r"[a-z0-9]+")


def _tokens(text: str) -> list[str]:
    return _TOKEN.findall(text.lower())


def chunk_text(text: str, chunk_tokens: int = 1500, overlap: int = 200) -> list[str]:
    lines = text.splitlines(keepends=True)
    chunks: list[str] = []
    current: list[str] = []
    count = 0
    for line in lines:
        cost = max(1, len(_tokens(line)))
        if count + cost > chunk_tokens and current:
            chunks.append("".join(current))
            tail: list[str] = []
            tail_count = 0
            for kept in reversed(current):
                kept_cost = max(1, len(_tokens(kept)))
                if tail_count + kept_cost > overlap:
                    break
                tail.insert(0, kept)
                tail_count += kept_cost
            current, count = tail, tail_count
        current.append(line)
        count += cost
    if current:
        chunks.append("".join(current))
    return chunks


class BM25:
    def __init__(self, documents: list[str], k1: float = 1.5, b: float = 0.75) -> None:
        self.documents = documents
        self.tokens = [_tokens(document) for document in documents]
        self.k1, self.b = k1, b
        self.avg_len = sum(len(t) for t in self.tokens) / max(1, len(self.tokens))
        self.freqs: list[dict[str, int]] = []
        df: dict[str, int] = {}
        for tokens in self.tokens:
            counts: dict[str, int] = {}
            for token in tokens:
                counts[token] = counts.get(token, 0) + 1
            self.freqs.append(counts)
            for token in counts:
                df[token] = df.get(token, 0) + 1
        n = max(1, len(self.tokens))
        self.idf = {token: math.log(1 + (n - count + 0.5) / (count + 0.5)) for token, count in df.items()}

    def scores(self, query: str) -> list[float]:
        query_tokens = _tokens(query)
        results = []
        for index, counts in enumerate(self.freqs):
            length = len(self.tokens[index]) or 1
            score = 0.0
            for token in query_tokens:
                tf = counts.get(token, 0)
                if not tf:
                    continue
                denominator = tf + self.k1 * (1 - self.b + self.b * length / self.avg_len)
                score += self.idf.get(token, 0.0) * tf * (self.k1 + 1) / denominator
            results.append(score)
        return results


def retrieve(
    query: str, chunks: list[str], window_tokens: int, chunk_tokens: int = 1500
) -> list[int]:
    """Top chunk indices that fit in the window, ranked by BM25."""
    bm25 = BM25(chunks)
    ranked = sorted(range(len(chunks)), key=lambda index: -bm25.scores(query)[index])
    chosen: list[int] = []
    used = 0
    for index in ranked:
        cost = max(1, len(_tokens(chunks[index])))
        if used + cost > window_tokens:
            continue
        chosen.append(index)
        used += cost
    return chosen
