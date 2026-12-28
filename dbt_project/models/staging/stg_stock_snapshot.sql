{{
    config(
        materialized='view'
    )
}}

-- Clean stock snapshots: convert types, link to dimensions, DEDUPLICATE
-- Keep only one row per (date, drug, warehouse) — prefer the one with valid quantity

WITH source AS (
    SELECT * FROM {{ source('raw', 'stock_snapshot') }}
),

cleaned AS (
    SELECT
        id,
        batch_id,
        source_file,
        source_row,
        loaded_at,
        
        -- Convert date from TEXT to DATE
        CASE 
            WHEN snapshot_date_raw ~ '^\d{4}-\d{2}-\d{2}$' 
            THEN snapshot_date_raw::DATE
            ELSE NULL
        END AS snapshot_date,
        
        -- Normalize drug name
        INITCAP(TRIM(drug_name_raw)) AS drug_name,
        
        -- Normalize warehouse name
        INITCAP(TRIM(warehouse_name_raw)) AS warehouse_name,
        
        -- Convert quantity from TEXT to INTEGER
        CASE 
            WHEN quantity_raw ~ '^\d+$' 
            THEN quantity_raw::INTEGER
            ELSE NULL
        END AS quantity,
        
        -- Keep original raw values for debugging
        snapshot_date_raw,
        drug_name_raw,
        warehouse_name_raw,
        quantity_raw,
        notes_raw,
        
        -- Flag if this row had any data quality issues
        CASE 
            WHEN snapshot_date_raw !~ '^\d{4}-\d{2}-\d{2}$' THEN true
            WHEN quantity_raw !~ '^\d+$' THEN true
            WHEN drug_name_raw != INITCAP(TRIM(drug_name_raw)) THEN true
            WHEN warehouse_name_raw != INITCAP(TRIM(warehouse_name_raw)) THEN true
            ELSE false
        END AS had_quality_issues
    FROM source
),

linked AS (
    SELECT
        c.*,
        d.drug_id,
        w.warehouse_id
    FROM cleaned c
    LEFT JOIN {{ ref('stg_drugs') }} d 
        ON c.drug_name = d.drug_name
    LEFT JOIN {{ ref('stg_warehouses') }} w 
        ON c.warehouse_name = w.warehouse_name
),

-- DEDUPLICATION: keep only one row per (date, drug, warehouse)
-- Priority: rows with valid quantity first, then by id (latest wins)
deduplicated AS (
    SELECT
        *,
        ROW_NUMBER() OVER (
            PARTITION BY snapshot_date, drug_id, warehouse_id
            ORDER BY 
                -- Prefer rows with valid quantity
                CASE WHEN quantity IS NOT NULL THEN 0 ELSE 1 END,
                -- Then prefer rows without quality issues
                CASE WHEN had_quality_issues = false THEN 0 ELSE 1 END,
                -- Finally, prefer later rows (higher id = later load)
                id DESC
        ) AS rn
    FROM linked
    WHERE snapshot_date IS NOT NULL 
      AND drug_id IS NOT NULL
      AND warehouse_id IS NOT NULL
)

SELECT
    id AS snapshot_id,
    batch_id,
    source_file,
    source_row,
    loaded_at,
    snapshot_date,
    drug_id,
    warehouse_id,
    quantity,
    had_quality_issues,
    -- Keep raw values for audit trail
    snapshot_date_raw,
    drug_name_raw,
    warehouse_name_raw,
    quantity_raw
FROM deduplicated
WHERE rn = 1
ORDER BY snapshot_date, drug_id, warehouse_id