-- src/pg_schema.sql — Production PostgreSQL 16 + pgvector Schema
-- Mounted into docker-entrypoint-initdb.d in docker-compose.yml

CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE IF NOT EXISTS material_pricing (
    sku_id              TEXT PRIMARY KEY,
    description         TEXT NOT NULL,
    unit_price          DOUBLE PRECISION NOT NULL,
    currency            TEXT DEFAULT 'INR',
    product_family      TEXT DEFAULT 'LT_POWER',
    voltage_kv          DOUBLE PRECISION DEFAULT 1.1,
    conductor_material  TEXT DEFAULT 'CU',
    formation_type      TEXT DEFAULT 'CORE',
    cores               INTEGER DEFAULT 1,
    cross_section_sqmm  DOUBLE PRECISION DEFAULT 4.0,
    insulation          TEXT DEFAULT 'PVC',
    armour_type         TEXT DEFAULT 'UNARMOURED',
    sheath_type         TEXT DEFAULT 'PVC',
    screening           TEXT DEFAULT 'NONE',
    standard_code       TEXT DEFAULT 'IS 694',
    metal_wt_kg_per_km  DOUBLE PRECISION DEFAULT 35.0,
    std_drum_m          INTEGER DEFAULT 500,
    hsn_code            TEXT DEFAULT '854449',
    embedding           vector(384)
);

CREATE INDEX IF NOT EXISTS idx_material_family_voltage
    ON material_pricing (product_family, voltage_kv, cross_section_sqmm);

CREATE TABLE IF NOT EXISTS service_pricing (
    service_id       TEXT PRIMARY KEY,
    description      TEXT NOT NULL,
    cost             DOUBLE PRECISION NOT NULL,
    category         TEXT DEFAULT 'ACCEPTANCE_TEST',
    trigger_phrases  TEXT DEFAULT '',
    billing_basis    TEXT DEFAULT 'FLAT'
);

CREATE TABLE IF NOT EXISTS tender_feed (
    tender_id           TEXT PRIMARY KEY,
    ref_no              TEXT,
    title               TEXT NOT NULL,
    authority           TEXT,
    portal              TEXT,
    url                 TEXT,
    local_file_path     TEXT,
    deadline            TEXT,
    relevance_score     INTEGER DEFAULT 0,
    pqr_summary         TEXT DEFAULT '',
    corrigendum_note    TEXT DEFAULT '',
    source_type         TEXT DEFAULT 'PORTAL',
    lifecycle_status    TEXT DEFAULT 'ACTIVE',
    content_hash        TEXT DEFAULT '',
    discovered_at       TEXT DEFAULT (NOW() AT TIME ZONE 'UTC')::TEXT
);

CREATE TABLE IF NOT EXISTS rejected_tenders (
    reject_id           TEXT PRIMARY KEY,
    portal              TEXT NOT NULL,
    title               TEXT NOT NULL,
    url                 TEXT DEFAULT '',
    rejection_reason    TEXT NOT NULL,
    relevance_score     INTEGER DEFAULT 0,
    rejected_at         TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS bid_jobs (
    job_id                  TEXT PRIMARY KEY,
    status                  TEXT NOT NULL,
    mode                    TEXT DEFAULT 'simulation',
    current_node            TEXT,
    progress_pct            INTEGER DEFAULT 0,
    rfp_data_json           TEXT DEFAULT '{}',
    selected_sku_json       TEXT DEFAULT '[]',
    final_quote_json        TEXT DEFAULT '{}',
    pqr_report_json         TEXT DEFAULT '{}',
    commercial_params_json  TEXT DEFAULT '{}',
    draft_response          TEXT DEFAULT '',
    technical_feedback      TEXT DEFAULT '',
    sku_overrides_json      TEXT DEFAULT '{}',
    needs_human_review      INTEGER DEFAULT 0,
    created_by              TEXT DEFAULT 'system',
    error                   TEXT,
    created_at              TEXT NOT NULL,
    completed_at            TEXT
);

CREATE TABLE IF NOT EXISTS company_profile (
    id                  INTEGER PRIMARY KEY,
    company_name        TEXT NOT NULL,
    max_voltage_kv      DOUBLE PRECISION DEFAULT 132.0,
    annual_turnover_cr  DOUBLE PRECISION DEFAULT 850.0,
    years_experience    INTEGER DEFAULT 18,
    past_supply_km      DOUBLE PRECISION DEFAULT 4200.0,
    rdso_approved       INTEGER DEFAULT 1,
    iso_certified       INTEGER DEFAULT 1,
    plant_location      TEXT DEFAULT 'Bhiwadi & Vadodara Works, India',
    default_margin_pct  DOUBLE PRECISION DEFAULT 22.0,
    updated_at          TEXT
);

CREATE TABLE IF NOT EXISTS certificate_vault (
    cert_id             TEXT PRIMARY KEY,
    cert_type           TEXT NOT NULL,
    standard_code       TEXT NOT NULL,
    title               TEXT NOT NULL,
    issuing_body        TEXT NOT NULL,
    certificate_no      TEXT NOT NULL,
    valid_from          TEXT,
    valid_until         TEXT NOT NULL,
    max_voltage_kv      DOUBLE PRECISION DEFAULT 1.1,
    file_path           TEXT DEFAULT '',
    status              TEXT DEFAULT 'ACTIVE',
    created_at          TEXT
);

CREATE TABLE IF NOT EXISTS users (
    user_id             TEXT PRIMARY KEY,
    email               TEXT UNIQUE NOT NULL,
    full_name           TEXT NOT NULL,
    role                TEXT NOT NULL,
    password_hash       TEXT NOT NULL,
    is_active           INTEGER DEFAULT 1,
    created_at          TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS audit_logs (
    log_id              TEXT PRIMARY KEY,
    timestamp           TEXT NOT NULL,
    user_email          TEXT NOT NULL,
    user_role           TEXT NOT NULL,
    action              TEXT NOT NULL,
    resource_type       TEXT NOT NULL,
    resource_id         TEXT DEFAULT '',
    details_json        TEXT DEFAULT '{}'
);

CREATE INDEX IF NOT EXISTS idx_audit_timestamp ON audit_logs (timestamp DESC);

CREATE TABLE IF NOT EXISTS scheduler_runs (
    run_id              TEXT PRIMARY KEY,
    trigger_type        TEXT NOT NULL,
    portals_json        TEXT DEFAULT '[]',
    tenders_found       INTEGER DEFAULT 0,
    corrigenda_detected INTEGER DEFAULT 0,
    status              TEXT NOT NULL,
    error               TEXT DEFAULT '',
    started_at          TEXT NOT NULL,
    finished_at         TEXT
);

CREATE TABLE IF NOT EXISTS document_chunks (
    chunk_id            TEXT PRIMARY KEY,
    collection_name     TEXT NOT NULL,
    rfp_id              TEXT DEFAULT '',
    source_file         TEXT NOT NULL,
    section             TEXT DEFAULT '',
    content             TEXT NOT NULL,
    embedding           vector(384),
    created_at          TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_doc_chunks_rfp ON document_chunks (collection_name, rfp_id);
CREATE INDEX IF NOT EXISTS idx_doc_chunks_embedding
    ON document_chunks USING hnsw (embedding vector_cosine_ops);
