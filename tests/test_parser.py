from __future__ import annotations

from decimal import Decimal
from pathlib import Path

import pytest

from src.generate_docs import render_invoice_json, render_invoice_pdf
from src.parser import ParseFailureError, compute_file_sha256, parse_json, parse_pdf
from src.validator import validate_invoice_payload


def test_sha256_determinism_and_tamper_detection(tmp_path: Path) -> None:
    f1 = tmp_path / "a.bin"
    f2 = tmp_path / "b.bin"
    f1.write_bytes(b"INVOICE-DATA-" * 6000)
    f2.write_bytes(b"INVOICE-DATA-" * 6000 + b"!")

    assert len(compute_file_sha256(f1)) == 64
    assert compute_file_sha256(f1) != compute_file_sha256(f2)


def test_pdf_roundtrip_extraction_and_validation(tmp_path: Path) -> None:
    payload = {
        "invoice_number": "INV-2026-7777",
        "po_number": "PO-2026-8888",
        "vendor_id": "V001",
        "vendor_name": "Siam Industrial Packaging Co., Ltd.",
        "vendor_tax_id": "0105560012341",
        "vendor_address": "128/45 Rama III Rd., Bangkok 10120",
        "bank_info": "Kasikornbank PCL | Acc: 012-3-45678-9",
        "invoice_date": "2026-03-10",
        "due_date": "2026-04-09",
        "payment_terms": "Net 30 Days",
        "currency": "THB",
        "line_items": [
            {
                "description": "Corrugated Cartons",
                "qty": 10,
                "unit": "Box",
                "unit_price": "1234.56",
                "line_total": "12345.60",
            }
        ],
        "vat_rate": "0.0700",
        "subtotal": "12345.60",
        "vat_amount": "864.19",
        "total_amount": "13209.79",
    }
    pdf_path = tmp_path / "b2b_invoice.pdf"
    render_invoice_pdf(pdf_path, payload)

    extracted = parse_pdf(pdf_path)
    outcome = validate_invoice_payload(extracted, {"V001"}, set())

    assert outcome.is_valid
    assert outcome.clean_invoice is not None
    assert outcome.clean_invoice.subtotal == Decimal("12345.60")
    assert outcome.clean_invoice.vat_amount == Decimal("864.19")
    assert outcome.clean_invoice.total_amount == Decimal("13209.79")


def test_json_parser_uses_decimal_for_numeric_floats(tmp_path: Path) -> None:
    raw_json = tmp_path / "numeric_float.json"
    raw_json.write_text('{"invoice_number": "INV-1", "total_amount": 10700.10}\n', encoding="utf-8")
    parsed = parse_json(raw_json)
    assert isinstance(parsed["total_amount"], Decimal)
    assert parsed["total_amount"] == Decimal("10700.10")


def test_malformed_pdf_and_json_raise_parse_failure(tmp_path: Path) -> None:
    bad_pdf = tmp_path / "corrupt.pdf"
    bad_pdf.write_bytes(b"%PDF-1.4 BROKEN")
    with pytest.raises(ParseFailureError):
        parse_pdf(bad_pdf)

    bad_json = tmp_path / "broken.json"
    bad_json.write_text('{"invoice_number": ', encoding="utf-8")
    with pytest.raises(ParseFailureError):
        parse_json(bad_json)

    good_json = tmp_path / "good.json"
    render_invoice_json(good_json, {"invoice_number": "INV-2", "total_amount": "107.00"})
    assert parse_json(good_json)["invoice_number"] == "INV-2"
