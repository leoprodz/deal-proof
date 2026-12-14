"""Prompts for the second-reader analysis.

The bundle is the only context. Every finding must cite an id that exists in
the bundle and a quote copied verbatim from it.
"""

SYSTEM = (
    "You are a forensic document auditor. You read a whole case file in one pass and "
    "report only what the file supports. You never invent an id or a quote."
)

USER_TEMPLATE = """\
The case file follows. Each item starts with a header line:
  --- MSG <id> <date> <sender> ---   for an email
  --- DOC <id> <title> ---           for an official document

TASK
Identify every energy-market manipulation strategy that the file describes, alleges or names.
The official report may define a strategy that the emails never corroborate: that is a valid finding,
but its evidence must come from the document that actually says it.

OUTPUT
Return ONLY a JSON object, no prose:
{{"findings": [
  {{"strategy": "<short name>",
    "confidence": <0..1>,
    "evidence": [
      {{"message_id": "<id exactly as in the header>",
        "quote": "<verbatim text copied from that item>",
        "why": "<one sentence>"}}
    ]}}
]}}

RULES
- Quote verbatim. The quote must appear exactly in the cited item after whitespace normalization.
- Never cite an id that is not in the file.
- If nothing in the file supports a strategy, do not list it.
- Prefer few strong findings over many weak ones.

CASE FILE
{bundle}
"""


def build_messages(bundle: str) -> list[dict]:
    return [
        {"role": "system", "content": SYSTEM},
        {"role": "user", "content": USER_TEMPLATE.format(bundle=bundle)},
    ]
