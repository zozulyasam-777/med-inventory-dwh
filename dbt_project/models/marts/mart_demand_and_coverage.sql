{{
    config(
        materialized='table'
    )
}}

-- Demand and Coverage Analysis
-- 
-- This mart answers the key warehouse question: "How much to order and when?"
-- 
-- KEY METRICS:
-- - avg_daily_demand: Average consumption over last 30 days
-- - safety_stock: Buffer for demand variability (95% service level)
-- - reorder_point: When to place new order
-- - days_of_supply: How many days current stock will last
-- - coverage_status: Actionable recommendation (OK / LOW / CRITICAL / OVERSTOCK)
--
-- BUSINESS PARAMETERS (can be adjusted):
-- - lookback_days: 30 (window for demand calculation)
-- - lead_time_days: 7 (days to receive new order)
-- - service_level: 0.95 (z-score = 1.65 for 95%)

WITH daily_demand AS (
    -- Calculate daily outbound demand per drug/warehouse
    SELECT
        movement_date,
        drug_id,
        warehouse_id,
        SUM(CASE WHEN movement_type = 'OUT' THEN quantity ELSE 0 END) AS daily_outbound
    FROM {{ ref('stg_stock_movement') }}
    WHERE movement_date >= CURRENT_DATE - INTERVAL '30 days'
    GROUP BY movement_date, drug_id, warehouse_id
),

demand_stats AS (
    -- Calculate rolling statistics over 30-day window
    SELECT
        drug_id,
        warehouse_id,
        AVG(daily_outbound) AS avg_daily_demand,
        STDDEV(daily_outbound) AS demand_stddev,
        COUNT(DISTINCT movement_date) AS active_days,
        MAX(movement_date) AS last_movement_date
    FROM daily_demand
    GROUP BY drug_id, warehouse_id
),

current_stock AS (
    -- Get latest snapshot for each drug/warehouse
    SELECT DISTINCT ON (drug_id, warehouse_id)
        drug_id,
        warehouse_id,
        quantity AS current_stock,
        snapshot_date AS last_snapshot_date
    FROM {{ ref('stg_stock_snapshot') }}
    ORDER BY drug_id, warehouse_id, snapshot_date DESC
),

coverage_calc AS (
    -- Calculate base metrics
    SELECT
        ds.drug_id,
        ds.warehouse_id,
        d.drug_name,
        w.warehouse_name,
        
        ROUND((ds.avg_daily_demand)::NUMERIC, 2) AS avg_daily_demand,
        ROUND((ds.demand_stddev)::NUMERIC, 2) AS demand_stddev,
        ds.active_days,
        ds.last_movement_date,
        
        cs.current_stock,
        cs.last_snapshot_date,
        
        7 AS lead_time_days,
        1.65 AS z_score,
        
        ROUND(
            (1.65 * COALESCE(ds.demand_stddev, 0) * SQRT(7))::NUMERIC, 
            2
        ) AS safety_stock,
        
        ROUND(
            (ds.avg_daily_demand * 7 + 1.65 * COALESCE(ds.demand_stddev, 0) * SQRT(7))::NUMERIC, 
            2
        ) AS reorder_point,
        
        CASE 
            WHEN ds.avg_daily_demand > 0 
            THEN ROUND((cs.current_stock / ds.avg_daily_demand)::NUMERIC, 1)
            ELSE NULL
        END AS days_of_supply
        
    FROM demand_stats ds
    LEFT JOIN current_stock cs 
        ON ds.drug_id = cs.drug_id 
        AND ds.warehouse_id = cs.warehouse_id
    LEFT JOIN {{ ref('stg_drugs') }} d ON ds.drug_id = d.drug_id
    LEFT JOIN {{ ref('stg_warehouses') }} w ON ds.warehouse_id = w.warehouse_id
),

-- NEW CTE: compute status and recommendation as regular columns
final_calc AS (
    SELECT
        drug_id,
        warehouse_id,
        drug_name,
        warehouse_name,
        avg_daily_demand,
        demand_stddev,
        active_days,
        last_movement_date,
        current_stock,
        last_snapshot_date,
        safety_stock,
        reorder_point,
        days_of_supply,
        
        CASE 
            WHEN days_of_supply IS NULL THEN 'NO_DATA'
            WHEN days_of_supply <= 7 THEN 'CRITICAL'
            WHEN days_of_supply <= 14 THEN 'LOW'
            WHEN days_of_supply <= 30 THEN 'OK'
            WHEN days_of_supply > 60 THEN 'OVERSTOCK'
            ELSE 'OK'
        END AS coverage_status,
        
        CASE 
            WHEN days_of_supply IS NULL THEN 'No movement data available'
            WHEN days_of_supply <= 7 THEN 'URGENT: Place order now'
            WHEN days_of_supply <= 14 THEN 'Place order within 3 days'
            WHEN current_stock <= reorder_point THEN 'Consider placing order'
            WHEN days_of_supply > 60 THEN 'Review: excess inventory'
            ELSE 'Stock level adequate'
        END AS recommendation
        
    FROM coverage_calc
)

SELECT
    drug_id,
    warehouse_id,
    drug_name,
    warehouse_name,
    avg_daily_demand,
    demand_stddev,
    active_days,
    last_movement_date,
    current_stock,
    last_snapshot_date,
    safety_stock,
    reorder_point,
    days_of_supply,
    coverage_status,
    recommendation,
    CURRENT_TIMESTAMP AS calculated_at
FROM final_calc
ORDER BY 
    CASE coverage_status
        WHEN 'CRITICAL' THEN 1
        WHEN 'LOW' THEN 2
        WHEN 'OK' THEN 3
        WHEN 'OVERSTOCK' THEN 4
        ELSE 5
    END,
    days_of_supply ASC,
    drug_name,
    warehouse_name