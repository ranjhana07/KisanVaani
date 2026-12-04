"""Small DB helpers used by the API and tests."""
import psycopg

from kisanvaani.config import get_settings


def connect(**kw) -> psycopg.Connection:
    return psycopg.connect(**get_settings().conninfo, **kw)


def check_database() -> dict:
    """Return connectivity and the number of loaded tables (no row contents)."""
    try:
        with connect(connect_timeout=3) as conn, conn.cursor() as cur:
            cur.execute("SELECT to_regclass('kv.ingest_log') IS NOT NULL")
            if not cur.fetchone()[0]:
                return {"status": "ok", "tables_loaded": 0}
            cur.execute("SELECT count(*), coalesce(sum(row_count), 0) FROM kv.ingest_log")
            tables, rows = cur.fetchone()
            return {"status": "ok", "tables_loaded": tables, "rows_loaded": int(rows)}
    except Exception as e:  # report, don't crash the health endpoint
        return {"status": "error", "error": type(e).__name__}
