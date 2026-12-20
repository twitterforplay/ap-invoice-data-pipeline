from __future__ import annotations

import re
from datetime import date
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any

from src.schemas import (
    TWO_PLACES,
    CleanInvoice,
    ErrorCode,
    ValidationIssue,
    ValidationOutcome,
)

MAX_MONEY_AMOUNT = Decimal("999999999999.99")

REQUIRED_FIELDS: tuple[str, ...] = (
    "vendor_id",
    "invoice_number",
    "invoice_date",
    "due_date",
    "subtotal",
    "vat_amount",
    "total_amount",
)


def _is_blank(value: Any) -> bool:
    if value is None or isinstance(value, bool):
        return True
    return str(value).strip() == ""


def _try_parse_decimal(value: Any) -> Decimal | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, Decimal):
        return value if value.is_finite() else None
    cleaned = re.sub(r"(?i)\bTHB\b|[฿,\s]", "", str(value)).strip()
    if not cleaned:
        return None
    try:
        parsed = Decimal(cleaned)
    except InvalidOperation:
        return None
    return parsed if parsed.is_finite() else None


def _try_parse_iso_date(value: Any) -> date | None:
    if _is_blank(value):
        return None
    try:
        return date.fromisoformat(str(value).strip())
    except ValueError:
        return None


def validate_invoice_payload(
    raw_data: dict[str, Any],
    active_vendor_ids: set[str],
    existing_invoice_keys: set[tuple[str, str]],
    default_vat_rate: Decimal = Decimal("0.0700"),
    rounding_tolerance: Decimal = Decimal("0.02"),
) -> ValidationOutcome:
    """
    Pure Python business-rule validation engine (zero database I/O).
    Evaluates all financial, referential, date, and logical dedup checks in one pass.
    """
    issues: list[ValidationIssue] = []

    raw_currency = raw_data.get("currency")
    currency = str(raw_currency).strip().upper()[:3] if not _is_blank(raw_currency) else "THB"

    raw_total_dec = _try_parse_decimal(raw_data.get("total_amount"))
    reported_total = (
        raw_total_dec.quantize(TWO_PLACES, rounding=ROUND_HALF_UP)
        if raw_total_dec is not None and abs(raw_total_dec) <= MAX_MONEY_AMOUNT
        else None
    )

    # 1. Completeness
    missing = [field for field in REQUIRED_FIELDS if _is_blank(raw_data.get(field))]
    if missing:
        issues.append(
            ValidationIssue(
                error_code=ErrorCode.MISSING_REQUIRED_FIELD,
                error_detail=f"Missing required fields: {', '.join(missing)}",
            )
        )

    # 2. Referential vendor & logical duplicate check
    vendor_id = (
        str(raw_data["vendor_id"]).strip() if not _is_blank(raw_data.get("vendor_id")) else None
    )
    invoice_number = (
        str(raw_data["invoice_number"]).strip()
        if not _is_blank(raw_data.get("invoice_number"))
        else None
    )

    if vendor_id is not None and vendor_id not in active_vendor_ids:
        issues.append(
            ValidationIssue(
                error_code=ErrorCode.UNKNOWN_VENDOR,
                error_detail=f"Vendor '{vendor_id}' is not registered or is inactive",
            )
        )

    if (
        vendor_id is not None
        and invoice_number is not None
        and (vendor_id, invoice_number) in existing_invoice_keys
    ):
        issues.append(
            ValidationIssue(
                error_code=ErrorCode.DUPLICATE_INVOICE_ID,
                error_detail=(
                    f"Logical duplicate: invoice '{invoice_number}' for vendor "
                    f"'{vendor_id}' already exists in clean_invoices"
                ),
            )
        )

    # 3. Date format & chronology
    inv_date: date | None = None
    due_date: date | None = None
    bad_dates: list[str] = []

    if not _is_blank(raw_data.get("invoice_date")):
        inv_date = _try_parse_iso_date(raw_data.get("invoice_date"))
        if inv_date is None:
            bad_dates.append(f"invoice_date='{raw_data.get('invoice_date')}'")

    if not _is_blank(raw_data.get("due_date")):
        due_date = _try_parse_iso_date(raw_data.get("due_date"))
        if due_date is None:
            bad_dates.append(f"due_date='{raw_data.get('due_date')}'")

    if bad_dates:
        issues.append(
            ValidationIssue(
                error_code=ErrorCode.INVALID_DATE_LOGIC,
                error_detail=f"Invalid ISO date (YYYY-MM-DD): {', '.join(bad_dates)}",
            )
        )
    elif inv_date is not None and due_date is not None and due_date < inv_date:
        issues.append(
            ValidationIssue(
                error_code=ErrorCode.INVALID_DATE_LOGIC,
                error_detail=(
                    f"due_date ({due_date.isoformat()}) cannot be earlier than "
                    f"invoice_date ({inv_date.isoformat()})"
                ),
            )
        )

    # 4. Financial arithmetic (Decimal only)
    subtotal = _try_parse_decimal(raw_data.get("subtotal"))
    vat_amount = _try_parse_decimal(raw_data.get("vat_amount"))
    total_amount = raw_total_dec
    vat_rate = (
        default_vat_rate
        if _is_blank(raw_data.get("vat_rate"))
        else _try_parse_decimal(raw_data.get("vat_rate"))
    )

    bad_numbers = [
        f"{fname}='{raw_data.get(fname)}'"
        for fname, val in (
            ("subtotal", subtotal),
            ("vat_amount", vat_amount),
            ("total_amount", total_amount),
            ("vat_rate", vat_rate),
        )
        if not _is_blank(raw_data.get(fname)) and val is None
    ]
    if bad_numbers:
        issues.append(
            ValidationIssue(
                error_code=ErrorCode.PARSE_ERROR,
                error_detail=f"Unparseable numeric field(s): {', '.join(bad_numbers)}",
            )
        )

    overflow_fields = [
        f"{fname}={val}"
        for fname, val in (
            ("subtotal", subtotal),
            ("vat_amount", vat_amount),
            ("total_amount", total_amount),
        )
        if val is not None and abs(val) > MAX_MONEY_AMOUNT
    ]
    if overflow_fields:
        issues.append(
            ValidationIssue(
                error_code=ErrorCode.PARSE_ERROR,
                error_detail=(
                    f"Amount exceeds NUMERIC(14,2) limit ({MAX_MONEY_AMOUNT}): "
                    f"{', '.join(overflow_fields)}"
                ),
            )
        )

    if (
        (subtotal is not None and subtotal <= 0)
        or (total_amount is not None and total_amount <= 0)
        or (vat_amount is not None and vat_amount < 0)
        or (vat_rate is not None and vat_rate < 0)
    ):
        issues.append(
            ValidationIssue(
                error_code=ErrorCode.NEGATIVE_AMOUNT,
                error_detail=(
                    f"Amounts must be positive (subtotal={subtotal}, "
                    f"vat_amount={vat_amount}, total_amount={total_amount})"
                ),
            )
        )

    if (
        subtotal is not None
        and subtotal > 0
        and vat_rate is not None
        and vat_rate >= 0
        and vat_amount is not None
        and vat_amount >= 0
    ):
        q_sub = subtotal.quantize(TWO_PLACES, rounding=ROUND_HALF_UP)
        q_vat = vat_amount.quantize(TWO_PLACES, rounding=ROUND_HALF_UP)
        expected_vat = (q_sub * vat_rate).quantize(TWO_PLACES, rounding=ROUND_HALF_UP)
        if abs(expected_vat - q_vat) > rounding_tolerance:
            issues.append(
                ValidationIssue(
                    error_code=ErrorCode.VAT_CALC_MISMATCH,
                    error_detail=(
                        f"Expected VAT {expected_vat:.2f} ({q_sub:.2f} * {vat_rate:.4f}), "
                        f"got {q_vat:.2f} (tolerance {rounding_tolerance:.2f})"
                    ),
                )
            )

        if total_amount is not None and total_amount > 0:
            q_tot = total_amount.quantize(TWO_PLACES, rounding=ROUND_HALF_UP)
            expected_total = q_sub + q_vat
            if abs(expected_total - q_tot) > rounding_tolerance:
                issues.append(
                    ValidationIssue(
                        error_code=ErrorCode.TOTAL_MISMATCH,
                        error_detail=(
                            f"Expected total {expected_total:.2f} (subtotal + VAT), "
                            f"got {q_tot:.2f} (tolerance {rounding_tolerance:.2f})"
                        ),
                    )
                )

    if issues:
        return ValidationOutcome(
            clean_invoice=None,
            issues=issues,
            reported_total=reported_total,
            reported_currency=currency,
        )

    assert vendor_id is not None
    assert invoice_number is not None
    assert inv_date is not None
    assert due_date is not None
    assert subtotal is not None
    assert vat_rate is not None
    assert vat_amount is not None
    assert total_amount is not None

    clean = CleanInvoice(
        vendor_id=vendor_id,
        invoice_number=invoice_number,
        invoice_date=inv_date,
        due_date=due_date,
        currency=currency,
        subtotal=subtotal,
        vat_rate=vat_rate,
        vat_amount=vat_amount,
        total_amount=total_amount,
    )
    return ValidationOutcome(
        clean_invoice=clean,
        issues=[],
        reported_total=clean.total_amount,
        reported_currency=clean.currency,
    )
