"""Database ingestion tests. Need the Postgres container running (docker compose up -d)."""
import csv
import hashlib
from datetime import date
from decimal import Decimal

import pytest

from kisanvaani.config import get_settings
from kisanvaani.db import connect
from kisanvaani.structured_ingest import PRIVATE_TABLES, TABLES, ingest_all

STRUCTURED = get_settings().data_pack / "structured"


def _csv_rows(name):
    with (STRUCTURED / f"{name}.csv").open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def _pack_hashes():
    return {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in STRUCTURED.glob("*.csv")}


@pytest.fixture(scope="module")
def loaded():
    before = _pack_hashes()
    counts = ingest_all()
    return counts, before


def test_all_17_csv_files_loaded(loaded):
    counts, _ = loaded
    assert len(list(STRUCTURED.glob("*.csv"))) == 17
    assert set(counts) == set(TABLES) == {p.stem for p in STRUCTURED.glob("*.csv")}


@pytest.mark.parametrize("table", sorted(TABLES))
def test_row_count_matches_csv(loaded, table):
    with connect() as conn, conn.cursor() as cur:
        cur.execute(f'SELECT count(*) FROM kv."{table}"')
        assert cur.fetchone()[0] == len(_csv_rows(table))


def test_ingest_log_records_every_table(loaded):
    with connect() as conn, conn.cursor() as cur:
        cur.execute("SELECT table_name, row_count, is_private, length(sha256) FROM kv.ingest_log")
        rows = {r[0]: r[1:] for r in cur.fetchall()}
    assert set(rows) == set(TABLES)
    for t, (n, private, hlen) in rows.items():
        assert n == len(_csv_rows(t)) and hlen == 64
        assert private == (t in PRIVATE_TABLES)


def test_values_and_types_preserved(loaded):
    with connect() as conn, conn.cursor() as cur:
        cur.execute("SELECT modal_price, date FROM kv.mandi_prices "
                    "WHERE mandi='Indore' AND commodity='soybean' AND date='2026-11-02'")
        assert cur.fetchone() == (4720, date(2026, 11, 2))
        cur.execute("SELECT max_dose_per_acre, dose_unit FROM kv.dose_limits "
                    "WHERE chemical='Florimectin 5 SG' AND crop='cotton'")
        assert cur.fetchone() == (Decimal("80"), "g")
        # Empty CSV cells become NULL, not 0 or ''
        cur.execute("SELECT coop_procurement_rate_rs_per_quintal FROM kv.msp_procurement WHERE commodity='cotton'")
        assert cur.fetchone()[0] is None


def test_banned_chemicals_loaded_with_aliases(loaded):
    expected = {r["chemical"] for r in _csv_rows("chemicals") if r["status"] == "banned"}
    with connect() as conn, conn.cursor() as cur:
        cur.execute("SELECT chemical, aliases FROM kv.chemicals WHERE status='banned'")
        rows = dict(cur.fetchall())
    assert set(rows) == expected and expected
    assert any("lal dawa" in a for a in rows.values())


def test_ingest_is_idempotent(loaded):
    assert ingest_all() == loaded[0]


def test_data_pack_not_modified(loaded):
    _, before = loaded
    assert _pack_hashes() == before
