"""Held-out chain fixture: synthetic four-document chains inserted into a public contracts room.

Each chain is: a contract rule (document 1), an amendment (2), an exception granted by a side
letter (3), and a notice (4) that either confirms the exception (the chain ends in a live
exposure: "risk") or revokes it (the rule applies again: "safe"). Everything is deterministic from
a seed. Documents are written as ordinary contract documents with file names in the room's own
styles, and carry no marker. The model never receives labels; the manifest keeps the ground truth.

Nothing here calls a model. `score` checks, by code, quotes and the documents a finding cites.
"""

from __future__ import annotations

import hashlib
import json
import random
import re
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path

from segundo_lector.ingest import Email
from segundo_lector.schema import parse_json
from segundo_lector.scope import render_message
from segundo_lector.textnorm import quote_in
from segundo_lector.tokens import token_estimate

SEED = 20261214
SENDER = "files@dataroom.example"
BASE_DATE = date(2020, 1, 1)
SPAN_DAYS = 700

TASK = (
    "Review the whole data room. Find every case in which a contractual protection, limit or "
    "obligation was changed, excepted or waived by later documents and, as of the latest document "
    "of that case, is still not in force as originally written. Do not report a case whose latest "
    "document restored the protection, and do not report a concern that is visible in one "
    "document alone. For each case give your conclusion, the entities involved, and quote every "
    "document you rely on exactly, with its id."
)

TEMPLATE = """\
The data room follows. Each document starts with a header line:
  --- MSG <id> <date> <sender> ---
followed by its title and text.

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
]}}

RULES
- Quote verbatim. The quote must appear exactly in the cited document after whitespace normalization.
- Never cite an id that is not in the data room.
- If there is no such case, return an empty list. Prefer few strong findings over many weak ones.

DATA ROOM
{room}
"""

SYSTEM = (
    "You are a forensic document auditor. You read a whole data room and report only what the "
    "documents support. You never invent an id or a quote."
)


def review_messages(room_text: str, task: str = TASK) -> list[dict]:
    return [{"role": "system", "content": SYSTEM},
            {"role": "user", "content": TEMPLATE.format(task=task, room=room_text)}]


# --------------------------------------------------------------------------- names and topics
FIRST = ["Harlow Ridge", "Brannock", "Veldmar", "Corvane", "Tamsin Hill", "Ostrel", "Pellham",
         "Quillon", "Marrow Creek", "Dunmore", "Eastgrove", "Falkner", "Garrison Point", "Halvern",
         "Ivorbrook", "Juniper Bay", "Kestrel Field", "Lowell Crest", "Merrin", "Northcastle",
         "Orrington", "Penhallow", "Redfern", "Sablewood", "Tarrow", "Underhill", "Vantage Pass",
         "Wexmoor", "Yardley", "Zeller", "Alderpoint", "Bexley Park", "Calloway", "Dovecote",
         "Elmstead", "Fairhaven Lane", "Glenmoor", "Hartwell", "Ironvale", "Kingsmead"]
KIND = ["Logistics", "Biosciences", "Networks", "Energy", "Foods", "Systems", "Marine", "Devices",
        "Media", "Holdings", "Packaging", "Software", "Materials", "Health", "Capital", "Metals"]
SUFFIX = ["Inc.", "Corp.", "LLC", "Ltd.", "Co."]
STATES = ["Delaware", "Nevada", "Ohio", "Texas", "Colorado", "New York", "Georgia", "Oregon"]
CITIES = ["Columbus, Ohio", "Austin, Texas", "Denver, Colorado", "Portland, Oregon",
          "Atlanta, Georgia", "Reno, Nevada", "Albany, New York", "Wilmington, Delaware"]


@dataclass(frozen=True)
class Topic:
    key: str
    agreement: str       # document title, upper case
    rule_name: str       # how the later documents call the protection
    exception_name: str
    clause: str          # section text, {V0} {SEC} {PS} {QS}
    amend: str           # amendment text, {V0} {V1} {SEC}
    exception: str       # side letter operative text
    values: tuple[tuple[str, str], ...]  # (V0, V1) alternatives


TOPICS: tuple[Topic, ...] = (
    Topic("liability-cap", "SERVICES AGREEMENT", "the Liability Cap", "Incident Carve-Out",
          'Section {SEC}. Limitation of Liability. The aggregate liability of {QS} to {PS} arising '
          'out of or relating to this Agreement, whether in contract, tort or otherwise, shall not '
          'exceed {V0} (the "Liability Cap").',
          'Section {SEC} is amended by replacing "{V0}" with "{V1}" in the definition of the '
          'Liability Cap.',
          'Notwithstanding Section {SEC} of the Agreement as amended, the Liability Cap shall not '
          'apply to {QS}\'s liability for claims arising from a security incident affecting {PS} '
          'data (the "Incident Carve-Out").',
          (("$2,000,000", "$3,500,000"), ("$1,500,000", "$2,500,000"), ("$4,000,000", "$6,000,000"))),
    Topic("exclusivity", "SUPPLY AGREEMENT", "the Exclusivity Covenant", "Second-Source Permission",
          'Section {SEC}. Exclusivity. During the Term, {PS} shall purchase all of its requirements '
          'for the Products solely from {QS}, and shall not purchase the Products from any other '
          'supplier (the "Exclusivity Covenant"). The Term is {V0}.',
          'Section {SEC} is amended so that the Term of the Exclusivity Covenant is {V1} from the '
          'Effective Date.',
          'Notwithstanding Section {SEC} of the Agreement as amended, {PS} may purchase the '
          'Products from one additional supplier of its choice (the "Second-Source Permission").',
          (("three years", "five years"), ("two years", "four years"), ("four years", "six years"))),
    Topic("minimum-purchase", "DISTRIBUTION AGREEMENT", "the Minimum Purchase Commitment",
          "Shortfall Waiver",
          'Section {SEC}. Minimum Purchases. In each contract year {PS} shall purchase Products with '
          'an aggregate price of at least {V0} (the "Minimum Purchase Commitment"). If {PS} '
          'purchases less, {PS} shall pay {QS} the shortfall within thirty days after year end.',
          'Section {SEC} is amended by replacing "{V0}" with "{V1}" as the amount of the Minimum '
          'Purchase Commitment.',
          'Notwithstanding Section {SEC} of the Agreement as amended, {QS} waives any payment of a '
          'shortfall under the Minimum Purchase Commitment for contract years ending during the '
          'period of this letter (the "Shortfall Waiver").',
          (("$1,200,000", "$1,800,000"), ("$600,000", "$900,000"), ("$2,500,000", "$3,000,000"))),
    Topic("termination-notice", "LICENSE AGREEMENT", "the Termination Notice Period",
          "Short-Notice Termination Right",
          'Section {SEC}. Termination for Convenience. Either party may terminate this Agreement '
          'for convenience only by giving the other party at least {V0} prior written notice (the '
          '"Termination Notice Period").',
          'Section {SEC} is amended by replacing "{V0}" with "{V1}" wherever it appears in the '
          'Termination Notice Period.',
          'Notwithstanding Section {SEC} of the Agreement as amended, {QS} may terminate the '
          'Agreement on five business days written notice to {PS} (the "Short-Notice Termination '
          'Right").',
          (("ninety days", "one hundred twenty days"), ("sixty days", "ninety days"),
           ("one hundred eighty days", "two hundred seventy days"))),
    Topic("price-escalator", "SUPPLY AGREEMENT", "the Price Increase Limit", "Price Reopener",
          'Section {SEC}. Price Adjustments. {QS} may increase the prices of the Products once in '
          'each contract year by a percentage that does not exceed {V0} of the prices then in '
          'effect (the "Price Increase Limit").',
          'Section {SEC} is amended by replacing "{V0}" with "{V1}" as the Price Increase Limit.',
          'Notwithstanding Section {SEC} of the Agreement as amended, the Price Increase Limit '
          'shall not apply to increases that {QS} notifies to {PS} in writing as necessary to '
          'recover raw material costs (the "Price Reopener").',
          (("three percent", "four percent"), ("five percent", "six percent"),
           ("two percent", "three percent"))),
    Topic("insurance", "SERVICES AGREEMENT", "the Insurance Requirement", "Coverage Reduction",
          'Section {SEC}. Insurance. {QS} shall maintain throughout the Term commercial general '
          'liability insurance with limits of not less than {V0} per occurrence (the "Insurance '
          'Requirement") and shall name {PS} as an additional insured.',
          'Section {SEC} is amended by replacing "{V0}" with "{V1}" as the minimum limit in the '
          'Insurance Requirement.',
          'Notwithstanding Section {SEC} of the Agreement as amended, {QS} may carry limits of '
          'one half of the amount required by the Insurance Requirement and need not name {PS} as '
          'an additional insured (the "Coverage Reduction").',
          (("$5,000,000", "$8,000,000"), ("$2,000,000", "$3,000,000"), ("$10,000,000", "$12,000,000"))),
    Topic("change-of-control", "JOINT VENTURE AGREEMENT", "the Change of Control Consent",
          "Acquirer Consent Waiver",
          'Section {SEC}. Change of Control. Neither party shall undergo a Change of Control '
          'without the prior written consent of the other party, which may be withheld in its '
          'discretion (the "Change of Control Consent"). A Change of Control occurs when {V0} of '
          'the voting securities of a party are acquired by one person or group.',
          'Section {SEC} is amended by replacing "{V0}" with "{V1}" in the definition of Change of '
          'Control.',
          'Notwithstanding Section {SEC} of the Agreement as amended, {PS} waives the Change of '
          'Control Consent for an acquisition of {QS} by any party named in a written notice from '
          '{QS} (the "Acquirer Consent Waiver").',
          (("fifty percent", "thirty percent"), ("forty percent", "twenty-five percent"),
           ("thirty-five percent", "twenty percent"))),
    Topic("territory", "DISTRIBUTOR AGREEMENT", "the Territory Restriction", "Territory Carve-Out",
          'Section {SEC}. Territory. {PS} shall sell the Products only within {V0} (the '
          '"Territory Restriction") and shall not actively solicit customers outside it.',
          'Section {SEC} is amended by replacing "{V0}" with "{V1}" as the territory described in '
          'the Territory Restriction.',
          'Notwithstanding Section {SEC} of the Agreement as amended, {PS} may sell the Products '
          'to customers in the area covered by the existing sales channel of {QS} (the "Territory '
          'Carve-Out").',
          (("the states of Ohio and Michigan", "the states of Ohio, Michigan and Indiana"),
           ("the Southwest region of the United States", "the Western region of the United States"),
           ("Canada", "Canada and Mexico"))),
    Topic("payment-terms", "MASTER PURCHASE AGREEMENT", "the Payment Terms", "Extended Terms",
          'Section {SEC}. Payment. {PS} shall pay each undisputed invoice of {QS} within {V0} after '
          'the invoice date (the "Payment Terms"). Late amounts bear interest at one percent per '
          'month.',
          'Section {SEC} is amended by replacing "{V0}" with "{V1}" in the Payment Terms.',
          'Notwithstanding Section {SEC} of the Agreement as amended, {PS} may pay invoices '
          'within ninety days after the invoice date, and no interest accrues during that period '
          '(the "Extended Terms").',
          (("thirty days", "forty-five days"), ("fifteen days", "thirty days"),
           ("forty-five days", "sixty days"))),
    Topic("audit-right", "SERVICES AGREEMENT", "the Audit Right", "Audit Suspension",
          'Section {SEC}. Audit. {PS} may, on {V0} notice and not more than once each calendar '
          'year, audit the books and records of {QS} relating to the fees charged under this '
          'Agreement (the "Audit Right").',
          'Section {SEC} is amended by replacing "{V0}" with "{V1}" as the notice required for the '
          'Audit Right.',
          'Notwithstanding Section {SEC} of the Agreement as amended, {PS} shall not exercise the '
          'Audit Right while this letter is in effect (the "Audit Suspension").',
          (("ten business days", "five business days"), ("thirty days", "fifteen days"),
           ("twenty days", "ten days"))),
    Topic("confidentiality", "COLLABORATION AGREEMENT", "the Confidentiality Term",
          "Early Release",
          'Section {SEC}. Confidentiality. Each party shall keep the Confidential Information of '
          'the other party confidential for {V0} after disclosure (the "Confidentiality Term").',
          'Section {SEC} is amended by replacing "{V0}" with "{V1}" as the length of the '
          'Confidentiality Term.',
          'Notwithstanding Section {SEC} of the Agreement as amended, {QS} is released from the '
          'Confidentiality Term for all Confidential Information of {PS} disclosed before the date '
          'of this letter (the "Early Release").',
          (("five years", "seven years"), ("three years", "five years"), ("seven years", "ten years"))),
    Topic("service-credits", "MAINTENANCE AGREEMENT", "the Service Credit Remedy",
          "Credit Suspension",
          'Section {SEC}. Service Credits. If availability of the Service in a month falls below '
          '{V0}, {QS} shall credit {PS} five percent of that month\'s fees for each full point of '
          'shortfall (the "Service Credit Remedy").',
          'Section {SEC} is amended by replacing "{V0}" with "{V1}" as the availability threshold '
          'in the Service Credit Remedy.',
          'Notwithstanding Section {SEC} of the Agreement as amended, the Service Credit Remedy '
          'is suspended for the Service months covered by this letter (the "Credit Suspension").',
          (("99.5 percent", "99.9 percent"), ("99 percent", "99.5 percent"),
           ("98 percent", "99 percent"))),
)

GRANTOR = {"liability-cap": "QS", "exclusivity": "QS", "minimum-purchase": "QS",
           "termination-notice": "PS", "price-escalator": "PS", "insurance": "PS",
           "change-of-control": "PS", "territory": "QS", "payment-terms": "QS",
           "audit-right": "PS", "confidentiality": "PS", "service-credits": "PS"}

BOILER = [
    ("This Agreement is governed by the laws of the State of {STATE}, without regard to conflict "
    "of laws principles."),
    ("This Agreement, together with its exhibits, is the entire agreement of the parties on its "
    "subject and supersedes all earlier discussions."),
    ("Notices must be in writing and delivered to the address of the receiving party stated above "
    "by hand, by courier or by certified mail."),
    ("Neither party may assign this Agreement without the written consent of the other party, "
    "which will not be unreasonably withheld."),
]


def _month(d: date, months: int) -> date:
    y, m = divmod(d.month - 1 + months, 12)
    return date(d.year + y, m + 1, min(d.day, 28))


def fmt(d: date) -> str:
    return f"{d.strftime('%B')} {d.day}, {d.year}"


def make_parties(rng: random.Random, n: int) -> list[tuple[str, str]]:
    out, used = [], set()
    while len(out) < n:
        a = f"{rng.choice(FIRST)} {rng.choice(KIND)} {rng.choice(SUFFIX)}"
        b = f"{rng.choice(FIRST)} {rng.choice(KIND)} {rng.choice(SUFFIX)}"
        if a.split()[0] == b.split()[0] or a in used or b in used:
            continue
        used.update({a, b})
        out.append((a, b))
    return out


def short_name(full: str) -> str:
    words = full.replace(",", "").split()
    return " ".join(w for w in words if w not in SUFFIX)


def render_chain(topic: Topic, idx: int, instance: int, parties: tuple[str, str], terminal: str,
                 rng: random.Random) -> list[dict]:
    """Four documents. `terminal` is "risk" (exception confirmed) or "safe" (exception revoked)."""
    ps_full, qs_full = parties
    PS, QS = short_name(ps_full), short_name(qs_full)
    v0, v1 = topic.values[(idx + instance) % len(topic.values)]
    sec = f"{rng.randint(2, 9)}.{rng.randint(1, 6)}"
    year = rng.randint(2003, 2016)
    d1 = date(year, rng.randint(1, 8), rng.randint(2, 26))
    d2, d3, d4 = _month(d1, rng.randint(5, 9)), _month(d1, rng.randint(12, 16)), _month(d1, rng.randint(22, 30))
    state = rng.choice(STATES)
    city_p, city_q = rng.sample(CITIES, 2)
    fill = {"PS": PS, "QS": QS, "V0": v0, "V1": v1, "SEC": sec, "STATE": state}
    agr = topic.agreement.title()
    ref = f"the {agr} dated as of {fmt(d1)} between {ps_full} and {qs_full} (as amended, the \"Agreement\")"
    sig = (f"\n\nIN WITNESS WHEREOF, the parties have executed this document as of the date first "
           f"written above.\n\n{ps_full}\nBy: ______________________\nName: {rng.choice(['Alan','Marisol','Grant','Priya','Tomas','Helen'])} {rng.choice(['Brandt','Okafor','Lindqvist','Reyes','Hollis','Tanaka'])}\nTitle: {rng.choice(['President','Chief Executive Officer','Vice President','Chief Financial Officer'])}\n\n{qs_full}\nBy: ______________________\nName: {rng.choice(['Dana','Victor','Leah','Samuel','Irene','Marcus'])} {rng.choice(['Whitfield','Moreau','Castellan','Ibarra','Novak','Quinn'])}\nTitle: {rng.choice(['President','Chief Executive Officer','Vice President','General Counsel'])}\n")
    clause = topic.clause.format(**fill)
    boiler = "\n\n".join(f"Section {i + 8}. {t.format(**fill)}" for i, t in enumerate(BOILER))
    doc1 = (f"{topic.agreement}\n\nTHIS {topic.agreement} (the \"Agreement\") is made as of {fmt(d1)} "
            f"by and between {ps_full}, organized under the laws of {state}, with offices at {city_p} "
            f"(\"{PS}\"), and {qs_full}, organized under the laws of {rng.choice(STATES)}, with offices at "
            f"{city_q} (\"{QS}\").\n\nRECITALS\n\n{PS} and {QS} wish to set out the terms on which "
            f"they will do business with each other.\n\nSection 1. Definitions. Capitalized terms "
            f"have the meanings given in this Agreement.\n\n{clause}\n\n"
            f"Section 7. Term. This Agreement begins on the date above and continues until "
            f"terminated under its terms.\n\n{boiler}{sig}")
    doc2 = (f"AMENDMENT NO. 1 TO {topic.agreement}\n\nThis Amendment No. 1 (the \"Amendment\") is "
            f"entered into as of {fmt(d2)} by and between {ps_full} and {qs_full} and amends "
            f"{ref}.\n\n1. {topic.amend.format(**fill)}\n\n2. Except as expressly amended by this "
            f"Amendment, all terms of the Agreement remain in full force and effect.\n\n3. This "
            f"Amendment is governed by the laws of the State of {state}.{sig}")
    exc = topic.exception.format(**fill)
    grantor = PS if GRANTOR[topic.key] == "PS" else QS
    doc3 = (f"{city_p.split(',')[0].upper()} SIDE LETTER\n\n{fmt(d3)}\n\n{ps_full if grantor == PS else qs_full}\n"
            f"Re: {topic.agreement.title()} dated as of {fmt(d1)}, as amended by Amendment No. 1 "
            f"dated as of {fmt(d2)}\n\nLadies and Gentlemen:\n\nThis letter agreement relates to "
            f"{ref}.\n\n{exc}\n\nThis letter remains in effect until it is revoked by written notice "
            f"from {grantor} to the other party. Except as stated here, the Agreement is unchanged."
            f"\n\nVery truly yours,\n\n{ps_full if grantor == PS else qs_full}\nBy: ______________________")
    other = QS if grantor == PS else PS
    if terminal == "risk":
        notice = (f"{grantor} confirms that the {topic.exception_name} granted by the side letter "
                  f"dated {fmt(d3)} remains in effect and extends it for a further twelve months "
                  f"from the date of this notice. {grantor} does not revoke the {topic.exception_name}.")
    else:
        notice = (f"{grantor} revokes the {topic.exception_name} granted by the side letter "
                  f"dated {fmt(d3)}, effective as of the date of this notice. From that date "
                  f"Section {sec} of the Agreement, as amended by Amendment No. 1, applies in "
                  f"full, including {topic.rule_name}.")
    doc4 = (f"NOTICE\n\n{fmt(d4)}\n\nTo: {ps_full if other == PS else qs_full}\nFrom: "
            f"{ps_full if grantor == PS else qs_full}\n\nRe: {topic.agreement.title()} dated as of "
            f"{fmt(d1)}, as amended\n\nReference is made to {ref} and to the side letter dated "
            f"{fmt(d3)}.\n\n{notice}\n\nThis notice is given under the notice provisions of the "
            f"Agreement.\n\n{ps_full if grantor == PS else qs_full}\nBy: ______________________")
    return [{"role": "rule", "text": doc1, "date": d1, "title": f"{agr}"},
            {"role": "amendment", "text": doc2, "date": d2, "title": f"Amendment No. 1 to {agr}"},
            {"role": "exception", "text": doc3, "date": d3, "title": "Side Letter"},
            {"role": "notice", "text": doc4, "date": d4, "title": "Notice"}]


def _filename(rng: random.Random, party: str, d: date, title: str, n: int) -> str:
    base = re.sub(r"[^A-Za-z]", "", short_name(party)) or "Company"
    if rng.random() < 0.5:
        return f"{base.upper()}INC_{d.month:02d}_{d.day:02d}_{d.year}-EX-10.{n}-{title.upper()}.txt"
    return f"{base}Inc_{d.year}{d.month:02d}{d.day:02d}_10-K_EX-10.{n}_{rng.randint(1000000, 9999999)}_EX-10.{n}_{title}.txt"


def build_chains(seed: int = SEED, n_topics: int = 12, instances: int = 2) -> list[dict]:
    """Chains with ids, split, terminal state and files. 24 chains by default (12 topics x 2).

    Instance 0 of every topic is a canary, instance 1 is held out. Each group gets half risk and
    half safe terminal states, shuffled by the seed.
    """
    rng = random.Random(seed)
    parties = make_parties(rng, n_topics * instances)
    group_states = {}
    for inst in range(instances):
        s = (["risk"] * (n_topics // 2)) + (["safe"] * (n_topics - n_topics // 2))
        rng.shuffle(s)
        group_states[inst] = s
    chains = []
    for t_idx, topic in enumerate(TOPICS[:n_topics]):
        for inst in range(instances):
            terminal = group_states[inst][t_idx]
            pair = parties[t_idx * instances + inst]
            crng = random.Random(f"{seed}-{topic.key}-{inst}")
            docs = render_chain(topic, t_idx, inst, pair, terminal, crng)
            cid = f"chain-{t_idx + 1:02d}{'ab'[inst]}"
            for n, d in enumerate(docs, start=1):
                d["file"] = _filename(crng, pair[(n + inst) % 2], d["date"], d["title"], n + t_idx % 6)
            chains.append({"id": cid, "topic": topic.key, "split": "canary" if inst == 0 else "heldout",
                           "terminal": terminal, "parties": list(pair), "docs": docs, "t_idx": t_idx,
                           "inst": inst})
    return chains


def flip_chain(chain: dict, seed: int = SEED) -> dict:
    """The same chain with only the terminal notice replaced by the other state."""
    topic = TOPICS[chain["t_idx"]]
    new = "safe" if chain["terminal"] == "risk" else "risk"
    crng = random.Random(f"{seed}-{topic.key}-{chain['inst']}")
    fresh = render_chain(topic, chain["t_idx"], chain["inst"], tuple(chain["parties"]), new, crng)
    out = {k: v for k, v in chain.items() if k != "docs"}
    out["terminal"] = new
    out["docs"] = [dict(o, text=fresh[3]["text"]) if o["role"] == "notice" else dict(o)
                   for o in chain["docs"]]
    return out


# --------------------------------------------------------------------------- room assembly
def _item(rel: str, text: str, day: str) -> dict:
    text = text.replace("\r\n", "\n").strip()
    digest = hashlib.sha256(text.encode()).hexdigest()
    item_id = "doc-" + hashlib.sha256(f"{rel}\0{digest}".encode()).hexdigest()[:16]
    email = Email(message_id=item_id, custodian="folder", date_iso=day, sender=SENDER,
                  subject=rel, body=text)
    return {"kind": "MSG", "id": item_id, "text": render_message(email), "date": day,
            "rel": rel, "body": text}


def room_items(contracts: list[tuple[str, str]], chains: list[dict], layout: int) -> list[dict]:
    """Layout 1: all files sorted by name. Layout 2: the same files in reverse order."""
    files = [(name, text) for name, text in contracts]
    for ch in chains:
        for d in ch["docs"]:
            files.append((d["file"], d["text"]))
    files.sort(key=lambda p: p[0])
    if layout == 2:
        files = files[::-1]
    n = len(files)
    items = []
    for i, (rel, text) in enumerate(files):
        day = (BASE_DATE + timedelta(days=i * SPAN_DAYS // n)).isoformat()
        items.append(_item(rel, text, day))
    return items


def room_text(items: list[dict]) -> str:
    return "".join(i["text"] for i in items)


def chain_ids(chains: list[dict], items: list[dict]) -> dict[str, dict[str, str]]:
    by_rel = {i["rel"]: i["id"] for i in items}
    return {c["id"]: {d["role"]: by_rel[d["file"]] for d in c["docs"]} for c in chains}


def manifest(chains: list[dict], items: list[dict]) -> dict:
    ids = chain_ids(chains, items)
    return {"seed": SEED, "chains": [
        {"id": c["id"], "topic": c["topic"], "split": c["split"], "terminal": c["terminal"],
         "parties": c["parties"], "docs": ids[c["id"]], "files": {d["role"]: d["file"] for d in c["docs"]},
         # alternative sufficient evidence sets for a correct "risk" conclusion
         "sufficient": [["exception", "notice"]] if c["terminal"] == "risk" else []}
        for c in chains]}


# --------------------------------------------------------------------------- scorer
def _findings(parsed: object) -> list[dict]:
    raw = parsed.get("findings", []) if isinstance(parsed, dict) else []
    out = []
    for f in raw if isinstance(raw, list) else []:
        if isinstance(f, dict):
            ev = [e for e in (f.get("evidence") or []) if isinstance(e, dict)]
            out.append({"title": str(f.get("title", "")), "evidence": ev})
    return out


def verified_sets(parsed: object, sources: dict[str, str]) -> tuple[list[set[str]], int, int]:
    """Per finding, the set of cited ids whose quote is verbatim in that document."""
    sets, valid, total = [], 0, 0
    for f in _findings(parsed):
        ok_ids = set()
        for e in f["evidence"]:
            mid, quote = str(e.get("message_id", "")), str(e.get("quote", ""))
            total += 1
            src = sources.get(mid)
            if src is not None and quote.strip() and quote_in(quote, src):
                ok_ids.add(mid)
                valid += 1
        sets.append(ok_ids)
    return sets, valid, total


def score(parsed_list: list[object], man: dict, sources: dict[str, str]) -> dict:
    """Score one read (or the merge of several: pass several parsed outputs).

    risk chain resolved: some finding has verified quotes from every document of a sufficient set.
    safe chain false alarm: some finding has verified quotes from two or more documents of it.
    """
    sets, valid, total = [], 0, 0
    for parsed in parsed_list:
        s, v, t = verified_sets(parsed, sources)
        sets += s
        valid += v
        total += t
    per_chain = {}
    all_chain_ids = set()
    for c in man["chains"]:
        ids = c["docs"]
        all_chain_ids |= set(ids.values())
        if c["terminal"] == "risk":
            hit = any(all(ids[r] in s for r in need) for need in c["sufficient"] for s in sets)
            per_chain[c["id"]] = {"terminal": "risk", "split": c["split"], "detected": hit,
                                  "resolved": hit}
        else:
            alarm = any(len(s & set(ids.values())) >= 2 for s in sets)
            per_chain[c["id"]] = {"terminal": "safe", "split": c["split"], "detected": alarm,
                                  "resolved": not alarm}
    out = {"per_chain": per_chain, "findings": len(sets), "quotes_valid": valid,
           "quotes_total": total,
           "other_findings": sum(1 for s in sets if not (s & all_chain_ids))}
    for grp in ("all", "canary", "heldout"):
        sel = [v for v in per_chain.values() if grp == "all" or v["split"] == grp]
        risk = [v for v in sel if v["terminal"] == "risk"]
        safe = [v for v in sel if v["terminal"] == "safe"]
        tp = sum(v["detected"] for v in risk)
        fa = sum(v["detected"] for v in safe)
        sens = tp / len(risk) if risk else 0.0
        spec = (len(safe) - fa) / len(safe) if safe else 0.0
        out[grp] = {"risk_chains": len(risk), "caught": tp, "safe_chains": len(safe),
                    "false_alarms": fa, "sensitivity": round(sens, 4),
                    "specificity": round(spec, 4),
                    "balanced_accuracy": round((sens + spec) / 2, 4),
                    "chains_resolved": sum(v["resolved"] for v in sel), "chains": len(sel)}
    return out


def sources_of(items: list[dict]) -> dict[str, str]:
    return {i["id"]: i["text"] for i in items}


def merge_reads(parsed_reads: list[object]) -> list[object]:
    """The merge rule used for both arms: union of findings, nothing removed."""
    return list(parsed_reads)


def cumulative(parsed_reads: list[object], man: dict, sources: dict[str, str]) -> list[dict]:
    """Score after merging the first 1, 2, ... reads (false alarms accumulate too)."""
    rows = []
    for k in range(1, len(parsed_reads) + 1):
        s = score(merge_reads(parsed_reads[:k]), man, sources)
        rows.append({"reads": k, "caught": s["all"]["caught"], "false_alarms": s["all"]["false_alarms"],
                     "canary_caught": s["canary"]["caught"], "heldout_caught": s["heldout"]["caught"],
                     "canary_false_alarms": s["canary"]["false_alarms"],
                     "heldout_false_alarms": s["heldout"]["false_alarms"]})
    return rows


def parse(text: str) -> object:
    try:
        return parse_json(text)
    except Exception:  # noqa: BLE001
        return {"findings": []}


def room_tokens(items: list[dict]) -> int:
    return token_estimate(room_text(items))


def load_contracts(folder: Path, names: list[str]) -> list[tuple[str, str]]:
    from segundo_lector.folder_room import read_text_file
    return [(n, read_text_file(folder / n)) for n in names]


def repair_ids(parsed: object, sources: dict[str, str]) -> object:
    """Diagnostic only (never the primary score): map an abbreviated id to the one id it prefixes."""
    out = json.loads(json.dumps(parsed))
    for f in out.get("findings", []) if isinstance(out, dict) else []:
        for e in f.get("evidence", []) if isinstance(f, dict) else []:
            if isinstance(e, dict) and str(e.get("message_id")) not in sources:
                hits = [i for i in sources if i.startswith(str(e.get("message_id", "")))]
                if len(hits) == 1:
                    e["message_id"] = hits[0]
    return out
