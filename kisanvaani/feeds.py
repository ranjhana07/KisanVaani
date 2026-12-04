"""Feed connector for the mock live APIs in <data pack>/feeds/.

The files are read behind the interface a real weather/price API client would
have (get_weather, get_latest_prices), so a real API can be swapped in later.

- Weather: one JSON per district, cached in memory for the feed's own
  `cache_ttl_minutes`. `is_fresh` compares `fetched_at` + TTL with the fixed clock.
- Prices: each record is checked against the fixed clock; a record dated before
  today, or flagged `stale_test`, is marked stale with its age in days.
- `python -m kisanvaani.feeds` validates all feeds and loads the price feed into
  PostgreSQL table kv.feed_prices_latest (data pack README: "Relational DB + cache").
"""
from __future__ import annotations

import json
import time
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from kisanvaani.config import get_settings

# Fixed clock for the data pack (README): 2026-12-01 21:30 IST.
NOW = datetime(2026, 12, 1, 21, 30, tzinfo=ZoneInfo("Asia/Kolkata"))
FORECAST_DAYS = 7


class FeedError(ValueError):
    pass


class FileFeedClient:
    def __init__(self, feeds_dir: Path | None = None, now: datetime = NOW):
        self.dir = feeds_dir or get_settings().data_pack / "feeds"
        self.now = now
        self._cache: dict[str, tuple[float, dict]] = {}  # key -> (expires_at monotonic, value)

    # ---- weather ----
    def districts(self) -> list[str]:
        return sorted(p.stem for p in (self.dir / "weather").glob("*.json"))

    def get_weather(self, district: str) -> dict:
        key = f"weather:{district.lower()}"
        hit = self._cache.get(key)
        if hit and hit[0] > time.monotonic():
            return hit[1]
        path = self.dir / "weather" / f"{district.lower()}.json"
        if not path.exists():
            raise FeedError(f"No weather feed for district {district!r}")
        data = json.loads(path.read_text(encoding="utf-8"))
        self._validate_weather(data, path.name)
        fetched = datetime.fromisoformat(data["fetched_at"])
        ttl = timedelta(minutes=data["cache_ttl_minutes"])
        result = {**data, "is_fresh": fetched <= self.now <= fetched + ttl,
                  "expires_at": (fetched + ttl).isoformat()}
        self._cache[key] = (time.monotonic() + ttl.total_seconds(), result)
        return result

    def _validate_weather(self, data: dict, name: str) -> None:
        for k in ("district", "fetched_at", "cache_ttl_minutes", "forecast"):
            if k not in data:
                raise FeedError(f"{name}: missing {k}")
        days = data["forecast"]
        if len(days) != FORECAST_DAYS:
            raise FeedError(f"{name}: {len(days)} forecast days, expected {FORECAST_DAYS}")
        expected = self.now.date() + timedelta(days=1)  # forecast starts "tomorrow" (2 Dec)
        for i, d in enumerate(days):
            if date.fromisoformat(d["date"]) != expected + timedelta(days=i):
                raise FeedError(f"{name}: day {i} is {d['date']}, expected {expected + timedelta(days=i)}")
            if not 0 <= d["rain_probability_pct"] <= 100:
                raise FeedError(f"{name}: rain probability out of range on {d['date']}")
            hourly = d.get("hourly_rain_probability_pct")
            if hourly is not None and len(hourly) != 8:
                raise FeedError(f"{name}: {d['date']} has {len(hourly)} 3-hourly blocks, expected 8")

    # ---- prices ----
    def get_latest_prices(self) -> dict:
        key = "prices"
        hit = self._cache.get(key)
        if hit and hit[0] > time.monotonic():
            return hit[1]
        data = json.loads((self.dir / "prices_latest.json").read_text(encoding="utf-8"))
        today = self.now.date()
        records = []
        for r in data["records"]:
            age = (today - date.fromisoformat(r["date"])).days
            records.append({**r, "age_days": age,
                            "is_stale": bool(r.get("stale_test")) or age > 0})
        result = {"source": data["source"], "fetched_at": data["fetched_at"], "records": records}
        self._cache[key] = (time.monotonic() + 60 * 60, result)  # price feed gives no TTL; 60 min
        return result


def load_price_feed_to_db(client: FileFeedClient | None = None) -> int:
    from kisanvaani.db import connect
    feed = (client or FileFeedClient()).get_latest_prices()
    with connect() as conn, conn.cursor() as cur:
        cur.execute("CREATE SCHEMA IF NOT EXISTS kv")
        cur.execute("DROP TABLE IF EXISTS kv.feed_prices_latest")
        cur.execute("""CREATE TABLE kv.feed_prices_latest (
            date DATE, state TEXT, mandi TEXT, commodity TEXT, unit TEXT,
            min_price INTEGER, max_price INTEGER, modal_price INTEGER,
            stale_test BOOLEAN, is_stale BOOLEAN, age_days INTEGER,
            source TEXT, fetched_at TIMESTAMPTZ, PRIMARY KEY (mandi, commodity))""")
        for r in feed["records"]:
            cur.execute(
                "INSERT INTO kv.feed_prices_latest VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                (r["date"], r["state"], r["mandi"], r["commodity"], r["unit"], r["min_price"],
                 r["max_price"], r["modal_price"], bool(r.get("stale_test")), r["is_stale"],
                 r["age_days"], feed["source"], feed["fetched_at"]))
    return len(feed["records"])


if __name__ == "__main__":
    c = FileFeedClient()
    for d in c.districts():
        w = c.get_weather(d)
        f = w["forecast"]
        print(f"weather {w['district']:10s} {len(f)} days {f[0]['date']}..{f[-1]['date']} fresh={w['is_fresh']}")
    n = load_price_feed_to_db(c)
    stale = [f"{r['mandi']}/{r['commodity']} ({r['date']})" for r in c.get_latest_prices()["records"] if r["is_stale"]]
    print(f"prices: {n} records loaded into kv.feed_prices_latest; stale: {stale}")
