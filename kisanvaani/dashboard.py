"""Read-only data for the app's Weather and Market screens. No LLM, no agent, no farmer data.

- weather(district): the district's 7-day forecast from the weather feed, whether the feed is
  still fresh (feeds.FileFeedClient: fetched_at + cache_ttl), and each day's spraying check by the
  same rule the agents use (weather.assess: rain >= 50% or wind > 15 km/h -> do not spray).
  A stale or missing feed is reported as such; no forecast is shown as current when it is not.
- prices(commodity, mandi): the latest price per mandi and commodity in kv.mandi_prices up to
  "today" (the market agent's own query), each marked current or old against DATA_AS_OF, and the
  live price feed's record for the same pair with its own staleness (feeds: age > 0 or stale_test).
"""
from __future__ import annotations

from datetime import date
from typing import Any

from kisanvaani.agents import DATA_AS_OF
from kisanvaani.db import connect
from kisanvaani.feeds import FeedError, FileFeedClient


def districts() -> list[str]:
    return [d.title() for d in FileFeedClient().districts()]


def weather(district: str) -> dict[str, Any]:
    """Raises FeedError when there is no (valid) feed for the district."""
    from kisanvaani import weather as rules
    client = FileFeedClient()
    w = client.get_weather(district)
    days = []
    for d in w["forecast"]:
        check = rules.assess(w["district"], date.fromisoformat(d["date"]), client)
        days.append({k: d.get(k) for k in ("date", "temp_min_c", "temp_max_c", "rain_probability_pct", "rain_mm",
                                           "humidity_pct", "wind_kmph")}
                    | {"spray": check.verdict, "spray_reason": check.reason})
    return {"district": w["district"], "state": w.get("state"), "source": w.get("source"),
            "fetched_at": w["fetched_at"], "expires_at": w.get("expires_at"), "is_fresh": bool(w.get("is_fresh")),
            "feed": f"feeds/weather/{w['district'].lower()}.json", "days": days}


def prices(commodity: str | None = None, mandi: str | None = None) -> dict[str, Any]:
    where, args = ["date <= %s"], [DATA_AS_OF]
    if commodity:
        where.append("commodity = %s")
        args.append(commodity.lower())
    if mandi:
        where.append("mandi = %s")
        args.append(mandi)
    with connect() as conn, conn.cursor() as cur:
        cur.execute("SELECT DISTINCT ON (mandi, commodity) mandi, district, state, commodity, date, min_price, "
                    "max_price, modal_price FROM kv.mandi_prices WHERE " + " AND ".join(where) +
                    " ORDER BY mandi, commodity, date DESC", args)
        rows = cur.fetchall()
        cur.execute("SELECT DISTINCT commodity FROM kv.mandi_prices ORDER BY 1")
        commodities = [r[0] for r in cur.fetchall()]
        cur.execute("SELECT DISTINCT mandi FROM kv.mandi_prices ORDER BY 1")
        mandis = [r[0] for r in cur.fetchall()]
    try:
        feed = FileFeedClient().get_latest_prices()
    except (OSError, ValueError, FeedError):
        feed = {"records": [], "fetched_at": None}
    live = {(r["mandi"], r["commodity"]): r for r in feed["records"]}
    out = []
    for m, dist, state, c, d, lo, hi, modal in rows:
        f = live.get((m, c))
        out.append({"mandi": m, "district": dist, "state": state, "commodity": c, "date": d.isoformat(),
                    "min_price": lo, "max_price": hi, "modal_price": modal, "unit": "Rs/quintal",
                    "is_current": d >= DATA_AS_OF, "age_days": (DATA_AS_OF - d).days,
                    "source": {"table": "mandi_prices", "mandi": m, "commodity": c, "date": d.isoformat()},
                    "feed": None if f is None else {"date": f["date"], "modal_price": f.get("modal_price"),
                                                    "is_stale": f["is_stale"], "age_days": f["age_days"],
                                                    "fetched_at": feed.get("fetched_at")}})
    return {"as_of": DATA_AS_OF.isoformat(), "prices": out, "commodities": commodities, "mandis": mandis}
