"""Run the calibration arms against the live model, one request at a time.

Usage: python scripts/run_calibration.py {tokens|run|chunk|merge} [--only LABEL] [--room-dir DIR] [--out-dir DIR]
The key comes from SUBQ_API_KEY in the environment or from a dotenv file in the repo root.
Every call is guarded by the pricing check; if Savant is not free, no call is made.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "scripts"))

from crossfile_experiment import pricing_is_free

from segundo_lector import api, seeded
from segundo_lector.calibrate import items_from_text

DEFAULT_ROOM = ROOT / "results" / "calibrate-20261213" / "room"
DEFAULT_OUT = ROOT / "results" / "calibrate-20261213" / "runs"
TIMEOUT = 900
MAX_TOKENS = 32000
EFFORT = "high"

DESK_TASK = (
    "Find emails in which the people who wrote them describe doing, or arranging to do, what the "
    "official report describes as a practice or strategy. Each finding must carry an exact quote "
    "from the report and an exact quote from an email, each with its id. If none, return an empty "
    "list."
)


def chat_once(messages: list[dict]) -> dict:
    key = api.load_key()
    body = {"model": api.SAVANT, "messages": messages, "max_tokens": MAX_TOKENS,
            "reasoning_effort": EFFORT}
    req = urllib.request.Request(
        api.API_URL, data=json.dumps(body).encode(), method="POST",
        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"})
    start = time.time()
    with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
        data = json.load(resp)
    usage = data.get("usage", {})
    return {"text": data["choices"][0]["message"]["content"] or "", "usage": usage,
            "seconds": round(time.time() - start, 2), "cost_notional": api.cost(usage)}


def call(messages: list[dict], events: list[str]) -> dict:
    """Backoff on 429/5xx; on a client timeout retry once, then record the hang."""
    delay, timeouts = 20, 0
    for attempt in range(30):
        ok, line = pricing_is_free()
        if not ok:
            raise SystemExit(f"PRICING NOT FREE, stopping: {line}")
        try:
            return chat_once(messages)
        except urllib.error.HTTPError as error:
            detail = error.read().decode(errors="replace")[:160]
            events.append(f"HTTP {error.code} attempt {attempt + 1}: {detail}")
            if error.code != 429 and error.code < 500:
                raise
            if error.code == 429:
                delay = 60
        except (TimeoutError, urllib.error.URLError, OSError) as error:
            timeouts += 1
            events.append(f"hang/timeout {timeouts} ({type(error).__name__}) attempt {attempt + 1}")
            if timeouts >= 2:
                raise
        print(f"  retry in {delay}s: {events[-1]}", flush=True)
        time.sleep(delay)
        if events[-1].startswith("HTTP 429"):
            delay = 60
        else:
            delay = min(delay * 2, 240)
    raise RuntimeError("gave up after 30 attempts")


def run_one(label: str, rep: int, messages: list[dict], out: Path, meta: dict) -> None:
    path = out / f"{label}__r{rep}.json"
    if path.exists() and "error" not in json.loads(path.read_text()):
        print(f"skip {path.name}", flush=True)
        return
    events: list[str] = []
    started = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    print(f"call {label} r{rep} prompt_chars={sum(len(m['content']) for m in messages)}", flush=True)
    try:
        rec = {**call(messages, events), **meta}
    except Exception as error:  # noqa: BLE001
        rec = {"error": str(error)[:400], **meta}
        print(f"  FAILED {rec['error'][:160]}", flush=True)
    rec.update({"label": label, "repeat": rep, "started_utc": started, "events": events,
                "effort": EFFORT, "max_tokens": MAX_TOKENS})
    path.write_text(json.dumps(rec, indent=2), encoding="utf-8")
    if "usage" in rec:
        print(f"  ok seconds={rec['seconds']} prompt={rec['usage'].get('prompt_tokens')} "
              f"completion={rec['usage'].get('completion_tokens')}", flush=True)


def messages_for(room_text: str, task: str = seeded.REVIEW_TASK) -> list[dict]:
    return seeded.review_messages(room_text, task)


def cmd_tokens(args) -> None:
    """One cheap call: real chars-per-token for the mail of this room (every 20th message)."""
    items = items_from_text((args.room_dir / "room-after.txt").read_text(encoding="utf-8"))
    sample = [it for it in items if it["kind"] == "MSG"][::20]
    text = "".join(it["text"] for it in sample)
    messages = [{"role": "user", "content": "Reply with the single word OK.\n\n" + text}]
    ok, line = pricing_is_free()
    print("guard:", ok, line, flush=True)
    if not ok:
        return
    body = {"model": api.SAVANT, "messages": messages, "max_tokens": 200, "reasoning_effort": "low"}
    req = urllib.request.Request(
        api.API_URL, data=json.dumps(body).encode(), method="POST",
        headers={"Authorization": f"Bearer {api.load_key()}",
                 "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
        usage = json.load(resp)["usage"]
    tokens = usage["prompt_tokens"] - 12
    print(json.dumps({"sample_chars": len(text), "prompt_tokens": usage["prompt_tokens"],
                      "msg_chars_per_token": round(len(text) / tokens, 4)}))


def arm_contexts(room_text: str, cpt: dict[str, float],
                 bm25_tokens: int = 120_000) -> dict[str, tuple[str, str]]:
    """label -> (context text, task text)."""
    items = items_from_text(room_text)
    chunks = seeded.header_chunks(items)
    arms = {"full": (room_text, seeded.REVIEW_TASK), "desk": (room_text, DESK_TASK)}
    for name, tok, query in (("bm25-120k", bm25_tokens, seeded.REVIEW_TASK),
                             ("bm25-64k", 64_000, seeded.REVIEW_TASK),
                             ("bm25-128k", 128_000, seeded.REVIEW_TASK),
                             ("lawyer-128k", 128_000, seeded.LAWYER_QUERY)):
        chosen = seeded.retrieval_window(chunks, query, tok, cpt)
        arms[name] = ("".join(c["text"] for c in chosen), seeded.REVIEW_TASK)
    return arms


def cmd_run(args) -> None:
    manifest = json.loads((args.room_dir / "manifest.json").read_text(encoding="utf-8"))
    cpt = manifest["chars_per_token_assumed"]
    room_text = (args.room_dir / "room-after.txt").read_text(encoding="utf-8")
    args.out_dir.mkdir(parents=True, exist_ok=True)
    if args.msg_cpt:
        cpt = {**cpt, "MSG": args.msg_cpt, "DOC": args.msg_cpt}
    arms = arm_contexts(room_text, cpt, args.bm25_tokens)
    plan = [("full", n) for n in range(5)] + [("bm25-120k", n) for n in range(3)] if args.plan == "contracts" else [("full", 0), ("full", 1), ("full", 2), ("full", 3), ("full", 4),
            ("bm25-64k", 0), ("bm25-128k", 0), ("lawyer-128k", 0),
            ("bm25-64k", 1), ("bm25-128k", 1), ("lawyer-128k", 1),
            ("bm25-64k", 2), ("bm25-128k", 2), ("lawyer-128k", 2), ("chunked-120k", 0)]
    for label, rep in plan:
        if args.only and args.only != label and args.only != f"{label}__r{rep}":
            continue
        if label == "chunked-120k":
            windows = seeded.consecutive_windows(items_from_text(room_text), 120_000, cpt)
            for n, win in enumerate(windows):
                run_one(f"chunked-120k-w{n:02d}", 0, messages_for(win), args.out_dir,
                        {"arm": "chunked-120k", "window": n, "windows": len(windows)})
            continue
        ctx, task = arms[label]
        run_one(label, rep, messages_for(ctx, task), args.out_dir,
                {"arm": label, "context_chars": len(ctx)})


def cmd_chunk(args) -> None:
    manifest = json.loads((args.room_dir / "manifest.json").read_text(encoding="utf-8"))
    room_text = (args.room_dir / "room-after.txt").read_text(encoding="utf-8")
    args.out_dir.mkdir(parents=True, exist_ok=True)
    windows = seeded.consecutive_windows(
        items_from_text(room_text), 120_000, manifest["chars_per_token_assumed"])
    n = args.window
    run_one(f"chunked-120k-w{n:02d}", 0, messages_for(windows[n]), args.out_dir,
            {"arm": "chunked-120k", "window": n, "windows": len(windows)})


MERGE_TASK = (
    "Below are notes written by readers who each saw only one consecutive part of a larger room. "
    "Each note lists a finding with the exact quotes and item ids it used. Combine the notes: "
    "report every risk that only appears when two or more items are read together, including "
    "items that come from different parts. Quote each item exactly as given in the notes, with "
    "its id. Do not invent ids or quotes."
)


def cmd_merge(args) -> None:
    from segundo_lector.schema import parse_json

    notes = []
    for path in sorted(args.out_dir.glob("chunked-120k-w*__r0.json")):
        rec = json.loads(path.read_text())
        if "error" in rec:
            continue
        try:
            parsed = parse_json(rec["text"])
        except Exception as error:  # noqa: BLE001
            print(f"skip unparseable {path.name}: {error}")
            continue
        for f in parsed.get("findings", []) if isinstance(parsed, dict) else []:
            ev = "; ".join(f'[{e.get("message_id")}] "{e.get("quote")}"' for e in f.get("evidence", []))
            notes.append(f'Part {rec["window"]}: {f.get("title")} -- {f.get("risk")} Evidence: {ev}')
    text = "\n".join(notes) or "(no notes)"
    run_one("chunked-120k-merge", 0, messages_for(text, MERGE_TASK), args.out_dir,
            {"arm": "chunked-120k-merge", "notes": len(notes)})


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["tokens", "run", "chunk", "merge"])
    ap.add_argument("--window", type=int, default=0)
    ap.add_argument("--only")
    ap.add_argument("--plan", default="enron", choices=["enron", "contracts"])
    ap.add_argument("--bm25-tokens", type=int, default=120_000)
    ap.add_argument("--msg-cpt", type=float, default=0.0, help="override chars per token for retrieval")
    ap.add_argument("--room-dir", type=Path, default=DEFAULT_ROOM)
    ap.add_argument("--out-dir", type=Path, default=DEFAULT_OUT)
    a = ap.parse_args()
    {"tokens": cmd_tokens, "run": cmd_run, "chunk": cmd_chunk, "merge": cmd_merge}[a.cmd](a)
