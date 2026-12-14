"""Cross-file evidence experiment (2026-12-13).

Question: when the model must link an EMAIL to a specific PASSAGE OF THE FERC REPORT,
does one full-context request find verified links that header-preserving BM25 windows
or the report alone cannot?

Everything here reuses repo code: build_case_file (same bundle builder), BM25, the
quote checker (verify.quote_in via verify_findings semantics) and the api client.
Usage:  python scripts/crossfile_experiment.py {contexts|run|metrics} [--only ARM]
The API key is read from the environment by segundo_lector.api and is never printed.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from segundo_lector import api
from segundo_lector.baseline import BM25, chunk_text
from segundo_lector.documents import load_documents
from segundo_lector.eval import GOLD, T1_QUERY, T2_GOLD, build_case_file, match_strategy
from segundo_lector.ingest import read_jsonl
from segundo_lector.prompts import SYSTEM, USER_TEMPLATE
from segundo_lector.schema import parse_json
from segundo_lector.textnorm import normalize, quote_in

OUT = ROOT / "results" / "crossfile-20261213"
BUNDLE = ROOT / "results" / "bundles" / "bundle.txt"
DOCS = ROOT / "results" / "case-docs.json"
EMAILS = ROOT / "_data" / "enron" / "emails.jsonl"

# chars per model token, calibrated from the real full run: 10,445,741 chars -> 2,756,381 tokens
CHARS_PER_TOKEN = 10_445_741 / 2_756_381
WINDOWS = {"64k": 64_000, "128k": 128_000}
HEADER = re.compile(r"^--- (MSG|DOC) (\S+) ", re.MULTILINE)

STRATEGY_NAMES = (
    "load shift, ricochet, megawatt laundering, fat boy, inc-ing load, death star, "
    "wheel-out, non-firm export, get shorty"
)
CROSS_TASK = (
    "Find findings where an EMAIL in the file is evidence of, or is explained by, a specific "
    "PASSAGE OF THE FERC REPORT. Each finding must carry at least one exact quote from the "
    "report and at least one exact quote from an email, each with its document id."
)
CROSS_QUERY = f"{CROSS_TASK} {STRATEGY_NAMES} megawatt laundering"

CROSS_TEMPLATE = """\
The case file follows. Each item starts with a header line:
  --- MSG <id> <date> <sender> ---   for an email
  --- DOC <id> <title> ---           for an official document (the FERC report)

TASK
Find findings where an EMAIL in the file is evidence of, or is explained by, a specific PASSAGE OF
THE FERC REPORT. A finding is a LINK between two different items: one passage of the report and one
or more emails. Each finding must carry at least one exact quote from the report and at least one
exact quote from an email, each with its item id.

A link counts only if the email actually shows the behavior the passage describes, or the passage
explains something in the email that would otherwise be opaque. Sharing a keyword is not a link.
If the file contains no such link, return an empty list. Do not pad the list.

OUTPUT
Return ONLY a JSON object, no prose:
{{"links": [
  {{"title": "<short name>",
    "relation": "email_is_evidence_of_passage" | "passage_explains_email",
    "confidence": <0..1>,
    "report_evidence": [{{"doc_id": "<DOC id exactly as in the header>", "quote": "<verbatim>", "why": "<one sentence>"}}],
    "email_evidence": [{{"message_id": "<MSG id exactly as in the header>", "quote": "<verbatim>", "why": "<one sentence>"}}],
    "link_explanation": "<one or two plain-English sentences: why seeing both together matters>"}}
]}}

RULES
- Quote verbatim. A quote must appear exactly in the cited item after whitespace normalization.
- Never cite an id that is not in the file.
- Prefer few strong links over many weak ones.

CASE FILE
{bundle}
"""

CROSS2_TEMPLATE = """\
The case file follows. Each item starts with a header line:
  --- MSG <id> <date> <sender> ---   for an email
  --- DOC <id> <title> ---           for an official document (the FERC report)

TASK
Find findings where an EMAIL in the file is evidence of, or is explained by, a specific PASSAGE OF
THE FERC REPORT. Each finding must carry at least one exact quote from the report and at least one
exact quote from an email, each with its document id. Report up to 10 candidates, best first, and
give a confidence for each. If you find none, return an empty list.

OUTPUT
Return ONLY a JSON object, no prose:
{{"links": [
  {{"title": "<short name>",
    "relation": "email_is_evidence_of_passage" | "passage_explains_email",
    "confidence": <0..1>,
    "report_evidence": [{{"doc_id": "<DOC id exactly as in the header>", "quote": "<verbatim>", "why": "<one sentence>"}}],
    "email_evidence": [{{"message_id": "<MSG id exactly as in the header>", "quote": "<verbatim>", "why": "<one sentence>"}}],
    "link_explanation": "<one or two plain-English sentences: why seeing both together matters>"}}
]}}

RULES
- Quote verbatim. A quote must appear exactly in the cited item after whitespace normalization.
- Never cite an id that is not in the file.

CASE FILE
{bundle}
"""

ARMS = {}  # filled by build_arms()


# ---------------------------------------------------------------- guard + calls
def pricing_is_free() -> tuple[bool, str]:
    req = urllib.request.Request(
        "https://docs.subq.ai/markdown/using-the-api/models.md", headers={"User-Agent": "curl/8"}
    )
    text = urllib.request.urlopen(req, timeout=60).read().decode()
    section = text.split("## SubQ Savant 1.4", 1)[1]
    line = next(x for x in section.splitlines() if x.startswith("- Pricing:"))
    ok = "$" not in line and line.count("(Free)") >= 3
    return ok, line.strip()


def call_with_backoff(messages: list[dict], max_tokens: int, effort: str | None) -> dict:
    import signal

    def _abort(*_a):
        raise RuntimeError("client abort after 420s without response")

    signal.signal(signal.SIGALRM, _abort)
    delay = 20
    for attempt in range(20):
        try:
            signal.alarm(420)
            result = api.chat(api.SAVANT, messages, max_tokens=max_tokens, reasoning_effort=effort)
            signal.alarm(0)
            return result
        except RuntimeError as error:
            signal.alarm(0)
            msg = str(error)
            transient = "HTTP 429" in msg or "HTTP 5" in msg or "timed out" in msg
            if not transient or attempt == 19:
                raise
            print(f"  retry {attempt + 1} after {delay}s: {msg[:80]}", flush=True)
            time.sleep(delay)
            delay = min(delay * 2, 300)
    raise RuntimeError("unreachable")


# ---------------------------------------------------------------- contexts
def split_items(case_file: str) -> list[tuple[str, str, str]]:
    """(kind, id, header_line + body) for every DOC / MSG item, in file order."""
    starts = [m.start() for m in HEADER.finditer(case_file)]
    items = []
    for i, start in enumerate(starts):
        end = starts[i + 1] if i + 1 < len(starts) else len(case_file)
        block = case_file[start:end]
        m = HEADER.match(block)
        items.append((m.group(1), m.group(2), block))
    return items


def header_chunks(items) -> list[dict]:
    """Chunk every item; EVERY chunk keeps the item's header line so it is citable."""
    chunks = []
    for kind, item_id, block in items:
        header, _, body = block.partition("\n")
        pieces = chunk_text(body, chunk_tokens=1500, overlap=0) or [""]
        for n, piece in enumerate(pieces):
            text = block if len(pieces) == 1 else f"{header}\n{piece}"
            if not text.endswith("\n"):
                text += "\n"
            chunks.append({"kind": kind, "id": item_id, "n": n, "text": text})
    return chunks


# Real tokenizer ratios measured from the API usage of the first full call and the FERC-only call:
# DOC 586,329 chars -> ~94.2K tokens; MSG remainder -> ~3.70 chars/token.
DOC_CPT, MSG_CPT = 6.22, 3.70


def bm25_window(chunks: list[dict], query: str, window_tokens: int, by_kind: bool = False) -> list[int]:
    bm = BM25([c["text"] for c in chunks])
    scores = bm.scores(query)
    ranked = sorted(range(len(chunks)), key=lambda i: -scores[i])
    budget = window_tokens * CHARS_PER_TOKEN
    chosen, used = [], 0.0
    for i in ranked:
        if scores[i] <= 0:
            break
        cost = len(chunks[i]["text"])
        if by_kind:
            cost = cost / (DOC_CPT if chunks[i]["kind"] == "DOC" else MSG_CPT) * CHARS_PER_TOKEN
        if used + cost > budget:
            continue
        chosen.append(i)
        used += cost
    return sorted(chosen)  # original document order


def build_arms() -> dict:
    case_file = build_case_file(BUNDLE, DOCS)
    items = split_items(case_file)
    chunks = header_chunks(items)
    ferc = "".join(b for k, _, b in items if k == "DOC")
    arms = {"full": case_file, "ferc-only": ferc}
    manifests = {}
    for task, query in (("cross", CROSS_QUERY), ("t1", T1_QUERY)):
        for wname, wtok in WINDOWS.items():
            idx = bm25_window(chunks, query, wtok)
            ctx = "".join(chunks[i]["text"] + "\n" for i in idx)
            name = f"bm25h-{wname}-{task}"
            arms[name] = ctx
            manifests[name] = {
                "query": query,
                "window_tokens_target": wtok,
                "chars_per_token": round(CHARS_PER_TOKEN, 4),
                "chunks": len(idx),
                "doc_chunks": sum(1 for i in idx if chunks[i]["kind"] == "DOC"),
                "msg_ids": sorted({chunks[i]["id"] for i in idx if chunks[i]["kind"] == "MSG"}),
                "context_chars": len(ctx),
                "est_tokens": round(len(ctx) / CHARS_PER_TOKEN),
                "sha256": hashlib.sha256(ctx.encode()).hexdigest(),
                "needle_ids_in_window": [n for n in T2_GOLD if n in ctx],
                "doc_headers_in_window": len(re.findall(r"^--- DOC ", ctx, re.MULTILINE)),
            }
    for wname, wtok in WINDOWS.items():
        idx = bm25_window(chunks, CROSS_QUERY, wtok - 700, by_kind=True)
        ctx = "".join(chunks[i]["text"] + "\n" for i in idx)
        name = f"bm25h-{wname}tok-cross"
        arms[name] = ctx
        manifests[name] = {"query": CROSS_QUERY, "window_tokens_target": wtok, "calibrated_by_kind": True,
                           "chunks": len(idx), "doc_chunks": sum(1 for i in idx if chunks[i]["kind"] == "DOC"),
                           "msg_ids": sorted({chunks[i]["id"] for i in idx if chunks[i]["kind"] == "MSG"}),
                           "context_chars": len(ctx), "sha256": hashlib.sha256(ctx.encode()).hexdigest(),
                           "needle_ids_in_window": [n for n in T2_GOLD if n in ctx],
                           "doc_headers_in_window": len(re.findall(r"^--- DOC ", ctx, re.MULTILINE))}
    return arms, manifests


# ---------------------------------------------------------------- commands
def cmd_contexts(_args) -> None:
    arms, manifests = build_arms()
    (OUT / "contexts").mkdir(parents=True, exist_ok=True)
    for name, ctx in arms.items():
        if name != "full":
            (OUT / "contexts" / f"{name}.txt").write_text(ctx, encoding="utf-8")
    manifests["full"] = {"context_chars": len(arms["full"]), "needle_ids_in_window": [n for n in T2_GOLD if n in arms["full"]]}
    manifests["ferc-only"] = {"context_chars": len(arms["ferc-only"]), "est_tokens": round(len(arms["ferc-only"]) / CHARS_PER_TOKEN)}
    (OUT / "context-manifests.json").write_text(json.dumps(manifests, indent=2), encoding="utf-8")
    print(json.dumps({k: {x: v[x] for x in v if x not in ("msg_ids", "query")} for k, v in manifests.items()}, indent=2))


# plan: (arm context name, prompt kind, repeats)
PLAN = [
    ("full", "cross", 2),
    ("bm25h-64k-cross", "cross", 2),
    ("bm25h-128k-cross", "cross", 2),
    ("ferc-only", "cross", 2),
    ("bm25h-64k-t1", "t1", 2),
    ("full", "cross2", 2),
    ("bm25h-64ktok-cross", "cross", 2),
    ("bm25h-128ktok-cross", "cross", 2),
    ("bm25h-64k-cross", "cross2", 2),
    ("bm25h-128k-cross", "cross2", 2),
    ("ferc-only", "cross2", 1),
    ("bm25h-64ktok-cross", "cross2", 2),
    ("bm25h-128ktok-cross", "cross2", 2),
    ("ferc-only", "t1", 1),
]


def messages_for(kind: str, ctx: str) -> list[dict]:
    template = {"cross": CROSS_TEMPLATE, "cross2": CROSS2_TEMPLATE}.get(kind, USER_TEMPLATE)
    return [{"role": "system", "content": SYSTEM}, {"role": "user", "content": template.format(bundle=ctx)}]


def cmd_run(args) -> None:
    arms, manifests = build_arms()
    raw_dir = OUT / "raw"
    raw_dir.mkdir(parents=True, exist_ok=True)
    (OUT / "context-manifests.json").write_text(json.dumps(manifests, indent=2), encoding="utf-8")
    for ctx_name, kind, repeats in PLAN:
        label = f"{ctx_name}__{kind}"
        if args.only and args.only != label:
            continue
        for rep in range(repeats):
            path = raw_dir / f"{label}__r{rep}.json"
            if path.exists() and "error" not in json.loads(path.read_text(encoding="utf-8")):
                print(f"skip {path.name}", flush=True)
                continue
            ok, line = pricing_is_free()
            print(f"guard: free={ok} | {line}", flush=True)
            if not ok:
                print("PRICING NOT FREE: stopping, no more model calls.", flush=True)
                return
            ctx = arms[ctx_name]
            started = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
            print(f"call {label} r{rep} chars={len(ctx)}", flush=True)
            try:
                resp = call_with_backoff(messages_for(kind, ctx), max_tokens=32000, effort=args.effort)
                record = {"label": label, "repeat": rep, "started_utc": started, "effort": args.effort,
                          "prompt_chars": len(ctx), **resp}
            except Exception as error:  # noqa: BLE001
                record = {"label": label, "repeat": rep, "started_utc": started, "error": str(error)[:800]}
                print(f"  FAILED: {record['error'][:200]}", flush=True)
            path.write_text(json.dumps(record, indent=2), encoding="utf-8")
            if "usage" in record:
                u = record["usage"]
                print(f"  ok seconds={record['seconds']} prompt={u.get('prompt_tokens')} "
                      f"cached={(u.get('prompt_tokens_details') or {}).get('cached_tokens')} "
                      f"completion={u.get('completion_tokens')}", flush=True)


# ---------------------------------------------------------------- metrics
def check_quote(item_id: str, quote: str, emails, docs, context: str) -> dict:
    email = emails.get(item_id)
    doc = docs.get(item_id)
    if email is not None:
        source, kind = f"{email.subject}\n{email.body}", "MSG"
    elif doc is not None:
        source, kind = doc.text, "DOC"
    else:
        return {"id": item_id, "kind": None, "valid": False, "reason": "unknown id", "in_context": False}
    valid = bool(quote and quote.strip()) and quote_in(quote, source)
    in_ctx = valid and (normalize(quote) in normalize(context))
    return {"id": item_id, "kind": kind, "valid": valid, "reason": "" if valid else "quote not in source",
            "in_context": in_ctx}


def score_cross(parsed: dict, emails, docs, context: str) -> dict:
    links = parsed.get("links", []) if isinstance(parsed, dict) else []
    out_links, verified_email_ids, total_q, valid_q = [], set(), 0, 0
    for link in links:
        rep = [check_quote(e.get("doc_id", ""), e.get("quote", ""), emails, docs, context) | {"quote": e.get("quote", "")}
               for e in link.get("report_evidence", []) or []]
        mail = [check_quote(e.get("message_id", ""), e.get("quote", ""), emails, docs, context) | {"quote": e.get("quote", "")}
                for e in link.get("email_evidence", []) or []]
        total_q += len(rep) + len(mail)
        valid_q += sum(c["valid"] for c in rep + mail)
        rep_ok = [c for c in rep if c["valid"] and c["kind"] == "DOC"]
        mail_ok = [c for c in mail if c["valid"] and c["kind"] == "MSG"]
        verified = bool(rep_ok and mail_ok)
        if verified:
            verified_email_ids.update(c["id"] for c in mail_ok)
        out_links.append({"title": link.get("title"), "relation": link.get("relation"),
                          "confidence": link.get("confidence"), "link_explanation": link.get("link_explanation"),
                          "report_evidence": rep, "email_evidence": mail, "verified_cross_file": verified})
    return {
        "findings": len(links),
        "verified_cross_file_links": sum(l["verified_cross_file"] for l in out_links),
        "distinct_verified_email_ids": len(verified_email_ids),
        "verified_email_ids": sorted(verified_email_ids),
        "quotes_total": total_q, "quotes_valid": valid_q,
        "citation_accuracy": round(valid_q / total_q, 3) if total_q else None,
        "needle_ids_cited": sorted({c["id"] for l in out_links for c in l["email_evidence"] if c["id"] in T2_GOLD}),
        "links": out_links,
    }


def score_t1(parsed: dict, emails, docs, context: str) -> dict:
    findings = parsed.get("findings", []) if isinstance(parsed, dict) else []
    names = [f.get("strategy", "") for f in findings]
    matched = sorted({m for n in names if (m := match_strategy(n))})
    total_q = valid_q = in_ctx_q = 0
    cited_doc = cited_msg = 0
    detail = []
    for f in findings:
        for e in f.get("evidence", []) or []:
            c = check_quote(e.get("message_id", ""), e.get("quote", ""), emails, docs, context)
            total_q += 1
            valid_q += c["valid"]
            in_ctx_q += c["in_context"]
            cited_doc += c["kind"] == "DOC"
            cited_msg += c["kind"] == "MSG"
        detail.append({"strategy": f.get("strategy"), "matched": match_strategy(f.get("strategy", "")),
                       "citations": [e.get("message_id") for e in f.get("evidence", []) or []]})
    return {"findings": len(findings), "strategies_matched": matched, "recall": round(len(matched) / len(GOLD), 3),
            "quotes_total": total_q, "quotes_valid": valid_q,
            "citation_accuracy": round(valid_q / total_q, 3) if total_q else None,
            "cited_doc_quotes": cited_doc, "cited_msg_quotes": cited_msg, "detail": detail}


def cmd_metrics(_args) -> None:
    arms, _ = build_arms()
    emails = {e.message_id: e for e in read_jsonl(EMAILS)}
    docs = load_documents(DOCS)
    rows, parsed_dir = [], OUT / "parsed"
    parsed_dir.mkdir(exist_ok=True)
    for path in sorted((OUT / "raw").glob("*.json")):
        rec = json.loads(path.read_text(encoding="utf-8"))
        label = rec["label"]
        ctx_name, kind = label.split("__")
        row = {"label": label, "repeat": rec["repeat"]}
        if "error" in rec:
            row["error"] = rec["error"]
            rows.append(row)
            continue
        u = rec["usage"]
        row.update({"prompt_tokens": u.get("prompt_tokens"),
                    "cached_tokens": (u.get("prompt_tokens_details") or {}).get("cached_tokens"),
                    "completion_tokens": u.get("completion_tokens"),
                    "reasoning_tokens": (u.get("completion_tokens_details") or {}).get("reasoning_tokens"),
                    "seconds": rec["seconds"], "notional_cost_repo_formula": rec["cost"]})
        try:
            parsed = parse_json(rec["text"])
        except Exception as error:  # noqa: BLE001
            row["parse_error"] = str(error)
            rows.append(row)
            continue
        scorer = score_cross if kind in ("cross", "cross2") else score_t1
        score = scorer(parsed, emails, docs, arms[ctx_name])
        (parsed_dir / path.name).write_text(json.dumps({"parsed": parsed, "score": score}, indent=2), encoding="utf-8")
        row.update({k: v for k, v in score.items() if k not in ("links", "detail")})
        rows.append(row)
    (OUT / "metrics.json").write_text(json.dumps(rows, indent=2), encoding="utf-8")
    for r in rows:
        print({k: v for k, v in r.items() if k not in ("verified_email_ids", "needle_ids_cited")})


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["contexts", "run", "metrics"])
    ap.add_argument("--only")
    ap.add_argument("--effort", default="high", choices=["low", "high", "max"])
    args = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    {"contexts": cmd_contexts, "run": cmd_run, "metrics": cmd_metrics}[args.cmd](args)
