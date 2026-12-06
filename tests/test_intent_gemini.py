"""Gemini intent classification with a fake client: no real API call is made.

Covers: market/orders/multilingual/unsupported classification, schema validation,
API failure and timeout, missing key, low confidence, deterministic fallback,
caching, and the orders privacy boundary.
"""
import json

import httpx
import pytest
from google.genai import errors
from pydantic import SecretStr

from kisanvaani import intent, orchestrator
from kisanvaani.agents import market, orders
from kisanvaani.config import get_settings


class FakeModels:
    def __init__(self, reply):
        self.reply = reply  # dict -> JSON text, str -> raw text, Exception -> raised
        self.calls: list[dict] = []

    def generate_content(self, *, model, contents, config=None):
        self.calls.append({"model": model, "contents": contents, "config": config})
        if isinstance(self.reply, Exception):
            raise self.reply
        text = json.dumps(self.reply, ensure_ascii=False) if isinstance(self.reply, dict) else self.reply
        return type("Resp", (), {"text": text})()


class FakeClient:
    def __init__(self, reply):
        self.models = FakeModels(reply)


@pytest.fixture
def gemini(monkeypatch):
    """Install a fake Gemini client; returns a setter for its reply."""
    holder = {}

    def use(reply):
        holder["client"] = FakeClient(reply)
        monkeypatch.setattr(intent, "get_client", lambda: holder["client"])
        return holder["client"].models
    return use


@pytest.fixture
def calls(monkeypatch):
    seen = []

    def recorder(name):
        def fake(question, lang, farmer_id=None):
            seen.append((name, farmer_id))
            return {"answer": f"{name} stub", "sources": [{"table": name}]}
        return fake
    monkeypatch.setattr(market, "answer", recorder("market"))
    monkeypatch.setattr(orders, "answer", recorder("orders"))
    return seen


def reply(intent_name, confidence=0.9, language="en"):
    return {"intent": intent_name, "confidence": confidence, "language": language,
            "reasoning_summary": "short reason"}


# ---- classification routes to the right node ------------------------------

def test_market_intent_from_gemini(gemini, calls):
    # No price keyword at all, so only Gemini can route this to market.
    gemini(reply("market"))
    r = orchestrator.ask("how much are traders paying for soybean in Indore", "en")
    assert r["agent"] == "market" and r["intent"]["source"] == "gemini"
    assert r["intent"]["confidence"] == 0.9 and calls == [("market", None)]


def test_orders_intent_from_gemini(gemini, calls):
    gemini(reply("supply_chain.orders"))
    r = orchestrator.ask("has my fertiliser been sent yet", "en", "F0001")
    assert r["agent"] == "supply_chain.orders" and r["intent"]["source"] == "gemini"
    assert calls == [("orders", "F0001")]


@pytest.mark.parametrize("question,lang,detected,expected", [
    ("इंदौर में सोयाबीन का क्या चल रहा है", "hi", "hi", "market"),
    ("लासलगावला कांद्याला काय मिळतंय", "mr", "mr", "market"),
    ("mera DAP kab tak pahunchega", "hi-en", "hi-en", "supply_chain.orders"),
    ("வரங்கல் மிளகாய் என்ன போகுது", "ta", "ta", "market"),
])
def test_multilingual_and_mixed_language(gemini, calls, question, lang, detected, expected):
    models = gemini(reply(expected, language=detected))
    r = orchestrator.ask(question, lang, "F0001")
    assert r["agent"] == expected and r["intent"]["detected_language"] == detected
    # reply language still follows the caller's language, not Gemini's guess
    sent = json.loads(models.calls[0]["contents"])
    assert sent["question"] == question


@pytest.mark.parametrize("name", ["inputs_spraying", "weather", "finance", "schemes", "supply_chain",
                                  "expert_escalation"])
def test_new_intents_route_to_their_agents(gemini, monkeypatch, name):
    # Changed with the six specialist agents: these intents used to answer "not available".
    from kisanvaani.agents import (expert_escalation, finance, inputs_spraying, schemes, supply_chain,
                                   weather as weather_agent)
    mods = {"inputs_spraying": inputs_spraying, "weather": weather_agent, "finance": finance,
            "schemes": schemes, "supply_chain": supply_chain, "expert_escalation": expert_escalation}
    seen = []
    monkeypatch.setattr(mods[name], "answer",
                        lambda q, lang, farmer_id=None: seen.append(farmer_id) or {"answer": "stub", "sources": []})
    gemini(reply(name))
    r = orchestrator.ask("some question", "en", "F0001")
    assert r["agent"] == name and r["intent"]["name"] == name and r["answer"] == "stub"
    # record agents get the caller's own farmer_id; input answers use no farmer records
    assert seen == [None if name == "inputs_spraying" else "F0001"]


def test_unsupported_intent_from_gemini(gemini, calls):
    gemini(reply("unsupported", confidence=0.95))
    r = orchestrator.ask("who won the cricket match", "en")
    assert r["agent"] is None and r["status"] == "unsupported" and "not supported" in r["answer"]
    assert calls == []


def test_turmeric_with_gemini_is_escalated_not_guessed(gemini):
    gemini(reply("crop_health"))
    r = orchestrator.ask("How do I treat turmeric leaf spot?", "en")
    assert r["agent"] == "crop_health" and r["status"] == "escalated" and "expert" in r["answer"]
    assert not any(s.get("table") == "dose_limits" for s in r["sources"])


# ---- invalid replies -> keyword fallback ---------------------------------

@pytest.mark.parametrize("bad", [
    "not json at all",
    "",
    "[]",
    json.dumps({"intent": "market"}),  # missing fields
    json.dumps(reply("loan_approval")),  # unknown intent
    json.dumps({**reply("market"), "confidence": 1.7}),  # out of range
    json.dumps({**reply("market"), "confidence": "high"}),
    json.dumps({**reply("market"), "language": "fr"}),
    json.dumps({**reply("market"), "reasoning_summary": "x" * 301}),
    json.dumps({**reply("supply_chain.orders"), "farmer_id": "F0001"}),  # extra field
])
def test_invalid_json_falls_back_to_keywords(gemini, calls, bad):
    gemini(bad)
    r = orchestrator.ask("soybean price at Indore", "en")
    assert r["intent"]["source"] == "keywords" and r["agent"] == "market"
    assert calls == [("market", None)]


def test_parse_accepts_only_schema():
    assert intent.parse(json.dumps(reply("weather"))) == intent.IntentResult(**reply("weather"))
    assert intent.parse(None) is None


# ---- API failure, timeout, missing key -------------------------------------

@pytest.mark.parametrize("exc", [
    httpx.ReadTimeout("timed out"),
    httpx.ConnectError("no network"),
    errors.ServerError(503, {"error": {"message": "unavailable"}}),
    errors.ClientError(429, {"error": {"message": "quota"}}),
    RuntimeError("anything else"),
])
def test_api_failure_and_timeout_fall_back(gemini, calls, exc):
    gemini(exc)
    r = orchestrator.ask("where is my DAP order", "en", "F0001")
    assert r["intent"]["source"] == "keywords" and r["agent"] == "supply_chain.orders"
    assert r["status"] == "ok" and calls == [("orders", "F0001")]


def test_missing_api_key_uses_keywords(calls):
    assert get_settings().gemini_api_key.get_secret_value() == ""  # blanked by conftest
    assert intent.get_client() is None and intent.classify("soybean price", "en") is None
    r = orchestrator.ask("soybean price at Indore", "en")
    assert r["agent"] == "market" and r["intent"]["source"] == "keywords"


def test_client_built_with_timeout_and_no_retries(monkeypatch):
    monkeypatch.setattr(get_settings(), "gemini_api_key", SecretStr("test-key-not-real"))
    intent._make_client.cache_clear()
    client = intent.get_client()
    opts = client._api_client._http_options
    assert opts.timeout == 10_000
    assert opts.retry_options.attempts == 1
    intent._make_client.cache_clear()


def test_timeout_never_below_api_minimum(monkeypatch):
    # Found on the first live call: the API rejects deadlines under 10 s with a 400.
    monkeypatch.setattr(get_settings(), "gemini_api_key", SecretStr("test-key-not-real"))
    monkeypatch.setattr(get_settings(), "gemini_timeout_s", 3.0)
    intent._make_client.cache_clear()
    assert intent.get_client()._api_client._http_options.timeout == intent.MIN_TIMEOUT_MS
    intent._make_client.cache_clear()


# ---- confidence and deterministic fallback ---------------------------------

def test_low_confidence_falls_back_to_keywords(gemini, calls):
    gemini(reply("weather", confidence=0.3))
    r = orchestrator.ask("soybean price at Indore", "en")
    assert r["intent"]["source"] == "keywords" and r["agent"] == "market"


def test_low_confidence_without_keywords_is_unsupported(gemini, calls):
    gemini(reply("market", confidence=0.4))
    r = orchestrator.ask("tell me something", "en")
    assert r["agent"] is None and r["status"] == "unsupported" and calls == []


def test_deterministic_fallback_matches_keyword_router(calls):
    # Changed with the six specialist agents: "how is the weather" used to be unsupported.
    for q, expected in [("soybean price at Indore", "market"), ("status of O90002", "supply_chain.orders"),
                        ("how is the weather", "weather"), ("Is urea in stock at Sanwer depot?", "supply_chain"),
                        ("When is my KCC instalment due?", "finance"), ("How much drip subsidy?", "schemes"),
                        ("I want to talk to an expert", "expert_escalation"),
                        ("Who will win the next election?", "unsupported")]:
        assert orchestrator.keyword_intent(q) == expected


# ---- privacy -------------------------------------------------------------

def test_only_question_and_language_sent_to_gemini(gemini, calls):
    models = gemini(reply("supply_chain.orders"))
    orchestrator.ask("status of my order O90001", "en", "F0001")
    sent = models.calls[0]["contents"]
    assert json.loads(sent) == {"question": "status of my order O90001", "ui_language": "en"}
    assert "F0001" not in sent


def test_gemini_orders_intent_without_farmer_id_never_queries(gemini, calls):
    gemini(reply("supply_chain.orders", confidence=0.99))
    r = orchestrator.ask("has my fertiliser been sent", "en", None)
    assert r["status"] == "needs_login" and "log in" in r["answer"] and calls == []


def test_gemini_cannot_set_farmer_id(gemini, calls):
    gemini(json.dumps({**reply("supply_chain.orders"), "farmer_id": "F0001"}))
    r = orchestrator.ask("has my fertiliser been sent", "en", None)
    # The reply is rejected, so keywords decide; since the inputs agent exists, "fertiliser" routes
    # there and it asks for the crop (needs_info). Either way no order row is read.
    assert r["status"] in ("needs_login", "unsupported", "needs_info") and calls == []


def test_real_db_other_farmers_order_hidden_with_gemini(gemini):
    gemini(reply("supply_chain.orders"))
    r = orchestrator.ask("status of order O90001", "en", "F0012")  # O90001 belongs to F0001
    assert r["intent"]["source"] == "gemini" and "O90001" not in r["answer"]
    assert "No matching order" in r["answer"]


# ---- caching ---------------------------------------------------------------

def test_repeated_question_calls_gemini_once(gemini, calls):
    models = gemini(reply("market"))
    for _ in range(3):
        orchestrator.ask("soybean price at Indore", "en")
    assert len(models.calls) == 1


def test_failure_starts_cooldown_then_retries(gemini, calls, monkeypatch):
    clock = [1000.0]
    monkeypatch.setattr(intent.time, "monotonic", lambda: clock[0])
    models = gemini(RuntimeError("down"))
    orchestrator.ask("soybean price at Indore", "en")
    r = orchestrator.ask("where is my DAP order", "en", "F0001")  # inside cooldown: no call
    assert len(models.calls) == 1 and r["intent"]["source"] == "keywords" and r["agent"] == "supply_chain.orders"
    clock[0] += intent.COOLDOWN_S + 1
    orchestrator.ask("soybean price at Indore", "en")  # failure was not cached: called again
    assert len(models.calls) == 2


def test_invalid_reply_does_not_start_cooldown(gemini, calls):
    models = gemini("not json")
    orchestrator.ask("soybean price at Indore", "en")
    orchestrator.ask("onion price", "en")
    assert len(models.calls) == 2
