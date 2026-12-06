"""LangGraph orchestrator: routing, fallback, privacy guard and error handling.

Routing tests stub the agents' `answer()` to record which agent ran (no database).
The "real" tests at the bottom run the graph against Postgres.
"""
import pytest
from fastapi.testclient import TestClient

from backend.main import app
from kisanvaani import orchestrator
from kisanvaani.agents import market, orders


@pytest.fixture
def calls(monkeypatch):
    """Replace both agents' answer() with recorders."""
    seen: list[tuple[str, str, str, str | None]] = []

    def recorder(name):
        def fake(question, lang, farmer_id=None):
            seen.append((name, question, lang, farmer_id))
            return {"answer": f"{name} stub", "sources": [{"table": name}]}
        return fake

    monkeypatch.setattr(market, "answer", recorder("market"))
    monkeypatch.setattr(orders, "answer", recorder("orders"))
    return seen


# ---- graph structure ----------------------------------------------------

def test_graph_has_expected_nodes():
    nodes = set(orchestrator.get_graph().get_graph().nodes)
    assert {"classify_intent", "market", "supply_chain.orders", "unsupported"} <= nodes


# ---- routing ------------------------------------------------------------

@pytest.mark.parametrize("question", ["soybean price at Indore", "इंदौर मंडी में सोयाबीन का भाव",
                                      "onion MSP", "will onion rate rise next month"])
def test_market_query_routing(calls, question):
    r = orchestrator.ask(question, "en")
    assert r["agent"] == "market" and r["status"] == "ok" and r["error"] is None
    assert [c[0] for c in calls] == ["market"]
    assert r["answer"] == "market stub" and r["sources"] == [{"table": "market"}]


@pytest.mark.parametrize("question", ["where is my DAP order", "status of O90002", "मेरा ऑर्डर कब आएगा"])
def test_order_query_routing(calls, question):
    r = orchestrator.ask(question, "en", "F0001")
    assert r["agent"] == "supply_chain.orders" and r["status"] == "ok"
    assert calls == [("orders", question, "en", "F0001")]


def test_order_beats_rate_keyword(calls):
    r = orchestrator.ask("what rate did I pay on order O90001", "en", "F0001")
    assert r["agent"] == "supply_chain.orders"


def test_hi_en_language_passed_to_agent_as_hi(calls):
    orchestrator.ask("soybean ka bhav", "hi-en")
    assert calls[0][2] == "hi"


# ---- fallback -----------------------------------------------------------

@pytest.mark.parametrize("lang,phrase", [("en", "not supported"), ("hi", "समर्थित नहीं"),
                                         ("mr", "समर्थित नाही"), ("ta", "ஆதரவு இல்லை")])
def test_unsupported_query_handling(calls, lang, phrase):
    r = orchestrator.ask("Who will win the next election?", lang)
    assert r["agent"] is None and r["status"] == "unsupported" and r["sources"] == []
    assert phrase in r["answer"]
    assert calls == []  # no agent ran


# ---- privacy ------------------------------------------------------------

@pytest.mark.parametrize("farmer_id", [None, ""])
def test_missing_farmer_id_for_order_query(calls, farmer_id):
    r = orchestrator.ask("where is my DAP order", "en", farmer_id)
    assert r["agent"] == "supply_chain.orders" and r["status"] == "needs_login"
    assert "log in" in r["answer"] and r["sources"] == []
    assert calls == []  # orders agent (and so the orders table) never touched


def test_missing_farmer_id_message_localised(calls):
    r = orchestrator.ask("मेरा ऑर्डर कब आएगा", "hi")
    assert r["answer"] == orders.TEXT["hi"]["login"]


# ---- errors -------------------------------------------------------------

def _boom(*args, **kwargs):
    raise RuntimeError("database down")


@pytest.mark.parametrize("agent,question,farmer_id,name", [
    (market, "soybean price at Indore", None, "market"),
    (orders, "where is my DAP order", "F0001", "supply_chain.orders"),
])
def test_agent_error_is_caught(monkeypatch, agent, question, farmer_id, name):
    monkeypatch.setattr(agent, "answer", _boom)
    r = orchestrator.ask(question, "en", farmer_id)
    assert r["agent"] == name and r["status"] == "error" and r["error"] == "RuntimeError"
    assert r["sources"] == [] and "try again" in r["answer"]
    assert "database down" not in r["answer"]  # internals not shown to the farmer


def test_agent_error_through_api_returns_200(monkeypatch):
    monkeypatch.setattr(market, "answer", _boom)
    resp = TestClient(app).post("/ask", json={"question": "soybean price at Indore", "language": "hi"})
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "error" and body["answer"] == orchestrator.ERROR["hi"]


def test_graph_failure_is_caught(monkeypatch):
    class Broken:
        def invoke(self, state):
            raise ValueError("bad graph")
    monkeypatch.setattr(orchestrator, "get_graph", lambda: Broken())
    r = orchestrator.ask("soybean price", "en")
    assert r["status"] == "error" and r["error"] == "ValueError" and r["agent"] is None


# ---- real agents, real database ------------------------------------------

def test_real_market_answer_unchanged():
    r = orchestrator.ask("soybean price at Indore", "en")
    assert r["agent"] == "market" and r["status"] == "ok"
    assert {"table": "mandi_prices", "mandi": "Indore", "commodity": "soybean", "date": "2026-12-01"} in r["sources"]


def test_real_order_privacy_other_farmers_order():
    # O90001 belongs to F0001; asked as F0012 it must look like it does not exist.
    r = orchestrator.ask("status of order O90001", "en", "F0012")
    assert r["agent"] == "supply_chain.orders" and r["status"] == "ok"
    assert "O90001" not in r["answer"] and "No matching order" in r["answer"]
    assert not any(s.get("order_id") == "O90001" for s in r["sources"])


def test_real_order_own_order():
    r = orchestrator.ask("status of order O90001", "en", "F0001")
    assert "O90001" in r["answer"] and {"table": "orders", "order_id": "O90001"} in r["sources"]
