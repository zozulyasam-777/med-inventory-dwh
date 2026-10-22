FROM python:3.11-slim

ENV PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        build-essential \
        curl \
        git \
    && rm -rf /var/lib/apt/lists/*

RUN pip install --no-cache-dir \
      "prefect>=3.0,<4.0" \
      "dbt-core==1.9.0" \
      "dbt-postgres==1.9.0" \
      "pandas>=2.2,<3.0" \
      "psycopg2-binary>=2.9,<3.0"

WORKDIR /app

COPY . /app

ENV DBT_PROFILES_DIR=/app/dbt_project
