# Data Architecture

## Core Principle
Raw data is never modified. Cleaning and calculations happen only in dbt.
Stock discrepancies are quality metrics, not errors to hide.

## RAW Layer (created by init-db.sql, written by Python ingester)

### raw.ingestion_log
Tracks every file load for audit and lineage.
- id, source_file, file_checksum, loaded_at
- row_count, rejected_count, status, error_message
- status: LOADED | PARTIAL | FAILED

### raw.stock_snapshot
Daily inventory snapshots from CSV. All business fields are TEXT intentionally.
- id, batch_id, source_file, source_row, loaded_at
- snapshot_date_raw, drug_name_raw, warehouse_name_raw
- quantity_raw, notes_raw

### raw.stock_movement
Daily movements (inbound + outbound) from CSV. Separation by movement_type_raw.
- id, batch_id, source_file, source_row, loaded_at
- movement_date_raw, drug_name_raw, warehouse_name_raw
- movement_type_raw, quantity_raw
- supplier_raw, invoice_number_raw, recipient_raw

## STAGING Layer (created by dbt)

### staging.dim_drugs
Normalized drug reference.
- drug_id (INTEGER PK)
- drug_name (TEXT UNIQUE) — normalized name
- is_active (BOOLEAN)

### staging.dim_warehouses
Warehouse reference.
- warehouse_id (INTEGER PK)
- warehouse_name (TEXT UNIQUE)

### staging.fct_stock_snapshots
Cleaned daily snapshots with proper types and foreign keys.
- snapshot_date (DATE)
- drug_id (INTEGER FK)
- warehouse_id (INTEGER FK)
- quantity (INTEGER)
- source_file (TEXT)
- PK: (snapshot_date, drug_id, warehouse_id)

### staging.fct_stock_movements
Cleaned movements with normalized types.
- movement_id (BIGINT PK)
- movement_date (DATE)
- drug_id (INTEGER FK)
- warehouse_id (INTEGER FK)
- movement_type (TEXT) — CHECK IN ('IN', 'OUT')
- quantity (INTEGER) — CHECK > 0
- supplier (TEXT)
- invoice_number (TEXT)
- recipient (TEXT)
- source_file (TEXT)

## MARTS Layer (created by dbt)

### marts.mart_demand_and_coverage
Business-ready view for demand planning and reorder decisions.
- report_date, drug_id, warehouse_id, drug_name, warehouse_name
- actual_stock (current inventory)
- avg_daily_out_14d (14-day rolling average outbound)
- coverage_days (how many days stock will last)
- lead_time_days (supplier delivery time)
- reorder_point (when to place order)
- needs_reorder (BOOLEAN flag)

### marts.mart_reconciliation
Daily balance check: opening + inbound - outbound vs closing.
- report_date, drug_id, warehouse_id
- opening_stock (previous day snapshot)
- inbound (SUM of IN movements for the day)
- outbound (SUM of OUT movements for the day)
- calculated_closing (opening + inbound - outbound)
- actual_closing (from snapshot)
- discrepancy (actual - calculated)
- status (OK | WARNING | CRITICAL)

## Key Architectural Decision: Daily Reconciliation

**We do NOT:**
cumulative_sum(all movements from history)

**We DO:**
opening_stock (fact) + inbound (day) - outbound (day) vs closing_stock (fact)


**Why:**
- Each day is independent
- Error on Jan 5 does not propagate to February
- Inventory discrepancy becomes an observable quality metric
- No need to invent "write-off acts" to balance the books

## Reference Data Strategy

- `dim_drugs` and `dim_warehouses` are built from raw data (DISTINCT + normalization)
- Business configuration (lead_time_days, safety_stock_days) comes via dbt seed files
- No UI for data entry — this is analytics configuration, not a WMS
- Seeds are version-controlled and reviewed like code

