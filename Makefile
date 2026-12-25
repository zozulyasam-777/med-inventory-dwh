.PHONY: help init up down ps logs psql etl dbt-debug dbt-run dbt-test dbt-docs smoke

COMPOSE = docker compose

help:
	@echo "make init       - to create .env from .env.example"
	@echo "make up         - collect and upset all servises"
	@echo "make down       - to stop (data keeping)"
	@echo "make ps         - status containers"
	@echo "make logs       - logs of all servises"
	@echo "make psql       - console PostgreSQL"
	@echo "make etl        - bash inside ETL-container"
	@echo "make dbt-debug  - test connection dbt"
	@echo "make dbt-run    - launch transformations"
	@echo "make dbt-test   - run quality tests"
	@echo "make dbt-docs   - generate documentation dbt"
	@echo "make smoke      - check the integrity of the infrastructure"
	@echo "make gen-init   - generate historical data (Initial Load)"
	@echo "make gen-daily  - generate data for yesterday (Incremental Load)"
	@echo "make gen-force  - force regenerate historical data"

init:
	@test -f .env || cp .env.example .env
	@echo ".env ready. To Check POSTGRES_PASSWORD."

up: init
	$(COMPOSE) up -d --build

down:
	$(COMPOSE) down

ps:
	$(COMPOSE) ps

logs:
	$(COMPOSE) logs -f --tail=100

psql:
	$(COMPOSE) exec postgres psql -U $${POSTGRES_USER:-meduser} -d $${POSTGRES_DB:-medinventory}

etl:
	$(COMPOSE) exec etl bash

dbt-debug:
	$(COMPOSE) exec etl dbt debug --project-dir /app/dbt_project --profiles-dir /app/dbt_project

dbt-run:
	$(COMPOSE) exec etl dbt run --project-dir /app/dbt_project --profiles-dir /app/dbt_project

dbt-test:
	$(COMPOSE) exec etl dbt test --project-dir /app/dbt_project --profiles-dir /app/dbt_project

dbt-docs:
	$(COMPOSE) exec etl dbt docs generate --project-dir /app/dbt_project --profiles-dir /app/dbt_project

smoke:
	@echo ">>> Schemas PostgreSQL:"
	$(COMPOSE) exec postgres psql -U $${POSTGRES_USER:-meduser} -d $${POSTGRES_DB:-medinventory} \
	  -c "SELECT schema_name FROM information_schema.schemata WHERE schema_name IN ('raw','staging','marts') ORDER BY 1;"
	@echo ">>> Tables RAW:"
	$(COMPOSE) exec postgres psql -U $${POSTGRES_USER:-meduser} -d $${POSTGRES_DB:-medinventory} \
	  -c "SELECT table_name FROM information_schema.tables WHERE table_schema='raw' ORDER BY 1;"
	@echo ">>> Generated data files:"
	@test -f data/stock_snapshot_init.csv && echo "✅ data/stock_snapshot_init.csv exists" || echo "❌ data/stock_snapshot_init.csv not found"
	@test -f data/stock_movements_init.csv && echo "✅ data/stock_movements_init.csv exists" || echo "❌ data/stock_movements_init.csv not found"
	@echo ">>> dbt connection:"
	$(MAKE) dbt-debug

# =============================================================================
# Data Generator Commands
# =============================================================================
.PHONY: gen-init gen-daily gen-dirty

gen-init:
	@echo ">>> Generating historical data (Initial Load)..."
	$(COMPOSE) run --rm data-generator \
		--mode init --days 365 --seed 42

gen-daily:
	@echo ">>> Generating data for yesterday (Incremental Load)..."
	$(COMPOSE) run --rm data-generator \
		--mode daily

gen-dirty:
	@echo ">>> Generating historical data WITH intentional errors (for dbt cleaning demo)..."
	$(COMPOSE) run --rm data-generator \
		--mode init --days 365 --seed 42 --dirty