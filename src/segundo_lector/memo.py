"""One-page diligence coverage memo, written offline from a manifest, the room and saved reads."""

from __future__ import annotations

from segundo_lector.seeded import merge_reads, score_reads
from segundo_lector.textnorm import quote_in

ONE_LINE = ("This score measures planted controls. It is not a count of real risks missed, "
            "and we have not shown that one predicts the other.")
MAX_FINDINGS = 10
QUOTE_CHARS = 260


def _real_findings(reads: list[object], manifest: dict, sources: dict[str, str]) -> list[dict]:
    """Merged findings with no verified quote from a planted email, with verified quotes only."""
    planted = {i for p in manifest["pairs"] for i in (p["first"], p["second"])}
    planted |= {d["id"] for d in manifest["decoys"]}
    names = {i["id"]: i["path"] for i in manifest["room"].get("items", [])}
    out = []
    for finding in merge_reads(reads):
        verified = []
        for ev in finding["evidence"]:
            mid, quote = str(ev.get("message_id", "")), str(ev.get("quote", ""))
            src = sources.get(mid)
            if src is not None and quote.strip() and quote_in(quote, src):
                verified.append((mid, names.get(mid, mid), " ".join(quote.split())))
        if not verified or any(v[0] in planted for v in verified):
            continue
        out.append({"title": finding["title"], "reads": finding["reads"], "quotes": verified})
    return out


HELDOUT_ONE_LINE = ("The canary column is the score on the chains a reader could be tuned on. The "
                    "held-out column is the score on chains of the same kind it was not tuned on. "
                    "Both are planted synthetic controls, not a count of real risks missed.")
FLAG_GAP = 0.15  # canary balanced accuracy above held-out by more than this is flagged


def build_heldout_memo(manifest: dict, sources: dict[str, str], reads: list[object]) -> str:
    """Per read: canary score next to held-out score, then the merged reads with false alarms."""
    from segundo_lector import heldout

    n = {g: sum(1 for c in manifest["chains"] if c["split"] == g) for g in ("canary", "heldout")}
    lines = ["# Diligence coverage memo (canary and held-out chains)", "", f"**{HELDOUT_ONE_LINE}**", "",
             "## Per read", "",
             ("| Read | Canary: risks caught | Canary: false alarms | Held-out: risks caught | "
              "Held-out: false alarms | Canary minus held-out (balanced accuracy) | Flag |"),
             "|---|---|---|---|---|---|---|"]
    for k, read in enumerate(reads, 1):
        sc = heldout.score([read], manifest, sources)
        c, h = sc["canary"], sc["heldout"]
        gap = round(c["balanced_accuracy"] - h["balanced_accuracy"], 3)
        flag = "looks good on canaries, fails held-out" if gap > FLAG_GAP else ""
        lines.append(f"| {k} | {c['caught']} of {c['risk_chains']} | {c['false_alarms']} of {c['safe_chains']} "
                     f"| {h['caught']} of {h['risk_chains']} | {h['false_alarms']} of {h['safe_chains']} "
                     f"| {gap:+.3f} | {flag} |")
    lines += ["", "## Reads merged in order (false alarms accumulate)", "",
              ("| Reads merged | Risks caught (all) | False alarms (all) | Canary caught | Held-out caught "
               "| Canary false alarms | Held-out false alarms |"), "|---|---|---|---|---|---|---|"]
    for row in heldout.cumulative(reads, manifest, sources):
        lines.append(f"| {row['reads']} | {row['caught']} | {row['false_alarms']} | {row['canary_caught']} "
                     f"| {row['heldout_caught']} | {row['canary_false_alarms']} | {row['heldout_false_alarms']} |")
    lines += ["", "## How to read this", "",
              (f"The room has {n['canary']} canary chains and {n['heldout']} held-out chains, each half "
               "ending in a live exposure and half ending safe. A safe chain with no alert measures the "
               "absence of a false alarm, not understanding. If canaries follow held-out results this is an "
               "exploratory signal for this fixture only; it is not a guarantee about real data rooms.")]
    return "\n".join(lines) + "\n"


def build_memo(manifest: dict, sources: dict[str, str], reads: list[object]) -> str:
    if "chains" in manifest:
        return build_heldout_memo(manifest, sources, reads)
    pairs = manifest["pairs"]
    res = score_reads(reads, manifest, sources)
    cum = res["cumulative_union"]
    files = manifest["room"].get("files")
    size = f"{files} files, " if files else ""
    lines = [
        "# Diligence coverage memo", "",
        f"**{ONE_LINE}**", "",
        "## The room", "",
        (f"- Size: {size}about {manifest['room_est_tokens_after']:,} tokens "
         "(estimated from characters, not API-reported), "
         f"{len(pairs)} planted two-document risks and {len(manifest['decoys'])} decoys added by code, "
         f"seed {manifest['seed']}."),
        f"- Reads: {len(reads)} whole-room reads with the same prompt.", "",
        "## Planted risks recovered, per read and merged", "",
        "| Read | Planted risks caught | Merged so far | Decoys flagged |",
        "|---|---|---|---|",
    ]
    for n, (one, merged) in enumerate(zip(res["per_read"], cum, strict=True), 1):
        lines.append(f"| {n} | {one['caught']} of {len(pairs)} | {merged['caught']} of {len(pairs)} "
                     f"| {one['decoy_false_alarms']} of {len(manifest['decoys'])} |")
    caught = set(cum[-1]["caught_keys"]) if cum else set()
    missed = [p["kind"] for p in pairs if p["key"] not in caught]
    lines += ["", "## Planted risks no read caught", ""]
    lines += [f"- {k}" for k in missed] or ["- None. Every planted risk was caught by at least one read."]
    real = _real_findings(reads, manifest, sources)
    lines += ["", "## Findings on the real documents", "",
              ("Quotes below are checked by code against the room. These findings are not scored "
               "against a ground truth."), ""]
    if not real:
        lines.append("- No read returned a finding with a verified quote on a real document.")
    for f in real[:MAX_FINDINGS]:
        lines.append(f"- **{f['title']}** (in {f['reads']} of {len(reads)} reads)")
        for _, name, quote in f["quotes"]:
            q = quote if len(quote) <= QUOTE_CHARS else quote[:QUOTE_CHARS] + "..."
            lines.append(f'  - {name}: "{q}"')
    if len(real) > MAX_FINDINGS:
        lines.append(f"- {len(real) - MAX_FINDINGS} more findings not shown.")
    lines += ["", "## How to read this", "",
              ("A planted risk counts as caught only if one finding carries exact quotes from both "
               "of its emails. Planted items are short fictional emails, easier to connect than a "
               "disguised real risk. A rerun gives different counts.")]
    return "\n".join(lines) + "\n"

