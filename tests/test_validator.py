from __future__ import annotations

from decimal import Decimal
from typing import Any

from src.schemas import ErrorCode
from src.validator import validate_invoice_payload

ACTIVE_VENDORS = {"V001", "V002"}


def _base_payload() -> dict[str, Any]:
    return {
        "invoice_number": "INV-2026-0100",
        "vendor_id": "V001",
        "invoice_date": "2026-03-01",
        "due_date": "2026-03-31",
        "currency": "THB",
        "vat_rate": "0.0700",
        "subtotal": "10000.00",
        "vat_amount": "700.00",
        "total_amount": "10700.00",
    }


def test_valid_invoice_and_rounding_tolerance_boundary() -> None:
    payload = _base_payload()
    payload["vat_amount"] = "700.02"
    payload["total_amount"] = "10700.02"

    outcome = validate_invoice_payload(
        payload, ACTIVE_VENDORS, set(), rounding_tolerance=Decimal("0.02")
    )
    assert outcome.is_valid
    assert outcome.clean_invoice is not None
    assert outcome.clean_invoice.total_amount == Decimal("10700.02")

    payload["vat_amount"] = "700.03"
    payload["total_amount"] = "10700.08"
    failed = validate_invoice_payload(
        payload, ACTIVE_VENDORS, set(), rounding_tolerance=Decimal("0.02")
    )
    codes = {i.error_code for i in failed.issues}
    assert codes == {ErrorCode.VAT_CALC_MISMATCH, ErrorCode.TOTAL_MISMATCH}


def test_missing_required_fields() -> None:
    payload = _base_payload()
    del payload["invoice_number"]
    payload["total_amount"] = ""

    outcome = validate_invoice_payload(payload, ACTIVE_VENDORS, set())
    assert ErrorCode.MISSING_REQUIRED_FIELD in {i.error_code for i in outcome.issues}


def test_date_format_and_chronology() -> None:
    p1 = _base_payload()
    p1["invoice_date"] = "2026-03-20"
    p1["due_date"] = "2026-03-01"
    assert [i.error_code for i in validate_invoice_payload(p1, ACTIVE_VENDORS, set()).issues] == [
        ErrorCode.INVALID_DATE_LOGIC
    ]

    p2 = _base_payload()
    p2["invoice_date"] = "2026-02-30"
    assert [i.error_code for i in validate_invoice_payload(p2, ACTIVE_VENDORS, set()).issues] == [
        ErrorCode.INVALID_DATE_LOGIC
    ]


def test_unknown_vendor_logical_duplicate_and_negative_amount() -> None:
    p_vendor = _base_payload()
    p_vendor["vendor_id"] = "V006"
    assert [
        i.error_code for i in validate_invoice_payload(p_vendor, ACTIVE_VENDORS, set()).issues
    ] == [ErrorCode.UNKNOWN_VENDOR]

    p_dup = _base_payload()
    assert [
        i.error_code
        for i in validate_invoice_payload(p_dup, ACTIVE_VENDORS, {("V001", "INV-2026-0100")}).issues
    ] == [ErrorCode.DUPLICATE_INVOICE_ID]

    p_neg = _base_payload()
    p_neg["subtotal"] = "-1000.00"
    p_neg["vat_amount"] = "-70.00"
    p_neg["total_amount"] = "-1070.00"
    out_neg = validate_invoice_payload(p_neg, ACTIVE_VENDORS, set())
    assert [i.error_code for i in out_neg.issues] == [ErrorCode.NEGATIVE_AMOUNT]
    assert out_neg.reported_total == Decimal("-1070.00")


def test_multi_error_collection_in_single_pass() -> None:
    compound = {
        "invoice_number": "INV-2026-9999",
        "vendor_id": "V999",
        "invoice_date": "2026-03-28",
        "due_date": "2026-03-01",
        "currency": "THB",
        "vat_rate": "0.0700",
        "subtotal": "40000.00",
        "vat_amount": "4000.00",
        "total_amount": "49999.00",
    }
    outcome = validate_invoice_payload(compound, ACTIVE_VENDORS, set())
    assert {i.error_code for i in outcome.issues} == {
        ErrorCode.UNKNOWN_VENDOR,
        ErrorCode.INVALID_DATE_LOGIC,
        ErrorCode.VAT_CALC_MISMATCH,
        ErrorCode.TOTAL_MISMATCH,
    }
    assert outcome.reported_total == Decimal("49999.00")


def test_numeric_14_2_overflow_is_quarantined_without_db_crash() -> None:
    payload = _base_payload()
    payload["total_amount"] = "999999999999999.99"
    outcome = validate_invoice_payload(payload, ACTIVE_VENDORS, set())
    assert not outcome.is_valid
    assert ErrorCode.PARSE_ERROR in {i.error_code for i in outcome.issues}
    assert outcome.reported_total is None
