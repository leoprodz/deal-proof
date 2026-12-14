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


def build_memo(manifest: dict, sources: dict[str, str], reads: list[object]) -> str:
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

