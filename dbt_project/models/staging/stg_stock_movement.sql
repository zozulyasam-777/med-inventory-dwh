{{
    config(
        materialized='view'
    )
}}

-- Clean stock movements: convert types, normalize movement_type, 
-- filter invalid rows, DEDUPLICATE

WITH source AS (
    SELECT * FROM {{ source('raw', 'stock_movement') }}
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
            WHEN movement_date_raw ~ '^\d{4}-\d{2}-\d{2}$' 
            THEN movement_date_raw::DATE
            ELSE NULL
        END AS movement_date,
        
        -- Normalize drug name
        INITCAP(TRIM(drug_name_raw)) AS drug_name,
        
        -- Normalize warehouse name
        INITCAP(TRIM(warehouse_name_raw)) AS warehouse_name,
        
        -- Normalize movement_type: 'in' → 'IN', 'out' → 'OUT'
        UPPER(TRIM(movement_type_raw)) AS movement_type,
        
        -- Convert quantity from TEXT to INTEGER
        CASE 
            WHEN quantity_raw ~ '^\d+$' 
            THEN quantity_raw::INTEGER
            ELSE NULL
        END AS quantity,
        
        -- Clean supplier, invoice_number, recipient
        NULLIF(TRIM(supplier_raw), '') AS supplier,
        NULLIF(TRIM(invoice_number_raw), '') AS invoice_number,
        NULLIF(TRIM(recipient_raw), '') AS recipient,
        
        -- Keep original raw values for debugging
        movement_date_raw,
        drug_name_raw,
        warehouse_name_raw,
        movement_type_raw,
        quantity_raw,
        
        -- Flag if this row had any data quality issues
        CASE 
            WHEN movement_date_raw !~ '^\d{4}-\d{2}-\d{2}$' THEN true
            WHEN quantity_raw !~ '^\d+$' THEN true
            WHEN drug_name_raw != INITCAP(TRIM(drug_name_raw)) THEN true
            WHEN warehouse_name_raw != INITCAP(TRIM(warehouse_name_raw)) THEN true
            WHEN movement_type_raw NOT IN ('in', 'out', 'IN', 'OUT') THEN true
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

-- DEDUPLICATION: keep only one row per unique movement
-- Priority: valid quantity first, then no quality issues, then latest id
deduplicated AS (
    SELECT
        *,
        ROW_NUMBER() OVER (
            PARTITION BY movement_date, drug_id, warehouse_id, movement_type, quantity
            ORDER BY 
                CASE WHEN quantity IS NOT NULL THEN 0 ELSE 1 END,
                CASE WHEN had_quality_issues = false THEN 0 ELSE 1 END,
                id DESC
        ) AS rn
    FROM linked
    WHERE movement_date IS NOT NULL 
      AND quantity IS NOT NULL
      AND quantity > 0
      AND drug_id IS NOT NULL
      AND warehouse_id IS NOT NULL
      AND movement_type IN ('IN', 'OUT')
)

SELECT
    {{ dbt_utils.generate_surrogate_key([
        'id', 
        'movement_date', 
        'drug_id', 
        'warehouse_id', 
        'movement_type'
    ]) }} AS movement_id,
    batch_id,
    source_file,
    source_row,
    loaded_at,
    movement_date,
    drug_id,
    warehouse_id,
    movement_type,
    quantity,
    supplier,
    invoice_number,
    recipient,
    had_quality_issues,
    movement_date_raw,
    drug_name_raw,
    warehouse_name_raw,
    movement_type_raw,
    quantity_raw
FROM deduplicated
WHERE rn = 1
ORDER BY movement_date, drug_id, warehouse_id