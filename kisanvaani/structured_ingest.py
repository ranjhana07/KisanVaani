"""Load every CSV in <data pack>/structured/ into PostgreSQL (schema `kv`).

- The data pack is only read, never modified.
- Each table gets explicit column types and a primary key, so bad rows fail loudly.
- Empty cells become NULL. Pipe-separated lists are kept as text, exactly as supplied.
- `kv.ingest_log` records the source file, its SHA-256, row count and load time.
- Logs print table names and row counts only, never farmer names or phones.

Run:  python -m kisanvaani.structured_ingest
"""
from __future__ import annotations

import csv
import hashlib
import sys
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

import psycopg

from kisanvaani.config import get_settings

SCHEMA = "kv"

# table -> (primary key columns, {column: SQL type}); unlisted columns are TEXT.
TABLES: dict[str, tuple[list[str], dict[str, str]]] = {
    "farmers": (["farmer_id"], {"land_acres": "NUMERIC", "member_since": "DATE"}),
    "staff": (["staff_id"], {}),
    "mandi_prices": (
        ["date", "mandi", "commodity", "variety"],
        {"date": "DATE", "min_price": "INTEGER", "max_price": "INTEGER",
         "modal_price": "INTEGER", "arrivals_tonnes": "NUMERIC"},
    ),
    "msp_procurement": (
        ["commodity", "season"],
        {"msp_rs_per_quintal": "INTEGER", "coop_procurement_rate_rs_per_quintal": "INTEGER"},
    ),
    "depots": (["depot_id"], {}),
    "depot_inventory": (
        ["depot_id", "item_id"],
        {"qty_available": "INTEGER", "price_rs_per_unit": "NUMERIC",
         "next_restock_date": "DATE", "last_updated": "TIMESTAMPTZ"},
    ),
    "orders": (
        ["order_id"],
        {"qty": "NUMERIC", "amount_rs": "NUMERIC", "ordered_on": "DATE",
         "expected_delivery": "DATE", "delivered_on": "DATE"},
    ),
    "cold_storage": (
        ["facility_id"],
        {"capacity_quintal": "NUMERIC", "free_quintal": "NUMERIC",
         "rate_rs_per_quintal_per_month": "NUMERIC", "min_booking_quintal": "NUMERIC",
         "last_updated": "TIMESTAMPTZ"},
    ),
    "storage_bookings": (
        ["booking_id"],
        {"quantity_quintal": "NUMERIC", "from_date": "DATE", "to_date": "DATE",
         "amount_due_rs": "NUMERIC"},
    ),
    "loans": (
        ["loan_id"],
        {"sanctioned_limit_rs": "NUMERIC", "outstanding_rs": "NUMERIC",
         "interest_rate_pct": "NUMERIC", "prompt_repayment_rate_pct": "NUMERIC",
         "next_due_date": "DATE", "next_due_amount_rs": "NUMERIC", "days_overdue": "INTEGER"},
    ),
    "ledger": (
        ["txn_id"],
        {"date": "DATE", "amount_rs": "NUMERIC", "member_account_balance_rs": "NUMERIC"},
    ),
    "insurance_claims": (
        ["claim_id"],
        {"sum_insured_rs": "NUMERIC", "loss_reported_on": "DATE", "assessed_loss_pct": "NUMERIC",
         "approved_amount_rs": "NUMERIC", "paid_on": "DATE"},
    ),
    "schemes": (["scheme_id"], {}),
    "subsidy_applications": (
        ["application_id"],
        {"applied_on": "DATE", "area_acres": "NUMERIC", "subsidy_rs": "NUMERIC", "paid_on": "DATE"},
    ),
    "chemicals": (["chemical"], {}),
    "dose_limits": (
        ["chemical", "crop", "target"],
        {"max_dose_per_acre": "NUMERIC", "water_litres_per_acre": "NUMERIC",
         "pre_harvest_interval_days": "INTEGER", "max_sprays_per_season": "INTEGER",
         "do_not_spray_if_rain_within_hours": "INTEGER"},
    ),
    "glossary": (["term", "language"], {}),
}

# Private farmer data (README): no API endpoint exposes these at this checkpoint.
PRIVATE_TABLES = {"farmers", "loans", "ledger", "insurance_claims",
                  "subsidy_applications", "orders", "storage_bookings"}


def _convert(value: str, sql_type: str):
    v = value.strip()
    if v == "":
        return None
    if sql_type == "INTEGER":
        return int(v)
    if sql_type == "NUMERIC":
        return Decimal(v)
    if sql_type == "DATE":
        return date.fromisoformat(v)
    if sql_type == "TIMESTAMPTZ":
        return datetime.fromisoformat(v)
    return v


def read_csv(path: Path) -> tuple[list[str], list[list[str]]]:
    with path.open(encoding="utf-8-sig", newline="") as f:
        rows = list(csv.reader(f))
    return rows[0], rows[1:]


def load_table(conn: psycopg.Connection, name: str, path: Path) -> int:
    pk, types = TABLES[name]
    header, rows = read_csv(path)
    unknown = set(types) - set(header)
    if unknown:
        raise ValueError(f"{name}: typed columns not in CSV header: {unknown}")
    cols_sql = ", ".join(f'"{c}" {types.get(c, "TEXT")}' for c in header)
    pk_sql = ", ".join(f'"{c}"' for c in pk)
    with conn.cursor() as cur:
        cur.execute(f'DROP TABLE IF EXISTS {SCHEMA}."{name}"')
        cur.execute(f'CREATE TABLE {SCHEMA}."{name}" ({cols_sql}, PRIMARY KEY ({pk_sql}))')
        col_list = ", ".join(f'"{c}"' for c in header)
        with cur.copy(f'COPY {SCHEMA}."{name}" ({col_list}) FROM STDIN') as copy:
            for i, row in enumerate(rows, start=2):
                if len(row) != len(header):
                    raise ValueError(f"{name}.csv line {i}: {len(row)} fields, expected {len(header)}")
                try:
                    copy.write_row([_convert(v, types.get(c, "TEXT")) for c, v in zip(header, row)])
                except ValueError as e:
                    raise ValueError(f"{name}.csv line {i}: {e}") from e
    return len(rows)


def ingest_all(data_pack: Path | None = None) -> dict[str, int]:
    s = get_settings()
    structured = (data_pack or s.data_pack) / "structured"
    files = sorted(structured.glob("*.csv"))
    missing = set(TABLES) - {p.stem for p in files}
    extra = {p.stem for p in files} - set(TABLES)
    if missing or extra:
        raise RuntimeError(f"CSV/table mismatch. missing={missing} unexpected={extra}")

    counts: dict[str, int] = {}
    with psycopg.connect(**s.conninfo) as conn:  # one transaction: all tables or none
        with conn.cursor() as cur:
            cur.execute(f"CREATE SCHEMA IF NOT EXISTS {SCHEMA}")
            cur.execute(f"DROP TABLE IF EXISTS {SCHEMA}.ingest_log")
            cur.execute(
                f"CREATE TABLE {SCHEMA}.ingest_log (table_name TEXT PRIMARY KEY, source_file TEXT, "
                "sha256 TEXT, row_count INTEGER, is_private BOOLEAN, loaded_at TIMESTAMPTZ DEFAULT now())"
            )
        for path in files:
            n = load_table(conn, path.stem, path)
            counts[path.stem] = n
            with conn.cursor() as cur:
                cur.execute(
                    f"INSERT INTO {SCHEMA}.ingest_log (table_name, source_file, sha256, row_count, is_private) "
                    "VALUES (%s, %s, %s, %s, %s)",
                    (path.stem, f"structured/{path.name}",
                     hashlib.sha256(path.read_bytes()).hexdigest(), n, path.stem in PRIVATE_TABLES),
                )
    return counts


if __name__ == "__main__":
    result = ingest_all()
    for t, n in result.items():
        print(f"{t:24s} {n:5d} rows")
    print(f"Loaded {len(result)} tables into schema '{SCHEMA}'.")
    sys.exit(0)
