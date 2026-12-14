
from segundo_lector.gold import GoldEntry, GoldMessage, load_gold, verify_gold
from segundo_lector.ingest import Email


def make_email(message_id: str, body: str) -> Email:
    return Email(message_id=message_id, custodian="jdoe", subject="s", body=body, sender="a@example.com")


def test_verify_gold_passes_real_and_flags_bad(tmp_path):
    ferc = tmp_path / "ferc"
    ferc.mkdir()
    (ferc / "part.txt").write_text("The strategy known as load shift involves\ncreating congestion.")
    entries = [
        GoldEntry(name="ok", ferc_file="part.txt", ferc_quote="load shift involves creating congestion",
                  messages=[GoldMessage("msg-1", "deliberately creating congestion")]),
        GoldEntry(name="bad-quote", ferc_file="part.txt", ferc_quote="this text is not in the report"),
        GoldEntry(name="bad-message", ferc_file="", messages=[GoldMessage("msg-2", "anything")]),
    ]
    result = verify_gold(entries, [make_email("msg-1", "We were deliberately creating congestion.")], ferc)
    assert "ok: FERC quote" in result["passed"]
    assert "ok: msg-1" in result["passed"]
    assert any("bad-quote" in failure for failure in result["failed"])
    assert any("msg-2" in failure for failure in result["failed"])


def test_load_gold_reads_yaml(tmp_path):
    path = tmp_path / "gold.yaml"
    path.write_text(
        "strategies:\n"
        "  - name: load shift\n"
        "    ferc_file: part.txt\n"
        "    ferc_quote: q\n"
        "    messages:\n"
        "      - message_id: msg-1\n"
        "        quote: c\n"
    )
    entries = load_gold(path)
    assert entries[0].name == "load shift"
    assert entries[0].messages[0].message_id == "msg-1"
