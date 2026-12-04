"""Feed connector tests. Expected facts are those stated in the data pack README:
Nashik 80% rain on 2 Dec, Indore dry, Erode groundnut dated 24 Nov and marked stale_test."""
from datetime import timedelta

import pytest

from kisanvaani.db import connect
from kisanvaani.feeds import NOW, FeedError, FileFeedClient, load_price_feed_to_db


@pytest.fixture
def client():
    return FileFeedClient()


def test_all_8_districts_have_valid_7_day_forecast(client):
    districts = client.districts()
    assert len(districts) == 8
    for d in districts:
        w = client.get_weather(d)  # raises FeedError if invalid
        assert [x["date"] for x in w["forecast"]][0] == "2026-12-02"
        assert len(w["forecast"]) == 7


def test_nashik_rain_and_indore_dry(client):
    nashik = client.get_weather("Nashik")["forecast"][0]
    assert nashik["date"] == "2026-12-02" and nashik["rain_probability_pct"] == 80
    indore = client.get_weather("Indore")["forecast"]
    assert all(d["rain_mm"] == 0 for d in indore)


def test_weather_freshness_follows_ttl(client):
    assert client.get_weather("Nashik")["is_fresh"] is True  # fetched 21:00, TTL 60 min, now 21:30
    later = FileFeedClient(now=NOW + timedelta(hours=2))
    assert later.get_weather("Nashik")["is_fresh"] is False


def test_unknown_district_raises(client):
    with pytest.raises(FeedError):
        client.get_weather("Atlantis")


def test_stale_price_record_flagged(client):
    recs = client.get_latest_prices()["records"]
    stale = [r for r in recs if r["is_stale"]]
    assert [(r["mandi"], r["commodity"], r["date"]) for r in stale] == [("Erode", "groundnut", "2026-11-24")]
    assert stale[0]["age_days"] == 7


def test_price_feed_loaded_to_db(client):
    n = load_price_feed_to_db(client)
    with connect() as conn, conn.cursor() as cur:
        cur.execute("SELECT count(*), count(*) FILTER (WHERE is_stale) FROM kv.feed_prices_latest")
        assert cur.fetchone() == (n, 1)
        cur.execute("SELECT modal_price FROM kv.feed_prices_latest WHERE mandi='Indore' AND commodity='soybean'")
        assert cur.fetchone()[0] == 4850  # same as eval Q001
