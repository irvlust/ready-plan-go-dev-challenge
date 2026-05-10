from __future__ import annotations

import base64
import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.error import URLError
from urllib.request import Request, urlopen


@dataclass(frozen=True, slots=True)
class QwenFallbackResult:
    ok: bool
    amount_text: str | None
    date_text: str | None
    description: str | None
    raw_text: str | None
    confidence: float | None
    quality_score: int
    error: str | None = None


def provider_enabled() -> bool:
    return os.getenv("OCR_FALLBACK_PROVIDER", "none").strip().lower() == "qwen_vl"


def should_attempt_fallback(*, quality_score: int, amount_text: str | None, date_text: str | None) -> bool:
    threshold = int(os.getenv("OCR_FALLBACK_THRESHOLD", "2"))
    if amount_text is None:
        return True
    if quality_score <= threshold:
        return True
    return date_text is None and amount_text is None


def _normalize_amount(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip().replace("$", "")
    if not text:
        return None
    allowed = set("0123456789.-")
    if any(ch not in allowed for ch in text):
        return None
    try:
        amount = float(text)
    except ValueError:
        return None
    return f"{amount:.2f}"


def _normalize_date(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _safe_float(value: Any) -> float | None:
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return None
    if parsed < 0:
        return 0.0
    if parsed > 1:
        return 1.0
    return parsed


def _score_result(*, amount_text: str | None, date_text: str | None, raw_text: str | None, confidence: float | None) -> int:
    score = 0
    if raw_text and raw_text.strip():
        score += 1
    if amount_text is not None:
        score += 2
    if date_text is not None:
        score += 1
    if confidence is not None and confidence >= 0.7:
        score += 1
    return score


def _extract_json_payload(model_text: str) -> dict[str, Any] | None:
    text = model_text.strip()
    if not text:
        return None
    try:
        parsed = json.loads(text)
        return parsed if isinstance(parsed, dict) else None
    except json.JSONDecodeError:
        pass

    start = text.find("{")
    end = text.rfind("}")
    if start == -1 or end == -1 or end <= start:
        return None
    try:
        parsed = json.loads(text[start : end + 1])
    except json.JSONDecodeError:
        return None
    return parsed if isinstance(parsed, dict) else None


def extract_with_qwen(image_path: Path) -> QwenFallbackResult:
    base_url = os.getenv("OLLAMA_BASE_URL", "http://127.0.0.1:11434").rstrip("/")
    model = os.getenv("OLLAMA_MODEL", "qwen2.5vl:3b")
    timeout_sec = float(os.getenv("OCR_FALLBACK_TIMEOUT_SEC", "30"))

    try:
        encoded_image = base64.b64encode(image_path.read_bytes()).decode("ascii")
    except OSError as exc:
        return QwenFallbackResult(
            ok=False,
            amount_text=None,
            date_text=None,
            description=None,
            raw_text=None,
            confidence=None,
            quality_score=0,
            error=f"read_error:{exc}",
        )

    prompt = (
        "You are extracting fields from a receipt image.\n"
        "Return JSON only with keys: raw_text, total, date, merchant, confidence.\n"
        "Rules: confidence is a float 0..1. If unknown, use null for that field.\n"
        "No markdown, no extra text."
    )
    body = {
        "model": model,
        "prompt": prompt,
        "images": [encoded_image],
        "stream": False,
        "options": {"temperature": 0},
    }

    request = Request(
        url=f"{base_url}/api/generate",
        data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )

    try:
        with urlopen(request, timeout=timeout_sec) as response:
            response_body = response.read().decode("utf-8")
    except URLError as exc:
        return QwenFallbackResult(
            ok=False,
            amount_text=None,
            date_text=None,
            description=None,
            raw_text=None,
            confidence=None,
            quality_score=0,
            error=f"network_error:{exc}",
        )

    try:
        parsed_response = json.loads(response_body)
    except json.JSONDecodeError:
        return QwenFallbackResult(
            ok=False,
            amount_text=None,
            date_text=None,
            description=None,
            raw_text=response_body,
            confidence=None,
            quality_score=0,
            error="bad_ollama_json",
        )

    model_text = parsed_response.get("response", "")
    payload = _extract_json_payload(model_text if isinstance(model_text, str) else "")
    if payload is None:
        return QwenFallbackResult(
            ok=False,
            amount_text=None,
            date_text=None,
            description=None,
            raw_text=model_text if isinstance(model_text, str) else None,
            confidence=None,
            quality_score=0,
            error="bad_model_json",
        )

    amount_text = _normalize_amount(payload.get("total"))
    date_text = _normalize_date(payload.get("date"))
    description = _normalize_date(payload.get("merchant"))
    raw_text = _normalize_date(payload.get("raw_text"))
    confidence = _safe_float(payload.get("confidence"))
    quality_score = _score_result(
        amount_text=amount_text,
        date_text=date_text,
        raw_text=raw_text,
        confidence=confidence,
    )
    ok = amount_text is not None

    return QwenFallbackResult(
        ok=ok,
        amount_text=amount_text,
        date_text=date_text,
        description=description,
        raw_text=raw_text,
        confidence=confidence,
        quality_score=quality_score,
        error=None if ok else "missing_total",
    )
