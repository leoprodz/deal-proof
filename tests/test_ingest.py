from pathlib import Path

from segundo_lector.ingest import ingest_maildir, parse_message, read_jsonl, stable_id, write_jsonl


def raw_email(sender: str, subject: str, body: str, date: str = "Mon, 14 May 2001 10:00:00 -0700") -> bytes:
    return (
        f"From: {sender}\r\nTo: someone@example.com\r\nDate: {date}\r\n"
        f"Subject: {subject}\r\nContent-Type: text/plain; charset=utf-8\r\n\r\n{body}\r\n"
    ).encode()


def make_maildir(root: Path) -> Path:
    maildir = root / "maildir"
    for custodian, folder, filename, payload in [
        ("jdoe", "inbox", "1.", raw_email("a@example.com", "Hello", "first body")),
        ("jdoe", "sent", "2.", raw_email("a@example.com", "Hello", "first body")),
        ("jdoe", "inbox", "3.", raw_email("b@example.com", "Second", "another body")),
        ("smith", "inbox", "4.", raw_email("c@example.com", "Empty", "")),
    ]:
        path = maildir / custodian / folder / filename
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(payload)
    return maildir


def test_stable_id_ignores_file_order():
    assert stable_id("a", "d", "s", "b") == stable_id("a", "d", "s", "b")
    assert stable_id("a", "d", "s", "b") != stable_id("a", "d", "s", "c")


def test_ingest_dedupes_and_merges_folders(tmp_path):
    result = ingest_maildir(make_maildir(tmp_path))
    assert result["files"] == 4
    assert result["messages"] and len(result["messages"]) == 2
    first = next(record for record in result["messages"].values() if record.subject == "Hello")
    assert first.folders == ["inbox", "sent"]
    assert all(record.custodian == "jdoe" for record in result["messages"].values())


def test_parse_message_keeps_provenance():
    path = Path("/tmp/x/maildir/jdoe/inbox/1.")
    email = parse_message(raw_email("a@example.com", "Hi", "body text"), "jdoe", "inbox", path)
    assert email is not None
    assert email.message_id.startswith("msg-")
    assert email.date_iso == "2001-05-14"
    assert email.source_path == str(path)
    assert email.body_line_start == 7


def test_jsonl_roundtrip(tmp_path):
    records = ingest_maildir(make_maildir(tmp_path))["messages"]
    out = tmp_path / "emails.jsonl"
    assert write_jsonl(records, out) == 2
    assert {email.message_id for email in read_jsonl(out)} == set(records)
