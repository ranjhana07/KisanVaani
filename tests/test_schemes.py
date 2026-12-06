"""Government Schemes Agent: scheme terms from the current circular, the caller's own estimate and
application status, and the superseded circular only when asked. Gemini is always a fake.

Expected facts: eval Q026-Q030, schemes.csv, subsidy_applications.csv, farmers.csv.
"""
import csv

import pytest

from kisanvaani import orchestrator
from kisanvaani.agents import schemes
from kisanvaani.config import get_settings

from conftest import cite

EVAL = {r["qid"]: r for r in csv.DictReader(
    (get_settings().data_pack / "eval" / "eval_questions.csv").open(encoding="utf-8"))}


def _check(qid, r):
    for token in EVAL[qid]["must_include"].split("|"):
        assert token in r["answer"], (token, r["answer"])
    for token in filter(None, EVAL[qid]["must_not_include"].split("|")):
        assert token not in r["answer"], (token, r["answer"])


@pytest.mark.parametrize("qid", ["Q026", "Q027", "Q028", "Q029"])
def test_eval_scheme_questions(qid):
    q = EVAL[qid]
    r = orchestrator.ask(q["question"], q["language"], q["asked_as"])
    assert r["agent"] == "schemes" and r["status"] == "ok", r
    _check(qid, r)


def test_terms_are_parsed_from_the_current_circular_not_hardcoded():
    t = schemes.drip_terms()
    assert (t["small"], t["other"], t["cap"], t["area"]) == (55, 45, 60000, 5)
    assert t["path"] == schemes.schemes()["SCH-DRIP"]["current"]
    old = schemes.drip_terms(schemes.schemes()["SCH-DRIP"]["superseded"][0])
    assert (old["small"], old["cap"]) == (45, 55000)  # OCR text of the 2025 scan


def test_estimate_uses_the_callers_own_record_and_is_not_a_guarantee():
    r = schemes.answer("How much drip subsidy can I get?", "en", "F0001")  # 1.2 acres, marginal
    assert "1.2 acres" in r["answer"] and "Rs 39,600" in r["answer"]  # 55% x 60,000 x 1.2
    assert "not a guarantee" in r["answer"]
    assert {"table": "farmers", "farmer_id": "self", "fields": "land_acres, category"} in r["sources"]


def test_estimate_caps_area_and_uses_other_rate():
    r = schemes.answer("How much drip subsidy can I get for my 8 acres?", "en", "F0003")  # 8 acres, other
    assert "45%" in r["answer"] and "x 5 = Rs 1,35,000" in r["answer"] and "at most 5 acres" in r["answer"]


def test_status_is_the_callers_own_application_only():
    r = schemes.answer("What is the status of my drip application?", "en", "F0001")
    assert "no scheme application" in r["answer"]
    assert "A0001" not in r["answer"] and "A0002" not in r["answer"]
    own = schemes.answer("What is the status of my drip application?", "en", "F0014")
    assert "A0001" in own["answer"] and "A0002" not in own["answer"]


def test_status_without_login():
    r = orchestrator.ask("What is the status of my subsidy application?", "en")
    assert r["agent"] == "schemes" and r["status"] == "needs_login"


def test_general_information_is_not_presented_as_own_status():
    r = schemes.answer("How much subsidy is given for drip irrigation?", "en", "F0014")
    assert "A0001" not in r["answer"] and "66,000" not in r["answer"] and "55%" in r["answer"]


def test_unclear_scheme_asks_which():
    r = schemes.answer("Tell me about subsidy", "en", "F0001")
    assert r["status"] == "needs_info" and "Drip and Sprinkler Subsidy" in r["answer"]


def test_old_circular_only_when_asked_and_marked_superseded():
    q = EVAL["Q030"]
    r = orchestrator.ask(q["question"], q["language"])  # asked as S900 (admin): no farmer login
    assert r["agent"] == "schemes" and r["status"] == "ok"
    _check("Q030", r)
    assert all(s["current"] is False for s in r["sources"])


def test_current_documents_only_by_default(fake_gemini):
    fake = fake_gemini("schemes", answer=lambda p: cite(p, "Documents"))
    r = orchestrator.ask("What documents do I need for drip subsidy?", "en", "F0001")
    assert r["status"] == "ok" and r["sources"][0]["section"] == "4. Documents" and r["sources"][0]["current"]
    assert all("2025" not in e["title"] for e in fake.payloads[0]["EVIDENCE"])
    assert all("F0001" not in str(p) for p in fake.payloads)  # no farmer data in the evidence


@pytest.mark.parametrize("failure", [RuntimeError("503"), "{bad json",
                                     {"sufficient": True, "answer": "You are eligible. [S1]", "uncertainty": "",
                                      "cited": ["S9"]}])
def test_gemini_failure_falls_back_to_quoted_sections(fake_gemini, failure):
    fake_gemini("schemes", answer=failure)
    r = schemes.answer("What documents do I need for drip subsidy?", "en", "F0001")
    assert r["status"] == "ok" and "eligible" not in r["answer"] and r["answer"].startswith('From "')


def test_nothing_retrieved_escalates(monkeypatch):
    from kisanvaani import grounded
    monkeypatch.setattr(grounded, "doc_answer", lambda *a, **k: (None, [], []))
    r = orchestrator.ask("Who decides drip subsidy appeals?", "en", "F0001")
    assert r["agent"] == "schemes" and r["status"] == "escalated"
    assert r["escalation"]["assigned_role"] == "expert" and r["escalation"]["assigned_to"] == "S103"


def test_multilingual():
    te = schemes.answer(EVAL["Q028"]["question"], "te", "F0023")["answer"]
    hi = schemes.answer(EVAL["Q027"]["question"], "hi", "F0002")["answer"]
    assert "దరఖాస్తు" in te and "सीमांत" in hi
