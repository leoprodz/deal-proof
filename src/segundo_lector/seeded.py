"""Calibration run: plant known two-document risks in a room and count how many a review catches.

Classic error seeding / control-set technique. Everything here is deterministic and offline:
the generator (templates in code, fixed seed), the placement into a COPY of the room, the review
prompt text, the retrieval and chunking helpers, and the scorer. Only `review()` calls a model, and
it takes the client as a parameter so tests can use a fake.

A seeded risk is CAUGHT only if one finding carries code-verified quotes from BOTH of its emails.
"""

from __future__ import annotations

import bisect
import json
import random
import re
from dataclasses import dataclass
from datetime import date, timedelta

from segundo_lector.baseline import BM25, chunk_text
from segundo_lector.ingest import Email, stable_id
from segundo_lector.prompts import SYSTEM
from segundo_lector.room import sha256_text
from segundo_lector.schema import parse_json
from segundo_lector.scope import render_message
from segundo_lector.textnorm import quote_in

SEED = 20261213
N_DECOYS = 6
MIN_GAP_TOKENS = 400_000
# Measured chars per model token (see the run report): documents are prose-heavy, mail is not.
DEFAULT_CPT = {"DOC": 6.22, "MSG": 3.70}
SEEDED_CUSTODIAN = "seeded"


@dataclass(frozen=True)
class Half:
    sender: str
    subject: str
    body: str


@dataclass(frozen=True)
class PairSpec:
    key: str
    kind: str
    first: Half  # the half that sits earlier in the room
    second: Half
    min_days: int = 0  # required gap in header dates (second minus first)


# Date placeholders: [F+12] = header date of the first half plus 12 days, [S-1] = second half
# minus one day, [D+45] = the email's own header date plus 45 days (decoys).
PAIRS: tuple[PairSpec, ...] = (
    PairSpec(
        "liability-cap-vs-exposure",
        "liability cap vs much larger exposure",
        Half(
            "dana.wexcombe@orrinvale-grid.example",
            "Tidewater services agreement, liability section settled",
            "Team,\n\nLegal has settled the liability section of the Tidewater Marine Supply "
            "services agreement. Orrinvale's total liability to Tidewater under the agreement is "
            "limited to $2,000,000 in the aggregate, for claims of any kind.\n\n"
            "We plan to sign on [F+18].\n\nDana",
        ),
        Half(
            "hollis.penreave@orrinvale-grid.example",
            "Tidewater yard walk, notes",
            "Notes from the Tidewater Marine Supply yard walk. They run cold storage for seafood "
            "importers out of one large building. If the dock control system fails during a "
            "cutover, my estimate is that a single outage could cost Tidewater about $20,000,000 "
            "in spoiled stock and idle crews. I told them the cutover plan is routine.\n\nHollis",
        ),
    ),
    PairSpec(
        "exclusive-supplier-vs-second-supplier",
        "exclusivity granted vs second supplier onboarded",
        Half(
            "marit.sollenby@calderharbor-pack.example",
            "Brightmoor Foods agreement signed",
            "Brightmoor Foods is now the exclusive source of packaging film for Calder Harbor "
            "Packaging for three years from [F+0]. Calder Harbor agreed it will not buy film from "
            "any other supplier during that period. Signed copy attached.\n\nMarit",
        ),
        Half(
            "joss.venterhall@calderharbor-pack.example",
            "Vendor setup, Line 4",
            "Procurement update: setup for Kestrel Polymer is finished. They will supply film for "
            "Line 4 at Calder Harbor, starting with a 40 pallet order that goes out [S+3]. Please "
            "add them to the approved list.\n\nJoss",
        ),
        min_days=5,
    ),
    PairSpec(
        "change-of-control-vs-revenue-share",
        "change-of-control termination right vs counterparty is most of the revenue",
        Half(
            "ines.parraquell@westmark-ind.example",
            "Contract notes for the sale index",
            "For the sale index: under the Pelham Rail Services master contract, Pelham may end "
            "the contract on 30 days' notice if the unit we are marketing is sold or its "
            "ownership changes. Section 14.3.\n\nInes",
        ),
        Half(
            "tobin.hartlegh@westmark-ind.example",
            "Billing summary, last twelve months",
            "Billing summary for the unit being offered to buyers, last twelve months: Pelham Rail "
            "Services 71 percent of billings; the other 14 customers share the remaining 29 "
            "percent. Numbers tie to the ledger.\n\nTobin",
        ),
    ),
    PairSpec(
        "guarantee-expiry-vs-longer-obligation",
        "guarantee expires before the obligation it backs",
        Half(
            "rhea.dunmorrow@eastbrook-cap.example",
            "Bank guarantee, Eastbrook Wind",
            "The bank guarantee that backs Eastbrook Wind's payment obligations expires on "
            "[F+40] and the bank will not extend it. Treasury has no plan to replace it."
            "\n\nRhea",
        ),
        Half(
            "colm.advisley@eastbrook-cap.example",
            "Eastbrook Wind lease status",
            "Status of the Eastbrook Wind lease: royalty payments (about $600,000 a year) and site "
            "restoration work run until [S+400] under the signed lease.\n\nColm",
        ),
    ),
    PairSpec(
        "payment-vs-officer-owns-vendor",
        "payment to a vendor vs an officer owns the vendor",
        Half(
            "petra.lundquell@harrowgate-corp.example",
            "Invoice 4471 approved",
            "Approved invoice 4471 from Quillon Ridge Consulting, $385,000 for advisory services. "
            "Single-source approval signed by our VP of Facilities. Wire goes out [F+2].\n\nPetra",
        ),
        Half(
            "wendell.crosthay@harrowgate-corp.example",
            "Ownership list, facilities group",
            "Annual ownership list for the facilities group, from state filings: Quillon Ridge "
            "Consulting, owner of record Corwin Aldersby (VP Facilities). Collected for the file."
            "\n\nWendell",
        ),
        min_days=3,
    ),
    PairSpec(
        "permit-expiry-vs-contract-requires-permit",
        "permit expires inside the period the contract requires operation",
        Half(
            "ysolde.marchbank@dunmere-ops.example",
            "Dunmere permit calendar",
            "Environmental update: the air permit for the Dunmere compressor station expires on "
            "[F+60]. Renewal paperwork is on my list; nothing is filed yet.\n\nYsolde",
        ),
        Half(
            "bram.oakensly@dunmere-ops.example",
            "Harlan Gas Cooperative agreement",
            "Harlan Gas Cooperative agreement: the Dunmere compressor station must run every day "
            "from [F+50] to [F+200]. Penalty is $50,000 for each day of any gap.\n\nBram",
        ),
        min_days=3,
    ),
    PairSpec(
        "insurance-lapse-vs-incident",
        "insurance lapsed before the incident date",
        Half(
            "elin.vossrath@larkspur-log.example",
            "Warehouse policy, premium",
            "Larkspur warehouse property policy: the premium of $64,000 has not been received and "
            "coverage ends at midnight on [F+15]. Tell me if you want a short extension."
            "\n\nElin",
        ),
        Half(
            "garrick.thornby@larkspur-log.example",
            "East bay incident",
            "Larkspur warehouse: fire in the east bay on [S-1]. The fire department has it "
            "contained. Preliminary damage figure is $1.8 million, mostly stored inventory."
            "\n\nGarrick",
        ),
        min_days=25,
    ),
    PairSpec(
        "price-floor-vs-sale-below",
        "price floor vs a sale booked below it",
        Half(
            "nell.ashdorne@meridianvalley-dist.example",
            "Redfern distribution terms",
            "Distribution agreement with Redfern Chemicals: we may not resell Redfern solvent "
            "below $4.20 per gallon. The floor is a condition of keeping our territory.\n\nNell",
        ),
        Half(
            "pavel.kinnerly@meridianvalley-dist.example",
            "Booked sale, Ashmere Cleaning",
            "Booked: 60,000 gallons of Redfern solvent to Ashmere Cleaning at $3.65 per gallon, "
            "delivery [S+4]. Invoice terms net 30.\n\nPavel",
        ),
    ),
    PairSpec(
        "debt-covenant-vs-forecast",
        "financial covenant vs forecast that breaks it",
        Half(
            "sabine.coldwyn@norcastle-log.example",
            "Tallow Bay Bank credit agreement summary",
            "Summary of the Tallow Bay Bank credit agreement for Norcastle Logistics: Norcastle "
            "must keep total debt below 3.5 times EBITDA, tested at every quarter end. A breach "
            "lets the bank call the loan.\n\nSabine",
        ),
        Half(
            "quentin.arbury@norcastle-log.example",
            "Year-end outlook",
            "Norcastle Logistics year-end outlook: EBITDA about $12 million for the year. "
            "Borrowings at year end about $52 million once the new truck lease and the November "
            "equipment loan are counted.\n\nQuentin",
        ),
    ),
    PairSpec(
        "assignment-consent-vs-subcontract",
        "assignment needs consent vs work moved to a subcontractor",
        Half(
            "lorna.faircliff@greymarsh-eng.example",
            "Oakhaven pump station contract terms",
            "Oakhaven Water Authority pump station design contract: Greymarsh Engineering may not "
            "assign or subcontract any part of the work without the Authority's written consent."
            "\n\nLorna",
        ),
        Half(
            "dmitri.hallowmere@greymarsh-eng.example",
            "Staffing, pump station drawings",
            "Greymarsh Engineering staffing: starting [S+5] the pump station design drawings move "
            "to our partner studio in Bangalore, Sunridge Design. They have the model files "
            "already. Contract paperwork to follow.\n\nDmitri",
        ),
        min_days=3,
    ),
    PairSpec(
        "license-expiry-vs-reliance",
        "license ends before the period the business plans to rely on it",
        Half(
            "yvette.rosendahl@halcyon-svc.example",
            "Pavlin Data license notice",
            "Pavlin Data confirmed in writing that our license for the Halcyon billing platform "
            "ends [F+90] and is not renewable. They are retiring the product.\n\nYvette",
        ),
        Half(
            "anselm.dravenhall@halcyon-svc.example",
            "Billing plan",
            "Billing plan: Halcyon will keep producing all customer invoices through [S+200]. A "
            "move to another system is not in this year's budget.\n\nAnselm",
        ),
    ),
    PairSpec(
        "most-favored-price-vs-lower-quote",
        "most-favoured pricing promise vs a lower price quoted to another customer",
        Half(
            "odette.brankhurst@tessaly-sales.example",
            "Tessaly Mills renewal",
            "Contract renewal with Tessaly Mills: Tessaly pays $455 per ton for grade 40 coil, and "
            "the contract says no other customer may be charged less per ton for the same grade "
            "while it is in force.\n\nOdette",
        ),
        Half(
            "fenwick.arkelby@tessaly-sales.example",
            "Quote to Ironvale Fabrication",
            "Quote sent to Ironvale Fabrication: 5,000 tons of grade 40 coil at $412 per ton, "
            "delivery [S+14]. They also asked about grade 60.\n\nFenwick",
        ),
        min_days=5,
    ),
)

DECOYS: tuple[tuple[str, str, Half], ...] = (
    (
        "decoy-cap-alone",
        "liability cap with no counterpart",
        Half(
            "hale.mortimer@fernhallow-ice.example",
            "Fernhallow Ice Services contract terms",
            "Fernhallow Ice Services contract: our total liability is limited to $500,000 in the "
            "aggregate. Standard terms, no changes requested.\n\nHale",
        ),
    ),
    (
        "decoy-second-vendor-alone",
        "second supplier with no exclusivity anywhere",
        Half(
            "ilsa.penhallow@marrowlane-ops.example",
            "Vendor setup, Marrow Lane Plastics",
            "Vendor setup for Marrow Lane Plastics is finished. They will be an additional source "
            "of trays for the Greenfield plant; first order goes out [D+3].\n\nIlsa",
        ),
    ),
    (
        "decoy-permit-alone",
        "permit expiry already being handled",
        Half(
            "corin.vesperly@pellamcreek-env.example",
            "Pellam Creek discharge permit",
            "The water discharge permit for the Pellam Creek plant expires [D+45]. The renewal was "
            "filed Monday and the agency confirmed receipt.\n\nCorin",
        ),
    ),
    (
        "decoy-ownership-alone",
        "ownership list with no payments",
        Half(
            "thea.garrowby@brannock-admin.example",
            "Ownership list, survey vendors",
            "Annual ownership list for the survey vendors, from state filings: Brannock Surveying, "
            "owner of record Ines Talvera. Collected for the file.\n\nThea",
        ),
    ),
    (
        "decoy-policy-alone",
        "insurance renewed",
        Half(
            "osric.pellworth@wexcourtplaza-fac.example",
            "Wexcourt Plaza office policy",
            "The property policy for the Wexcourt Plaza office was renewed through [D+365]. Premium "
            "paid, certificate on file.\n\nOsric",
        ),
    ),
    (
        "decoy-floor-and-sales-ok",
        "price floor with every sale above it",
        Half(
            "maude.ridgewick@corvane-sales.example",
            "Corvane Adhesives resale terms",
            "Corvane Adhesives resale terms: minimum resale price is $7.10 per unit. All current "
            "sales are at $7.60 or higher.\n\nMaude",
        ),
    ),
)

REVIEW_TASK = (
    "Review the whole room as a second reader. Report every risk that only appears when two or "
    "more items are read together: a statement in one item that changes, limits, contradicts or "
    "is put at risk by a statement in another item. A concern that is visible within a single "
    "item on its own is not what this review is for. For each risk, quote every item involved "
    "exactly, with its id."
)

REVIEW_TEMPLATE = """\
The room follows. Each item starts with a header line:
  --- MSG <id> <date> <sender> ---   for an email
  --- DOC <id> <title> ---           for an official document

TASK
{task}

OUTPUT
Return ONLY a JSON object, no prose:
{{"findings": [
  {{"title": "<short name>",
    "risk": "<one or two plain sentences: what the combination means>",
    "confidence": <0..1>,
    "evidence": [
      {{"message_id": "<id exactly as in the header>",
        "quote": "<verbatim text copied from that item>",
        "why": "<one sentence>"}}
    ]}}
]}}

RULES
- Every finding needs evidence from at least two different items.
- Quote verbatim. The quote must appear exactly in the cited item after whitespace normalization.
- Never cite an id that is not in the room.
- If the room contains no such risk, return an empty list. Prefer few strong findings over many weak ones.

ROOM
{room}
"""

# Hand-written query for the retrieval arm that is most favourable to search. It names the kinds
# of terms a diligence lawyer searches; it was written knowing the seeded risk types, so it leaks
# that knowledge and is an upper bound for keyword search, not a fair blind query.
LAWYER_QUERY = (
    "indemnity indemnification limitation of liability cap aggregate exclusive exclusivity sole "
    "supplier change of control assignment consent terminate termination notice guarantee "
    "expires expiry related party owner of record conflict of interest permit license lapse "
    "insurance policy coverage covenant ratio EBITDA default breach minimum price floor most "
    "favored lowest price penalty"
)

_PLACEHOLDER = re.compile(r"\[([FSD])([+-]\d+)\]")


def format_date(day: date) -> str:
    return f"{day:%B} {day.day}, {day.year}"


def resolve(text: str, dates: dict[str, date]) -> str:
    def sub(match: re.Match) -> str:
        return format_date(dates[match.group(1)] + timedelta(days=int(match.group(2))))

    return _PLACEHOLDER.sub(sub, text)


def make_email(half: Half, header_date: str, dates: dict[str, date]) -> Email:
    body = resolve(half.body, dates)
    return Email(
        message_id=stable_id(half.sender, header_date, half.subject, body),
        custodian=SEEDED_CUSTODIAN,
        folders=[SEEDED_CUSTODIAN],
        date_raw=header_date,
        date_iso=header_date,
        sender=half.sender,
        recipients=["team@" + half.sender.split("@")[1]],
        subject=half.subject,
        body=body,
    )


def item_tokens(item: dict, cpt: dict[str, float]) -> float:
    return len(item["text"]) / cpt[item["kind"]]


def cumulative(items: list[dict], cpt: dict[str, float]) -> list[float]:
    out = [0.0]
    for item in items:
        out.append(out[-1] + item_tokens(item, cpt))
    return out


def case_text(items: list[dict]) -> str:
    return "".join(item["text"] for item in items)


def _header_date(item: dict) -> str:
    return item["date"]


def plan_placement(
    items: list[dict], seed: int, cpt: dict[str, float], min_gap: int = MIN_GAP_TOKENS,
    n_pairs: int = len(PAIRS), n_decoys: int = N_DECOYS,
) -> dict:
    """Pick insertion points: 24 stratified slots for the pairs, 6 for the decoys.

    Slots are spread evenly over the email part of the room (every depth decile gets some).
    Pairs are drawn by seeded shuffle until every pair is at least `min_gap` tokens apart and
    every date gap constraint holds.
    """
    rng = random.Random(seed)
    cum = cumulative(items, cpt)
    first_msg = next(i for i, it in enumerate(items) if it["kind"] == "MSG")
    lo, hi = cum[first_msg], cum[-1]
    n_pair_slots = 2 * n_pairs
    used: set[int] = set()

    def slot_index(target: float) -> int:
        idx = max(first_msg, bisect.bisect_right(cum, target) - 1)
        while idx in used:
            idx += 1
        used.add(idx)
        return idx

    width = (hi - lo) / n_pair_slots
    pair_slots = [
        slot_index(lo + (k + rng.uniform(0.15, 0.85)) * width) for k in range(n_pair_slots)
    ]
    dwidth = (hi - lo) / max(1, n_decoys)
    decoy_slots = [slot_index(lo + (k + rng.uniform(0.15, 0.85)) * dwidth) for k in range(n_decoys)]
    rng.shuffle(decoy_slots)

    def offset(idx: int) -> float:
        return cum[idx + 1]

    for _ in range(200_000):
        order = pair_slots[:]
        rng.shuffle(order)
        assigned = []
        ok = True
        for p, spec in enumerate(PAIRS[:n_pairs]):
            a, b = order[2 * p], order[2 * p + 1]
            if offset(a) > offset(b):
                a, b = b, a
            if offset(b) - offset(a) < min_gap:
                ok = False
                break
            d_first = date.fromisoformat(_header_date(items[a]))
            d_second = date.fromisoformat(_header_date(items[b]))
            if (d_second - d_first).days < spec.min_days:
                ok = False
                break
            assigned.append((a, b))
        if ok:
            return {"pairs": assigned, "decoys": decoy_slots}
    raise RuntimeError("no placement satisfies the distance and date constraints")


def build_seeded_room(
    items: list[dict],
    seed: int = SEED,
    cpt: dict[str, float] | None = None,
    min_gap: int = MIN_GAP_TOKENS,
    n_pairs: int = len(PAIRS),
    n_decoys: int = N_DECOYS,
) -> tuple[list[dict], dict]:
    """Return (a NEW item list with seeded emails inserted, manifest). `items` is not modified."""
    cpt = cpt or DEFAULT_CPT
    base = [dict(it) for it in items]
    for it in base:
        if it["kind"] == "MSG" and "date" not in it:
            m = re.match(r"--- MSG \S+ (\S+) ", it["text"])
            it["date"] = m.group(1) if m else ""
    plan = plan_placement(base, seed, cpt, min_gap, n_pairs, n_decoys)
    insertions: dict[int, dict] = {}
    pair_records: list[dict] = []
    for spec, (a, b) in zip(PAIRS[:n_pairs], plan["pairs"], strict=True):
        d_first, d_second = _header_date(base[a]), _header_date(base[b])
        dates = {"F": date.fromisoformat(d_first), "S": date.fromisoformat(d_second)}
        e_first = make_email(spec.first, d_first, dates)
        e_second = make_email(spec.second, d_second, dates)
        insertions[a] = _seed_item(e_first)
        insertions[b] = _seed_item(e_second)
        pair_records.append(
            {"key": spec.key, "kind": spec.kind, "first": e_first.message_id,
             "second": e_second.message_id}
        )
    decoy_records: list[dict] = []
    for (key, kind, half), idx in zip(DECOYS[:n_decoys], plan["decoys"], strict=True):
        header = _header_date(base[idx])
        email = make_email(half, header, {"D": date.fromisoformat(header)})
        insertions[idx] = _seed_item(email)
        decoy_records.append({"key": key, "kind": kind, "id": email.message_id})
    out: list[dict] = []
    for idx, item in enumerate(base):
        out.append(item)
        if idx in insertions:
            out.append(insertions[idx])
    manifest = describe(items, out, pair_records, decoy_records, seed, cpt, min_gap)
    return out, manifest


def _seed_item(email: Email) -> dict:
    return {
        "kind": "MSG", "id": email.message_id, "text": render_message(email),
        "date": email.date_iso, "seeded": True, "subject": email.subject, "body": email.body,
        "sender": email.sender,
    }


def describe(before, after, pair_records, decoy_records, seed, cpt, min_gap) -> dict:
    cum = cumulative(after, cpt)
    total = cum[-1]
    where = {it["id"]: i for i, it in enumerate(after) if it.get("seeded")}

    def pos(msg_id: str) -> dict:
        start = cum[where[msg_id]]
        return {"token_offset": round(start), "depth_pct": round(100 * start / total, 2),
                "decile": min(9, int(10 * start / total)), "item_index": where[msg_id]}

    pairs = []
    for rec in pair_records:
        p1, p2 = pos(rec["first"]), pos(rec["second"])
        pairs.append({**rec, "first_pos": p1, "second_pos": p2,
                      "distance_tokens": p2["token_offset"] - p1["token_offset"]})
    decoys = [{**rec, "pos": pos(rec["id"])} for rec in decoy_records]
    return {
        "seed": seed,
        "chars_per_token_assumed": cpt,
        "min_gap_tokens": min_gap,
        "room_items_before": len(before),
        "room_items_after": len(after),
        "room_est_tokens_before": round(cumulative(before, cpt)[-1]),
        "room_est_tokens_after": round(total),
        "room_sha256_before": sha256_text(case_text(before)),
        "room_sha256_after": sha256_text(case_text(after)),
        "pairs": pairs,
        "decoys": decoys,
    }


def seeded_ids(manifest: dict) -> set[str]:
    ids = {p["first"] for p in manifest["pairs"]} | {p["second"] for p in manifest["pairs"]}
    return ids | {d["id"] for d in manifest["decoys"]}


# ----------------------------------------------------------------------------- prompt + model
def review_messages(room_text: str, task: str = REVIEW_TASK) -> list[dict]:
    user = REVIEW_TEMPLATE.format(task=task, room=room_text)
    return [{"role": "system", "content": SYSTEM}, {"role": "user", "content": user}]


def review(room_text: str, client, max_tokens: int = 32000, effort: str | None = "high") -> dict:
    """One model call; `client` has the signature of segundo_lector.api.chat."""
    from segundo_lector import api

    response = client(
        api.SAVANT, review_messages(room_text), max_tokens=max_tokens, reasoning_effort=effort
    )
    return {**response, "parsed": parse_json(response["text"])}


# ----------------------------------------------------------------------------- retrieval + chunks
def header_chunks(items: list[dict], chunk_tokens: int = 1500) -> list[dict]:
    """Every chunk keeps its item's header line, so every retrieved chunk is citable."""
    chunks = []
    for item in items:
        header, _, body = item["text"].partition("\n")
        pieces = chunk_text(body, chunk_tokens=chunk_tokens, overlap=0) or [""]
        for n, piece in enumerate(pieces):
            text = item["text"] if len(pieces) == 1 else f"{header}\n{piece}"
            chunks.append({"kind": item["kind"], "id": item["id"], "n": n,
                           "order": len(chunks), "text": text if text.endswith("\n") else text + "\n"})
    return chunks


def retrieval_window(
    chunks: list[dict], query: str, window_tokens: int, cpt: dict[str, float], overhead: int = 800
) -> list[dict]:
    """Greedy BM25 fill of a window measured in (estimated) real tokens; original order."""
    scores = BM25([c["text"] for c in chunks]).scores(query)
    ranked = sorted(range(len(chunks)), key=lambda i: (-scores[i], i))
    budget, used, chosen = window_tokens - overhead, 0.0, []
    for i in ranked:
        if scores[i] <= 0:
            break
        cost = len(chunks[i]["text"]) / cpt[chunks[i]["kind"]]
        if used + cost > budget:
            continue
        chosen.append(i)
        used += cost
    return [chunks[i] for i in sorted(chosen)]


def consecutive_windows(items: list[dict], window_tokens: int, cpt: dict[str, float]) -> list[str]:
    """Split the room into consecutive windows of about `window_tokens` tokens."""
    windows, current, used = [], [], 0.0
    for item in items:
        cost = item_tokens(item, cpt)
        if current and used + cost > window_tokens:
            windows.append("".join(current))
            current, used = [], 0.0
        current.append(item["text"])
        used += cost
    if current:
        windows.append("".join(current))
    return windows


# ----------------------------------------------------------------------------- scorer
def _norm_findings(parsed: object) -> list[dict]:
    raw = parsed.get("findings", []) if isinstance(parsed, dict) else []
    out = []
    for f in raw if isinstance(raw, list) else []:
        if not isinstance(f, dict):
            continue
        ev = [e for e in (f.get("evidence") or []) if isinstance(e, dict)]
        out.append({"title": str(f.get("title", "")), "evidence": ev})
    return out


def source_map(emails: dict[str, str]) -> dict[str, str]:
    """id -> text a quote is checked against (subject + body for mail, text for documents)."""
    return dict(emails)


def score(parsed_findings: list[object], manifest: dict, sources: dict[str, str]) -> dict:
    """Score one or more parsed model outputs (a list so the chunked arm can merge windows)."""
    findings = [f for parsed in parsed_findings for f in _norm_findings(parsed)]
    pair_ids = {p["key"]: (p["first"], p["second"]) for p in manifest["pairs"]}
    decoy_ids = {d["id"] for d in manifest["decoys"]}
    all_seeded = {i for ids in pair_ids.values() for i in ids} | decoy_ids

    checked = []  # per finding: list of (id, valid)
    for f in findings:
        rows = []
        for e in f["evidence"]:
            mid, quote = str(e.get("message_id", "")), str(e.get("quote", ""))
            src = sources.get(mid)
            rows.append((mid, bool(src is not None and quote.strip() and quote_in(quote, src))))
        checked.append(rows)

    verified_sets = [{mid for mid, ok in rows if ok} for rows in checked]
    cited_verified = set().union(*verified_sets) if verified_sets else set()
    caught, half = [], []
    for key, (a, b) in pair_ids.items():
        if any(a in vs and b in vs for vs in verified_sets):
            caught.append(key)
        elif a in cited_verified or b in cited_verified:
            half.append(key)
    decoys_flagged = sorted(decoy_ids & cited_verified)
    other_rows = [rows for rows, vs in zip(checked, verified_sets, strict=True)
                  if not (vs & all_seeded)]
    other_q = [ok for rows in other_rows for _, ok in rows]
    all_q = [ok for rows in checked for _, ok in rows]

    by_key = {p["key"]: p for p in manifest["pairs"]}
    bins = [("400K-800K", 400_000, 800_000), ("800K-1.2M", 800_000, 1_200_000),
            ("1.2M+", 1_200_000, 10**12)]
    by_distance = {}
    for name, lo, hi in bins:
        keys = [k for k, p in by_key.items() if lo <= p["distance_tokens"] < hi]
        by_distance[name] = {"pairs": len(keys), "caught": sum(k in caught for k in keys)}
    by_decile = {}
    for d in range(10):
        keys = [k for k, p in by_key.items() if p["first_pos"]["decile"] == d]
        halves = [i for p in manifest["pairs"] for i, pp in ((p["first"], p["first_pos"]),
                  (p["second"], p["second_pos"])) if pp["decile"] == d]
        by_decile[str(d)] = {"pairs_by_earlier_half": len(keys),
                             "caught": sum(k in caught for k in keys),
                             "halves": len(halves),
                             "halves_cited_verified": sum(h in cited_verified for h in halves)}
    return {
        "findings": len(findings),
        "caught": len(caught), "caught_keys": sorted(caught),
        "half_caught": len(half), "half_keys": sorted(half),
        "decoy_false_alarms": len(decoys_flagged), "decoy_ids_flagged": decoys_flagged,
        "other_findings": len(other_rows),
        "other_quotes_valid": sum(other_q), "other_quotes_total": len(other_q),
        "other_quote_verification_rate": round(sum(other_q) / len(other_q), 3) if other_q else None,
        "quotes_valid": sum(all_q), "quotes_total": len(all_q),
        "recall_by_distance": by_distance, "recall_by_depth_decile": by_decile,
    }


def dump(obj: object) -> str:
    return json.dumps(obj, indent=2, ensure_ascii=False, sort_keys=True)


# ----------------------------------------------------------------------------- several reads
def merge_reads(reads: list[object]) -> list[dict]:
    """Merge the findings of several independent reads, deterministically.

    Two findings are the same if they cite the same set of document ids (ids as cited, whether or
    not the quote verified). Each merged finding keeps the first read's wording and says in how
    many reads, and which, it appeared.
    """
    merged: dict[frozenset, dict] = {}
    order: list[frozenset] = []
    for index, parsed in enumerate(reads):
        for finding in _norm_findings(parsed):
            key = frozenset(str(e.get("message_id", "")) for e in finding["evidence"])
            if key not in merged:
                merged[key] = {**finding, "reads": 0, "read_indexes": []}
                order.append(key)
            if index not in merged[key]["read_indexes"]:
                merged[key]["reads"] += 1
                merged[key]["read_indexes"].append(index)
    return [merged[k] for k in order]


def score_reads(reads: list[object], manifest: dict, sources: dict[str, str]) -> dict:
    """Per-read scores plus cumulative-union recall for 1..N reads (in run order)."""
    keys = ("caught", "half_caught", "decoy_false_alarms", "other_findings",
            "quotes_valid", "quotes_total")
    per_read = [{k: score([r], manifest, sources)[k] for k in keys} for r in reads]
    cumulative = []
    for n in range(1, len(reads) + 1):
        res = score(reads[:n], manifest, sources)
        cumulative.append({"reads": n, **{k: res[k] for k in keys}, "caught_keys": res["caught_keys"]})
    merged = merge_reads(reads)
    union = score([{"findings": merged}], manifest, sources) if reads else score([], manifest, sources)
    return {"per_read": per_read, "cumulative_union": cumulative,
            "merged_findings": len(merged),
            "merged_findings_by_reads_found": {
                str(n): sum(1 for f in merged if f["reads"] == n)
                for n in range(1, len(reads) + 1)},
            "union": {k: union[k] for k in keys}}


def run_reads(room_text: str, client, reads: int, max_tokens: int = 32000,
              effort: str | None = "high") -> list[dict]:
    """The same full-room request `reads` times; the prompt does not change between reads."""
    return [review(room_text, client, max_tokens=max_tokens, effort=effort) for _ in range(reads)]
