from rpg_backend.parsers.ocr_fallback_qwen import (
    _extract_json_payload,
    _normalize_amount,
    provider_enabled,
    should_attempt_fallback,
)


def test_provider_enabled_toggle(monkeypatch):
    monkeypatch.setenv("OCR_FALLBACK_PROVIDER", "qwen_vl")
    assert provider_enabled() is True
    monkeypatch.setenv("OCR_FALLBACK_PROVIDER", "none")
    assert provider_enabled() is False


def test_should_attempt_fallback_when_amount_missing(monkeypatch):
    monkeypatch.setenv("OCR_FALLBACK_THRESHOLD", "2")
    assert should_attempt_fallback(quality_score=5, amount_text=None, date_text="2025-03-14")


def test_should_attempt_fallback_when_quality_low(monkeypatch):
    monkeypatch.setenv("OCR_FALLBACK_THRESHOLD", "2")
    assert should_attempt_fallback(quality_score=1, amount_text="10.00", date_text="2025-03-14")
    assert not should_attempt_fallback(quality_score=5, amount_text="10.00", date_text="2025-03-14")


def test_extract_json_payload_accepts_plain_or_wrapped_json():
    assert _extract_json_payload('{"total":"12.34"}') == {"total": "12.34"}
    assert _extract_json_payload("Here:\n{\"total\":\"12.34\"}\nThanks") == {"total": "12.34"}
    assert _extract_json_payload("not json") is None


def test_normalize_amount():
    assert _normalize_amount("$12.30") == "12.30"
    assert _normalize_amount("abc") is None
    assert _normalize_amount(None) is None
