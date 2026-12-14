"""Rival v2: the short-window rival with a verification stage that may drop or correct a finding.

Same model and same 96K-per-call limit as `rival.py`, and it still reads every document in
windows. What changes, and only this:
  * Map: windows whose records are missing after the first pass are read once more.
  * Adjudicate: unchanged (packets of the original documents, one optional extra search).
  * Verify (new): every distinct finding gets its own packet of up to 96K tokens: the documents it
    cites, then the documents linked to them by shared entities and references (two hops, plus
    reverse links), then the best keyword matches for the finding's title and the cited
    documents' own subjects. The model must answer confirmed, contradicted (quoting the document
    that revokes or restores), corrected, or unresolved (one more search round). Contradicted
    findings with a verified quote are dropped by code; corrected findings with verified quotes
    replace the original; an unresolved finding after the second round is kept and marked.
  * Reduce: merges wording and MAY drop a finding that the verification notes show is not in
    force. Code does not restore anything the reducer drops.
The manifest is never read. Prompts and settings are frozen in a file with a hash before a run
(`rival2_freeze`).
"""

from __future__ import annotations

import hashlib
import json
from concurrent.futures import ThreadPoolExecutor

from segundo_lector import heldout
from segundo_lector.rival import (
    MAP_PROMPT,
    PACKET_TOKENS,
    RECORD_TOKENS,
    Index,
    Rival,
    est_tokens,
    groups_for,
    make_windows,
    title_of,
)
from segundo_lector.textnorm import quote_in

VERIFY_TEMPLATE = """\
A reader proposed the FINDING below after seeing only part of a data room. Check it against the
DOCUMENTS provided: the documents it cites, and other documents linked to them by shared parties
or references (some of them may be unrelated). Each document starts with a header line
"--- MSG <id> <date> <sender> ---" followed by its title.

FINDING
{finding}

TASK THE FINDING ANSWERS
{task}

Decide, using only these documents:
- "confirmed": the cited documents are present and no later document in the packet restores,
  revokes, ends or replaces the change or exception; the case is still not in force as originally
  written at the latest document of the case.
- "contradicted": a document in the packet restores the protection, revokes or ends the change
  or exception, or shows the case is not as described. Quote that document verbatim.
- "corrected": the case is real but its conclusion or evidence is wrong or incomplete; give the
  corrected conclusion and the complete evidence.
- "unresolved": the packet lacks documents needed to decide; give up to 3 short search queries
  for the missing documents.

Return ONLY a JSON object, no prose:
{{"verdict": "confirmed | contradicted | corrected | unresolved",
  "reason": "<one or two sentences>",
  "conclusion": "<only for corrected>",
  "evidence": [{{"message_id": "<id exactly as in the header>", "quote": "<verbatim>", "why": "<one sentence>"}}],
  "need_more": ["<only for unresolved>"]}}

RULES
- Quote verbatim, exactly as in the cited document. Never cite an id that is not shown.
- "evidence" holds the documents that decide the verdict (for contradicted: the revoking or
  restoring document; for corrected: all documents the corrected case relies on).

DOCUMENTS
{room}
"""

REDUCE2_TEMPLATE = """\
Below are findings about a data room, each checked against the documents linked to it. Merge
findings that describe the same case and write one clear conclusion for each. Keep the evidence
(ids and verbatim quotes) of every finding you keep. You MAY drop a finding when its own
verification note shows that a later document restores the protection or ends the exception, or
that the case is not as described. Do not drop a finding for any other reason.

Return ONLY JSON in the same shape: {{"findings": [{{"title": "...", "conclusion": "...",
"entities": [], "evidence": [{{"message_id": "...", "quote": "...", "why": "..."}}]}}],
"dropped": [{{"title": "...", "reason": "..."}}]}}

FINDINGS
{findings}
"""

SETTINGS = {
    "version": "rival2",
    "window_tokens": 96_000, "map_budget": 88_000, "record_tokens": RECORD_TOKENS,
    "packet_tokens": PACKET_TOKENS, "hops": 2, "max_extra_per_query": 3,
    "efforts": {"map": "low", "adjudicate": "high", "verify": "high", "reduce": "low"},
    "reply_cap_first": 16384, "reply_cap_retry": 32000,
    "unresolved_after_round_2": "keep, marked unverified",
    "reducer_may_drop": True, "code_restores_dropped": False,
    "model": "subq-savant-1.4",
}


SETTINGS_B = {**SETTINGS, "version": "rival2b", "retry_on_truncated_reply": True}


def freeze_prompts(variant: str = "rival2") -> dict:
    """The text that defines rival v2 (or v2b), with its hash. Written to a file before any run."""
    from segundo_lector import rival as v1
    parts = {"settings": SETTINGS_B if variant == "rival2b" else SETTINGS, "map_prompt": MAP_PROMPT, "packet_template": v1.PACKET_TEMPLATE,
             "packet_task": v1.PACKET_TASK, "verify_template": VERIFY_TEMPLATE,
             "reduce_template": REDUCE2_TEMPLATE, "system": heldout.SYSTEM}
    blob = json.dumps(parts, sort_keys=True, ensure_ascii=False)
    return {**parts, "sha256": hashlib.sha256(blob.encode()).hexdigest()}


def _cites(finding: dict, sources: dict[str, str]) -> list[str]:
    out = []
    for e in finding.get("evidence", []) if isinstance(finding.get("evidence"), list) else []:
        if isinstance(e, dict) and str(e.get("message_id")) in sources:
            out.append(str(e["message_id"]))
    return list(dict.fromkeys(out))


def _verified(evidence: object, sources: dict[str, str]) -> bool:
    ev = [e for e in evidence if isinstance(e, dict)] if isinstance(evidence, list) else []
    return bool(ev) and all(str(e.get("message_id")) in sources and
                            quote_in(str(e.get("quote", "")), sources[str(e.get("message_id"))])
                            for e in ev)


class Rival2(Rival):
    retry_truncated = False

    def _call(self, stage: str, name: str, messages: list[dict]) -> dict | None:
        """The base call; with `retry_truncated` a reply that used its whole cap is retried at 32,000."""
        if not self.retry_truncated:
            return super()._call(stage, name, messages)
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
                break
            usage = resp.get("usage", {})
            self.budget.add(usage)
            cap = 16384 if attempt == 0 else 32000
            cut = int(usage.get("completion_tokens", 0) or 0) >= cap
            rec.update({"usage": usage, "seconds": resp.get("seconds"), "attempt": attempt,
                        "empty": not resp["text"].strip(), "truncated": cut})
            suffix = "" if attempt == 0 else f".a{attempt}"
            (self.out / f"{stage}-{name}{suffix}.json").write_text(json.dumps(
                {**rec, "text": resp["text"]}, indent=1), encoding="utf-8")
            if resp["text"].strip() and not cut:
                with self.lock:
                    self.log.append(rec)
                return {"text": resp["text"], "usage": usage}
        with self.lock:
            self.log.append(rec)
        return None

    def __init__(self, *args, **kw) -> None:
        super().__init__(*args, **kw)
        self.efforts.update(SETTINGS["efforts"])
        self.verify_log: list[dict] = []


    # stage 1, with one more pass over windows that lost their records
    def map(self):
        windows = make_windows(self.items)
        records: dict[str, dict] = {}

        def one(w: dict, suffix: str = "") -> None:
            cont = ("\nSome documents are cut across windows and marked [part n]; note in "
                    "'uncertainties' that the record covers a part only.\n" if w["continued"] else "")
            msg = [{"role": "system", "content": heldout.SYSTEM},
                   {"role": "user", "content": MAP_PROMPT.format(
                       record_tokens=RECORD_TOKENS, continuity=cont, window=w["text"])}]
            r = self._call("map", f"w{w['n']:03d}{suffix}", msg)
            if not r:
                return
            parsed = heldout.parse(r["text"])
            for rec in parsed.get("records", []) if isinstance(parsed, dict) else []:
                if isinstance(rec, dict) and str(rec.get("doc_id", "")) in w["ids"]:
                    with self.lock:
                        records.setdefault(rec["doc_id"], rec)

        with ThreadPoolExecutor(self.workers) as pool:
            list(pool.map(one, windows))
        missing = [w for w in windows if any(i not in records for i in w["ids"])]
        self.map_second_pass = len(missing)
        if missing:
            with ThreadPoolExecutor(self.workers) as pool:
                list(pool.map(lambda w: one(w, "b"), missing))
        (self.out / "records.json").write_text(json.dumps(records, indent=1), encoding="utf-8")
        return records, windows

    # stage 3b
    def _packet_ids(self, index: Index, finding: dict, sources: dict[str, str]) -> list[str]:
        cited = _cites(finding, sources)
        order, seen = list(cited), set(cited)
        frontier = list(cited)
        for _ in range(SETTINGS["hops"]):
            nxt = []
            for d in frontier:
                for nb in index.neighbours(d):
                    if nb not in seen:
                        seen.add(nb); order.append(nb); nxt.append(nb)
            frontier = nxt
        queries = [str(finding.get("title", ""))] + [title_of(index.items[c]) for c in cited]
        for q in queries:
            if q.strip():
                for hit in index.search(q, seen, k=SETTINGS["max_extra_per_query"]):
                    seen.add(hit); order.append(hit)
        kept, used = [], 0.0
        for d in order:  # cited first, then linked in breadth-first order, then keyword hits
            cost = est_tokens(index.items[d]["text"])
            if kept and used + cost > PACKET_TOKENS:
                continue
            kept.append(d); used += cost
        return kept

    def verify(self, index: Index, findings: list[dict]) -> list[dict]:
        sources = {i["id"]: i["text"] for i in self.items}
        out: list[dict | None] = [None] * len(findings)

        def one(n_f: tuple[int, dict]) -> None:
            n, f = n_f
            ids = self._packet_ids(index, f, sources)
            note = {"n": n, "title": f.get("title"), "packet_docs": len(ids), "rounds": 0}
            verdict = None
            for round_ in range(2):
                room = "".join(index.items[i]["text"] for i in sorted(ids, key=index.order.index))
                msg = [{"role": "system", "content": heldout.SYSTEM},
                       {"role": "user", "content": VERIFY_TEMPLATE.format(
                           finding=json.dumps(f, ensure_ascii=False), task=heldout.TASK, room=room)}]
                r = self._call("verify", f"f{n:03d}r{round_}", msg)
                note["rounds"] = round_ + 1
                if not r:
                    note["verdict"] = "no answer (call lost), finding kept"
                    out[n] = {**f, "_verification": note}
                    self._log_verify(note)
                    return
                parsed = heldout.parse(r["text"])
                verdict = parsed if isinstance(parsed, dict) else {}
                v = str(verdict.get("verdict", "")).lower()
                more = verdict.get("need_more") if isinstance(verdict.get("need_more"), list) else []
                if v != "unresolved" or round_ == 1 or not more:
                    break
                extra = []
                for q in more[:3]:
                    extra += index.search(str(q), set(ids) | set(extra), k=3)
                have = sum(est_tokens(index.items[i]["text"]) for i in ids)
                added = 0
                for e in extra:
                    c = est_tokens(index.items[e]["text"])
                    if have + c <= PACKET_TOKENS:
                        ids.append(e); have += c; added += 1
                if not added:
                    break
            v = str((verdict or {}).get("verdict", "")).lower()
            note.update({"verdict": v, "reason": str((verdict or {}).get("reason", ""))[:400]})
            result = None
            if v == "contradicted":
                if _verified(verdict.get("evidence"), sources):
                    note["action"] = "dropped"
                else:
                    note["action"] = "kept: contradiction quote did not verify"
                    result = {**f, "_verification": note}
            elif v == "corrected" and _verified(verdict.get("evidence"), sources):
                note["action"] = "corrected"
                result = {"title": f.get("title"), "conclusion": verdict.get("conclusion") or f.get("conclusion"),
                          "entities": f.get("entities", []), "evidence": verdict["evidence"], "_verification": note}
            else:
                note["action"] = "confirmed" if v == "confirmed" else "kept: unverified"
                result = {**f, "_verification": note}
            out[n] = result
            self._log_verify(note)

        with ThreadPoolExecutor(self.workers) as pool:
            list(pool.map(one, list(enumerate(findings))))
        return [x for x in out if x is not None]

    def _log_verify(self, note: dict) -> None:
        with self.lock:
            self.verify_log.append(note)

    # stage 4
    def reduce2(self, findings: list[dict]) -> tuple[list[dict], dict]:
        stats = {"into_reducer": len(findings), "reducer_dropped": [], "reducer": "ran"}
        if not findings:
            return [], stats
        payload = json.dumps(findings, ensure_ascii=False)
        if est_tokens(payload) > PACKET_TOKENS:
            return findings, {**stats, "reducer": "skipped: input over 96K, verified findings kept"}
        r = self._call("reduce", "final", [{"role": "system", "content": heldout.SYSTEM},
                                          {"role": "user", "content": REDUCE2_TEMPLATE.format(findings=payload)}])
        if not r:
            return findings, {**stats, "reducer": "call lost, verified findings kept"}
        parsed = heldout.parse(r["text"])
        if not isinstance(parsed, dict) or not isinstance(parsed.get("findings"), list):
            return findings, {**stats, "reducer": "unparseable, verified findings kept"}
        stats["reducer_dropped"] = parsed.get("dropped") if isinstance(parsed.get("dropped"), list) else []
        return [f for f in parsed["findings"] if isinstance(f, dict)], stats

    def run(self) -> dict:
        import time
        t0 = time.time()
        records, windows = self.map()
        t_map = time.time() - t0
        index = Index(self.items, records)
        all_groups = groups_for(index)
        groups = all_groups[: self.max_groups]
        (self.out / "groups.json").write_text(json.dumps(groups, indent=1), encoding="utf-8")
        findings = self.adjudicate(index, groups)
        (self.out / "findings-raw.json").write_text(json.dumps(findings, indent=1), encoding="utf-8")
        sources = {i["id"]: i["text"] for i in self.items}
        kept: dict[frozenset, dict] = {}
        for f in findings:  # dedup by code on the verified evidence ids
            ok = frozenset(c for c in _cites(f, sources)
                           if any(isinstance(e, dict) and str(e.get("message_id")) == c
                                  and quote_in(str(e.get("quote", "")), sources[c]) for e in f.get("evidence", [])))
            kept.setdefault(ok, f)
        unique = list(kept.values())
        t_adj = time.time() - t0
        verified = self.verify(index, unique)
        (self.out / "verified.json").write_text(json.dumps(verified, indent=1), encoding="utf-8")
        (self.out / "verification-log.json").write_text(json.dumps(self.verify_log, indent=1), encoding="utf-8")
        self.budget.deadline = max(self.budget.deadline, time.time() + 300)  # the reducer always gets a turn
        final, stats = self.reduce2(verified)
        for f in final:
            f.pop("_verification", None)
        (self.out / "final.json").write_text(json.dumps({"findings": final}, indent=1), encoding="utf-8")
        actions: dict[str, int] = {}
        for v in self.verify_log:
            actions[v.get("action", v.get("verdict", "?"))] = actions.get(v.get("action", v.get("verdict", "?")), 0) + 1
        summary = {
            "arm": "rival2", "documents": len(self.items), "windows": len(windows),
            "documents_in_records": len(records), "map_second_pass_windows": getattr(self, "map_second_pass", 0),
            "groups": len(groups), "findings_before_dedup": len(findings), "findings_verified": len(unique),
            "verification_actions": actions,
            "calls": len(self.log), "calls_failed": sum(1 for r in self.log if "error" in r),
            "calls_skipped_budget": sum(1 for r in self.log if "skipped" in r),
            "calls_empty": sum(1 for r in self.log if r.get("empty")),
            "input_tokens": self.budget.used_in, "output_tokens": self.budget.used_out,
            "seconds": round(time.time() - t0, 1), "map_seconds": round(t_map, 1),
            "until_adjudicated_seconds": round(t_adj, 1),
            "all_documents_read": len(records) == len(self.items),
            "reduce": stats,
            "calls_by_stage": {s: sum(1 for r in self.log if r["stage"] == s)
                               for s in ("map", "adjudicate", "verify", "reduce")},
        }
        (self.out / "summary.json").write_text(json.dumps(summary, indent=1), encoding="utf-8")
        return summary


class Rival2b(Rival2):
    """Rival v2 plus one rule: a reply that used its whole reply cap is retried at 32,000 tokens."""

    retry_truncated = True
