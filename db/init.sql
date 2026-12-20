-- PostgreSQL 16 Schema & Reference Seed for AP Invoice Data Pipeline

CREATE TABLE IF NOT EXISTS vendor_master (
    vendor_id        VARCHAR(20) PRIMARY KEY,
    vendor_name      VARCHAR(150) NOT NULL,
    tax_id           VARCHAR(13) UNIQUE NOT NULL CHECK (tax_id ~ '^[0-9]{13}$'),
    default_currency VARCHAR(3) NOT NULL DEFAULT 'THB',
    is_active        BOOLEAN NOT NULL DEFAULT TRUE
);

CREATE TABLE IF NOT EXISTS pipeline_runs (
    run_id              UUID PRIMARY KEY,
    started_at          TIMESTAMPTZ NOT NULL,
    finished_at         TIMESTAMPTZ,
    status              VARCHAR(20) NOT NULL CHECK (status IN ('RUNNING', 'COMPLETED', 'FAILED')),
    total_files         INT NOT NULL DEFAULT 0,
    processed_count     INT NOT NULL DEFAULT 0,
    quarantined_count   INT NOT NULL DEFAULT 0,
    duplicate_count     INT NOT NULL DEFAULT 0,
    duration_ms         INT,
    error_rate_pct      NUMERIC(5,2),
    sla_breached        BOOLEAN NOT NULL DEFAULT FALSE,
    sla_reason          TEXT
);

CREATE TABLE IF NOT EXISTS raw_documents (
    file_hash           VARCHAR(64) PRIMARY KEY CHECK (length(file_hash) = 64),
    run_id              UUID NOT NULL REFERENCES pipeline_runs(run_id),
    file_name           VARCHAR(255) NOT NULL,
    file_type           VARCHAR(10) NOT NULL,
    file_size_bytes     INT NOT NULL CHECK (file_size_bytes > 0),
    raw_payload         JSONB,
    processing_status   VARCHAR(20) NOT NULL CHECK (processing_status IN ('PROCESSED', 'QUARANTINED')),
    ingested_at         TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS clean_invoices (
    invoice_pk          BIGSERIAL PRIMARY KEY,
    vendor_id           VARCHAR(20) NOT NULL REFERENCES vendor_master(vendor_id),
    invoice_number      VARCHAR(50) NOT NULL,
    invoice_date        DATE NOT NULL,
    due_date            DATE NOT NULL,
    currency            VARCHAR(3) NOT NULL DEFAULT 'THB',
    subtotal            NUMERIC(14,2) NOT NULL CHECK (subtotal > 0),
    vat_rate            NUMERIC(5,4) NOT NULL DEFAULT 0.0700 CHECK (vat_rate >= 0),
    vat_amount          NUMERIC(14,2) NOT NULL CHECK (vat_amount >= 0),
    total_amount        NUMERIC(14,2) NOT NULL CHECK (total_amount > 0),
    file_hash           VARCHAR(64) UNIQUE NOT NULL REFERENCES raw_documents(file_hash),
    run_id              UUID NOT NULL REFERENCES pipeline_runs(run_id),
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT chk_invoice_dates CHECK (due_date >= invoice_date),
    CONSTRAINT uq_vendor_invoice UNIQUE (vendor_id, invoice_number)
);

CREATE TABLE IF NOT EXISTS quarantine_errors (
    error_id            BIGSERIAL PRIMARY KEY,
    run_id              UUID NOT NULL REFERENCES pipeline_runs(run_id),
    file_name           VARCHAR(255) NOT NULL,
    file_hash           VARCHAR(64),
    file_type           VARCHAR(20),
    error_code          VARCHAR(40) NOT NULL,
    error_detail        TEXT NOT NULL,
    reported_total      NUMERIC(14,2),
    reported_currency   VARCHAR(3),
    raw_payload         JSONB,
    is_resolved         BOOLEAN NOT NULL DEFAULT FALSE,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_raw_docs_run_id ON raw_documents(run_id);
CREATE INDEX IF NOT EXISTS idx_clean_invoices_run_id ON clean_invoices(run_id);
CREATE INDEX IF NOT EXISTS idx_clean_invoices_invoice_number ON clean_invoices(invoice_number);
CREATE INDEX IF NOT EXISTS idx_quarantine_run_id ON quarantine_errors(run_id);
CREATE INDEX IF NOT EXISTS idx_quarantine_error_code ON quarantine_errors(error_code);

INSERT INTO vendor_master (vendor_id, vendor_name, tax_id, default_currency, is_active)
VALUES
    ('V001', 'Siam Industrial Packaging Co., Ltd.', '0105560012341', 'THB', TRUE),
    ('V002', 'Eastern Logistics & Freight Ltd.',    '0105560023452', 'THB', TRUE),
    ('V003', 'Metro Cloud & IT Services Co., Ltd.', '0105560034563', 'THB', TRUE),
    ('V004', 'AgroTech Chemical Supply Co., Ltd.',  '0105560045674', 'THB', TRUE),
    ('V005', 'Bangkok Precision Parts Co., Ltd.',   '0105560056785', 'THB', TRUE),
    ('V006', 'Legacy Suspended Trading Co., Ltd.',  '0105560099999', 'THB', FALSE)
ON CONFLICT (vendor_id) DO NOTHING;
