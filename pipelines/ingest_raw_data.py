"""
Ingest raw CSV data into PostgreSQL RAW layer.

This Prefect flow loads stock snapshots and movements from CSV files
into the raw schema. It supports idempotency via file checksums.
"""

import hashlib
import os
from datetime import datetime
from pathlib import Path

import pandas as pd
import psycopg2
from prefect import flow, task, get_run_logger
from prefect.blocks.system import Secret

# Database connection parameters (from environment variables)
DB_CONFIG = {
    "host": os.getenv("POSTGRES_HOST", "postgres"),
    "port": int(os.getenv("POSTGRES_PORT", "5432")),
    "user": os.getenv("POSTGRES_USER", "meduser"),
    "password": os.getenv("POSTGRES_PASSWORD", "medpass_dev_change_me"),
    "dbname": os.getenv("POSTGRES_DB", "medinventory"),
}

DATA_DIR = Path("/app/data")


@task
def calculate_file_checksum(file_path: Path) -> str:
    """Calculate SHA-256 checksum of a file for idempotency checks."""
    logger = get_run_logger()
    logger.info(f"Calculating checksum for {file_path}")
    
    sha256_hash = hashlib.sha256()
    with open(file_path, "rb") as f:
        for byte_block in iter(lambda: f.read(4096), b""):
            sha256_hash.update(byte_block)
    
    checksum = sha256_hash.hexdigest()
    logger.info(f"Checksum: {checksum}")
    return checksum


@task
def check_if_already_loaded(file_checksum: str) -> bool:
    """Check if file with this checksum was already loaded."""
    logger = get_run_logger()
    
    conn = psycopg2.connect(**DB_CONFIG)
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT COUNT(*) FROM raw.ingestion_log WHERE file_checksum = %s",
                (file_checksum,)
            )
            count = cur.fetchone()[0]
            
        if count > 0:
            logger.warning(f"File with checksum {file_checksum} already loaded. Skipping.")
            return True
        return False
    finally:
        conn.close()


@task
def read_csv(file_path: Path) -> pd.DataFrame:
    """Read CSV file into pandas DataFrame."""
    logger = get_run_logger()
    logger.info(f"Reading CSV: {file_path}")
    
    df = pd.read_csv(file_path, encoding="utf-8")
    logger.info(f"Loaded {len(df)} rows, {len(df.columns)} columns")
    return df


@task
def load_snapshot_to_raw(df: pd.DataFrame, source_file: str, batch_id: int) -> int:
    """Load snapshot DataFrame into raw.stock_snapshot table."""
    logger = get_run_logger()
    logger.info(f"Loading {len(df)} rows into raw.stock_snapshot")
    
    conn = psycopg2.connect(**DB_CONFIG)
    try:
        with conn.cursor() as cur:
            rows_loaded = 0
            for idx, row in df.iterrows():
                cur.execute(
                    """
                    INSERT INTO raw.stock_snapshot 
                    (batch_id, source_file, source_row, snapshot_date_raw, 
                     drug_name_raw, warehouse_name_raw, quantity_raw, notes_raw)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                    """,
                    (
                        batch_id,
                        source_file,
                        idx + 1,  # source_row is 1-indexed
                        str(row.get("snapshot_date", "")),
                        str(row.get("drug_name", "")),
                        str(row.get("warehouse_name", "")),
                        str(row.get("quantity", "")),
                        str(row.get("notes", "")) if pd.notna(row.get("notes")) else None,
                    )
                )
                rows_loaded += 1
                
                # Commit in batches of 1000 for performance
                if rows_loaded % 1000 == 0:
                    conn.commit()
                    logger.info(f"Committed {rows_loaded} rows")
            
            conn.commit()
            logger.info(f"Successfully loaded {rows_loaded} rows")
            return rows_loaded
    except Exception as e:
        conn.rollback()
        logger.error(f"Error loading snapshot: {e}")
        raise
    finally:
        conn.close()


@task
def load_movements_to_raw(df: pd.DataFrame, source_file: str, batch_id: int) -> int:
    """Load movements DataFrame into raw.stock_movement table."""
    logger = get_run_logger()
    logger.info(f"Loading {len(df)} rows into raw.stock_movement")
    
    conn = psycopg2.connect(**DB_CONFIG)
    try:
        with conn.cursor() as cur:
            rows_loaded = 0
            for idx, row in df.iterrows():
                cur.execute(
                    """
                    INSERT INTO raw.stock_movement 
                    (batch_id, source_file, source_row, movement_date_raw,
                     drug_name_raw, warehouse_name_raw, movement_type_raw, quantity_raw,
                     supplier_raw, invoice_number_raw, recipient_raw)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                    """,
                    (
                        batch_id,
                        source_file,
                        idx + 1,
                        str(row.get("movement_date", "")),
                        str(row.get("drug_name", "")),
                        str(row.get("warehouse_name", "")),
                        str(row.get("movement_type", "")),
                        str(row.get("quantity", "")),
                        str(row.get("supplier", "")) if pd.notna(row.get("supplier")) else None,
                        str(row.get("invoice_number", "")) if pd.notna(row.get("invoice_number")) else None,
                        str(row.get("recipient", "")) if pd.notna(row.get("recipient")) else None,
                    )
                )
                rows_loaded += 1
                
                if rows_loaded % 1000 == 0:
                    conn.commit()
                    logger.info(f"Committed {rows_loaded} rows")
            
            conn.commit()
            logger.info(f"Successfully loaded {rows_loaded} rows")
            return rows_loaded
    except Exception as e:
        conn.rollback()
        logger.error(f"Error loading movements: {e}")
        raise
    finally:
        conn.close()


@task
def log_ingestion(
    source_file: str,
    file_checksum: str,
    row_count: int,
    rejected_count: int,
    status: str,
    error_message: str = None,
) -> int:
    """Log ingestion metadata to raw.ingestion_log and return batch_id."""
    logger = get_run_logger()
    
    conn = psycopg2.connect(**DB_CONFIG)
    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO raw.ingestion_log 
                (source_file, file_checksum, row_count, rejected_count, status, error_message)
                VALUES (%s, %s, %s, %s, %s, %s)
                RETURNING id
                """,
                (source_file, file_checksum, row_count, rejected_count, status, error_message)
            )
            batch_id = cur.fetchone()[0]
            conn.commit()
            logger.info(f"Logged ingestion with batch_id={batch_id}, status={status}")
            return batch_id
    finally:
        conn.close()


@task
def update_ingestion_log(batch_id: int, row_count: int, status: str, error_message: str = None):
    """Update ingestion log after loading is complete."""
    logger = get_run_logger()
    
    conn = psycopg2.connect(**DB_CONFIG)
    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                UPDATE raw.ingestion_log
                SET row_count = %s, status = %s, error_message = %s
                WHERE id = %s
                """,
                (row_count, status, error_message, batch_id)
            )
            conn.commit()
            logger.info(f"Updated batch_id={batch_id} with row_count={row_count}, status={status}")
    finally:
        conn.close()


@flow(name="ingest-raw-data")
def ingest_raw_data():
    """Main flow to ingest CSV files into RAW layer."""
    logger = get_run_logger()
    logger.info("Starting RAW data ingestion flow")
    
    # Define files to load
    files_to_load = [
        {
            "path": DATA_DIR / "stock_snapshot_init.csv",
            "type": "snapshot",
        },
        {
            "path": DATA_DIR / "stock_movements_init.csv",
            "type": "movements",
        },
    ]
    
    for file_info in files_to_load:
        file_path = file_info["path"]
        file_type = file_info["type"]
        
        logger.info(f"\n{'='*60}")
        logger.info(f"Processing file: {file_path.name}")
        logger.info(f"{'='*60}")
        
        if not file_path.exists():
            logger.error(f"File not found: {file_path}")
            continue
        
        # Step 1: Calculate checksum
        file_checksum = calculate_file_checksum(file_path)
        
        # Step 2: Check if already loaded (idempotency)
        if check_if_already_loaded(file_checksum):
            continue
        
        try:
            # Step 3: Read CSV
            df = read_csv(file_path)
            
            # Step 4: Create ingestion log entry (we'll update it after loading)
            batch_id = log_ingestion(
                source_file=file_path.name,
                file_checksum=file_checksum,
                row_count=0,
                rejected_count=0,
                status="LOADED",  # Will be updated after successful load
            )
            
            # Step 5: Load to RAW
            if file_type == "snapshot":
                rows_loaded = load_snapshot_to_raw(df, file_path.name, batch_id)
            elif file_type == "movements":
                rows_loaded = load_movements_to_raw(df, file_path.name, batch_id)
            else:
                raise ValueError(f"Unknown file type: {file_type}")
            
            # Step 6: Update log with final count
            update_ingestion_log(
                batch_id=batch_id,
                row_count=rows_loaded,
                status="LOADED",
            )
            
            logger.info(f"✅ Successfully loaded {rows_loaded} rows from {file_path.name}")
            
        except Exception as e:
            logger.error(f"❌ Error processing {file_path.name}: {e}")
            # If we created a log entry, mark it as failed
            if 'batch_id' in locals():
                update_ingestion_log(
                    batch_id=batch_id,
                    row_count=0,
                    status="FAILED",
                    error_message=str(e),
                )
            raise
    
    logger.info("\n" + "="*60)
    logger.info("RAW data ingestion flow completed successfully")
    logger.info("="*60)

if __name__ == "__main__":
    ingest_raw_data()