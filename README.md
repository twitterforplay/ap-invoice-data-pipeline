# Automated Invoice & AP Document Data Pipeline

An end-to-end **Accounts Payable (AP) Document Ingestion, Financial Data Quality, 2-Layer Deduplication, and Operational Observability Pipeline** built with **Python 3.12, PostgreSQL 16, Pydantic v2, `pdfplumber`, Streamlit, and Docker Compose** (100% local-first, zero cloud credentials required).

Designed to combine **Data Engineering reliability** (crash-safe per-file ACID transactions, `Decimal` precision, batch-scoped `ANY(%s)` deduplication, Dead-Letter Queue lineage) with **Finance / DX / IE operational visibility** (SLA breach detection, blocked financial exposure, and cycle-time benchmarking).

---

## 1. Business Context: As-Is vs. To-Be

| Dimension | As-Is (Manual AP Workflow) | To-Be (Automated AP Pipeline) |
|---|---|---|
| **Document Intake** | AP clerks open supplier PDF/JSON files manually and key line items into Excel/ERP | Automated intake scans drop-folder, verifies file guardrails, and extracts native PDF text layers & EDI JSON |
| **Duplicate Protection** | Relies on human memory or post-payment reconciliation at month-end | **2-Layer Defense:** Binary `SHA-256` physical hash + `UNIQUE(vendor_id, invoice_number)` cross-format logical dedup |
| **Financial Precision** | Manual VAT spot-checks; spreadsheet floating-point drift risk | Strict `Decimal` (`json.loads(..., parse_float=Decimal)`) + PostgreSQL `NUMERIC(14,2)` with configurable rounding tolerance (`±0.02 THB`) |
| **Vendor Governance** | Suspended or unregistered vendors occasionally slip into staging | Referential check against `vendor_master` (`is_active = TRUE`) prior to ledger posting |
| **Exception Handling** | Ad-hoc email back-and-forth without structured root-cause tracking | Multi-error Dead-Letter Queue (`quarantine_errors`) retaining `raw_payload JSONB` for audit and replay |
| **Observability** | Quality issues surface late during financial close | Live Streamlit console tracking Pass Rate, Latency, SLA Breaches, and Deduplicated THB Exposure Prevented |

---

## 2. Observability Console

### Ingestion & Data Quality Tab
![Ingestion and Data Quality Dashboard](docs/1.png)

### Financial Impact & FinOps Tab
![Financial Impact and FinOps Dashboard](docs/2.png)

> Use the collapsible sidebar to switch **Batch Scope** (individual runs vs. aggregated history), adjust the **Manual Benchmark** slider (`1–15 min/doc`), and inspect active **Validation Policy** thresholds.
>
> *Note: In the Financial Impact tab, **Est. Time Saved** and **Cycle Reduction** are simulated operational estimates comparing the sidebar manual baseline against measured `pipeline_runs.duration_ms`. All THB totals are queried live from PostgreSQL (`NUMERIC(14,2)`).*

---

## 3. System Architecture

```mermaid
flowchart LR
    subgraph SRC["1. Source Documents"]
        G["generate_docs.py (Seed 42)"] --> IN["data/incoming/ (PDF, JSON)"]
    end

    subgraph PIPE["2. Python Ingestion & DQ Engine (Per-File ACID)"]
        GUARD{"Gate 1: File Guard (.pdf/.json, 0 < size <= 10MB)"}
        HASH["Gate 2: Binary SHA-256 + Batch ANY(%s) Lookup"]
        PARSE["Gate 3: src/parser.py (pdfplumber / JSON Decimal)"]
        VAL{"Gate 4-5: Pure Multi-Error Validator"}
    end

    subgraph DB["3. PostgreSQL 16"]
        RUNS[("pipeline_runs")]
        VM[("vendor_master")]
        RAW[("raw_documents")]
        CLEAN[("clean_invoices")]
        QUAR[("quarantine_errors")]
    end

    subgraph OUT["4. Archive & Monitoring"]
        PDIR["data/processed/"]
        DDIR["data/duplicates/"]
        QDIR["data/quarantine/"]
        UI["Streamlit Console (localhost:8501)"]
    end

    IN --> GUARD
    GUARD -- "Fail (UNSUPPORTED_FILE)" --> QUAR
    GUARD -- "Fail" --> QDIR
    GUARD -- "Pass" --> HASH
    HASH -- "Match (DUPLICATE_FILE)" --> QUAR
    HASH -- "Match" --> DDIR
    HASH -- "New" --> PARSE --> VAL
    VM -.-> VAL
    CLEAN -.-> VAL
    VAL -- "Pass (Commit First)" --> RAW
    VAL -- "Pass" --> CLEAN --> PDIR
    VAL -- "Fail (Multi-Error Commit)" --> RAW
    VAL -- "Fail" --> QUAR --> QDIR
    PIPE --> RUNS
    RUNS --> UI
    CLEAN --> UI
    QUAR --> UI
```

---

## 4. Tech Stack & Scope Boundaries

- **Document Generation & Parsing:** `fpdf2` (native digital B2B Tax Invoice PDFs with fixed `CreationDate` for deterministic hashing), `pdfplumber`, Python `json` (`parse_float=Decimal`) & `hashlib`
- **Validation & Schemas:** `Pydantic v2` + `decimal.Decimal` (`ROUND_HALF_UP`)
- **Database:** `PostgreSQL 16` (`NUMERIC(14,2)`, `TIMESTAMPTZ`, `JSONB`, defense-in-depth `CHECK` & `UNIQUE` constraints) via `psycopg` v3
- **Dashboard:** `Streamlit` + `Plotly` + `pandas` (single DB connection per load + `@st.cache_data`)
- **Quality Gates:** `ruff` (lint + format), `pytest`, Structured JSON logging, GitHub Actions CI
- **Intentionally Excluded from V1:** Airflow, Kafka, Spark, MinIO/S3, Tesseract OCR, and React SPA — keeping the entire stack reproducible locally in one command without external dependencies.

---

## 5. Quickstart

### One-Command Launch (Docker Compose)

```bash
docker compose up --build -d
```

1. **`postgres`** starts PostgreSQL 16 on `127.0.0.1:5433` (avoiding collisions with default `5432` instances), executes `db/init.sql`, and passes `pg_isready`.
2. **`pipeline`** runs `python -m src.pipeline --bootstrap`, generating a deterministic 80-document batch (`seed=42`, covering 62 valid invoices, 3 exact duplicates, and 15 quarantined cases across all 10 error codes), committing per-file ACID transactions, and archiving files into `data/{processed,duplicates,quarantine}/`.
3. **`dashboard`** waits for `pipeline` (`service_completed_successfully`) and serves the console at **http://localhost:8501**.

### Prove True Idempotency (Run #2 Verification)

Re-drop the exact same 80 documents into `data/incoming/` and re-run the pipeline:

```bash
docker compose run --rm pipeline python -m src.generate_docs
docker compose run --rm pipeline python -m src.pipeline
```

- **Run 1:** `62` posted to `clean_invoices`, `15` quarantined (`18.75%` error rate → triggers SLA Breach `> 15%`), `3` exact duplicates skipped.
- **Run 2:** **`0` new rows added to `clean_invoices`** (`78` previously hashed documents skipped as `DUPLICATE_FILE`, `2` unhashed File Guard rejects → `2.50%` error rate, SLA Healthy). Use the sidebar **Batch Scope** selector to compare Run 1 vs. Run 2 live.

### Useful CLI & Local Dev Commands

```bash
# Generate a healthy batch (< 15% quarantine rate -> Green SLA)
docker compose run --rm pipeline python -m src.generate_docs --healthy
docker compose run --rm pipeline python -m src.pipeline

# Offline validation dry-run (zero DB writes, zero file moves)
python -m src.pipeline --dry-run

# Run linter, formatter check, and unit tests locally
ruff check .
ruff format --check .
pytest -v

# Clean reset (wipes Postgres volume and restarts fresh)
docker compose down -v
```

---

## 6. Data Quality Rules Matrix (10 Error Codes)

| Gate | `error_code` | Category | Condition |
|---|---|---|---|
| **1** | `UNSUPPORTED_FILE` | File Guard | Extension not in `{.pdf, .json}`, `0 bytes`, or `> 10 MB` (dotfiles like `.gitkeep` are ignored before hashing) |
| **2** | `DUPLICATE_FILE` | Physical Dedup | Binary `SHA-256` already present in `raw_documents` → archived to `data/duplicates/` |
| **3** | `PARSE_ERROR` | Syntax / Extraction | Malformed JSON, non-object JSON root, corrupted PDF stream, or PDF without extractable text layer |
| **4** | `MISSING_REQUIRED_FIELD` | Completeness | Missing/blank `vendor_id`, `invoice_number`, `invoice_date`, `due_date`, `subtotal`, `vat_amount`, or `total_amount` |
| **4–5** | `INVALID_DATE_LOGIC` | Date Integrity | Invalid ISO calendar date (e.g., `2026-02-30`) or `due_date < invoice_date` |
| **5** | `UNKNOWN_VENDOR` | Referential | `vendor_id` missing from `vendor_master` or `is_active = FALSE` (`V006`) |
| **5** | `DUPLICATE_INVOICE_ID` | Logical Dedup | `(vendor_id, invoice_number)` already exists in `clean_invoices` (catches cross-format PDF → JSON double-billing) |
| **5** | `NEGATIVE_AMOUNT` | Range Check | `subtotal <= 0`, `total_amount <= 0`, or `vat_amount < 0` |
| **5** | `VAT_CALC_MISMATCH` | Financial Math | `abs(round_half_up(subtotal * vat_rate) - vat_amount) > ROUNDING_TOLERANCE` (`0.02 THB`) |
| **5** | `TOTAL_MISMATCH` | Financial Math | `abs((subtotal + vat_amount) - total_amount) > ROUNDING_TOLERANCE` |

### Sample Structured JSON Log

```json
{"timestamp": "2026-12-20T11:53:56.412011+00:00", "level": "WARNING", "logger": "ap_pipeline.runner", "message": "Document quarantined by business rules", "run_id": "2b8d67e0-4aa6-4b9d-bb9c-e3721c22153b", "file_name": "080_multi_error_compound_case.pdf", "error_codes": ["UNKNOWN_VENDOR", "INVALID_DATE_LOGIC", "VAT_CALC_MISMATCH", "TOTAL_MISMATCH"]}
{"timestamp": "2026-12-20T11:53:56.425910+00:00", "level": "INFO", "logger": "ap_pipeline.runner", "message": "Pipeline run completed", "run_id": "2b8d67e0-4aa6-4b9d-bb9c-e3721c22153b", "dry_run": false, "total_files": 80, "processed_count": 62, "quarantined_count": 15, "duplicate_count": 3, "duration_ms": 3492, "error_rate_pct": 18.75, "sla_breached": true, "sla_reason": "Quarantine error rate 18.75% exceeded SLA threshold 15.00%"}
```

---

## 7. Key Engineering Decisions, Trade-offs & Production Roadmap

### Implemented Engineering Standards
- **Crash-Safe Commit-Before-Move:** Each document executes inside an explicit `psycopg` transaction (`autocommit=True` + `with conn.transaction():`). Files are archived via `shutil.move` (with `<run_id[:8]>_` collision-safe prefixes) **only after** PostgreSQL commits to disk.
- **Batch-Scoped `ANY(%s)` Lookups:** Instead of loading entire historical tables into RAM, `repository.py` queries only candidate hashes (`WHERE file_hash = ANY(%s)`) and candidate invoice numbers (`WHERE invoice_number = ANY(%s)`) for the active batch, while updating in-memory sets immediately after each commit to prevent within-batch duplicates from hitting `UniqueViolation`.
- **No Multi-Error Exposure Double-Counting:** `validator.py` records every violated rule on a document into `quarantine_errors`, while the Financial Impact query uses `SELECT DISTINCT ON (run_id, file_name) ABS(reported_total)` so a 4-error invoice is counted once (`฿680,909.25` across `10` risky documents with quantifiable amounts).
- **Synthetic Enterprise Dataset:** Uses a deterministic synthetic generator (`seed=42`) producing multi-line B2B Tax Invoices and ERP/EDI JSON feeds to avoid exposing confidential supplier tax IDs or PDPA-restricted financial records on public repositories.

### Known V1 Trade-offs & Production Scaling Roadmap
1. **Native Digital PDF Regex vs. OCR Adapter:** V1 targets machine-readable digital PDFs (representative of modern ERP / e-Tax feeds) using `pdfplumber` regex patterns. In production, scanned image PDFs or arbitrary vendor layouts can route to an OCR / Document AI adapter registered in `src/parser.py` (`PARSERS` dispatch table) without modifying `validator.py` or database tables.
2. **Quarantine Replay Workflow:** In V1, previously quarantined `file_hash` values remain in `raw_documents` so re-dropping unchanged broken files is strictly idempotent (`DUPLICATE_FILE`). Adding a `--replay-quarantine` command to re-validate `raw_documents WHERE processing_status = 'QUARANTINED'` after master-data updates (e.g., reactivating `V006`) and flipping `quarantine_errors.is_resolved = TRUE` is the next natural V2 step.
3. **CI Database Integration Tests & Event-Driven Scale:** `tests/` runs fast zero-DB unit & dry-run tests in GitHub Actions CI, while live PostgreSQL verification is run via Docker Compose. For production CI/CD, adding a PostgreSQL service container to `.github/workflows/ci.yml` can automate constraint and concurrency tests on every PR. At 100k+ daily documents, local folder polling can be replaced with **S3/GCS Object-Created Events → SQS/PubSub → Stateless Worker Containers** plus an `invoice_line_items` table for 3-Way PO Matching.
