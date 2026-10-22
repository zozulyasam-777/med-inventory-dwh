-- =============================================================================
-- med-inventory-dwh : RAW layer initialization
--
-- IMPORTANT: This script runs ONLY on first startup of empty volume.
-- Subsequent schema changes - via migrations, not this file.
--
-- Responsibility:
--   raw      -> created here
--   staging  -> created by dbt
--   marts    -> created by dbt
-- =============================================================================

BEGIN;

CREATE SCHEMA IF NOT EXISTS raw;
CREATE SCHEMA IF NOT EXISTS staging;
CREATE SCHEMA IF NOT EXISTS marts;

-- -----------------------------------------------------------------------------
-- 1. Ingestion log (lineage / audit)
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS raw.ingestion_log (
    id              BIGSERIAL    PRIMARY KEY,
    source_file     TEXT         NOT NULL,
    file_checksum   TEXT,
    loaded_at       TIMESTAMPTZ  NOT NULL DEFAULT now(),
    row_count       INTEGER      NOT NULL DEFAULT 0,
    rejected_count  INTEGER      NOT NULL DEFAULT 0,
    status          TEXT         NOT NULL
                    CHECK (status IN ('LOADED', 'PARTIAL', 'FAILED')),
    error_message   TEXT
);

CREATE INDEX IF NOT EXISTS idx_ingestion_checksum
    ON raw.ingestion_log (file_checksum);

-- -----------------------------------------------------------------------------
-- 2. Stock snapshots (source: stock_snapshot_YYYY-MM-DD.csv)
--    All business fields are TEXT. This is intentional.
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS raw.stock_snapshot (
    id                  BIGSERIAL    PRIMARY KEY,
    batch_id            BIGINT       REFERENCES raw.ingestion_log(id),
    source_file         TEXT         NOT NULL,
    source_row          INTEGER,
    loaded_at           TIMESTAMPTZ  NOT NULL DEFAULT now(),

    snapshot_date_raw   TEXT         NOT NULL,
    drug_name_raw       TEXT         NOT NULL,
    warehouse_name_raw  TEXT         NOT NULL,
    quantity_raw        TEXT,
    notes_raw           TEXT
);

CREATE INDEX IF NOT EXISTS idx_raw_snapshot_file
    ON raw.stock_snapshot (source_file);

CREATE INDEX IF NOT EXISTS idx_raw_snapshot_date
    ON raw.stock_snapshot (snapshot_date_raw);

-- -----------------------------------------------------------------------------
-- 3. Stock movements (source: stock_movements_YYYY-MM-DD.csv)
--    One file = inbound + outbound. Separation by movement_type_raw.
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS raw.stock_movement (
    id                    BIGSERIAL    PRIMARY KEY,
    batch_id              BIGINT       REFERENCES raw.ingestion_log(id),
    source_file           TEXT         NOT NULL,
    source_row            INTEGER,
    loaded_at             TIMESTAMPTZ  NOT NULL DEFAULT now(),

    movement_date_raw     TEXT         NOT NULL,
    drug_name_raw         TEXT         NOT NULL,
    warehouse_name_raw    TEXT         NOT NULL,
    movement_type_raw     TEXT         NOT NULL,
    quantity_raw          TEXT,
    supplier_raw          TEXT,
    invoice_number_raw    TEXT,
    recipient_raw         TEXT
);

CREATE INDEX IF NOT EXISTS idx_raw_movement_file
    ON raw.stock_movement (source_file);

CREATE INDEX IF NOT EXISTS idx_raw_movement_date
    ON raw.stock_movement (movement_date_raw);

COMMIT;
