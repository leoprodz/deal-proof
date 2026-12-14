from segundo_lector.ingest import Email
from segundo_lector.scope import Scope, build_bundle, select


def email(idx: int, custodian: str = "jdoe", date: str = "2001-05-14", subject: str = "", body: str = "") -> Email:
    return Email(
        message_id=f"msg-{idx:04d}",
        custodian=custodian,
        date_iso=date,
        subject=subject,
        body=body or f"body number {idx}",
        sender="a@example.com",
        source_path=f"/maildir/jdoe/inbox/{idx}.",
    )


def test_scope_filters_by_custodian_date_and_keyword():
    emails = [email(1), email(2, custodian="smith"), email(3, date="2002-01-01"), email(4, subject="Gas swap")]
    scope = Scope(name="t", custodians=("jdoe",), date_from="2001-01-01", date_to="2001-12-31", keywords=("gas",))
    assert [item.message_id for item in select(emails, scope)] == ["msg-0004"]


def test_bundle_is_deterministic_and_capped():
    emails = [email(i) for i in range(20)]
    bundle_a, manifest_a = build_bundle(emails, cap=120)
    bundle_b, manifest_b = build_bundle(list(reversed(emails)), cap=120)
    assert bundle_a == bundle_b
    assert manifest_a["sha256"] == manifest_b["sha256"]
    assert manifest_a["total_tokens"] <= 120
    assert manifest_a["messages_dropped"] > 0
    assert "--- MSG msg-" in bundle_a
    assert all(source["source_path"] for source in manifest_a["sources"])


def test_keyword_priority_keeps_relevant_messages():
    emails = [email(1, body="noise " * 20), email(2, body="swap deal " * 3)]
    bundle, manifest = build_bundle(emails, cap=25, keywords=("swap",))
    assert "msg-0002" in bundle
    assert manifest["messages_included"] == 1
