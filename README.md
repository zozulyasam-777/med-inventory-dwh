# med-inventory-dwh

DWH-a pipeline for a pharmaceutical warehouse. Solves the problem of reconstructing the movements of goods (income/expense) based on daily CSV snapshots of balances and the transaction log.

## Stack

- **PostgreSQL 16** —  data warehouse (three schemas: : `raw`, `staging`, `marts`)
- **dbt-core 1.9** — transformations and data quality tests
- **Prefect 3.x** — ETL pipeline orchestration
- **Metabase** — BI-visualization of storefronts
- **Docker Compose** — local deployment

## Architecture
 -CSV-files → ETL-container → PostgreSQL (raw → staging → marts) → Metabase

##Prefect (orchestration)

ree-layer architecture (Medallion):
- **raw** - raw data "as is" from sources (TEXT fields, without validation)
- **staging** — cleaned reference books and facts (types given, normalized names)
- **marts** — showcases for BI: demand, coverage, reconciliation of discrepancies


##  Key architectural decision

**Reconciliation by day, not cumulatively.**

The discrepancy is calculated as: opening_stock + inbound - outbound ≠ closing_stock
Every day is independent. A one-day error does not apply to future periods. The inventory difference becomes an observable metric of data quality, rather than a problem that needs to be "hidden."

## Quick start

``bash
make init # create .env from template
make up # assemble and upgrade all services
make smoke # check the integrity of the infrastructure
make dbt-debug # check the dbt connection to the database
make dbt-run # run transformations
make dbt-test # run quality tests

## After the launch:

-   Prefect UI: http://localhost:4200
-   Metabase: http://localhost:3000
-   PostgreSQL: localhost:5433 (user meduser, database medinventory)

## Project evolution
The first iteration is https://github.com/zozulyasam-777/med-inventory-alert-legacy
: MVP on n8n with Telegram alerts. The limitations of the approach (lack of movement facts, primitive forecasting, dependence on external APIs) led to a complete redesign of the architecture in the form of a DWH pipeline.

## License
MIT License — feel free to use, modify, and deploy.

