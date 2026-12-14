"""The exhaustive short-window rival: reads every document in pieces and rebuilds the links.

Same model as the whole-context arm, but each call is limited to 96K input tokens. Design:
  1. Map: split the room at document boundaries into windows of at most 96K tokens (a document
     longer than a window is cut with overlap and marked as continued). Every window gets one call
     that returns compact JSON records (up to 4K tokens) with entities, aliases, contract, amounts,
     dates, modifications, exceptions, revocations, references and short quotes. Records are saved.
  2. Index (deterministic, code only): BM25 over the original documents and over the records, an
     entity index, a contract index and a reference index. Seeds are documents whose record shows a
     modification, exception, waiver, revocation or notice. Candidate groups are the seed plus every
     document reachable in two hops over shared entities or references. Groups are deduplicated.
  3. Adjudicate: each group becomes a packet of the ORIGINAL documents (up to 96K tokens; an
     oversized group is cut in breadth-first order). The model may ask for one extra search, which
     adds the best BM25 documents and re-adjudicates once.
  4. Reduce: findings are deduplicated by code on their verified evidence, then one reducer call
     (up to 96K tokens) merges wording. The reducer cannot remove a documented finding: code
     restores any finding the reducer dropped.
The manifest is never used. `call(messages, effort) -> {text, usage, seconds}` is injected, so tests
use a fake and the live runner reuses the repo's client.
"""

from __future__ import annotations

import json
import re
import threading
import time
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from segundo_lector import heldout
from segundo_lector.baseline import BM25
from segundo_lector.textnorm import quote_in

CPT = 4.2  # conservative chars per token; real contract text is nearer 4.8
WINDOW_TOKENS = 96_000
MAP_BUDGET = 88_000      # room for instructions and the reply
RECORD_TOKENS = 4_000
PACKET_TOKENS = 88_000
REDUCER_TOKENS = 88_000
LINK_KINDS = ("amend", "side letter", "waiver", "notice", "revoc", "exception", "consent",
              "extension", "termination", "letter agreement")
STOP_ENTITY = {"company", "agreement", "buyer", "seller", "licensee", "licensor", "party",
               "parties", "customer", "supplier", "distributor", "contractor", "client",
               "purchaser", "vendor", "the company", "corporation", "partnership"}
SUFFIX = re.compile(r"\b(inc|corp|corporation|llc|ltd|co|company|incorporated|limited|plc|lp)\b\.?")

MAP_PROMPT = """\
You are reading ONE window of a larger data room. Other windows are read separately; you cannot see them.
Each document starts with a header line "--- MSG <id> <date> <sender> ---" followed by its title.

For EVERY document in this window return one compact JSON record. Preserve explicitly every
exception, waiver, change of term, change of validity period, revocation and confirmation, and
every reference to another document (name, date and parties of the referred document).

Return ONLY JSON, no prose, and keep the whole reply under {record_tokens} tokens:
{{"records": [
  {{"doc_id": "<id exactly as in the header>",
    "doc_type": "<agreement | amendment | side letter | notice | waiver | other>",
    "contract": "<contract title and date>",
    "entities": ["<every party and alias, as written>"],
    "obligations": ["<short>"], "amounts": ["<short>"], "effective_dates": ["<short>"],
    "modifications": ["<what it changes, and in which document>"],
    "exceptions": ["<exceptions or waivers granted or limited>"],
    "revocations": ["<anything revoked, confirmed, extended or restored>"],
    "references": ["<other documents it refers to: title, date, parties>"],
    "uncertainties": ["<short>"],
    "quotes": ["<up to 2 short verbatim quotes on the points above>"]}}
]}}
{continuity}
WINDOW
{window}
"""

PACKET_TASK = heldout.TASK
PACKET_TEMPLATE = """\
The documents below are a GROUP selected from a larger data room because they look related. Each
document starts with a header line "--- MSG <id> <date> <sender> ---" followed by its title.

TASK
{task}

OUTPUT
Return ONLY a JSON object, no prose:
{{"findings": [
  {{"title": "<short name>",
    "conclusion": "<one or two plain sentences: what is in force as of the latest document>",
    "entities": ["<parties, contract names>"],
    "evidence": [
      {{"message_id": "<id exactly as in the header>",
        "quote": "<verbatim text copied from that document>",
        "why": "<one sentence>"}}
    ]}}
],
 "need_more": ["<optional: up to 3 short search queries for documents that seem missing from this group>"]}}

RULES
- Quote verbatim, exactly as in the cited document. Never cite an id that is not shown.
- Report only a case that is still not in force as originally written at the latest document.
- If there is no such case, return an empty findings list.

DOCUMENTS
{room}
"""

REDUCE_TEMPLATE = """\
Below are findings written by readers who each saw one group of documents of a data room. Merge
findings that describe the same case and write one clear conclusion for each. Keep the evidence
(ids and verbatim quotes) of every finding you merge. Do not drop a finding.

Return ONLY JSON in the same shape: {{"findings": [{{"title": "...", "conclusion": "...",
"entities": [], "evidence": [{{"message_id": "...", "quote": "...", "why": "..."}}]}}]}}

FINDINGS
{findings}
"""


def est_tokens(text: str) -> float:
    return len(text) / CPT


def norm_entity(name: str) -> str:
    s = re.sub(r"[^a-z0-9 ]", " ", str(name).lower())
    s = SUFFIX.sub(" ", s)
    return " ".join(s.split())


def entity_keys(name: str) -> list[str]:
    """The normalized name plus its first two and three words (models often append addresses)."""
    k = norm_entity(name)
    words = k.split()
    keys = [k] + [" ".join(words[:n]) for n in (2, 3) if len(words) > n]
    return [x for x in dict.fromkeys(keys) if len(x) >= 6 and x not in STOP_ENTITY]


def title_of(item: dict) -> str:
    m = re.search(r"^Subject: (.*)$", item["text"], re.MULTILINE)
    return m.group(1) if m else item["id"]


# --------------------------------------------------------------------------------- windows
def make_windows(items: list[dict], budget: float = MAP_BUDGET, overlap: int = 2000) -> list[dict]:
    """Windows at document boundaries; an oversized document is cut with overlap and flagged."""
    windows, cur, used = [], [], 0.0

    def flush() -> None:
        nonlocal cur, used
        if cur:
            windows.append({"n": len(windows), "text": "".join(c["text"] for c in cur),
                            "ids": [c["id"] for c in cur],
                            "continued": [c["id"] for c in cur if c.get("continued")]})
        cur, used = [], 0.0

    for item in items:
        cost = est_tokens(item["text"])
        if cost > budget:  # cut the document, keep the header on every part
            header, _, body = item["text"].partition("\n")
            step = int((budget - 500) * CPT)
            pos, part = 0, 0
            while pos < len(body):
                piece = body[pos:pos + step]
                tag = f"{header}\n[part {part + 1}; text continues across parts]\n{piece}\n"
                flush()
                cur.append({"id": item["id"], "text": tag, "continued": True})
                used = est_tokens(tag)
                flush()
                pos += step - overlap * int(CPT)
                part += 1
            continue
        if cur and used + cost > budget:
            flush()
        cur.append({"id": item["id"], "text": item["text"]})
        used += cost
    flush()
    return windows


# --------------------------------------------------------------------------------- indexes
class Index:
    """Deterministic code-only indexes over the originals and the records."""

    def __init__(self, items: list[dict], records: dict[str, dict]) -> None:
        self.items = {i["id"]: i for i in items}
        self.order = [i["id"] for i in items]
        self.records = records
        self.orig_bm25 = BM25([i["text"] for i in items])
        rec_ids = [d for d in self.order if d in records]
        self.rec_ids = rec_ids
        self.rec_bm25 = BM25([json.dumps(records[d], ensure_ascii=False) for d in rec_ids])
        self.entity: dict[str, set[str]] = {}
        self.contract: dict[str, set[str]] = {}
        for d, rec in records.items():
            for e in _list(rec.get("entities")):
                for k in entity_keys(e):
                    self.entity.setdefault(k, set()).add(d)
            c = norm_entity(rec.get("contract", ""))
            if c:
                self.contract.setdefault(c, set()).add(d)
        self.reference: dict[str, list[str]] = {}
        for d, rec in records.items():
            hits: list[str] = []
            for ref in _list(rec.get("references")):
                scores = self.orig_bm25.scores(str(ref))
                best = sorted(range(len(self.order)), key=lambda i: (-scores[i], i))[:2]
                top, second = scores[best[0]], scores[best[1]] if len(best) > 1 else 0.0
                # a reference links only when one document clearly matches it
                if top > 0 and top >= 1.5 * second and self.order[best[0]] != d:
                    hits.append(self.order[best[0]])
            self.reference[d] = list(dict.fromkeys(hits))

    def neighbours(self, d: str) -> list[str]:
        out: list[str] = []
        rec = self.records.get(d, {})
        for e in _list(rec.get("entities")):
            for k in entity_keys(e):
                docs = self.entity.get(k, set())
                if 2 <= len(docs) <= 14:  # a name shared by many documents says nothing
                    out += sorted(docs - {d})
        out += self.reference.get(d, [])
        # reverse links: documents whose references point here
        out += [o for o, refs in self.reference.items() if d in refs]
        return list(dict.fromkeys(out))

    def search(self, query: str, exclude: set[str], k: int = 4) -> list[str]:
        scores = self.orig_bm25.scores(query)
        ranked = sorted(range(len(self.order)), key=lambda i: (-scores[i], i))
        return [self.order[i] for i in ranked if scores[i] > 0 and self.order[i] not in exclude][:k]


def _list(x: object) -> list[str]:
    return [str(v) for v in x if isinstance(v, (str, int, float))] if isinstance(x, list) else []


def is_seed(rec: dict) -> bool:
    kind = str(rec.get("doc_type", "")).lower()
    if any(k in kind for k in LINK_KINDS):
        return True
    return any(_list(rec.get(k)) for k in ("modifications", "exceptions", "revocations"))


def groups_for(index: Index, hops: int = 2, budget: float = PACKET_TOKENS) -> list[dict]:
    """One candidate group per seed: breadth-first over shared entities and references."""
    groups: dict[frozenset, dict] = {}
    for d in index.order:
        rec = index.records.get(d)
        if rec is None or not is_seed(rec):
            continue
        seen, order, q = {d}, [d], deque([(d, 0)])
        while q:
            cur, depth = q.popleft()
            if depth >= hops:
                continue
            for nb in index.neighbours(cur):
                if nb not in seen:
                    seen.add(nb)
                    order.append(nb)
                    q.append((nb, depth + 1))
        if len(order) < 2:
            continue
        kept, used = [], 0.0
        for x in order:  # breadth-first order, so the closest documents stay when we must cut
            cost = est_tokens(index.items[x]["text"])
            if kept and used + cost > budget:
                continue
            kept.append(x)
            used += cost
        groups[frozenset(kept)] = {"seed": d, "ids": kept, "truncated": len(order) - len(kept)}
    sets = list(groups)
    final = [g for g in sets if not any(g < other for other in sets)]  # drop strict subsets
    def linked(g: frozenset) -> int:  # documents that are amendments, letters, notices, waivers
        return sum(1 for x in g if any(k in str(index.records.get(x, {}).get("doc_type", "")).lower()
                                       for k in LINK_KINDS))

    ranked = sorted(final, key=lambda g: (-linked(g), -len(g), min(index.order.index(x) for x in g)))
    return [groups[g] for g in ranked]


# --------------------------------------------------------------------------------- the run
class Budget:
    def __init__(self, input_tokens: int, output_tokens: int, seconds: float) -> None:
        self.input, self.output, self.deadline = input_tokens, output_tokens, time.time() + seconds
        self.used_in = self.used_out = 0
        self.lock = threading.Lock()

    def ok(self) -> bool:
        with self.lock:
            return (self.used_in < self.input and self.used_out < self.output
                    and time.time() < self.deadline)

    def add(self, usage: dict) -> None:
        with self.lock:
            self.used_in += int(usage.get("prompt_tokens", 0))
            self.used_out += int(usage.get("completion_tokens", 0))


class Rival:
    def __init__(self, items: list[dict], call, out: Path, budget: Budget, workers: int = 4,
                 efforts: dict[str, str] | None = None, max_groups: int = 60) -> None:
        self.items, self.call, self.out, self.budget = items, call, out, budget
        self.workers, self.max_groups = workers, max_groups
        self.efforts = {"map": "low", "adjudicate": "high", "reduce": "low", **(efforts or {})}
        self.log: list[dict] = []
        self.lock = threading.Lock()
        out.mkdir(parents=True, exist_ok=True)

    def _call(self, stage: str, name: str, messages: list[dict]) -> dict | None:
        """One logged call, up to two retries on an empty reply; None if skipped or failed."""
        rec = {"stage": stage, "name": name}
        for attempt in range(3):
            if not self.budget.ok():
                rec.update({"skipped": "budget", "attempt": attempt})
                break
            try:
                resp = self.call(messages, self.efforts[stage], attempt)
            except SystemExit:
                raise
            except Exception as error:  # noqa: BLE001
                rec.update({"error": str(error)[:200], "attempt": attempt})
                break  # the client already retried 429s and hangs
            usage = resp.get("usage", {})
            self.budget.add(usage)
            rec.update({"usage": usage, "seconds": resp.get("seconds"), "attempt": attempt,
                        "empty": not resp["text"].strip()})
            (self.out / f"{stage}-{name}.json").write_text(json.dumps(
                {**rec, "text": resp["text"]}, indent=1), encoding="utf-8")
            if resp["text"].strip():
                with self.lock:
                    self.log.append(rec)
                return {"text": resp["text"], "usage": usage}
        with self.lock:
            self.log.append(rec)
        return None

    # stage 1
    def map(self) -> tuple[dict[str, dict], list[dict]]:
        windows = make_windows(self.items)
        records: dict[str, dict] = {}

        def one(w: dict) -> None:
            cont = ("\nSome documents are cut across windows and marked [part n]; note in "
                    "'uncertainties' that the record covers a part only.\n" if w["continued"] else "")
            msg = [{"role": "system", "content": heldout.SYSTEM},
                   {"role": "user", "content": MAP_PROMPT.format(
                       record_tokens=RECORD_TOKENS, continuity=cont, window=w["text"])}]
            r = self._call("map", f"w{w['n']:03d}", msg)
            if not r:
                return
            parsed = heldout.parse(r["text"])
            for rec in parsed.get("records", []) if isinstance(parsed, dict) else []:
                if isinstance(rec, dict) and str(rec.get("doc_id", "")) in w["ids"]:
                    with self.lock:
                        records.setdefault(rec["doc_id"], rec)

        with ThreadPoolExecutor(self.workers) as pool:
            list(pool.map(one, windows))
        (self.out / "records.json").write_text(json.dumps(records, indent=1), encoding="utf-8")
        return records, windows

    # stage 3
    def adjudicate(self, index: Index, groups: list[dict]) -> list[dict]:
        findings: list[dict] = []

        def packet_text(ids: list[str]) -> str:
            return "".join(index.items[i]["text"] for i in sorted(ids, key=index.order.index))

        def one(n_g: tuple[int, dict]) -> None:
            n, g = n_g
            ids = list(g["ids"])
            for round_ in range(2):
                msg = [{"role": "system", "content": heldout.SYSTEM},
                       {"role": "user", "content": PACKET_TEMPLATE.format(
                           task=PACKET_TASK, room=packet_text(ids))}]
                r = self._call("adjudicate", f"g{n:03d}r{round_}", msg)
                if not r:
                    return
                parsed = heldout.parse(r["text"])
                for f in parsed.get("findings", []) if isinstance(parsed, dict) else []:
                    if isinstance(f, dict):
                        with self.lock:
                            findings.append(f)
                more = _list(parsed.get("need_more")) if isinstance(parsed, dict) else []
                if round_ == 1 or not more:
                    return
                extra = []
                for q in more[:3]:
                    extra += index.search(q, set(ids) | set(extra), k=3)
                room = sum(est_tokens(index.items[i]["text"]) for i in ids)
                for e in extra:
                    c = est_tokens(index.items[e]["text"])
                    if room + c <= PACKET_TOKENS:
                        ids.append(e)
                        room += c
                if len(ids) == len(g["ids"]):
                    return

        with ThreadPoolExecutor(self.workers) as pool:
            list(pool.map(one, list(enumerate(groups))))
        return findings

    # stage 4
    def reduce(self, findings: list[dict], sources: dict[str, str]) -> tuple[list[dict], dict]:
        kept: dict[frozenset, dict] = {}
        for f in findings:  # dedup by code on the verified evidence ids
            ev = [e for e in f.get("evidence", []) if isinstance(e, dict)]
            ok = frozenset(str(e.get("message_id")) for e in ev
                           if str(e.get("message_id")) in sources
                           and quote_in(str(e.get("quote", "")), sources[str(e.get("message_id"))]))
            kept.setdefault(ok, f)
        unique = list(kept.values())
        stats = {"findings_before_dedup": len(findings), "after_dedup": len(unique),
                 "reducer_dropped_restored": 0}
        if not unique:
            return [], stats
        payload = json.dumps(unique, ensure_ascii=False)
        if est_tokens(payload) > REDUCER_TOKENS:
            return unique, {**stats, "reducer": "skipped: input over 96K, deduplicated union kept"}
        r = self._call("reduce", "final", [{"role": "system", "content": heldout.SYSTEM},
                                          {"role": "user", "content": REDUCE_TEMPLATE.format(findings=payload)}])
        out = []
        if r:
            parsed = heldout.parse(r["text"])
            out = [f for f in parsed.get("findings", []) if isinstance(f, dict)] if isinstance(parsed, dict) else []
        covered = [{str(e.get("message_id")) for e in f.get("evidence", []) if isinstance(e, dict)}
                   for f in out]
        for ok, f in kept.items():
            if ok and not any(ok <= c for c in covered):
                out.append(f)  # code restores a documented finding the reducer dropped
                stats["reducer_dropped_restored"] += 1
            elif not ok and not out:
                out.append(f)
        return out, stats

    def run(self) -> dict:
        t0 = time.time()
        records, windows = self.map()
        t_map = time.time() - t0
        index = Index(self.items, records)
        all_groups = groups_for(index)
        allowed = self.budget.input - self.budget.used_in - 400_000  # keep room for retries and reduce
        groups, spent = [], 0.0
        for g in all_groups[: self.max_groups]:
            cost = sum(est_tokens(index.items[x]["text"]) for x in g["ids"]) * (CPT / 4.8)
            if spent + cost > allowed:
                break
            groups.append(g)
            spent += cost
        (self.out / "groups.json").write_text(json.dumps(groups, indent=1), encoding="utf-8")
        findings = self.adjudicate(index, groups)
        (self.out / "findings-raw.json").write_text(json.dumps(findings, indent=1), encoding="utf-8")
        sources = {i["id"]: i["text"] for i in self.items}
        final, stats = self.reduce(findings, sources)
        (self.out / "final.json").write_text(json.dumps({"findings": final}, indent=1), encoding="utf-8")
        summary = {
            "documents": len(self.items), "windows": len(windows),
            "documents_in_records": len(records), "groups": len(groups),
            "groups_found": len(all_groups), "groups_dropped_for_budget": len(all_groups) - len(groups),
            "calls": len(self.log), "calls_failed": sum(1 for r in self.log if "error" in r),
            "calls_skipped_budget": sum(1 for r in self.log if "skipped" in r),
            "calls_empty": sum(1 for r in self.log if r.get("empty")),
            "input_tokens": self.budget.used_in, "output_tokens": self.budget.used_out,
            "seconds": round(time.time() - t0, 1), "map_seconds": round(t_map, 1),
            "all_documents_read": len(records) == len(self.items),
            "reduce": stats,
            "calls_by_stage": {s: sum(1 for r in self.log if r["stage"] == s)
                               for s in ("map", "adjudicate", "reduce")},
        }
        (self.out / "summary.json").write_text(json.dumps(summary, indent=1), encoding="utf-8")
        return summary
