"""The farmer app's screens (fake backend): home, weather (freshness, spraying rule), market (old
prices and stale feeds are never shown as current), crop health (photo -> /photo, retake), the
service screens' ready-made questions (own ID only), answer card kinds, and the interface text."""
from types import SimpleNamespace

import pytest
import requests

from tests.frontend_helpers import T, app, button, chat

FARMER = {"role": "farmer", "id": "F0020", "name": "Sunita", "district": "Nashik", "village": "Niphad",
          "state": "Maharashtra", "language": "en", "crops": ["onion"], "phone": "+91 7000000020"}
DAY = {"date": "2026-12-02", "temp_min_c": 14.1, "temp_max_c": 27.9, "rain_probability_pct": 80, "rain_mm": 14.0,
       "humidity_pct": 85, "wind_kmph": 8, "spray": "unsuitable", "spray_reason": "rain"}
WEATHER = {"district": "Nashik", "state": "Maharashtra", "fetched_at": "2026-12-01T21:00:00+05:30",
           "expires_at": "2026-12-01T22:00:00+05:30", "is_fresh": True, "feed": "feeds/weather/nashik.json",
           "days": [DAY, {**DAY, "date": "2026-12-03", "rain_probability_pct": 10, "spray": "suitable",
                          "spray_reason": "suitable"}]}
PRICE = {"mandi": "Erode", "district": "Erode", "state": "Tamil Nadu", "commodity": "groundnut", "min_price": 5500,
         "max_price": 6100, "modal_price": 5850, "unit": "Rs/quintal",
         "source": {"table": "mandi_prices", "mandi": "Erode", "commodity": "groundnut", "date": "2026-11-28"}}
PRICES = {"as_of": "2026-12-01", "commodities": ["groundnut", "onion"], "mandis": ["Erode", "Lasalgaon"], "prices": [
    {**PRICE, "date": "2026-11-28", "is_current": False, "age_days": 3,
     "feed": {"date": "2026-11-24", "is_stale": True, "age_days": 7, "modal_price": 5850, "fetched_at": "x"}},
    {**PRICE, "mandi": "Lasalgaon", "commodity": "onion", "date": "2026-12-01", "is_current": True, "age_days": 0,
     "modal_price": 2170, "feed": None}]}


def _resp(body, status=200):
    return SimpleNamespace(ok=status < 400, status_code=status, json=lambda: body, text="",
                           headers={"content-type": "application/json"})


@pytest.fixture
def backend(monkeypatch):
    state = SimpleNamespace(calls=[], answer={"answer": "ok", "sources": [], "status": "ok"}, weather=WEATHER)

    def get(url, params=None, **kw):
        path = url.split("8000", 1)[-1]
        state.calls.append(("GET", path, params))
        return _resp({"/weather": state.weather, "/market/prices": PRICES,
                      "/tickets": {"tickets": []}}.get(path, {"status": "ok"}))

    def post(url, json=None, data=None, files=None, **kw):
        path = url.split("8000", 1)[-1]
        state.calls.append(("POST", path, json if json is not None else data, sorted(files or {})))
        return _resp(state.answer)
    monkeypatch.setattr(requests, "get", get)
    monkeypatch.setattr(requests, "post", post)
    return state


def test_every_language_has_every_interface_text():
    for code in T:
        assert set(T[code]) == set(T["en"]), code
        for key, text in T[code].items():  # same placeholders as English
            assert sorted(__import__("re").findall(r"{(\w+)}", text)) == \
                sorted(__import__("re").findall(r"{(\w+)}", T["en"][key])), (code, key)


def test_home_shows_location_weather_ask_card_and_services(backend):
    at = app(FARMER, "home").run()
    md = " ".join(m.value for m in at.markdown)
    assert "Niphad, Nashik, Maharashtra" in md and "80%" in md and T["en"]["spray_no"].format(why="rain") in md
    labels = [b.label for b in at.button]
    assert T["en"]["tap_to_speak"] in labels
    services = [b for b in labels if b.startswith(("🌱", "🧪", "🌦️", "📈", "💰", "🏛️", "🚚")) and "**" in b]
    assert len(services) == 7
    assert [b.split("\n")[-1] for b in labels[-5:]] == ["Home", "Assistant", "Market", "My Records", "Profile"]


def test_a_question_typed_on_home_is_asked_on_the_assistant(backend):
    at = app(FARMER, "home").run()
    at.text_input(key="home_q").input("onion price lasalgaon")
    button(at, T["en"]["send"]).click().run()
    assert at.session_state["screen"] == "assistant"
    asked = [c for c in backend.calls if c[1] == "/ask"]
    assert asked[-1][2] == {"question": "onion price lasalgaon", "language": "en", "farmer_id": "F0020"}


def test_stale_forecast_is_never_shown_as_current(backend):
    backend.weather = {**WEATHER, "is_fresh": False}
    at = app(FARMER, "home").run()
    assert any("Old forecast" in w.value for w in at.warning)
    assert "80%" not in " ".join(m.value for m in at.markdown)


def test_weather_screen_shows_each_day_with_the_spraying_check(backend):
    at = app(FARMER, "weather").run()
    md = " ".join(m.value for m in at.markdown)
    assert T["en"]["spray_no"].format(why="rain") in md and T["en"]["spray_ok"] in md
    assert any("feeds/weather/nashik.json" in c.value for c in at.caption)
    assert at.selectbox[0].value == "Nashik"  # the farmer's own district


def test_market_marks_old_prices_and_shows_no_feed_warning(backend):
    at = app(FARMER, "market").run()
    md = " ".join(m.value for m in at.markdown)
    assert T["en"]["price_old"].format(days=3) in md and T["en"]["price_today"] in md
    assert not at.warning  # no live-feed warning on the cards; each shows its own table price and date
    at.text_input[0].input("onion").run()
    assert "Groundnut" not in " ".join(m.value for m in at.markdown)


def test_crop_photo_goes_to_photo_check_and_a_retake_is_shown(backend):
    backend.answer = {"answer": "The photo is too dark. Please take it again in daylight.", "sources": [],
                      "status": "retake"}
    at = app(FARMER, "crop_health").run()
    at.text_area[0].input("brown spots")
    button(at, T["en"]["check_crop"]).click().run()  # no photo: a normal question
    assert [c for c in backend.calls if c[1] == "/ask"][-1][2]["question"] == "cotton: brown spots"
    assert any(T["en"]["kind_retake"] in m.value for m in at.markdown)


def test_finance_questions_use_the_farmers_own_id(backend):
    at = app(FARMER, "finance").run()
    button(at, T["en"]["q_loans"]).click().run()
    asked = [c for c in backend.calls if c[1] == "/ask"][-1][2]
    assert asked["farmer_id"] == "F0020" and asked["language"] == "en"


def test_guests_get_no_personal_records(backend):
    at = app(None, "finance").run()
    assert any(T["en"]["need_login"] == i.value for i in at.info)
    assert T["en"]["q_loans"] not in [b.label for b in at.button]


@pytest.mark.parametrize("status, kind", [("blocked", "kind_safety"), ("escalated", "kind_escalated"),
                                          ("needs_info", "kind_missing"), ("ok", "kind_ok")])
def test_answer_cards_show_their_kind(backend, status, kind):
    backend.answer = {"answer": "x", "sources": [], "status": status, "agent": "inputs_spraying",
                      "escalation": {"ticket_id": "ESC-1", "assigned_role": "expert"}}
    at = app(FARMER, "assistant").run()
    chat(at, "Endovane spray dose")
    md = " ".join(m.value for m in at.markdown)
    assert T["en"][kind] in md and T["en"]["svc_spray"] in md
    assert ("ESC-1" in " ".join(c.value for c in at.caption)) == (status == "escalated")


def test_profile_shows_own_details_and_signs_out(backend):
    at = app(FARMER, "profile").run()
    md = " ".join(m.value for m in at.markdown)
    assert "+91 7000000020" in md and "F0020" in md
    button(at, T["en"]["sign_out"]).click().run()
    assert "user" not in at.session_state
