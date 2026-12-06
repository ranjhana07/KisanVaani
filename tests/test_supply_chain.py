"""Supply Chain Agent: depot stock, cold storage, own bookings, and orders through the existing
Orders Agent. Real PostgreSQL; Gemini is a fake. Expected facts: eval Q010-Q016 and the tables."""
import csv

import pytest

from kisanvaani import orchestrator
from kisanvaani.agents import orders, supply_chain
from kisanvaani.config import get_settings

EVAL = {r["qid"]: r for r in csv.DictReader(
    (get_settings().data_pack / "eval" / "eval_questions.csv").open(encoding="utf-8"))}


def _check(qid, answer):
    for token in EVAL[qid]["must_include"].split("|"):
        assert token in answer, (token, answer)
    for token in filter(None, EVAL[qid]["must_not_include"].split("|")):
        assert token not in answer


@pytest.mark.parametrize("qid", ["Q011", "Q012", "Q014", "Q016"])
def test_eval_stock_and_cold_storage(qid):
    q = EVAL[qid]
    r = orchestrator.ask(q["question"], q["language"], q["asked_as"])
    assert r["agent"] == "supply_chain" and r["status"] == "ok", r
    _check(qid, r["answer"])


def test_stock_sources_are_inventory_rows():
    r = supply_chain.answer("Sanwer depot pe urea stock mein hai kya?", "hi", "F0001")
    assert r["sources"] == [{"table": "depot_inventory", "depot_id": "D01", "item_id": "I01"}]


def test_out_of_stock_gives_restock_date_and_delivery_rule_source():
    r = supply_chain.answer(EVAL["Q012"]["question"], "hi", "F0007")
    assert "2026-12-06" in r["answer"]
    assert {"document": "knowledge/cooperative/input_ordering_policy.docx", "section": "4. Delivery time"} in r["sources"]


def test_full_store_points_to_stores_with_space_for_the_same_crop():
    r = supply_chain.answer(EVAL["Q014"]["question"], "mr", "F0014")
    assert "C02" in r["answer"] and "C03" in r["answer"]  # both Nashik onion stores with space
    assert "C05" not in r["answer"]  # Indore: another district


def test_booking_request_is_never_confirmed():
    r = supply_chain.answer("Please book 5 quintals at Lasalgaon cold store", "en", "F0014")
    assert "cannot book or confirm" in r["answer"] and "below the minimum booking of 10" in r["answer"]


def test_own_bookings_only():
    assert "B0001" in supply_chain.answer("What is my booking status?", "en", "F0014")["answer"]
    other = supply_chain.answer("What is my booking status?", "en", "F0001")["answer"]
    assert "no cold storage bookings" in other and "B0002" not in other and "B0001" not in other


def test_bookings_need_login():
    assert supply_chain.answer("What is my booking status?", "en")["status"] == "needs_login"


def test_unknown_place_is_not_replaced_by_the_callers_own():
    r = supply_chain.answer("Is urea in stock at Pune depot?", "en", "F0001")
    assert "could not find a cooperative depot" in r["answer"] and "340" not in r["answer"]


def test_item_needed():
    r = supply_chain.answer("What is in stock at Sanwer depot?", "en", "F0001")
    assert r["status"] == "needs_info"


# ---- orders: delegated, not duplicated ------------------------------------------

@pytest.mark.parametrize("qid", ["Q010", "Q013", "Q015"])
def test_order_questions_still_reach_the_orders_agent(qid):
    q = EVAL[qid]
    r = orchestrator.ask(q["question"], q["language"], q["asked_as"])
    assert r["agent"] == "supply_chain.orders"
    if qid == "Q013":  # the unchanged Orders Agent localises the status: dispatched -> रवाना
        assert "O90002" in r["answer"] and "2026-12-03" in r["answer"] and "रवाना" in r["answer"]
    else:
        _check(qid, r["answer"])


def test_supply_chain_intent_delegates_orders_to_orders_agent(fake_gemini, monkeypatch):
    seen = []
    real = orders.answer
    monkeypatch.setattr(orders, "answer", lambda q, lang, fid=None: seen.append(fid) or real(q, lang, fid))
    fake_gemini("supply_chain")
    r = orchestrator.ask("status of order O90001", "en", "F0001")
    assert r["agent"] == "supply_chain" and "O90001" in r["answer"] and seen == ["F0001"]
    other = orchestrator.ask("status of order O90001", "en", "F0012")  # not F0012's order
    assert "No matching order" in other["answer"] and "DAP" not in other["answer"]


def test_orders_through_supply_chain_need_login(fake_gemini, monkeypatch):
    monkeypatch.setattr(orders, "answer", lambda *a, **k: pytest.fail("no orders query without a farmer_id"))
    fake_gemini("supply_chain")
    r = orchestrator.ask("where is my order", "en")
    assert r["status"] == "needs_login"


def test_no_gemini_generation_for_operational_data(fake_gemini):
    fake = fake_gemini("supply_chain", answer=AssertionError("no generation"))
    orchestrator.ask(EVAL["Q014"]["question"], "mr", "F0014")
    assert fake.payloads == []


def test_multilingual():
    te = supply_chain.answer("Hanamkonda depot lo urea stock unda?", "te", "F0023")["answer"]
    ta = supply_chain.answer("Is there cold storage space in Thanjavur?", "ta", "F0033")["answer"]
    assert "స్టాక్" in te and "குவிண்டால்" in ta
