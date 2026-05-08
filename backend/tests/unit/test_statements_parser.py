from pathlib import Path

from rpg_backend.parsers import statements


def test_parse_card_statement_extracts_and_suffixes_duplicate_txn_ids(monkeypatch):
    fake_text = "\n".join(
        [
            "TXN-0215-001 Feb 15 SHOPIFY* 1234567 $39.00",
            "TXN-0215-001 Feb 15 SHOPIFY* 1234567 $39.00",
            "TXN-0214-001 Feb 14 ADOBE *CREATIVE CL -$40.00",
        ]
    )

    monkeypatch.setattr(statements, "_extract_text", lambda _path: fake_text)

    records = statements.parse_card_statement(Path("dummy.pdf"))

    assert len(records) == 3
    assert records[0].record_id == "statement:TXN-0215-001"
    assert records[1].record_id == "statement:TXN-0215-001:2"
    assert records[2].raw_amount_text == "-$40.00"
    assert records[1].metadata["txn_occurrence"] == 2
