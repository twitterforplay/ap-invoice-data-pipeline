from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from src.schemas import CleanInvoice, ErrorCode, ValidationIssue


def _to_jsonb(payload: dict[str, Any] | None) -> Jsonb | None:
    if payload is None:
        return None
    return Jsonb(json.loads(json.dumps(payload, default=str)))


@dataclass
class ReferenceState:
    active_vendor_ids: set[str]
    existing_invoice_keys: set[tuple[str, str]]
    known_file_hashes: dict[str, tuple[Decimal | None, str | None]]


class PostgresRepository:
    """
    PostgreSQL persistence layer using psycopg v3 (autocommit=True + explicit per-file
    transaction blocks) so every document commits to disk BEFORE file archival.
    """

    def __init__(self, conninfo: str) -> None:
        self.conninfo = conninfo

    def connect(self) -> psycopg.Connection[Any]:
        return psycopg.connect(self.conninfo, autocommit=True)

    def has_any_runs(self, conn: psycopg.Connection[Any]) -> bool:
        with conn.cursor() as cur:
            cur.execute("SELECT EXISTS (SELECT 1 FROM pipeline_runs);")
            row = cur.fetchone()
            return bool(row and row[0])

    def load_active_vendors(self, conn: psycopg.Connection[Any]) -> set[str]:
        """Loads active reference vendors (small master table)."""
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute("SELECT vendor_id FROM vendor_master WHERE is_active = TRUE;")
            return {str(r["vendor_id"]) for r in cur.fetchall()}

    def load_existing_file_hashes(
        self,
        conn: psycopg.Connection[Any],
        candidate_hashes: list[str],
    ) -> dict[str, tuple[Decimal | None, str | None]]:
        """Batch-scoped hash lookup using ANY(%s) — O(batch_size) RAM instead of full table."""
        if not candidate_hashes:
            return {}
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute(
                """
                SELECT
                    r.file_hash,
                    COALESCE(c.total_amount, q.reported_total) AS known_total,
                    COALESCE(c.currency, q.reported_currency, 'THB') AS known_currency
                FROM raw_documents r
                LEFT JOIN clean_invoices c ON c.file_hash = r.file_hash
                LEFT JOIN LATERAL (
                    SELECT reported_total, reported_currency
                    FROM quarantine_errors qe
                    WHERE qe.file_hash = r.file_hash AND qe.reported_total IS NOT NULL
                    LIMIT 1
                ) q ON TRUE
                WHERE r.file_hash = ANY(%s);
                """,
                (candidate_hashes,),
            )
            return {
                str(r["file_hash"]): (r["known_total"], r["known_currency"]) for r in cur.fetchall()
            }

    def load_existing_invoice_keys(
        self,
        conn: psycopg.Connection[Any],
        candidate_invoice_numbers: list[str],
    ) -> set[tuple[str, str]]:
        """Batch-scoped logical duplicate lookup using ANY(%s) on invoice_number."""
        if not candidate_invoice_numbers:
            return set()
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute(
                """
                SELECT vendor_id, invoice_number
                FROM clean_invoices
                WHERE invoice_number = ANY(%s);
                """,
                (candidate_invoice_numbers,),
            )
            return {(str(r["vendor_id"]), str(r["invoice_number"])) for r in cur.fetchall()}

    def start_run(
        self,
        conn: psycopg.Connection[Any],
        run_id: UUID,
        started_at: datetime,
        total_files: int,
    ) -> None:
        with conn.transaction(), conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO pipeline_runs (run_id, started_at, status, total_files)
                VALUES (%s, %s, 'RUNNING', %s);
                """,
                (run_id, started_at, total_files),
            )

    def finish_run(
        self,
        conn: psycopg.Connection[Any],
        *,
        run_id: UUID,
        finished_at: datetime,
        status: str,
        processed_count: int,
        quarantined_count: int,
        duplicate_count: int,
        duration_ms: int,
        error_rate_pct: Decimal,
        sla_breached: bool,
        sla_reason: str | None,
    ) -> None:
        with conn.transaction(), conn.cursor() as cur:
            cur.execute(
                """
                UPDATE pipeline_runs
                SET finished_at = %s,
                    status = %s,
                    processed_count = %s,
                    quarantined_count = %s,
                    duplicate_count = %s,
                    duration_ms = %s,
                    error_rate_pct = %s,
                    sla_breached = %s,
                    sla_reason = %s
                WHERE run_id = %s;
                """,
                (
                    finished_at,
                    status,
                    processed_count,
                    quarantined_count,
                    duplicate_count,
                    duration_ms,
                    error_rate_pct,
                    sla_breached,
                    sla_reason,
                    run_id,
                ),
            )

    def record_unsupported_file(
        self,
        conn: psycopg.Connection[Any],
        *,
        run_id: UUID,
        file_name: str,
        file_type: str,
        detail: str,
    ) -> None:
        with conn.transaction(), conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO quarantine_errors (
                    run_id, file_name, file_hash, file_type,
                    error_code, error_detail, reported_total, reported_currency, raw_payload
                )
                VALUES (%s, %s, NULL, %s, %s, %s, NULL, NULL, NULL);
                """,
                (run_id, file_name, file_type, ErrorCode.UNSUPPORTED_FILE.value, detail),
            )

    def record_duplicate_file(
        self,
        conn: psycopg.Connection[Any],
        *,
        run_id: UUID,
        file_name: str,
        file_hash: str,
        file_type: str,
        reported_total: Decimal | None,
        reported_currency: str | None,
    ) -> None:
        detail = f"Exact SHA-256 file hash already ingested ({file_hash[:16]}...)"
        with conn.transaction(), conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO quarantine_errors (
                    run_id, file_name, file_hash, file_type,
                    error_code, error_detail, reported_total, reported_currency, raw_payload
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, NULL);
                """,
                (
                    run_id,
                    file_name,
                    file_hash,
                    file_type,
                    ErrorCode.DUPLICATE_FILE.value,
                    detail,
                    reported_total,
                    reported_currency,
                ),
            )

    def record_quarantined_document(
        self,
        conn: psycopg.Connection[Any],
        *,
        run_id: UUID,
        file_name: str,
        file_hash: str,
        file_type: str,
        file_size_bytes: int,
        raw_payload: dict[str, Any] | None,
        issues: list[ValidationIssue],
        reported_total: Decimal | None,
        reported_currency: str | None,
    ) -> None:
        jsonb_payload = _to_jsonb(raw_payload)
        rows = [
            (
                run_id,
                file_name,
                file_hash,
                file_type,
                issue.error_code.value,
                issue.error_detail,
                reported_total,
                reported_currency,
                jsonb_payload,
            )
            for issue in issues
        ]
        with conn.transaction(), conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO raw_documents (
                    file_hash, run_id, file_name, file_type,
                    file_size_bytes, raw_payload, processing_status
                )
                VALUES (%s, %s, %s, %s, %s, %s, 'QUARANTINED')
                ON CONFLICT (file_hash) DO NOTHING;
                """,
                (file_hash, run_id, file_name, file_type, file_size_bytes, jsonb_payload),
            )
            cur.executemany(
                """
                INSERT INTO quarantine_errors (
                    run_id, file_name, file_hash, file_type,
                    error_code, error_detail, reported_total, reported_currency, raw_payload
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s);
                """,
                rows,
            )

    def record_clean_invoice(
        self,
        conn: psycopg.Connection[Any],
        *,
        run_id: UUID,
        file_name: str,
        file_hash: str,
        file_type: str,
        file_size_bytes: int,
        raw_payload: dict[str, Any],
        invoice: CleanInvoice,
    ) -> str:
        """
        Atomically inserts raw_documents + clean_invoices.
        Returns 'INSERTED', or gracefully handles concurrent UniqueViolation conflicts.
        """
        jsonb_payload = _to_jsonb(raw_payload)
        try:
            with conn.transaction(), conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO raw_documents (
                        file_hash, run_id, file_name, file_type,
                        file_size_bytes, raw_payload, processing_status
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, 'PROCESSED');
                    """,
                    (file_hash, run_id, file_name, file_type, file_size_bytes, jsonb_payload),
                )
                cur.execute(
                    """
                    INSERT INTO clean_invoices (
                        vendor_id, invoice_number, invoice_date, due_date, currency,
                        subtotal, vat_rate, vat_amount, total_amount, file_hash, run_id
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s);
                    """,
                    (
                        invoice.vendor_id,
                        invoice.invoice_number,
                        invoice.invoice_date,
                        invoice.due_date,
                        invoice.currency,
                        invoice.subtotal,
                        invoice.vat_rate,
                        invoice.vat_amount,
                        invoice.total_amount,
                        file_hash,
                        run_id,
                    ),
                )
            return "INSERTED"
        except psycopg.errors.UniqueViolation as exc:
            constraint = getattr(exc.diag, "constraint_name", "") or ""
            if "uq_vendor_invoice" in constraint:
                return "CONFLICT_INVOICE"
            return "CONFLICT_HASH"
