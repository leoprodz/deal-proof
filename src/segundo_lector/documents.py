"""Official documents that live alongside the emails in a case file."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from pathlib import Path


@dataclass(frozen=True)
class Document:
    doc_id: str
    title: str
    text: str


def render_document(document: Document) -> str:
    return f"--- DOC {document.doc_id} {document.title} ---\n{document.text.strip()}\n\n"


def load_documents(path: Path) -> dict[str, Document]:
    data = json.loads(path.read_text(encoding="utf-8"))
    documents = [Document(**item) for item in data]
    return {document.doc_id: document for document in documents}


def save_documents(documents: list[Document], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = [asdict(document) for document in documents]
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
