"""Weather and Market screen data (kisanvaani/dashboard.py) and their endpoints. Weather reads the
data pack's own feed files (read-only); the price table is a fake connection. No LLM."""
from datetime import date

import pytest
from fastapi.testclient import TestClient

from backend.main import app
from kisanvaani import dashboard
from kisanvaani import weather as rules
from kisanvaani.feeds import FeedError, FileFeedClient


def test_weather_is_the_feed_with_freshness_and_the_agents_spraying_rule():
    w = dashboard.weather("indore")
    assert (w["district"], w["feed"], len(w["days"])) == ("Indore", "feeds/weather/indore.json", 7)
    assert w["is_fresh"] is True  # fetched_at + TTL covers the data pack's "now"
    feed = FileFeedClient().get_weather("Indore")["forecast"]
    for day, raw in zip(w["days"], feed):
        assert day["rain_probability_pct"] == raw["rain_probability_pct"] and day["date"] == raw["date"]
        assert day["spray"] == rules.assess("Indore", date.fromisoformat(raw["date"]), FileFeedClient()).verdict


def test_unknown_district_has_no_forecast():
    with pytest.raises((FeedError, FileNotFoundError)):
        dashboard.weather("Atlantis")
    r = TestClient(app).get("/weather", params={"district": "Atlantis"})
    assert r.status_code == 404 and "Indore" in r.json()["detail"]  # says where forecasts do exist


def test_weather_districts_endpoint():
    assert "Nashik" in TestClient(app).get("/weather/districts").json()["districts"]


class _Cur:
    def __init__(self, rows):
        self.rows, self.queries = rows, []

    def execute(self, sql, args=None):
        self.queries.append((sql, args))
        self.last = (self.rows if "DISTINCT ON" in sql else
                     [("groundnut",), ("onion",)] if "DISTINCT commodity" in sql else [("Erode",), ("Lasalgaon",)])

    def fetchall(self):
        return self.last

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class _Conn(_Cur):
    def cursor(self):
        return self.cur


@pytest.fixture
def table(monkeypatch):
    cur = _Cur([("Erode", "Erode", "Tamil Nadu", "groundnut", date(2026, 11, 28), 5500, 6100, 5850),
                ("Lasalgaon", "Nashik", "Maharashtra", "onion", date(2026, 12, 1), 1900, 2400, 2170)])
    conn = _Conn([])
    conn.cur = cur
    monkeypatch.setattr(dashboard, "connect", lambda: conn)
    return cur


def test_prices_are_marked_current_or_old_and_carry_the_live_feeds_staleness(table):
    out = dashboard.prices()
    erode, onion = out["prices"]
    assert (erode["is_current"], erode["age_days"]) == (False, 3)  # never shown as today's price
    assert (onion["is_current"], onion["age_days"]) == (True, 0)
    assert erode["feed"]["is_stale"] is True and erode["feed"]["age_days"] == 7  # Erode feed is a week old
    assert onion["feed"]["is_stale"] is False
    assert erode["source"] == {"table": "mandi_prices", "mandi": "Erode", "commodity": "groundnut",
                               "date": "2026-11-28"}
    assert table.queries[0][1] == [date(2026, 12, 1)]  # nothing after the data pack's "today"


def test_price_filters_and_endpoint(table):
    body = TestClient(app).get("/market/prices", params={"commodity": "Onion", "mandi": "Lasalgaon"}).json()
    assert table.queries[0][1] == [date(2026, 12, 1), "onion", "Lasalgaon"]
    assert body["as_of"] == "2026-12-01" and body["commodities"] == ["groundnut", "onion"]


def test_startup_warms_up_each_part_once_and_survives_a_failure(monkeypatch):
    """The backend loads the embedding model, index, question bank and Gemini client at startup
    (so the first farmer does not wait for them); one failing part never stops startup."""
    import backend.main as main
    from kisanvaani import intent, question_bank, vector_store
    done = []
    monkeypatch.setattr(vector_store, "embed", lambda texts, kind: done.append("embed") or [[0.0]])
    monkeypatch.setattr(vector_store, "get_collection", lambda: (_ for _ in ()).throw(OSError("disk")))
    monkeypatch.setattr(question_bank, "collection",
                        lambda: done.append("bank") or type("C", (), {"count": lambda self: 3})())
    monkeypatch.setattr(intent, "get_client", lambda: done.append("gemini"))
    took = main.warm_up()
    assert done == ["embed", "bank", "gemini"] and set(took) == {"embedding_model", "knowledge_index",
                                                                  "question_bank", "gemini_client"}
    monkeypatch.setenv("KV_WARMUP", "1")
    calls = []
    monkeypatch.setattr(main, "warm_up", lambda: calls.append(1))
    with TestClient(main.app):  # the lifespan runs the warm-up before serving
        pass
    assert calls == [1]
