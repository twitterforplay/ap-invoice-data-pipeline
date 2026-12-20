from __future__ import annotations

from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, field_validator, model_validator

TWO_PLACES = Decimal("0.01")
FOUR_PLACES = Decimal("0.0001")


class ErrorCode(StrEnum):
    UNSUPPORTED_FILE = "UNSUPPORTED_FILE"
    PARSE_ERROR = "PARSE_ERROR"
    DUPLICATE_FILE = "DUPLICATE_FILE"
    DUPLICATE_INVOICE_ID = "DUPLICATE_INVOICE_ID"
    MISSING_REQUIRED_FIELD = "MISSING_REQUIRED_FIELD"
    INVALID_DATE_LOGIC = "INVALID_DATE_LOGIC"
    UNKNOWN_VENDOR = "UNKNOWN_VENDOR"
    VAT_CALC_MISMATCH = "VAT_CALC_MISMATCH"
    TOTAL_MISMATCH = "TOTAL_MISMATCH"
    NEGATIVE_AMOUNT = "NEGATIVE_AMOUNT"


class ValidationIssue(BaseModel):
    model_config = ConfigDict(frozen=True)

    error_code: ErrorCode
    error_detail: str


class CleanInvoice(BaseModel):
    """Trusted domain entity persisted into clean_invoices."""

    model_config = ConfigDict(frozen=True)

    vendor_id: str
    invoice_number: str
    invoice_date: date
    due_date: date
    currency: str = "THB"
    subtotal: Decimal
    vat_rate: Decimal
    vat_amount: Decimal
    total_amount: Decimal

    @field_validator("subtotal", "vat_amount", "total_amount")
    @classmethod
    def quantize_currency(cls, value: Decimal) -> Decimal:
        return value.quantize(TWO_PLACES, rounding=ROUND_HALF_UP)

    @field_validator("vat_rate")
    @classmethod
    def quantize_rate(cls, value: Decimal) -> Decimal:
        return value.quantize(FOUR_PLACES, rounding=ROUND_HALF_UP)

    @model_validator(mode="after")
    def enforce_invariants(self) -> CleanInvoice:
        if self.due_date < self.invoice_date:
            raise ValueError("due_date must be on or after invoice_date")
        if self.subtotal <= 0 or self.total_amount <= 0 or self.vat_amount < 0:
            raise ValueError("Invoice monetary amounts violate positivity constraints")
        return self


class ValidationOutcome(BaseModel):
    model_config = ConfigDict(frozen=True)

    clean_invoice: CleanInvoice | None = None
    issues: list[ValidationIssue]
    reported_total: Decimal | None = None
    reported_currency: str | None = None

    @property
    def is_valid(self) -> bool:
        return self.clean_invoice is not None and not self.issues
