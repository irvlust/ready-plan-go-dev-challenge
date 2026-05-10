from __future__ import annotations

import re
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageEnhance, ImageOps

from rpg_backend.models.core import SourceType
from rpg_backend.models.raw import RawParsedRecord
from rpg_backend.parsers.ocr_fallback_qwen import extract_with_qwen, provider_enabled, should_attempt_fallback

SUPPORTED_EXTENSIONS = {".png", ".jpg", ".jpeg"}


@dataclass(frozen=True, slots=True)
class OcrTextResult:
    text: str | None
    engine: str
    ok: bool
    error: str | None = None


class OcrEngine:
    def extract_text(self, path: Path) -> OcrTextResult:
        raise NotImplementedError


class TesseractOcrEngine(OcrEngine):
    def extract_text(self, path: Path) -> OcrTextResult:
        try:
            completed = subprocess.run(
                ["tesseract", str(path), "stdout"],
                check=False,
                capture_output=True,
                text=True,
            )
        except FileNotFoundError:
            return OcrTextResult(text=None, engine="tesseract", ok=False, error="tesseract_not_installed")

        if completed.returncode != 0:
            return OcrTextResult(
                text=None,
                engine="tesseract",
                ok=False,
                error=(completed.stderr or "ocr_failed").strip(),
            )

        return OcrTextResult(text=completed.stdout, engine="tesseract", ok=True)


def _extract_amount_from_text(text: str) -> str | None:
    total_match = re.search(
        r"^\s*[*\s]*TOTAL\b\s*[:]?\s*\$?\s*(-?\d+\.\d{2})",
        text,
        flags=re.IGNORECASE | re.MULTILINE,
    )
    if total_match:
        return total_match.group(1)

    any_amounts = re.findall(r"-?\$\s*\d+\.\d{2}", text)
    if any_amounts:
        return any_amounts[-1].replace("$", "").strip()

    return None


def _extract_date_from_text(text: str) -> str | None:
    for pattern in [r"\b\d{4}[-/]\d{2}[-/]\d{2}\b", r"\b\d{2}[-/]\d{2}[-/]\d{4}\b"]:
        match = re.search(pattern, text)
        if match:
            return match.group(0)
    return None


def _text_quality_score(text: str) -> int:
    stripped = text.strip()
    if not stripped:
        return 0

    score = 0
    tokens = stripped.split()
    if len(tokens) >= 5:
        score += 1
    if re.search(r"\$\s*\d+\.\d{2}", text):
        score += 2
    if re.search(r"\bTOTAL\b", text, flags=re.IGNORECASE):
        score += 2
    if _extract_date_from_text(text):
        score += 1
    return score


def _needs_retry(text: str, first_line: str, amount_text: str | None, date_text: str | None, file_stem: str) -> bool:
    if _text_quality_score(text) < 3:
        return True
    if amount_text is None:
        return True
    if date_text is None and amount_text is None:
        return True
    # If OCR returns filename fallback only, retry with heavy preprocessing.
    if first_line.lower() == file_stem.lower():
        return True
    return False


def _light_preprocess(image: Image.Image) -> Image.Image:
    # Light pass: EXIF-orientation fix, grayscale, mild contrast.
    img = ImageOps.exif_transpose(image)
    img = ImageOps.grayscale(img)
    img = ImageEnhance.Contrast(img).enhance(1.3)
    return img


def _heavy_preprocess_variants(image: Image.Image) -> list[Image.Image]:
    # Heavy pass: multiple rotations + stronger contrast + binarization.
    base = ImageOps.exif_transpose(image)
    variants: list[Image.Image] = []
    for angle in (0, 90, 180, 270):
        rotated = base.rotate(angle, expand=True)
        gray = ImageOps.grayscale(rotated)
        contrast = ImageEnhance.Contrast(gray).enhance(2.0)
        bw = contrast.point(lambda p: 255 if p > 165 else 0)
        variants.append(bw)
    return variants


def _ocr_image_with_engine(img: Image.Image, engine: OcrEngine) -> OcrTextResult:
    with tempfile.NamedTemporaryFile(suffix=".png") as tmp:
        img.save(tmp.name, format="PNG")
        return engine.extract_text(Path(tmp.name))


def _best_heavy_ocr(base_image: Image.Image, engine: OcrEngine) -> tuple[OcrTextResult, str]:
    best_result = OcrTextResult(text=None, engine="tesseract", ok=False, error="no_variant")
    best_label = "heavy:none"
    best_score = -1

    for idx, variant in enumerate(_heavy_preprocess_variants(base_image), start=1):
        result = _ocr_image_with_engine(variant, engine)
        text = result.text or ""
        score = _text_quality_score(text)
        if score > best_score:
            best_score = score
            best_result = result
            best_label = f"heavy:variant_{idx}"

    return best_result, best_label


def parse_receipts_with_ocr(receipts_dir: Path, ocr_engine: OcrEngine | None = None) -> list[RawParsedRecord]:
    engine = ocr_engine or TesseractOcrEngine()
    records: list[RawParsedRecord] = []

    for path in sorted(receipts_dir.iterdir()):
        if path.suffix.lower() not in SUPPORTED_EXTENSIONS:
            continue

        with Image.open(path) as src_img:
            light_img = _light_preprocess(src_img)
            ocr_result = _ocr_image_with_engine(light_img, engine)
            pass_used = "light"

            text = ocr_result.text or ""
            first_line = next((ln.strip() for ln in text.splitlines() if ln.strip()), path.stem)
            amount_text = _extract_amount_from_text(text)
            date_text = _extract_date_from_text(text)

            if _needs_retry(text, first_line, amount_text, date_text, path.stem):
                heavy_result, heavy_label = _best_heavy_ocr(src_img, engine)
                heavy_text = heavy_result.text or ""
                heavy_first = next((ln.strip() for ln in heavy_text.splitlines() if ln.strip()), path.stem)
                heavy_amount = _extract_amount_from_text(heavy_text)
                heavy_date = _extract_date_from_text(heavy_text)

                if _text_quality_score(heavy_text) >= _text_quality_score(text):
                    ocr_result = heavy_result
                    text = heavy_text
                    first_line = heavy_first
                    amount_text = heavy_amount
                    date_text = heavy_date
                    pass_used = heavy_label

        fallback_attempted = False
        fallback_ok = False
        fallback_error = None
        fallback_provider = None
        fallback_confidence = None
        fallback_raw_amount_text = None
        fallback_raw_date_text = None
        fallback_raw_description = None
        fallback_raw_text = None

        if provider_enabled() and should_attempt_fallback(
            quality_score=_text_quality_score(text),
            amount_text=amount_text,
            date_text=date_text,
        ):
            fallback_attempted = True
            fallback_provider = "qwen_vl"
            fallback = extract_with_qwen(path)
            fallback_ok = fallback.ok
            fallback_error = fallback.error
            fallback_confidence = fallback.confidence
            fallback_raw_amount_text = fallback.amount_text
            fallback_raw_date_text = fallback.date_text
            fallback_raw_description = fallback.description
            fallback_raw_text = fallback.raw_text

            if fallback.ok:
                if amount_text is None and fallback.amount_text is not None:
                    amount_text = fallback.amount_text
                if date_text is None and fallback.date_text is not None:
                    date_text = fallback.date_text
                if date_text is None and fallback.raw_text:
                    date_text = _extract_date_from_text(fallback.raw_text)
                if first_line.lower() == path.stem.lower() and fallback.description:
                    first_line = fallback.description
                elif len(first_line.strip()) <= 3 and fallback.description:
                    first_line = fallback.description
                if fallback.raw_text and (not text.strip() or _text_quality_score(text) <= fallback.quality_score):
                    text = fallback.raw_text

        records.append(
            RawParsedRecord(
                record_id=f"receipt:{path.name}",
                source_type=SourceType.RECEIPT_IMAGE,
                source_file=str(path),
                raw_date_text=date_text,
                raw_description=first_line,
                raw_amount_text=amount_text,
                raw_currency="CAD" if amount_text else None,
                raw_text=text if text else None,
                metadata={
                    "ocr_engine": ocr_result.engine,
                    "ocr_ok": ocr_result.ok,
                    "ocr_error": ocr_result.error,
                    "ocr_pass": pass_used,
                    "ocr_quality_score": _text_quality_score(text),
                    "fallback_attempted": fallback_attempted,
                    "fallback_provider": fallback_provider,
                    "fallback_ok": fallback_ok,
                    "fallback_error": fallback_error,
                    "fallback_confidence": fallback_confidence,
                    "fallback_raw_amount_text": fallback_raw_amount_text,
                    "fallback_raw_date_text": fallback_raw_date_text,
                    "fallback_raw_description": fallback_raw_description,
                    "fallback_raw_text": fallback_raw_text,
                    "raw_date_text": date_text,
                    "raw_amount_text": amount_text,
                    "raw_description": first_line,
                },
            )
        )

    return records
