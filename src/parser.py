from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Callable
from decimal import Decimal
from pathlib import Path
from typing import Any

import pdfplumber

CHUNK_SIZE = 65_536


class ParseFailureError(Exception):
    """Raised when a document is unreadable, malformed, or lacks extractable text."""


def compute_file_sha256(file_path: Path) -> str:
    """Computes binary SHA-256 digest consistently across Windows and Linux."""
    digest = hashlib.sha256()
    with file_path.open("rb") as handle:
        while chunk := handle.read(CHUNK_SIZE):
            digest.update(chunk)
    return digest.hexdigest()


def _clean_money_token(raw: str) -> str:
    return re.sub(r"(?i)\bTHB\b|[฿,\s]", "", raw).strip()


_PDF_PATTERNS: list[tuple[str, re.Pattern[str], bool]] = [
    ("invoice_number", re.compile(r"Invoice Number:\s*([^\s]+)", re.IGNORECASE), False),
    ("vendor_id", re.compile(r"Vendor ID:\s*([^\s]+)", re.IGNORECASE), False),
    ("invoice_date", re.compile(r"Invoice Date:\s*([^\s]+)", re.IGNORECASE), False),
    ("due_date", re.compile(r"Due Date:\s*([^\s]+)", re.IGNORECASE), False),
    ("currency", re.compile(r"Currency:\s*([A-Za-z]{3})\b", re.IGNORECASE), False),
    ("subtotal", re.compile(r"Subtotal:\s*([^\r\n]+)", re.IGNORECASE), True),
    ("vat_rate", re.compile(r"VAT Rate:\s*([^\r\n]+)", re.IGNORECASE), True),
    ("vat_amount", re.compile(r"VAT Amount:\s*([^\r\n]+)", re.IGNORECASE), True),
    ("total_amount", re.compile(r"Total Amount:\s*([^\r\n]+)", re.IGNORECASE), True),
]


def parse_pdf(file_path: Path) -> dict[str, Any]:
    """Extracts structured invoice fields from native text-layer PDFs via pdfplumber."""
    try:
        with pdfplumber.open(file_path) as pdf:
            if not pdf.pages:
                raise ParseFailureError("PDF document contains zero pages")
            text = "\n".join(page.extract_text() or "" for page in pdf.pages).strip()
    except ParseFailureError:
        raise
    except Exception as exc:
        raise ParseFailureError(f"Failed to read PDF structure: {exc}") from exc

    if not text:
        raise ParseFailureError(
            "PDF has no extractable text layer (scanned image requires OCR adapter)"
        )

    extracted: dict[str, Any] = {}
    for field_name, pattern, is_numeric in _PDF_PATTERNS:
        match = pattern.search(text)
        if match:
            val = match.group(1).strip()
            if is_numeric:
                val = _clean_money_token(val)
            if val:
                extracted[field_name] = val

    if not extracted:
        raise ParseFailureError("PDF text layer did not match any recognized invoice fields")

    return extracted


def parse_json(file_path: Path) -> dict[str, Any]:
    """Parses JSON invoice feeds with parse_float=Decimal to prevent float precision loss."""
    try:
        raw_text = file_path.read_text(encoding="utf-8")
    except UnicodeDecodeError as exc:
        raise ParseFailureError(f"Invalid UTF-8 encoding in JSON file: {exc}") from exc

    try:
        parsed = json.loads(raw_text, parse_float=Decimal)
    except json.JSONDecodeError as exc:
        raise ParseFailureError(
            f"Malformed JSON syntax at line {exc.lineno}, column {exc.colno}: {exc.msg}"
        ) from exc

    if not isinstance(parsed, dict):
        raise ParseFailureError(f"Expected top-level JSON object, got {type(parsed).__name__}")

    return parsed


# Extension dispatch table (future OCR/XML adapters register here without touching validator/DB)
PARSERS: dict[str, Callable[[Path], dict[str, Any]]] = {
    ".pdf": parse_pdf,
    ".json": parse_json,
}


def parse_document(file_path: Path) -> dict[str, Any]:
    ext = file_path.suffix.lower()
    parser_fn = PARSERS.get(ext)
    if parser_fn is None:
        raise ParseFailureError(f"No parser registered for extension '{ext}'")
    return parser_fn(file_path)
