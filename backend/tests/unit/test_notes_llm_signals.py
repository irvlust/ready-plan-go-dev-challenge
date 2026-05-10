from rpg_backend.pipeline import classifier


def test_llm_note_signals_filtered_by_confidence_and_entity(monkeypatch):
    note_records = [
        {
            "record_id": "notes:line:1",
            "raw_description": "charge was personal",
            "metadata": {"line_number": 1, "tag": "bullet"},
        }
    ]
    statement_entities = ["PETCO #4521"]
    invoice_entities = []

    monkeypatch.setenv("NOTES_LLM_MIN_CONFIDENCE", "0.8")
    monkeypatch.setattr(
        classifier,
        "_call_ollama_note_signals",
        lambda _n, _s, _i: [
            {
                "signal_type": "expense_exception",
                "line_number": 1,
                "entity_text": "PETCO",
                "entity_type": "merchant",
                "status": "personal",
                "confidence": 0.95,
            },
            {
                "signal_type": "expense_exception",
                "line_number": 1,
                "entity_text": "UNKNOWN",
                "entity_type": "merchant",
                "status": "personal",
                "confidence": 0.95,
            },
            {
                "signal_type": "expense_exception",
                "line_number": 1,
                "entity_text": "PETCO",
                "entity_type": "merchant",
                "status": "personal",
                "confidence": 0.5,
            },
        ],
    )

    signals = classifier._extract_note_signals_llm(note_records, statement_entities, invoice_entities)
    assert len(signals) == 1
    assert signals[0].signal_type == "expense_exception"
    assert signals[0].merchant == "PETCO #4521"


def test_extract_notes_hints_merges_rule_and_llm_without_duplicates(monkeypatch):
    notes = [
        {
            "record_id": "notes:line:1",
            "raw_description": "- netflix is on this card, personal",
            "metadata": {"line_number": 1, "tag": "bullet"},
        }
    ]
    statement = [{"raw_description": "NETFLIX.COM"}]

    monkeypatch.setenv("NOTES_LLM_PROVIDER", "ollama")
    monkeypatch.setattr(classifier, "_call_ollama_note_signals", lambda _n, _s, _i: [])

    hints = classifier.extract_notes_hints(notes, statement_records=statement, invoice_records=[])
    personal_signals = [s for s in hints.note_signals if s.signal_type == "expense_exception"]
    assert len(personal_signals) == 1


def test_llm_line_number_mismatch_recovers_by_entity_text(monkeypatch):
    notes = [
        {
            "record_id": "notes:line:9",
            "raw_description": "- the petco charge was dog food for baxter lol, used business card by accident",
            "metadata": {"line_number": 9, "tag": "bullet"},
        },
    ]
    statement_entities = ["PETCO #4521"]
    invoice_entities = []

    monkeypatch.setenv("NOTES_LLM_MIN_CONFIDENCE", "0.8")
    monkeypatch.setattr(
        classifier,
        "_call_ollama_note_signals",
        lambda _n, _s, _i: [
            {
                "signal_type": "expense_exception",
                "line_number": 8,  # off-by-one from model
                "entity_text": "petco",
                "entity_type": "merchant",
                "status": "personal",
                "confidence": 0.95,
            }
        ],
    )

    signals = classifier._extract_note_signals_llm(notes, statement_entities, invoice_entities)
    assert len(signals) == 1
    assert signals[0].merchant == "PETCO #4521"


def test_llm_missing_netflix_is_not_recovered_by_rules(monkeypatch):
    notes = [
        {
            "record_id": "notes:line:9",
            "raw_description": "- the petco charge was dog food for baxter lol, used business card by accident",
            "metadata": {"line_number": 9, "tag": "bullet"},
        },
        {
            "record_id": "notes:line:10",
            "raw_description": "- netflix is also on this card.. need to move that to my personal one",
            "metadata": {"line_number": 10, "tag": "bullet"},
        },
    ]
    statement_entities = ["PETCO #4521", "NETFLIX.COM"]
    invoice_entities = []

    monkeypatch.setenv("NOTES_LLM_MIN_CONFIDENCE", "0.8")
    monkeypatch.setattr(
        classifier,
        "_call_ollama_note_signals",
        lambda _n, _s, _i: [
            {
                "signal_type": "expense_exception",
                "line_number": 8,  # wrong line; should map to petco via fallback
                "entity_text": "petco",
                "entity_type": "merchant",
                "status": "personal",
                "confidence": 0.95,
            }
            # netflix intentionally missing from LLM output
        ],
    )

    signals = classifier._extract_note_signals_llm(notes, statement_entities, invoice_entities)
    merchants = {s.merchant for s in signals}
    assert "PETCO #4521" in merchants
    assert "NETFLIX.COM" not in merchants


def test_llm_expense_exception_requires_personal_status(monkeypatch):
    notes = [
        {
            "record_id": "notes:line:5",
            "raw_description": "[done] adobe plan downgraded feb 14, refund came through (~$40)",
            "metadata": {"line_number": 5, "tag": "done"},
        }
    ]
    statement_entities = ["ADOBE *CREATIVE CL"]
    invoice_entities = []

    monkeypatch.setenv("NOTES_LLM_MIN_CONFIDENCE", "0.8")
    monkeypatch.setattr(
        classifier,
        "_call_ollama_note_signals",
        lambda _n, _s, _i: [
            {
                "signal_type": "expense_exception",
                "line_number": 5,
                "entity_text": "adobe",
                "entity_type": "merchant",
                "status": None,
                "confidence": 0.95,
            }
        ],
    )

    signals = classifier._extract_note_signals_llm(notes, statement_entities, invoice_entities)
    assert signals == []
