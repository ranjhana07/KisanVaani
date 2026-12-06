"""Weather Agent: forecasts from the feed for the caller's or the named district, the documented
spraying rules, and honest answers for missing, stale or unknown data. No LLM is involved."""
import json
import shutil
from datetime import timedelta

import pytest

from kisanvaani import orchestrator
from kisanvaani.agents import weather as agent
from kisanvaani.config import get_settings
from kisanvaani.feeds import NOW, FileFeedClient


def _feed(district):
    p = get_settings().data_pack / "feeds" / "weather" / f"{district.lower()}.json"
    return json.loads(p.read_text(encoding="utf-8"))


def test_tomorrow_for_the_callers_district_with_feed_values():
    r = agent.answer("Will it rain tomorrow?", "en", "F0012")  # Nashik
    day = _feed("Nashik")["forecast"][0]
    assert r["weather"]["district"] == "Nashik" and r["weather"]["district_from"] == "farmer_record"
    for k in ("rain_probability_pct", "humidity_pct", "wind_kmph"):
        assert f"{day[k]:g}" in r["answer"]
    assert f"{day['temp_min_c']:g} to {day['temp_max_c']:g}" in r["answer"]
    # 80% rain (85% in a 3-hour block) breaks the documented rule: a spraying warning, policy cited
    assert "Spraying not advised on 2026-12-02" in r["answer"] and "85%" in r["answer"]
    assert {"document": "knowledge/cooperative/pesticide_safety_policy.md", "section": "3. Weather"} in r["sources"]


def test_week_lists_every_forecast_day():
    r = agent.answer("Indore weather this week?", "en")
    assert all(d["date"] in r["answer"] for d in _feed("Indore")["forecast"])
    assert "Spraying not advised" not in r["answer"]  # Indore: dry, light wind all week


def test_named_district_or_village_beats_the_farmer_record():
    assert agent.answer("Will it rain in Warangal tomorrow?", "en", "F0001")["weather"]["district"] == "Warangal"
    assert agent.answer("Will it rain in Sanwer tomorrow?", "en", "F0012")["weather"]["district"] == "Indore"


def test_unknown_place_gets_no_forecast():
    r = agent.answer("Pune weather tomorrow?", "en", "F0001")
    assert "no weather feed for Pune" in r["answer"] and "%" not in r["answer"]


def test_no_district_asks():
    r = agent.answer("Will it rain tomorrow?", "en")
    assert r["status"] == "needs_info" and "Which district" in r["answer"]


def test_day_outside_the_forecast_is_not_invented():
    r = agent.answer("What is the weather today?", "en", "F0001")  # forecast starts tomorrow
    assert "no data for 2026-12-01" in r["answer"] and "rain chance" not in r["answer"]


def test_stale_feed_gives_no_values():
    client = FileFeedClient(now=NOW + timedelta(hours=2))  # fetched 21:00, TTL 60 min
    r = agent.forecast("Will it rain tomorrow?", "en", "F0001", client=client)
    assert "expired" in r["answer"] and r["weather"]["reason"] == "stale" and "rain chance" not in r["answer"]


def test_missing_field_is_said_missing(tmp_path):
    shutil.copytree(get_settings().data_pack / "feeds", tmp_path / "feeds")
    p = tmp_path / "feeds" / "weather" / "indore.json"
    data = json.loads(p.read_text(encoding="utf-8"))
    del data["forecast"][0]["humidity_pct"]
    p.write_text(json.dumps(data), encoding="utf-8")
    r = agent.forecast("Will it rain tomorrow?", "en", "F0001", client=FileFeedClient(feeds_dir=tmp_path / "feeds"))
    assert "humidity not in the forecast" in r["answer"]


def test_spraying_question_uses_the_spraying_check():
    r = agent.answer("उद्या कांद्यावर फवारणी करू का?", "mr", "F0012")
    assert r["weather"]["verdict"] == "unsuitable" and "फवारणी करू नका" in r["answer"]


@pytest.mark.parametrize("q,lang,word", [("कल बारिश होगी क्या?", "hi", "बारिश की संभावना"),
                                         ("రేపు వర్షం పడుతుందా?", "te", "వర్షం అవకాశం"),
                                         ("நாளை மழை வருமா?", "ta", "மழை வாய்ப்பு"),
                                         ("उद्या पाऊस पडेल का?", "mr", "पावसाची शक्यता")])
def test_routed_and_multilingual(q, lang, word, fake_gemini):
    fake = fake_gemini(answer=AssertionError("no generation for weather"))
    r = orchestrator.ask(q, lang, "F0023")  # Warangal
    assert r["agent"] == "weather" and r["status"] == "ok" and word in r["answer"]
    assert r["weather"]["district"] == "Warangal" and fake.payloads == []
