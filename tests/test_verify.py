from segundo_lector.documents import Document
from segundo_lector.ingest import Email
from segundo_lector.redact import redact
from segundo_lector.verify import verify_findings


def make_email(message_id: str, body: str) -> Email:
    return Email(message_id=message_id, custodian="jdoe", subject="s", body=body, sender="a@example.com")


def finding(message_id: str, quote: str) -> dict:
    return {"strategy": "x", "confidence": 0.5,
            "evidence": [{"message_id": message_id, "quote": quote, "why": "w"}]}


def test_verify_accepts_real_and_rejects_fake():
    emails = {"msg-1": make_email("msg-1", "We deliberately created congestion.")}
    docs = {"doc-1": Document("doc-1", "report", "Load shift involves creating congestion.")}
    findings = [
        finding("msg-1", "deliberately created congestion"),
        finding("msg-1", "this quote is not there"),
        finding("doc-1", "involves creating congestion"),
        finding("msg-404", "anything"),
    ]
    verification = verify_findings(findings, emails, docs)
    assert verification.total == 4
    assert verification.valid == 2
    reasons = {check.message_id: check.reason for check in verification.invalid}
    assert reasons["msg-1"] == "quote not in source"
    assert reasons["msg-404"] == "unknown id"
    assert verification.accuracy == 0.5


def test_verify_with_no_citations_is_vacuously_accurate():
    assert verify_findings([{"strategy": "x", "evidence": []}], {}).accuracy == 1.0


def test_redact_removes_pii():
    text = "SSN 123-45-6789, call (713) 555-0199, card 4111 1111 1111 1111."
    cleaned = redact(text)
    assert "123-45-6789" not in cleaned
    assert "555-0199" not in cleaned
    assert "4111 1111 1111 1111" not in cleaned
    assert cleaned.count("[REDACTED-") == 3


def test_redact_keeps_normal_numbers():
    text = "In 2001 Enron lost $1.2 billion on 3,000 MW."
    assert redact(text) == text


def test_twenty_real_citations_all_accepted_and_twenty_fakes_all_rejected():
    emails, findings = {}, []
    for i in range(20):
        message_id = f"msg-{i:03d}"
        emails[message_id] = make_email(message_id, f"Record {i}: congestion payment of {i} dollars was deliberate.")
        findings.append(finding(message_id, f"congestion payment of {i} dollars was deliberate"))
        findings.append(finding(message_id, f"congestion payment of {i} dollars was accidental"))
    verification = verify_findings(findings, emails)
    assert verification.total == 40
    assert verification.valid == 20
    assert len(verification.invalid) == 20
    assert all(check.reason == "quote not in source" for check in verification.invalid)
