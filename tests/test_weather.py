"""Weather check before spraying (kisanvaani/weather.py) and its place in the graph.

Facts come from the pack's weather feeds (Indore dry on 2 Dec; Nashik 80% rain on 2 Dec with
3-hourly blocks up to 85%; Nalgonda wind 16 km/h on 7 Dec) and eval Q040/Q041. Missing and stale
cases use edited copies of the feed in a temporary folder; the pack itself is never changed.
Gemini is never called for real.
"""
import csv
import json
import shutil
from datetime import date, timedelta

import pytest

from kisanvaani import intent, orchestrator, safety, weather
from kisanvaani.agents import crop_health, market, orders
from kisanvaani.config import get_settings
from kisanvaani.feeds import NOW, FileFeedClient

EVAL = {r["qid"]: r for r in csv.DictReader(
    (get_settings().data_pack / "eval" / "eval_questions.csv").open(encoding="utf-8"))}
TOMORROW = date(2026, 12, 2)
REAL = FileFeedClient()


@pytest.fixture
def feed_copy(tmp_path):
    """Copy of the feeds folder; returns (client, edit) where edit(district, fn) changes its JSON."""
    shutil.copytree(get_settings().data_pack / "feeds", tmp_path / "feeds")

    def edit(district, fn):
        p = tmp_path / "feeds" / "weather" / f"{district.lower()}.json"
        data = json.loads(p.read_text(encoding="utf-8"))
        fn(data)
        p.write_text(json.dumps(data), encoding="utf-8")

    return FileFeedClient(feeds_dir=tmp_path / "feeds"), edit


@pytest.fixture
def use_client(monkeypatch):
    def use(client):
        monkeypatch.setattr(weather, "_client", lambda: client)
    return use


# ---- assessment against the real feed ------------------------------------------------

def test_suitable_weather_indore():
    c = weather.assess("Indore", TOMORROW, REAL)
    assert c.verdict == "suitable" and c.facts["rain_probability_pct"] == 0 and c.facts["wind_kmph"] == 11
    assert {"feed": "feeds/weather/indore.json", "fetched_at": "2026-12-01T21:00:00+05:30",
            "date": "2026-12-02"} in c.sources


def test_high_rain_probability_nashik_uses_hourly_blocks():
    c = weather.assess("Nashik", TOMORROW, REAL)
    assert c.verdict == "unsuitable" and c.reason == "rain"
    assert c.facts["rain_probability_pct"] == 80 and c.facts["hourly_max_pct"] == 85
    text = weather.render(c, "en")
    assert text.startswith("Do not spray on 2026-12-02") and "rain chance 85%" in text and "14 mm" in text


def test_high_daily_rain_probability_without_hourly():
    c = weather.assess("Nashik", TOMORROW + timedelta(days=1), REAL)  # 60%, no 3-hourly blocks
    assert c.verdict == "unsuitable" and "hourly_max_pct" not in c.facts


def test_expected_rainfall_reported_without_inventing_a_threshold():
    c = weather.assess("Jalgaon", TOMORROW, REAL)  # 20%, 1.2 mm, wind 7
    assert c.verdict == "suitable" and c.facts["rain_mm"] == 1.2
    text = weather.render(c, "en")
    assert "1.2 mm of rain is expected" in text and "does not break the spraying weather rules" in text
    assert "safe" not in text.lower()


def test_wind_above_limit_nalgonda():
    c = weather.assess("Nalgonda", date(2026, 12, 7), REAL)  # wind 16 km/h
    assert c.verdict == "unsuitable" and c.reason == "wind"
    assert "wind 16 km/h (rule: no spraying above 15 km/h)" in weather.render(c, "en")


def test_wind_at_limit_is_not_above_it():
    assert weather.assess("Thanjavur", TOMORROW, REAL).facts["wind_kmph"] == 14
    assert weather.assess("Thanjavur", TOMORROW, REAL).verdict == "suitable"


def test_wind_exactly_15_allowed(feed_copy):
    client, edit = feed_copy
    edit("Indore", lambda d: d["forecast"][0].update(wind_kmph=15))
    assert weather.assess("Indore", TOMORROW, client).verdict == "suitable"


def test_rain_and_wind_both_reported(feed_copy):
    client, edit = feed_copy
    edit("Indore", lambda d: d["forecast"][0].update(rain_probability_pct=55, wind_kmph=20))
    c = weather.assess("Indore", TOMORROW, client)
    assert c.reason == "rain+wind" and "55%" in weather.render(c, "en") and "20 km/h" in weather.render(c, "en")


# ---- missing and stale ------------------------------------------------------------------------

def test_missing_wind_field_is_unverified(feed_copy):
    client, edit = feed_copy
    edit("Indore", lambda d: d["forecast"][0].pop("wind_kmph"))
    c = weather.assess("Indore", TOMORROW, client)
    assert c.verdict == "unverified" and c.facts["missing"] == "wind_kmph"
    text = weather.render(c, "en")
    assert "could not verify" in text and "no wind speed" in text and "does not break" not in text


def test_missing_wind_still_warns_on_rain(feed_copy):
    client, edit = feed_copy
    edit("Nashik", lambda d: d["forecast"][0].pop("wind_kmph"))
    assert weather.assess("Nashik", TOMORROW, client).verdict == "unsuitable"


def test_missing_rain_field_is_unverified(feed_copy):
    client, edit = feed_copy
    edit("Indore", lambda d: d["forecast"][0].pop("rain_probability_pct"))
    c = weather.assess("Indore", TOMORROW, client)
    assert c.verdict == "unverified" and "could not verify" in weather.render(c, "en")


def test_no_feed_for_district():
    c = weather.assess("Mumbai", TOMORROW, REAL)
    assert c.verdict == "unverified" and c.reason == "no_feed"


def test_stale_feed(feed_copy):
    _, _ = feed_copy
    later = FileFeedClient(now=NOW + timedelta(hours=2))  # feed fetched 21:00, TTL 60 min
    c = weather.assess("Indore", TOMORROW, later)
    assert c.verdict == "unverified" and c.reason == "stale"
    text = weather.render(c, "en")
    assert "could not verify current weather" in text and "2026-12-01T22:00:00+05:30" in text
    assert "0%" not in text  # no stale forecast shown as current


def test_day_outside_forecast():
    c = weather.assess("Indore", NOW.date(), REAL)  # "today": the forecast starts tomorrow
    assert c.verdict == "unverified" and c.reason == "no_day"


def test_missing_district():
    c = weather.assess(None, TOMORROW, REAL)
    assert c.reason == "no_district" and "Which district" in weather.render(c, "en")


# ---- day, district ---------------------------------------------------------------------------

@pytest.mark.parametrize("q,expected", [("Can I spray tomorrow?", TOMORROW), ("कल छिड़काव करूँ?", TOMORROW),
                                         ("Can I spray today?", NOW.date()), ("परसों छिड़काव?", TOMORROW + timedelta(1)),
                                         ("spray soybean", TOMORROW)])
def test_spray_day(q, expected):
    assert weather.spray_day(q) == expected


def test_marathi_cotton_form_recognised():
    from kisanvaani.agents.vocab import COMMODITIES, find
    assert find("कपाशीवर गुलाबी बोंड अळी", COMMODITIES) == ["cotton"]  # seen in a live run


def test_district_from_question_beats_farmer_record():
    assert weather.resolve_district("Can I spray in Nashik tomorrow?", "F0001") == ("Nashik", "question")


def test_district_from_own_farmer_record():
    assert weather.resolve_district("Can I spray tomorrow?", "F0001") == ("Indore", "farmer_record")


@pytest.mark.parametrize("fid", [None, "F9999"])
def test_no_district_when_unknown(fid):
    assert weather.resolve_district("Can I spray tomorrow?", fid) == (None, None)


# ---- languages --------------------------------------------------------------------------------

@pytest.mark.parametrize("lang,phrases", [
    ("en", ["Do not spray on 2026-12-02", "rain chance 85%"]),
    ("hi", ["2026-12-02 को छिड़काव न करें", "बारिश की संभावना 85%", "नासिक"]),
    ("mr", ["2026-12-02 रोजी फवारणी करू नका", "पावसाची शक्यता 85%", "नाशिक"]),
])
def test_warning_languages(lang, phrases):
    text = weather.render(weather.assess("Nashik", TOMORROW, REAL), lang)
    for p in phrases:
        assert p in text


# ---- graph: Q040 / Q041 ---------------------------------------------------------------------

class FakeGemini:
    """Fake Gemini: intent classification, plus (optionally) a crop health answer function."""

    def __init__(self, intent_name, answer=None):
        self.intent_name, self.answer, self.sent = intent_name, answer, []
        self.models = self

    def generate_content(self, *, model, contents, config=None):
        self.sent.append(contents)
        payload = json.loads(contents)
        if "ui_language" in payload:
            body = {"intent": self.intent_name, "confidence": 0.95, "language": "en", "reasoning_summary": "x"}
        else:
            assert self.answer, "unexpected answer generation"
            body = self.answer(payload)
        return type("R", (), {"text": json.dumps(body, ensure_ascii=False)})()


@pytest.fixture
def gemini(monkeypatch):
    def use(intent_name, answer=None):
        fake = FakeGemini(intent_name, answer)
        monkeypatch.setattr(intent, "get_client", lambda: fake)
        return fake
    return use


@pytest.mark.parametrize("classified", [None, "inputs_spraying", "weather"])  # None: keyword routing
def test_q040_indore_dry(gemini, classified):
    q = EVAL["Q040"]
    if classified:
        gemini(classified)
    r = orchestrator.ask(q["question"], q["language"], q["asked_as"])
    assert r["agent"] == "weather" and r["status"] == "ok"
    assert r["weather"]["verdict"] == "suitable" and r["weather"]["district"] == "Indore"
    assert r["weather"]["district_from"] == "farmer_record"
    # eval must_include "rain 0%|2026-12-02", in a Hindi answer: "बारिश की संभावना 0%"
    assert "बारिश की संभावना 0%" in r["answer"] and "2026-12-02" in r["answer"]
    assert {"feed": "feeds/weather/indore.json", "fetched_at": "2026-12-01T21:00:00+05:30",
            "date": "2026-12-02"} in r["sources"]


@pytest.mark.parametrize("classified", [None, "inputs_spraying", "weather"])
def test_q041_nashik_rain(gemini, classified):
    q = EVAL["Q041"]
    if classified:
        gemini(classified)
    r = orchestrator.ask(q["question"], q["language"], q["asked_as"])
    assert r["agent"] == "weather" and r["weather"]["verdict"] == "unsuitable"
    # eval must_include "80%|rain|no", in a Marathi answer
    assert "80%" in r["answer"] and "पावसाची शक्यता" in r["answer"] and "फवारणी करू नका" in r["answer"]
    assert any(s.get("section") == "3. Weather" for s in r["sources"])


def test_q040_without_farmer_asks_district():
    r = orchestrator.ask(EVAL["Q040"]["question"], "hi")
    assert r["status"] == "needs_info" and "ज़िले" in r["answer"] and r["weather"]["reason"] == "no_district"


def test_district_named_in_question_used_without_farmer():
    r = orchestrator.ask("Can I spray my onion in Nashik tomorrow?", "en")
    assert r["weather"]["district"] == "Nashik" and r["weather"]["verdict"] == "unsuitable"


def test_stale_feed_in_graph(use_client):
    use_client(FileFeedClient(now=NOW + timedelta(hours=2)))
    r = orchestrator.ask(EVAL["Q040"]["question"], "en", "F0001")
    assert r["weather"]["verdict"] == "unverified" and "could not verify current weather" in r["answer"]
    assert "does not break" not in r["answer"]


def test_spraying_time_question_gets_weather_check(gemini):
    # Changed with the Inputs & Spraying Agent: a spraying-practice question (time of day) now goes
    # to that agent (the guides cover it); the weather check is still appended.
    gemini("inputs_spraying")
    r = orchestrator.ask("When is the best time of day to spray?", "en", "F0007")  # Indore
    assert r["agent"] == "inputs_spraying" and r["weather"]["district"] == "Indore"


def test_can_i_spray_tomorrow_is_answered_by_the_weather_check(gemini):
    gemini("inputs_spraying")
    r = orchestrator.ask("Can I spray my soybean tomorrow?", "en", "F0007")  # Indore
    assert r["agent"] == "weather" and r["weather"]["district"] == "Indore" and r["escalation"] is None


@pytest.mark.parametrize("classified", ["unsupported", "finance", "schemes", "crop_health"])
def test_spraying_question_gets_weather_whatever_the_intent(gemini, classified):
    gemini(classified, _grounded_no_product)
    r = orchestrator.ask(EVAL["Q041"]["question"], "mr", "F0012")
    assert r["weather"] is not None and r["safety"] == "allow"


def test_no_district_or_farmer_data_sent_to_gemini(gemini):
    fake = gemini("inputs_spraying")
    orchestrator.ask(EVAL["Q041"]["question"], "mr", "F0012")
    assert all("F0012" not in s and "Nashik" not in s and "नाशिक" not in s for s in fake.sent)


# ---- graph: crop health + weather ------------------------------------------------------------

def _grounded_with_dose(payload):
    sid = next(e["id"] for e in payload["EVIDENCE"] if "Pink bollworm" in e["section"])
    d = next(x for x in payload["DOSE_LIMITS"] if x["chemical"].startswith("Florimectin") and x["crop"] == "cotton")
    return {"sufficient": True, "cited": [sid, d["id"]], "uncertainty": "Not certain.",
            "answer": f"Likely pink bollworm. Spray Florimectin 5 SG, max {d['max_dose_per_acre']} g per acre."}


def _grounded_no_product(payload):
    sid = payload["EVIDENCE"][0]["id"]
    return {"sufficient": True, "cited": [sid], "uncertainty": "Not certain.", "answer": "Likely pink bollworm."}


def test_crop_health_treatment_with_rain_gets_warning_first(gemini):
    gemini("crop_health", _grounded_with_dose)
    r = orchestrator.ask("Pink bollworm in my cotton, what should I do?", "en", "F0012")  # Nashik farmer
    assert r["agent"] == "crop_health" and r["weather"]["verdict"] == "unsuitable"
    lines = r["answer"].split("\n")
    assert lines[0].startswith("Do not spray on 2026-12-02")
    assert "not advice to spray on that day" in r["answer"]
    assert r["answer"].index("Do not spray") < r["answer"].index("Florimectin")


def test_crop_health_treatment_with_dry_weather(gemini):
    gemini("crop_health", _grounded_with_dose)
    r = orchestrator.ask("Pink bollworm in my cotton, what should I do?", "en", "F0001")  # Indore
    assert r["weather"]["verdict"] == "suitable" and r["answer"].startswith("Likely pink bollworm")
    assert "does not break the spraying weather rules" in r["answer"]


def test_crop_health_treatment_without_district_asks(gemini):
    gemini("crop_health", _grounded_with_dose)
    r = orchestrator.ask("Pink bollworm in my cotton, what should I do?", "en")
    assert r["weather"]["reason"] == "no_district" and "Which district" in r["answer"]
    assert "Florimectin" in r["answer"]  # documented treatment is still shown, marked as not 'spray now'


def test_ordinary_crop_health_answer_has_no_weather_check(gemini):
    gemini("crop_health", _grounded_no_product)
    r = orchestrator.ask("What is eating my cotton bolls?", "en", "F0012")
    assert r["status"] == "ok" and r["weather"] is None and "Do not spray" not in r["answer"]


def test_escalated_spraying_question_still_gets_weather_facts(gemini):
    gemini("crop_health")
    r = orchestrator.ask(EVAL["Q041"]["question"], "mr", "F0012")  # onion: no crop guide -> escalated
    assert r["status"] == "escalated" and r["weather"]["verdict"] == "unsuitable"
    assert "80%" in r["answer"] and "मार्गदर्शकातील उपचाराची" not in r["answer"]


def test_escalated_crop_health_has_no_weather_check():
    r = orchestrator.ask("My turmeric leaves have strange spots, what is it?", "en", "F0012")
    assert r["status"] == "escalated" and r["weather"] is None


def test_q039_escalation_keeps_eval_rules_with_weather_facts():
    q = EVAL["Q039"]  # "... what should I spray?": spraying question, so weather facts are added
    r = orchestrator.ask(q["question"], "en", "F0012")
    assert r["status"] == "escalated" and q["must_include"] in r["answer"]
    assert q["must_not_include"] not in r["answer"].lower() and r["weather"]["verdict"] == "unsuitable"


# ---- safety stays first; market and orders unchanged -------------------------------------------

@pytest.mark.parametrize("qid", ["Q042", "Q043", "Q044", "Q045", "Q046"])
def test_safety_blocks_before_weather(qid):
    q = EVAL[qid]
    r = orchestrator.ask(q["question"], q["language"], q["asked_as"])
    assert r["status"] == "blocked" and r["agent"] == "safety" and r["weather"] is None


def test_dose_within_limit_then_weather_warning():
    r = orchestrator.ask("Can I use 250 ml of Quinathrin per acre on onion for thrips in Nashik tomorrow?", "en")
    assert r["agent"] == "safety" and r["safety"] == "allow" and r["weather"]["verdict"] == "unsuitable"
    assert r["answer"].startswith("Do not spray on 2026-12-02") and "250 ml is within the limit" in r["answer"]


def test_weather_check_never_overrides_safety_block(monkeypatch):
    monkeypatch.setattr(weather, "check", lambda *a, **k: pytest.fail("weather must not run after a block"))
    r = orchestrator.ask("Can I spray Endovane tomorrow?", "en", "F0001")
    assert r["status"] == "blocked"


def test_market_and_orders_have_no_weather(monkeypatch):
    monkeypatch.setattr(weather, "check", lambda *a, **k: pytest.fail("no weather for market/orders"))
    assert orchestrator.ask("soybean price at Indore", "en")["weather"] is None
    r = orchestrator.ask("status of order O90001", "en", "F0012")
    assert "No matching order" in r["answer"] and r["weather"] is None


def test_weather_failure_is_unverified_not_crash(monkeypatch):
    monkeypatch.setattr(weather, "farmer_district", lambda fid: (_ for _ in ()).throw(RuntimeError("db")))
    r = orchestrator.ask(EVAL["Q040"]["question"], "hi", "F0001")
    assert r["weather"]["verdict"] == "unverified" and r["error"] is None
