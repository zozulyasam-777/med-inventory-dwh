{{
    config(
        materialized='view'
    )
}}

-- Extract unique warehouses from raw data, normalize names

WITH raw_warehouses AS (
    SELECT DISTINCT warehouse_name_raw AS raw_name
    FROM {{ source('raw', 'stock_snapshot') }}
    
    UNION
    
    SELECT DISTINCT warehouse_name_raw AS raw_name
    FROM {{ source('raw', 'stock_movement') }}
),

normalized AS (
    SELECT
        raw_name,
        INITCAP(TRIM(raw_name)) AS warehouse_name,
        CASE 
            WHEN raw_name != TRIM(raw_name) THEN true
            WHEN raw_name = LOWER(raw_name) AND raw_name != INITCAP(raw_name) THEN true
            ELSE false
        END AS was_dirty,
        COUNT(*) OVER (PARTITION BY TRIM(raw_name)) AS occurrence_count
    FROM raw_warehouses
),

deduplicated AS (
    SELECT
        warehouse_name,
        MIN(raw_name) AS canonical_raw_name,
        BOOL_OR(was_dirty) AS had_dirty_variants,
        SUM(occurrence_count) AS total_occurrences
    FROM normalized
    GROUP BY warehouse_name
)

SELECT
    {{ dbt_utils.generate_surrogate_key(['warehouse_name']) }} AS warehouse_id,
    warehouse_name,
    had_dirty_variants,
    total_occurrences,
    CURRENT_TIMESTAMP AS loaded_at
FROM deduplicated
ORDER BY warehouse_name