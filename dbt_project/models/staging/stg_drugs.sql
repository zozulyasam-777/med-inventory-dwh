{{
    config(
        materialized='view'
    )
}}

-- Extract unique drugs from raw data, normalize names
-- This is a "silver" layer: cleaned, deduplicated, with surrogate keys

WITH raw_drugs AS (
    -- Collect all drug names from both sources
    SELECT DISTINCT drug_name_raw AS raw_name
    FROM {{ source('raw', 'stock_snapshot') }}
    
    UNION
    
    SELECT DISTINCT drug_name_raw AS raw_name
    FROM {{ source('raw', 'stock_movement') }}
),

normalized AS (
    -- Clean up names: trim whitespace, normalize case
    SELECT
        raw_name,
        -- Primary name: trimmed and title-cased
        INITCAP(TRIM(raw_name)) AS drug_name,
        -- Check if name looks dirty (has trailing space, all lowercase, etc.)
        CASE 
            WHEN raw_name != TRIM(raw_name) THEN true
            WHEN raw_name = LOWER(raw_name) AND raw_name != INITCAP(raw_name) THEN true
            ELSE false
        END AS was_dirty,
        -- Count how many times this raw name appeared (for QA)
        COUNT(*) OVER (PARTITION BY TRIM(raw_name)) AS occurrence_count
    FROM raw_drugs
),

deduplicated AS (
    -- Group by normalized name to merge variants (e.g., "Инсулин " -> "Инсулин")
    SELECT
        drug_name,
        -- Take the most common raw variant as "canonical"
        MIN(raw_name) AS canonical_raw_name,
        BOOL_OR(was_dirty) AS had_dirty_variants,
        SUM(occurrence_count) AS total_occurrences
    FROM normalized
    GROUP BY drug_name
)

SELECT
    -- Surrogate key: hash of the normalized drug name
    {{ dbt_utils.generate_surrogate_key(['drug_name']) }} AS drug_id,
    drug_name,
    had_dirty_variants,
    total_occurrences,
    CURRENT_TIMESTAMP AS loaded_at
FROM deduplicated
ORDER BY drug_name