{{
    config(
        materialized='table'
    )
}}

-- Daily reconciliation: compare calculated closing stock vs actual snapshot
-- 
-- KEY ARCHITECTURAL DECISION: Daily reconciliation, not cumulative.
-- Each day is independent. An error on Jan 5 does not propagate to February.
-- Inventory discrepancy becomes an observable quality metric.
--
-- Formula:
--   calculated_closing = opening_stock + inbound - outbound
--   discrepancy = actual_closing - calculated_closing

WITH daily_movements AS (
    -- Aggregate movements by day, drug, warehouse
    SELECT
        movement_date,
        drug_id,
        warehouse_id,
        SUM(CASE WHEN movement_type = 'IN' THEN quantity ELSE 0 END) AS inbound,
        SUM(CASE WHEN movement_type = 'OUT' THEN quantity ELSE 0 END) AS outbound
    FROM {{ ref('stg_stock_movement') }}
    GROUP BY movement_date, drug_id, warehouse_id
),

daily_snapshots AS (
    -- Get actual stock from snapshots
    SELECT
        snapshot_date,
        drug_id,
        warehouse_id,
        quantity AS actual_closing
    FROM {{ ref('stg_stock_snapshot') }}
),

-- Get opening stock: previous day's snapshot
opening_stock AS (
    SELECT
        snapshot_date + INTERVAL '1 day' AS current_date,
        drug_id,
        warehouse_id,
        quantity AS opening_stock
    FROM {{ ref('stg_stock_snapshot') }}
),

reconciliation AS (
    SELECT
        -- Date and dimensions
        COALESCE(dm.movement_date, ds.snapshot_date) AS report_date,
        COALESCE(dm.drug_id, ds.drug_id) AS drug_id,
        COALESCE(dm.warehouse_id, ds.warehouse_id) AS warehouse_id,
        
        -- Reference data for readability
        d.drug_name,
        w.warehouse_name,
        
        -- Actual values
        os.opening_stock,
        COALESCE(dm.inbound, 0) AS inbound,
        COALESCE(dm.outbound, 0) AS outbound,
        ds.actual_closing,
        
        -- Calculated values
        COALESCE(os.opening_stock, 0) 
            + COALESCE(dm.inbound, 0) 
            - COALESCE(dm.outbound, 0) AS calculated_closing,
        
        -- Discrepancy
        ds.actual_closing - (
            COALESCE(os.opening_stock, 0) 
            + COALESCE(dm.inbound, 0) 
            - COALESCE(dm.outbound, 0)
        ) AS discrepancy
        
    FROM daily_snapshots ds
    FULL OUTER JOIN daily_movements dm 
        ON ds.snapshot_date = dm.movement_date 
        AND ds.drug_id = dm.drug_id 
        AND ds.warehouse_id = dm.warehouse_id
    LEFT JOIN opening_stock os
        ON COALESCE(dm.movement_date, ds.snapshot_date) = os.current_date
        AND COALESCE(dm.drug_id, ds.drug_id) = os.drug_id
        AND COALESCE(dm.warehouse_id, ds.warehouse_id) = os.warehouse_id
    LEFT JOIN {{ ref('stg_drugs') }} d 
        ON COALESCE(dm.drug_id, ds.drug_id) = d.drug_id
    LEFT JOIN {{ ref('stg_warehouses') }} w 
        ON COALESCE(dm.warehouse_id, ds.warehouse_id) = w.warehouse_id
)

SELECT
    report_date,
    drug_id,
    warehouse_id,
    drug_name,
    warehouse_name,
    opening_stock,
    inbound,
    outbound,
    calculated_closing,
    actual_closing,
    discrepancy,
    -- Classify discrepancy severity
    CASE 
        WHEN discrepancy IS NULL THEN 'NO_DATA'
        WHEN discrepancy = 0 THEN 'OK'
        WHEN ABS(discrepancy) <= 5 THEN 'WARNING'
        ELSE 'CRITICAL'
    END AS status
FROM reconciliation
WHERE report_date IS NOT NULL
ORDER BY report_date DESC, drug_name, warehouse_name
