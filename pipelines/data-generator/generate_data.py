#!/usr/bin/env python3
"""
Synthetic data generator for pharmaceutical warehouse monitoring system.

This script generates realistic synthetic data about drug consumption and
saves it to a CSV file. It supports two modes:
- init: Generate historical data for N days (one-time setup)
- daily: Generate data for yesterday only (incremental load)

Features:
- Configuration-driven (YAML)
- Reproducible (seed-based)
- Data validation (pandera)
- Idempotent (no duplicates)
"""

import argparse
import logging
import sys
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd
import yaml
import pandera as pa
from pandera.typing import Series, DataFrame

# --- Logging Configuration ---
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)-8s | %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S"
)
logger = logging.getLogger(__name__)

# --- Data Contract (Schema Validation) using Pandera ---
class StockSchema(pa.SchemaModel):
    """Defines the expected schema for generated data."""
    date: Series[pa.typing.DateTime] = pa.Field(coerce=True, description="Operation date")
    drug_name: Series[str] = pa.Field(description="Drug name")
    category: Series[str] = pa.Field(description="Drug category")
    quantity: Series[int] = pa.Field(ge=0, description="Quantity (cannot be negative)")
    warehouse_id: Series[int] = pa.Field(ge=1, description="Warehouse ID")
    operation_type: Series[str] = pa.Field(
        isin=["in", "out"], 
        description="Operation type: 'in' for replenishment, 'out' for consumption"
    )

# --- Configuration Loading ---
def load_config(config_path: str) -> dict:
    """Load YAML configuration file."""
    with open(config_path, 'r', encoding='utf-8') as f:
        return yaml.safe_load(f)

# --- Data Generation Mathematics ---
def generate_drug_series(
    drug_config: dict, 
    dates: pd.DatetimeIndex, 
    rng: np.random.Generator
) -> pd.DataFrame:
    """
    Generate time series for a single drug.
    
    Formula: quantity = base + trend + seasonality + noise
    
    Args:
        drug_config: Drug configuration from YAML
        dates: Date range for generation
        rng: Random number generator for reproducibility
    
    Returns:
        DataFrame with generated quantities
    """
    n_days = len(dates)
    base = drug_config['base_quantity']
    
    # 1. Trend: Linear change over time
    days_from_start = np.arange(n_days)
    trend = (drug_config['trend_slope_per_year'] / 365.0) * days_from_start
    
    # 2. Seasonality: Cosine wave pattern
    day_of_year = dates.dayofyear.values
    peak_day = drug_config['seasonality']['peak_month'] * 30.44  # Approximate day of year
    seasonality = drug_config['seasonality']['amplitude'] * np.cos(
        2 * np.pi * (day_of_year - peak_day) / 365.25
    )
    
    # 3. Noise: Normal distribution
    noise = rng.normal(0, drug_config['noise_std'], n_days)
    
    # Final quantity: rounded to integer, minimum 0
    quantities = np.maximum(0, np.round(base + trend + seasonality + noise)).astype(int)
    
    return pd.DataFrame({
        'date': dates,
        'drug_name': drug_config['name'],
        'category': drug_config['category'],
        'quantity': quantities
    })

def apply_correlations(
    df: pd.DataFrame, 
    config: dict, 
    rng: np.random.Generator
) -> pd.DataFrame:
    """
    Apply global correlations (e.g., flu season effect).
    
    Args:
        df: Input DataFrame
        config: Full configuration with correlations section
        rng: Random number generator
    
    Returns:
        DataFrame with applied correlations
    """
    corr = config.get('correlations', {})
    if not corr:
        return df
        
    df_out = df.copy()
    flu_multiplier = corr.get('flu_season_multiplier', 1.0)
    flu_drugs = corr.get('flu_season_drugs', [])
    
    # Find winter months (December, January, February)
    is_winter = df_out['date'].dt.month.isin([12, 1, 2])
    is_flu_drug = df_out['drug_name'].isin(flu_drugs)
    mask = is_winter & is_flu_drug
    
    # Increase quantity and add additional noise for realism
    df_out.loc[mask, 'quantity'] = (
        df_out.loc[mask, 'quantity'] * flu_multiplier + 
        rng.normal(0, 2, mask.sum())
    ).round().clip(lower=0).astype(int)
    
    return df_out

# --- Main Generation Logic ---
def generate_data(
    mode: str, 
    days: int, 
    seed: int, 
    force: bool, 
    config: dict, 
    output_file: Path
):
    """
    Main data generation function.
    
    Args:
        mode: 'init' or 'daily'
        days: Number of days for init mode
        seed: Random seed for reproducibility
        force: Overwrite existing file without confirmation
        config: Loaded configuration
        output_file: Path to output CSV file
    """
    rng = np.random.default_rng(seed)
    general_cfg = config['general']
    
    # Determine date range
    end_date = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(days=1)
    
    if mode == 'init':
        start_date = end_date - timedelta(days=days - 1)
        if output_file.exists() and not force:
            logger.error(f"File {output_file} already exists. Use --force to overwrite.")
            sys.exit(1)
        logger.info(f"INIT mode: Generating data for {days} days ({start_date.date()} ... {end_date.date()})")
    elif mode == 'daily':
        if output_file.exists():
            existing_df = pd.read_csv(output_file, parse_dates=['date'])
            last_date = existing_df['date'].max().to_pydatetime()
            # Generate for the next day after last record, but not later than "yesterday"
            target_date = (last_date + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
            if target_date > end_date:
                logger.info("Data for yesterday already exists. Skipping (idempotency).")
                return
            start_date = target_date
            logger.info(f"DAILY mode: Generating data for {start_date.date()}")
        else:
            # If file doesn't exist, daily works as init for 1 day
            start_date = end_date
            logger.warning(f"File not found. DAILY mode switched to generation for {start_date.date()}")
    else:
        raise ValueError("Invalid mode. Use 'init' or 'daily'")

    dates = pd.date_range(start=start_date, end=end_date, freq='D')
    all_records = []

    # Generate data for each drug
    for drug_cfg in config['drugs']:
        drug_df = generate_drug_series(drug_cfg, dates, rng)
        all_records.append(drug_df)
        
    df = pd.concat(all_records, ignore_index=True)
    
    # Apply correlations
    df = apply_correlations(df, config, rng)
    
    # Add warehouse and operation type (with weights)
    df['warehouse_id'] = rng.choice(general_cfg['warehouses'], size=len(df))
    ops = general_cfg['operation_types']
    weights = [general_cfg['operation_weights'][op] for op in ops]
    df['operation_type'] = rng.choice(ops, size=len(df), p=weights)
    
    # Sort for readability
    df = df.sort_values(by=['date', 'drug_name']).reset_index(drop=True)
    
    # --- DATA VALIDATION (Data Contract) ---
    logger.info("Validating generated data...")
    try:
        validated_df: DataFrame[StockSchema] = StockSchema.validate(df, lazy=True)
        logger.info("Validation passed successfully.")
    except pa.errors.SchemaErrors as e:
        logger.error("Data validation error!")
        logger.error(e.failure_cases)
        sys.exit(1)

    # --- Write to File ---
    output_file.parent.mkdir(parents=True, exist_ok=True)
    
    if mode == 'init' or not output_file.exists():
        validated_df.to_csv(output_file, index=False, date_format='%Y-%m-%d')
        logger.info(f"File created: {output_file} ({len(validated_df)} records)")
    else:
        # Daily mode: append to existing file
        validated_df.to_csv(output_file, mode='a', header=False, index=False, date_format='%Y-%m-%d')
        logger.info(f"Added {len(validated_df)} records to {output_file}")

# --- Command Line Interface ---
if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Synthetic data generator for pharmaceutical warehouse"
    )
    parser.add_argument(
        "--mode", 
        required=True, 
        choices=["init", "daily"], 
        help="Operation mode: 'init' for historical data, 'daily' for incremental"
    )
    parser.add_argument(
        "--days", 
        type=int, 
        default=365, 
        help="Number of days for init mode (default: 365)"
    )
    parser.add_argument(
        "--seed", 
        type=int, 
        default=42, 
        help="Random seed for reproducibility (default: 42)"
    )
    parser.add_argument(
        "--force", 
        action="store_true", 
        help="Overwrite existing file without confirmation"
    )
    parser.add_argument(
        "--config", 
        type=str, 
        default="config.yaml", 
        help="Path to configuration file (default: config.yaml)"
    )
    parser.add_argument(
        "--output", 
        type=str, 
        default="/app/data/stock_report.csv", 
        help="Path to output CSV file (default: /app/data/stock_report.csv)"
    )
    
    args = parser.parse_args()
    
    config_path = Path(args.config)
    if not config_path.exists():
        logger.error(f"Configuration file not found: {config_path}")
        sys.exit(1)
        
    cfg = load_config(config_path)
    out_path = Path(args.output).resolve()
    
    logger.info(f"Starting generator (seed={args.seed}, mode={args.mode})")
    generate_data(
        mode=args.mode,
        days=args.days,
        seed=args.seed,
        force=args.force,
        config=cfg,
        output_file=out_path
    )
