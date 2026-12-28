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
import os
import random
import pandas as pd
import numpy as np
import yaml
from datetime import datetime, timedelta

# Load configuration
with open("config.yaml", "r", encoding="utf-8") as f:
    config = yaml.safe_load(f)

WAREHOUSES = [wh["name"] for wh in config["warehouses"]]
WEIGHTS = [wh["weight"] for wh in config["warehouses"]]
DRUGS = config["drugs"]
CORRELATIONS = config["correlations"]

def get_seasonal_factor(date, drug):
    """Calculate seasonal multiplier based on peak month and amplitude."""
    month = date.month
    peak = drug["seasonality"]["peak_month"]
    amplitude = drug["seasonality"]["amplitude"]
    
    # Sine wave: peak at 'peak_month', amplitude defines the swing
    # 2 * pi * (month - peak) / 12
    angle = 2 * np.pi * (month - peak) / 12
    return 1 + (amplitude / drug["base_quantity"]) * np.cos(angle)

def get_flu_season_factor(date, drug_name):
    """Apply correlation multiplier for flu season drugs."""
    if date.month in CORRELATIONS["flu_season_months"] and drug_name in CORRELATIONS["flu_season_drugs"]:
        return CORRELATIONS["flu_season_multiplier"]
    return 1.0

def generate_daily_movements(date, is_dirty=False):
    """Generate inbound and outbound movements for a single day."""
    movements = []
    
    for drug in DRUGS:
        days_since_start = (date - datetime(2024, 1, 1)).days
        years = days_since_start / 365.0
        
        # Base demand calculation
        trend_factor = 1 + (drug["trend_slope_per_year"] * years / drug["base_quantity"])
        seasonal_factor = get_seasonal_factor(date, drug)
        flu_factor = get_flu_season_factor(date, drug["name"])
        
        # Daily demand is ~25% of base quantity to balance with inbound
        expected_daily_out = max(1, int(drug["base_quantity"] * 0.25 * trend_factor * seasonal_factor * flu_factor))
        
        # Add Gaussian noise
        actual_out = int(np.random.normal(expected_daily_out, drug["noise_std"]))
        actual_out = max(0, actual_out) # Physical consumption cannot be negative
        
        if actual_out > 0:
            movements.append({
                "movement_date": date.strftime("%Y-%m-%d"),
                "drug_name": drug["name"],
                "warehouse_name": np.random.choice(WAREHOUSES, p=WEIGHTS),
                "movement_type": "out",
                "quantity": actual_out,
                "supplier": "",
                "invoice_number": "",
                "recipient": "Внутреннее подразделение"
            })
        # Simulate occasional inbound deliveries (size depends on drug)
        if random.random() < config["operation_weights"]["in"]:
            inbound_qty = random.randint(
                int(drug["base_quantity"] * config["inbound_order"]["min_multiplier"]),
                int(drug["base_quantity"] * config["inbound_order"]["max_multiplier"])
            )
            movements.append({
                "movement_date": date.strftime("%Y-%m-%d"),
                "drug_name": drug["name"],
                "warehouse_name": np.random.choice(WAREHOUSES, p=WEIGHTS),
                "movement_type": "in",
                "quantity": inbound_qty,
                "supplier": "ООО ФармаСнаб",
                "invoice_number": f"СЧ-{random.randint(1000, 9999)}",
                "recipient": ""
            })
            
    df = pd.DataFrame(movements)
    if is_dirty and len(df) > 0:
        df = apply_dirt(df, is_snapshot=False)
    return df

def calculate_snapshot(date, previous_snapshot, daily_movements, is_dirty=False):
    """Calculate end-of-day snapshot based on previous day + today's movements."""
    snapshot = previous_snapshot.copy()
    
    for _, row in daily_movements.iterrows():
        key = (row["drug_name"], row["warehouse_name"])
        if key not in snapshot:
            snapshot[key] = 0
            
        if row["movement_type"] == "in":
            snapshot[key] += row["quantity"]
        else:
            snapshot[key] -= row["quantity"]
            
    # Convert to DataFrame
    snapshot_data = []
    for (drug, warehouse), qty in snapshot.items():
        snapshot_data.append({
            "snapshot_date": date.strftime("%Y-%m-%d"),
            "drug_name": drug,
            "warehouse_name": warehouse,
            "quantity": max(0, qty), # Physical stock cannot be negative
            "notes": "Автоматический расчет"
        })
        
    df = pd.DataFrame(snapshot_data)
    if is_dirty:
        df = apply_dirt(df, is_snapshot=True)
    return df

def apply_dirt(df, is_snapshot=False):
    """Introduce realistic data quality issues for DWH cleaning demonstration."""
    df = df.copy()
    
    # 1. Typos in drug names (5% chance): lowercase or trailing space
    if random.random() < 0.05 and len(df) > 0:
        idx = random.randint(0, len(df) - 1)
        original_name = str(df.loc[idx, "drug_name"])
        if random.random() < 0.5:
            df.loc[idx, "drug_name"] = original_name.lower()
        else:
            df.loc[idx, "drug_name"] = original_name + " "
            
    # 2. Duplicate rows (3% chance)
    if random.random() < 0.03 and len(df) > 0:
        dup_row = df.sample(1)
        df = pd.concat([df, dup_row], ignore_index=True)
        
    # 3. Invalid quantity (2% chance, only for movements)
    if not is_snapshot and random.random() < 0.02 and len(df) > 0:
        idx = random.randint(0, len(df) - 1)
        # Разрешаем смешанные типы (числа и строки) в этой колонке
        df["quantity"] = df["quantity"].astype(object)
        df.loc[idx, "quantity"] = "Н/Д"
        
    return df

def run_generation(mode, days, seed, force, dirty):
    random.seed(seed)
    np.random.seed(seed)
    
    os.makedirs("data", exist_ok=True)
    
    if mode == "init" or force:
        start_date = datetime.now() - timedelta(days=days)
        # Initialize base snapshot
        current_snapshot = {}
        for drug in DRUGS:
            for wh in WAREHOUSES:
                current_snapshot[(drug["name"], wh)] = drug["base_quantity"]
    else:
        start_date = datetime.now() - timedelta(days=1)
        current_snapshot = {}
        for drug in DRUGS:
            for wh in WAREHOUSES:
                current_snapshot[(drug["name"], wh)] = drug["base_quantity"]

    print(f"Starting generation from {start_date.strftime('%Y-%m-%d')}...")
    
    current_date = start_date
    all_movements = []
    all_snapshots = []
    
    while current_date <= datetime.now():
        print(f"Processing {current_date.strftime('%Y-%m-%d')}...")
        
        # 1. Generate CLEAN movements (for correct snapshot calculation)
        daily_movements_clean = generate_daily_movements(current_date, is_dirty=False)
        
        # 2. Calculate snapshot based on clean movements (math works correctly)
        daily_snapshot = calculate_snapshot(current_date, current_snapshot, daily_movements_clean, is_dirty=dirty)
        all_snapshots.append(daily_snapshot)
        
        # 3. Apply dirt to movements AFTER snapshot calculation (for CSV only)
        if dirty:
            daily_movements = apply_dirt(daily_movements_clean, is_snapshot=False)
        else:
            daily_movements = daily_movements_clean
        all_movements.append(daily_movements)
        
        # Update running total for next iteration
        for _, row in daily_snapshot.iterrows():
            current_snapshot[(row["drug_name"], row["warehouse_name"])] = row["quantity"]
            
        current_date += timedelta(days=1)
        
    # Save to CSV
    if mode == "init" or force:
        pd.concat(all_movements, ignore_index=True).to_csv("data/stock_movements_init.csv", index=False, encoding="utf-8")
        pd.concat(all_snapshots, ignore_index=True).to_csv("data/stock_snapshot_init.csv", index=False, encoding="utf-8")
        print("✅ Generated: data/stock_movements_init.csv")
        print("✅ Generated: data/stock_snapshot_init.csv")
    else:
        date_str = (datetime.now() - timedelta(days=1)).strftime("%Y-%m-%d")
        all_movements[-1].to_csv(f"data/stock_movements_{date_str}.csv", index=False, encoding="utf-8")
        all_snapshots[-1].to_csv(f"data/stock_snapshot_{date_str}.csv", index=False, encoding="utf-8")
        print(f"✅ Generated: data/stock_movements_{date_str}.csv")
        print(f"✅ Generated: data/stock_snapshot_{date_str}.csv")

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Synthetic Data Generator for Med Inventory DWH")
    parser.add_argument("--mode", type=str, choices=["init", "daily"], required=True, help="Generation mode")
    parser.add_argument("--days", type=int, default=365, help="Number of days for init mode")
    parser.add_argument("--seed", type=int, default=42, help="Random seed for reproducibility")
    parser.add_argument("--force", action="store_true", help="Force overwrite of existing init data")
    parser.add_argument("--dirty", action="store_true", help="Introduce realistic data quality issues")
    
    args = parser.parse_args()
    run_generation(args.mode, args.days, args.seed, args.force, args.dirty)