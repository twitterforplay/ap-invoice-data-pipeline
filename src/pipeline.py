from __future__ import annotations

import argparse
import shutil
import time
from datetime import UTC, datetime
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

from src.config import Settings
from src.generate_docs import ACTIVE_VENDORS, generate_mock_batch
from src.logger import get_logger
from src.parser import PARSERS, ParseFailureError, compute_file_sha256, parse_document
from src.repository import PostgresRepository, ReferenceState
from src.schemas import TWO_PLACES, ErrorCode, ValidationIssue
from src.validator import validate_invoice_payload

logger = get_logger("ap_pipeline.runner")


def list_incoming_files(incoming_dir: Path) -> list[Path]:
    """Lists non-hidden files sorted deterministically by filename."""
    if not incoming_dir.exists():
        return []
    return [
        path
        for path in sorted(incoming_dir.iterdir(), key=lambda p: p.name)
        if path.is_file() and not path.name.startswith(".")
    ]


def _archive_file(src_path: Path, target_dir: Path, run_id: UUID) -> Path:
    target_dir.mkdir(parents=True, exist_ok=True)
    dest_path = target_dir / f"{str(run_id)[:8]}_{src_path.name}"
    shutil.move(str(src_path), str(dest_path))
    return dest_path


def evaluate_sla(
    *,
    total_files: int,
    quarantined_count: int,
    duration_ms: int,
    settings: Settings,
) -> tuple[Decimal, bool, str | None]:
    if total_files == 0:
        return Decimal("0.00"), False, None

    error_rate_pct = (Decimal(quarantined_count) * Decimal("100") / Decimal(total_files)).quantize(
        TWO_PLACES, rounding=ROUND_HALF_UP
    )
    avg_ms = duration_ms / total_files

    reasons: list[str] = []
    if error_rate_pct > settings.sla_max_error_rate_pct:
        reasons.append(
            f"Quarantine error rate {error_rate_pct:.2f}% exceeded SLA threshold "
            f"{settings.sla_max_error_rate_pct:.2f}%"
        )
    if avg_ms > settings.sla_max_ms_per_file:
        reasons.append(
            f"Average latency {avg_ms:.1f} ms/file exceeded SLA threshold "
            f"{settings.sla_max_ms_per_file} ms/file"
        )
    return error_rate_pct, bool(reasons), "; ".join(reasons) if reasons else None


def run_pipeline(settings: Settings, *, dry_run: bool = False) -> dict[str, Any]:
    """
    Executes the document ingestion pipeline with per-file ACID persistence
    guaranteed BEFORE archiving files out of data/incoming/.
    """
    files = list_incoming_files(settings.incoming_dir)
    run_id = uuid4()
    started_at = datetime.now(tz=UTC)
    t0 = time.perf_counter()

    repo = PostgresRepository(settings.conninfo)
    conn = None if dry_run else repo.connect()
    run_started = False

    # Pre-compute binary hashes for Gate-1-passing files to enable O(batch_size) ANY(%s) DB lookup
    batch_hashes: dict[Path, str] = {}
    for file_path in files:
        ext = file_path.suffix.lower()
        size = file_path.stat().st_size
        if ext in PARSERS and 0 < size <= settings.max_file_size_bytes:
            batch_hashes[file_path] = compute_file_sha256(file_path)

    processed_count = 0
    quarantined_count = 0
    duplicate_count = 0

    try:
        if dry_run:
            ref_state = ReferenceState(
                active_vendor_ids={v.vendor_id for v in ACTIVE_VENDORS},
                existing_invoice_keys=set(),
                known_file_hashes={},
            )
        else:
            assert conn is not None
            unique_batch_hashes = list(set(batch_hashes.values()))
            ref_state = ReferenceState(
                active_vendor_ids=repo.load_active_vendors(conn),
                existing_invoice_keys=set(),
                known_file_hashes=repo.load_existing_file_hashes(conn, unique_batch_hashes),
            )
            repo.start_run(conn, run_id, started_at, len(files))
            run_started = True

        # Pre-parse new files to fetch only matching logical invoice keys via ANY(%s)
        parsed_cache: dict[Path, dict[str, Any] | ParseFailureError] = {}
        candidate_invoice_numbers: set[str] = set()
        seen_in_preparse: set[str] = set(ref_state.known_file_hashes.keys())
        for file_path, fhash in batch_hashes.items():
            if fhash in seen_in_preparse:
                continue
            seen_in_preparse.add(fhash)
            try:
                payload = parse_document(file_path)
                parsed_cache[file_path] = payload
                inv_no = payload.get("invoice_number")
                if inv_no is not None and str(inv_no).strip():
                    candidate_invoice_numbers.add(str(inv_no).strip())
            except ParseFailureError as exc:
                parsed_cache[file_path] = exc

        if conn is not None and candidate_invoice_numbers:
            ref_state.existing_invoice_keys = repo.load_existing_invoice_keys(
                conn, list(candidate_invoice_numbers)
            )
        for file_path in files:
            ext = file_path.suffix.lower()
            file_type = ext.lstrip(".") or "unknown"
            file_size = file_path.stat().st_size

            # Gate 1: File Guard (extension, non-empty, max size guard BEFORE hashing)
            if ext not in PARSERS or file_size == 0 or file_size > settings.max_file_size_bytes:
                if file_size == 0:
                    detail = "Empty 0-byte file detected"
                elif file_size > settings.max_file_size_bytes:
                    detail = (
                        f"File size {file_size:,} bytes exceeded guard limit "
                        f"({settings.max_file_size_bytes:,} bytes)"
                    )
                else:
                    detail = f"Unsupported file extension '{ext or '(none)'}'"

                if conn is not None:
                    repo.record_unsupported_file(
                        conn,
                        run_id=run_id,
                        file_name=file_path.name,
                        file_type=file_type,
                        detail=detail,
                    )
                    _archive_file(file_path, settings.quarantine_dir, run_id)
                quarantined_count += 1
                logger.warning(
                    "File rejected by File Guard",
                    extra={
                        "context": {
                            "run_id": str(run_id),
                            "file_name": file_path.name,
                            "error_code": ErrorCode.UNSUPPORTED_FILE.value,
                        }
                    },
                )
                continue

            # Gate 2: Exact Binary SHA-256 Deduplication (reuses pre-computed batch hash)
            file_hash = batch_hashes[file_path]
            if file_hash in ref_state.known_file_hashes:
                known_total, known_curr = ref_state.known_file_hashes[file_hash]
                if conn is not None:
                    repo.record_duplicate_file(
                        conn,
                        run_id=run_id,
                        file_name=file_path.name,
                        file_hash=file_hash,
                        file_type=file_type,
                        reported_total=known_total,
                        reported_currency=known_curr,
                    )
                    _archive_file(file_path, settings.duplicates_dir, run_id)
                duplicate_count += 1
                logger.info(
                    "Skipped exact duplicate file",
                    extra={
                        "context": {
                            "run_id": str(run_id),
                            "file_name": file_path.name,
                            "file_hash": file_hash[:16],
                            "error_code": ErrorCode.DUPLICATE_FILE.value,
                        }
                    },
                )
                continue

            # Gate 3: Format Parsing (reuses pre-parsed batch result)
            cached = parsed_cache.get(file_path)
            if isinstance(cached, ParseFailureError):
                issue = ValidationIssue(error_code=ErrorCode.PARSE_ERROR, error_detail=str(cached))
                if conn is not None:
                    repo.record_quarantined_document(
                        conn,
                        run_id=run_id,
                        file_name=file_path.name,
                        file_hash=file_hash,
                        file_type=file_type,
                        file_size_bytes=file_size,
                        raw_payload=None,
                        issues=[issue],
                        reported_total=None,
                        reported_currency=None,
                    )
                    _archive_file(file_path, settings.quarantine_dir, run_id)
                ref_state.known_file_hashes[file_hash] = (None, None)
                quarantined_count += 1
                logger.warning(
                    "Document failed parsing",
                    extra={
                        "context": {
                            "run_id": str(run_id),
                            "file_name": file_path.name,
                            "error_code": ErrorCode.PARSE_ERROR.value,
                        }
                    },
                )
                continue
            raw_payload = cached if cached is not None else parse_document(file_path)

            # Gate 4 & 5: Pure Multi-Error Validation
            outcome = validate_invoice_payload(
                raw_payload,
                active_vendor_ids=ref_state.active_vendor_ids,
                existing_invoice_keys=ref_state.existing_invoice_keys,
                default_vat_rate=settings.default_vat_rate,
                rounding_tolerance=settings.rounding_tolerance,
            )

            if not outcome.is_valid or outcome.clean_invoice is None:
                if conn is not None:
                    repo.record_quarantined_document(
                        conn,
                        run_id=run_id,
                        file_name=file_path.name,
                        file_hash=file_hash,
                        file_type=file_type,
                        file_size_bytes=file_size,
                        raw_payload=raw_payload,
                        issues=outcome.issues,
                        reported_total=outcome.reported_total,
                        reported_currency=outcome.reported_currency,
                    )
                    _archive_file(file_path, settings.quarantine_dir, run_id)
                ref_state.known_file_hashes[file_hash] = (
                    outcome.reported_total,
                    outcome.reported_currency,
                )
                quarantined_count += 1
                logger.warning(
                    "Document quarantined by business rules",
                    extra={
                        "context": {
                            "run_id": str(run_id),
                            "file_name": file_path.name,
                            "error_codes": [i.error_code.value for i in outcome.issues],
                        }
                    },
                )
                continue

            clean = outcome.clean_invoice
            if conn is not None:
                result = repo.record_clean_invoice(
                    conn,
                    run_id=run_id,
                    file_name=file_path.name,
                    file_hash=file_hash,
                    file_type=file_type,
                    file_size_bytes=file_size,
                    raw_payload=raw_payload,
                    invoice=clean,
                )
                if result == "CONFLICT_HASH":
                    repo.record_duplicate_file(
                        conn,
                        run_id=run_id,
                        file_name=file_path.name,
                        file_hash=file_hash,
                        file_type=file_type,
                        reported_total=clean.total_amount,
                        reported_currency=clean.currency,
                    )
                    _archive_file(file_path, settings.duplicates_dir, run_id)
                    ref_state.known_file_hashes[file_hash] = (clean.total_amount, clean.currency)
                    duplicate_count += 1
                    continue
                if result == "CONFLICT_INVOICE":
                    conflict_issue = ValidationIssue(
                        error_code=ErrorCode.DUPLICATE_INVOICE_ID,
                        error_detail=(
                            f"Concurrent logical duplicate for ({clean.vendor_id}, "
                            f"{clean.invoice_number})"
                        ),
                    )
                    repo.record_quarantined_document(
                        conn,
                        run_id=run_id,
                        file_name=file_path.name,
                        file_hash=file_hash,
                        file_type=file_type,
                        file_size_bytes=file_size,
                        raw_payload=raw_payload,
                        issues=[conflict_issue],
                        reported_total=clean.total_amount,
                        reported_currency=clean.currency,
                    )
                    _archive_file(file_path, settings.quarantine_dir, run_id)
                    ref_state.known_file_hashes[file_hash] = (clean.total_amount, clean.currency)
                    ref_state.existing_invoice_keys.add((clean.vendor_id, clean.invoice_number))
                    quarantined_count += 1
                    continue
                _archive_file(file_path, settings.processed_dir, run_id)

            ref_state.known_file_hashes[file_hash] = (clean.total_amount, clean.currency)
            ref_state.existing_invoice_keys.add((clean.vendor_id, clean.invoice_number))
            processed_count += 1

        duration_ms = max(1, int((time.perf_counter() - t0) * 1000))
        error_rate_pct, sla_breached, sla_reason = evaluate_sla(
            total_files=len(files),
            quarantined_count=quarantined_count,
            duration_ms=duration_ms,
            settings=settings,
        )

        if conn is not None:
            repo.finish_run(
                conn,
                run_id=run_id,
                finished_at=datetime.now(tz=UTC),
                status="COMPLETED",
                processed_count=processed_count,
                quarantined_count=quarantined_count,
                duplicate_count=duplicate_count,
                duration_ms=duration_ms,
                error_rate_pct=error_rate_pct,
                sla_breached=sla_breached,
                sla_reason=sla_reason,
            )

        summary: dict[str, Any] = {
            "run_id": str(run_id),
            "dry_run": dry_run,
            "total_files": len(files),
            "processed_count": processed_count,
            "quarantined_count": quarantined_count,
            "duplicate_count": duplicate_count,
            "duration_ms": duration_ms,
            "error_rate_pct": float(error_rate_pct),
            "sla_breached": sla_breached,
            "sla_reason": sla_reason,
        }
        logger.info("Pipeline run completed", extra={"context": summary})
        return summary

    except Exception as exc:
        duration_ms = max(1, int((time.perf_counter() - t0) * 1000))
        if conn is not None and run_started:
            repo.finish_run(
                conn,
                run_id=run_id,
                finished_at=datetime.now(tz=UTC),
                status="FAILED",
                processed_count=processed_count,
                quarantined_count=quarantined_count,
                duplicate_count=duplicate_count,
                duration_ms=duration_ms,
                error_rate_pct=Decimal("0.00"),
                sla_breached=True,
                sla_reason=f"Pipeline crashed: {exc}",
            )
        logger.exception("Pipeline run failed", extra={"context": {"run_id": str(run_id)}})
        raise
    finally:
        if conn is not None:
            conn.close()


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Automated Invoice & AP Document Ingestion Pipeline"
    )
    parser.add_argument(
        "--bootstrap",
        action="store_true",
        help="Auto-generate initial mock batch if DB has no runs and incoming/ is empty",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Validate files in incoming/ without writing to PostgreSQL or moving files",
    )
    args = parser.parse_args()
    settings = Settings.from_env()

    if args.bootstrap and not args.dry_run:
        repo = PostgresRepository(settings.conninfo)
        with repo.connect() as conn:
            has_runs = repo.has_any_runs(conn)
        incoming = list_incoming_files(settings.incoming_dir)
        if not incoming and not has_runs:
            generate_mock_batch(settings.incoming_dir)
        elif not incoming and has_runs:
            logger.info("Bootstrap skipped: existing runs found and incoming/ is empty")
            return

    run_pipeline(settings, dry_run=args.dry_run)


if __name__ == "__main__":
    main()
