"""Build the case-file documents JSON from the local FERC report text.

Usage:
    python3 scripts/build_case_docs.py --ferc-dir _data/ferc --out results/case-docs.json
"""

from __future__ import annotations

import argparse
from pathlib import Path

from segundo_lector.documents import Document, save_documents

DOCS = (
    ("doc-ferc-part-i", "FERC Final Report on Price Manipulation, Part I", "part-i.txt"),
    ("doc-ferc-part-ii", "FERC Final Report on Price Manipulation, Part II", "part-i-ii.txt"),
)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--ferc-dir", default="_data/ferc")
    parser.add_argument("--out", default="results/case-docs.json")
    args = parser.parse_args()
    ferc = Path(args.ferc_dir)
    documents = [
        Document(doc_id, title, (ferc / filename).read_text(encoding="utf-8", errors="replace"))
        for doc_id, title, filename in DOCS
        if (ferc / filename).exists()
    ]
    if not documents:
        raise SystemExit(f"no FERC text found under {ferc}")
    save_documents(documents, Path(args.out))
    print(f"documents={len(documents)} chars={sum(len(d.text) for d in documents)} out={args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
