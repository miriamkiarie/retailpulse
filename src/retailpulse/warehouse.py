"""Warehouse: one DuckDB file holds every table. Grain is written above each table."""

from __future__ import annotations

from pathlib import Path

import duckdb

from .ingest_core import LEDGER_SQL

SCHEMA = """
-- one item, one store, one day
CREATE TABLE IF NOT EXISTS fact_sales (
    item_id VARCHAR NOT NULL, store_id VARCHAR NOT NULL, date DATE NOT NULL,
    units INTEGER NOT NULL, price DOUBLE, source_sha VARCHAR,
    PRIMARY KEY (item_id, store_id, date)
);
-- one day
CREATE TABLE IF NOT EXISTS dim_calendar (
    date DATE PRIMARY KEY, weekday VARCHAR, event_name VARCHAR
);
-- one item, one store, one forecast date
CREATE TABLE IF NOT EXISTS fact_forecast (
    as_of DATE, item_id VARCHAR, store_id VARCHAR, horizon_days INTEGER,
    p50 DOUBLE, p_service DOUBLE, service_level DOUBLE, avg_daily_28d DOUBLE,
    PRIMARY KEY (as_of, item_id, store_id)
);
-- one item, one store, one order date
CREATE TABLE IF NOT EXISTS fact_order_reco (
    as_of DATE, item_id VARCHAR, store_id VARCHAR,
    order_up_to INTEGER, naive_order_up_to INTEGER,
    PRIMARY KEY (as_of, item_id, store_id)
);
-- one policy, one day of the replay
CREATE TABLE IF NOT EXISTS sim_daily (
    policy VARCHAR, date DATE, item_days INTEGER, empty_shelf INTEGER,
    demand INTEGER, sold INTEGER, on_hand INTEGER,
    PRIMARY KEY (policy, date)
);
-- one policy
CREATE TABLE IF NOT EXISTS sim_summary (
    policy VARCHAR PRIMARY KEY, fill_rate DOUBLE, empty_per_100 DOUBLE,
    avg_on_hand DOUBLE, lost_units BIGINT, coverage DOUBLE, items INTEGER,
    start_date DATE, end_date DATE
);
"""


def connect(path: Path | str, read_only: bool = False) -> duckdb.DuckDBPyConnection:
    path = Path(path)
    if read_only:
        return duckdb.connect(str(path), read_only=True)
    path.parent.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect(str(path))
    con.execute(SCHEMA)
    con.execute(LEDGER_SQL)  # the dashboard reads the ledger even before any file arrives
    return con
