"""Render a verified case file. Unverified citations are never shown as evidence."""

from __future__ import annotations

import html
from datetime import UTC, datetime

from segundo_lector.redact import redact
from segundo_lector.verify import Verification


def _valid_ids(verification: Verification) -> set[tuple[int, int]]:
    return {(check.finding_index, check.evidence_index) for check in verification.checks if check.valid}


def _rejected(verification: Verification) -> list:
    return verification.invalid


def build_markdown(
    findings: list[dict],
    verification: Verification,
    meta: dict,
) -> str:
    valid = _valid_ids(verification)
    lines = [
        "# Segundo Lector · Case file",
        "",
        f"Generado: {datetime.now(UTC).isoformat()} · modelo: {meta.get('model', '')}",
        f"Costo de la corrida: ${meta.get('cost', 0):.4f} · segundos: {meta.get('seconds', 0)}",
        "",
        "## Resumen",
        "",
        f"- Hallazgos: {len(findings)}",
        f"- Citas: {verification.total} · válidas: {verification.valid} · exactitud: {verification.accuracy:.0%}",
        "",
        "## Hallazgos",
        "",
    ]
    for finding_index, finding in enumerate(findings):
        lines += [
            f"### {finding['strategy']} · confianza {finding['confidence']:.2f}",
            "",
        ]
        evidence_lines = []
        for evidence_index, evidence in enumerate(finding.get("evidence", [])):
            if (finding_index, evidence_index) not in valid:
                continue
            evidence_lines += [
                f"- **{evidence['message_id']}**",
                f"  > {redact(evidence['quote'])}",
                f"  {redact(evidence.get('why', ''))}",
                "",
            ]
        lines += evidence_lines or ["_Sin evidencia verificada._", ""]
    rejected = _rejected(verification)
    if rejected:
        lines += ["## Descartado (cita no verificada)", ""]
        for check in rejected:
            lines.append(f"- hallazgo {check.finding_index}, cita {check.evidence_index}: {check.message_id} · {check.reason}")
        lines.append("")
    lines += [
        "---",
        "Fuentes públicas. Datos personales redactados. Cada cita válida resuelve contra el mensaje original.",
        "",
    ]
    return "\n".join(lines)


_CSS = """
body{font:16px/1.55 -apple-system,Segoe UI,sans-serif;max-width:860px;margin:40px auto;padding:0 20px;color:#1a1a1a}
h1{font-size:28px;margin-bottom:4px} .meta{color:#666;font-size:14px}
.finding{border:1px solid #e2e2e2;border-radius:10px;padding:18px 20px;margin:20px 0}
.finding h2{font-size:19px;margin:0 0 4px} .conf{color:#666;font-size:13px;font-weight:400}
blockquote{margin:10px 0 4px;padding:10px 14px;background:#f7f7f5;border-left:3px solid #c9c9c4;font-family:ui-monospace,monospace;font-size:14px}
.id{font-family:ui-monospace,monospace;font-size:12px;color:#555}
.rejected{color:#8a1f11;background:#fff4f2;border:1px solid #f2d1cc;border-radius:10px;padding:14px 18px}
.summary{background:#f4f6f8;border-radius:10px;padding:14px 18px}
"""


def build_html(findings: list[dict], verification: Verification, meta: dict) -> str:
    valid = _valid_ids(verification)
    parts = [
        "<!doctype html><html lang='es'><head><meta charset='utf-8'>",
        "<title>Segundo Lector · Case file</title>",
        f"<style>{_CSS}</style></head><body>",
        "<h1>Segundo Lector · Case file</h1>",
        (
            f"<p class='meta'>Generado {datetime.now(UTC).isoformat()} · modelo "
            f"{html.escape(str(meta.get('model', '')))} · "
            f"costo ${meta.get('cost', 0):.4f} · {meta.get('seconds', 0)} s</p>"
        ),
        "<div class='summary'>",
        (
            f"<p><strong>{len(findings)}</strong> hallazgos · "
            f"<strong>{verification.valid}/{verification.total}</strong> citas verificadas · "
            f"exactitud <strong>{verification.accuracy:.0%}</strong></p>"
        ),
        "</div>",
    ]
    for finding_index, finding in enumerate(findings):
        parts.append("<div class='finding'>")
        parts.append(
            f"<h2>{html.escape(finding['strategy'])} "
            f"<span class='conf'>confianza {finding['confidence']:.2f}</span></h2>"
        )
        shown = 0
        for evidence_index, evidence in enumerate(finding.get("evidence", [])):
            if (finding_index, evidence_index) not in valid:
                continue
            shown += 1
            parts.append(f"<p class='id'>{html.escape(evidence['message_id'])}</p>")
            parts.append(f"<blockquote>{html.escape(redact(evidence['quote']))}</blockquote>")
            parts.append(f"<p>{html.escape(redact(evidence.get('why', '')))}</p>")
        if not shown:
            parts.append("<p><em>Sin evidencia verificada.</em></p>")
        parts.append("</div>")
    if verification.invalid:
        parts.append("<div class='rejected'><h2>Descartado (cita no verificada)</h2><ul>")
        for check in verification.invalid:
            parts.append(
                f"<li>hallazgo {check.finding_index}, cita {check.evidence_index}: "
                f"{html.escape(check.message_id)} · {html.escape(check.reason)}</li>"
            )
        parts.append("</ul></div>")
    parts.append(
        "<p class='meta'>Fuentes públicas. Datos personales redactados. "
        "Cada cita válida resuelve contra el mensaje original.</p>"
    )
    parts.append("</body></html>")
    return "\n".join(parts)
