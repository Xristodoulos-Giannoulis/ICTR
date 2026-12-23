-- ===========================================================================
-- etl/schema.sql
-- Canonical ETL schema for the ICTR project (Synthea first, MIMIC-IV later).
--
-- Primary target : PostgreSQL 15+
-- Local analytics: DuckDB (same DDL; JSON instead of JSONB)
--
-- Apply to an empty schema:
--   psql -U postgres -d ictr -f etl/schema.sql
--   duckdb ictr_local.duckdb -c ".read etl/schema.sql"
--
-- Contract and column semantics: docs/schema.md
-- ===========================================================================

CREATE SCHEMA IF NOT EXISTS ictr;

-- ---------------------------------------------------------------------------
-- 1. patient
-- Grain: one row per patient. Current-state demographics (see docs/schema.md).
-- ---------------------------------------------------------------------------
CREATE TABLE ictr.patient (
    patient_id           UUID PRIMARY KEY,
    birthdate            DATE,
    deathdate            DATE,
    gender               TEXT,
    race                 TEXT,
    ethnicity            TEXT,
    marital_status       TEXT,
    birthplace           TEXT,
    address              TEXT,
    city                 TEXT,
    state                TEXT,
    county               TEXT,
    fips                 TEXT,
    zip                  TEXT,
    lat                  DOUBLE PRECISION,
    lon                  DOUBLE PRECISION,
    healthcare_expenses  NUMERIC(14, 2),
    healthcare_coverage  NUMERIC(14, 2),
    income               NUMERIC(14, 2),
    source_file          TEXT   NOT NULL,
    source_row           BIGINT NOT NULL,
    CONSTRAINT patient_death_after_birth
        CHECK (deathdate IS NULL OR birthdate IS NULL OR deathdate >= birthdate),
    CONSTRAINT patient_lat_range CHECK (lat IS NULL OR lat BETWEEN -90 AND 90),
    CONSTRAINT patient_lon_range CHECK (lon IS NULL OR lon BETWEEN -180 AND 180)
);

-- ---------------------------------------------------------------------------
-- 2. encounter
-- Grain: one row per encounter.
-- encounter_class is the Service proxy (see docs/schema.md, section 6).
-- ---------------------------------------------------------------------------
CREATE TABLE ictr.encounter (
    encounter_id        UUID PRIMARY KEY,
    patient_id          UUID NOT NULL REFERENCES ictr.patient (patient_id),
    start_ts            TIMESTAMPTZ NOT NULL,
    stop_ts             TIMESTAMPTZ,
    encounter_class     TEXT NOT NULL,
    code                TEXT,
    description         TEXT,
    reason_code         TEXT,
    reason_description  TEXT,
    organization_id     UUID,
    provider_id         UUID,
    payer_id            UUID,
    base_encounter_cost NUMERIC(14, 2),
    total_claim_cost    NUMERIC(14, 2),
    payer_coverage      NUMERIC(14, 2),
    source_file         TEXT   NOT NULL,
    source_row          BIGINT NOT NULL,
    CONSTRAINT encounter_time_order CHECK (stop_ts IS NULL OR stop_ts >= start_ts)
);

-- ---------------------------------------------------------------------------
-- 3. clinical_item
-- Grain: one row per item instance from any clinical source table.
-- item_id = source_table || ':' || source_row  (deterministic).
-- item_type: condition | medication | observation | procedure | immunization
--            | device | supply | allergy | care_plan | imaging_study
-- Date-only sources use timestamp_precision = 'date' (00:00 UTC anchor).
-- ---------------------------------------------------------------------------
CREATE TABLE ictr.clinical_item (
    item_id             TEXT PRIMARY KEY,
    patient_id          UUID NOT NULL REFERENCES ictr.patient (patient_id),
    encounter_id        UUID REFERENCES ictr.encounter (encounter_id),
    item_type           TEXT NOT NULL,
    source_table        TEXT NOT NULL,
    source_row          BIGINT NOT NULL,
    source_vocabulary   TEXT NOT NULL,
    source_code         TEXT NOT NULL,
    description         TEXT,
    start_ts            TIMESTAMPTZ NOT NULL,
    stop_ts             TIMESTAMPTZ,
    timestamp_precision TEXT NOT NULL,
    category            TEXT,
    value               TEXT,
    units               TEXT,
    value_type          TEXT,
    reason_code         TEXT,
    reason_description  TEXT,
    details             JSON,
    CONSTRAINT clinical_item_source_unique UNIQUE (source_table, source_row),
    CONSTRAINT clinical_item_precision
        CHECK (timestamp_precision IN ('date', 'datetime'))
);

-- ---------------------------------------------------------------------------
-- 4. claim / claim_line
-- Financial and administrative records; not used for clinical relevance.
-- ---------------------------------------------------------------------------
CREATE TABLE ictr.claim (
    claim_id                  UUID PRIMARY KEY,
    patient_id                UUID NOT NULL REFERENCES ictr.patient (patient_id),
    encounter_id              UUID REFERENCES ictr.encounter (encounter_id),
    provider_id               UUID,
    supervising_provider_id   UUID,
    referring_provider_id     UUID,
    primary_insurance_id      UUID,
    secondary_insurance_id    UUID,
    department_id             TEXT,
    patient_department_id     TEXT,
    appointment_id            UUID,
    current_illness_ts        TIMESTAMPTZ,
    service_ts                TIMESTAMPTZ,
    status1                   TEXT,
    status2                   TEXT,
    statusp                   TEXT,
    outstanding1              NUMERIC(14, 2),
    outstanding2              NUMERIC(14, 2),
    outstandingp              NUMERIC(14, 2),
    diagnosis_codes           JSON,
    details                   JSON,
    source_file               TEXT   NOT NULL,
    source_row                BIGINT NOT NULL
);

CREATE TABLE ictr.claim_line (
    claim_line_id         UUID PRIMARY KEY,
    claim_id              UUID NOT NULL REFERENCES ictr.claim (claim_id),
    patient_id            UUID NOT NULL REFERENCES ictr.patient (patient_id),
    line_type             TEXT,
    amount                NUMERIC(14, 2),
    method                TEXT,
    from_ts               TIMESTAMPTZ,
    to_ts                 TIMESTAMPTZ,
    place_of_service      UUID,
    procedure_code        TEXT,
    units                 NUMERIC(14, 2),
    unit_amount           NUMERIC(14, 2),
    payments              NUMERIC(14, 2),
    adjustments           NUMERIC(14, 2),
    transfers             NUMERIC(14, 2),
    outstanding           NUMERIC(14, 2),
    details               JSON,
    source_file           TEXT   NOT NULL,
    source_row            BIGINT NOT NULL
);

-- ---------------------------------------------------------------------------
-- 5. concept
-- Grain: one row per (vocabulary, code). Populated in Step 3 (Normalize).
-- ---------------------------------------------------------------------------
CREATE TABLE ictr.concept (
    vocabulary     TEXT NOT NULL,
    code           TEXT NOT NULL,
    display        TEXT,
    umls_cui       TEXT,
    semantic_group TEXT,
    preferred_name TEXT,
    PRIMARY KEY (vocabulary, code)
);

-- ---------------------------------------------------------------------------
-- 6. etl_manifest
-- One row per source file per loader run; pins results to an exact dataset.
-- ---------------------------------------------------------------------------
CREATE TABLE ictr.etl_manifest (
    run_id      UUID   NOT NULL,
    source_file TEXT   NOT NULL,
    sha256      TEXT   NOT NULL,
    row_count   BIGINT NOT NULL,
    loaded_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (run_id, source_file),
    CONSTRAINT manifest_sha256_len CHECK (length(sha256) = 64)
);

-- ---------------------------------------------------------------------------
-- Indexes for the access patterns we expect (patient timeline, visit slice,
-- item type, code lookup, claim joins).
-- ---------------------------------------------------------------------------
CREATE INDEX encounter_patient_start_idx
    ON ictr.encounter (patient_id, start_ts);

CREATE INDEX clinical_item_patient_start_idx
    ON ictr.clinical_item (patient_id, start_ts);

CREATE INDEX clinical_item_encounter_idx
    ON ictr.clinical_item (encounter_id);

CREATE INDEX clinical_item_type_idx
    ON ictr.clinical_item (item_type);

CREATE INDEX clinical_item_code_idx
    ON ictr.clinical_item (source_vocabulary, source_code);

CREATE INDEX claim_patient_idx ON ictr.claim (patient_id);
CREATE INDEX claim_encounter_idx ON ictr.claim (encounter_id);
CREATE INDEX claim_line_claim_idx ON ictr.claim_line (claim_id);
CREATE INDEX concept_umls_idx ON ictr.concept (umls_cui);
