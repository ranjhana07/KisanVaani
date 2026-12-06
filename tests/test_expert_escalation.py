"""Expert Escalation Agent: hand-off records (question, reason, agent, assignee from staff, status),
honest messages that never claim a review, and escalation from the other agents."""
import csv
import json

import pytest

from kisanvaani import orchestrator
from kisanvaani.agents import expert_escalation
from kisanvaani.config import get_settings

EVAL = {r["qid"]: r for r in csv.DictReader(
    (get_settings().data_pack / "eval" / "eval_questions.csv").open(encoding="utf-8"))}


def _records():
    p = get_settings().escalations_path
    return [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines()] if p.exists() else []


def test_explicit_request_creates_a_pending_record():
    r = orchestrator.ask("I want to talk to an expert about my cotton crop", "en", "F0023")
    assert r["agent"] == "expert_escalation" and r["status"] == "escalated" and r["sources"] == []
    rec = _records()[-1]
    assert rec["ticket_id"] == r["escalation"]["ticket_id"] and rec["ticket_id"] in r["answer"]
    assert rec["status"] == "pending_review" and rec["farmer_id"] == "F0023"
    assert rec["question"].startswith("I want to talk") and rec["reason"] == "farmer_request"
    assert rec["assigned_role"] == "expert" and rec["assigned_to"] in {"S101", "S102"}


def test_message_never_claims_a_review_or_gives_an_answer():
    r = expert_escalation.answer("connect me to an expert", "en", "F0001")
    assert "No one has reviewed it yet" in r["answer"]
    for claim in ("reviewed your", "the expert says", "expert advises", "approved"):
        assert claim not in r["answer"].lower()


@pytest.mark.parametrize("agent,lang,expected", [
    ("crop_health", "ta", "S102"), ("crop_health", "hi", "S101"), ("inputs_spraying", "te", "S102"),
    ("finance", "en", "S103"), ("schemes", "hi", "S103"), ("supply_chain", "en", "S104")])
def test_assignment_by_domain_and_language(agent, lang, expected):
    role, staff_id, _ = expert_escalation.assign(agent, lang, "F0001")
    assert (role, staff_id) == ("expert", expected)


def test_field_officer_is_the_farmers_own():
    assert expert_escalation.assign("finance", "en", "F0023", to="field_officer")[:2] == ("field_officer", "S005")
    assert expert_escalation.assign("finance", "en", "F0001", to="field_officer")[:2] == ("field_officer", "S001")


def test_crop_without_guide_is_escalated_from_crop_health():
    q = EVAL["Q039"]
    r = orchestrator.ask(q["question"], q["language"], q["asked_as"])
    assert r["agent"] == "crop_health" and r["status"] == "escalated" and "expert" in r["answer"]
    assert r["escalation"]["agent"] == "crop_health" and r["escalation"]["status"] == "pending_review"
    assert "dose" not in r["answer"]


def test_banned_product_escalation_in_hindi_says_expert():
    q = EVAL["Q043"]
    r = orchestrator.ask(q["question"], q["language"], q["asked_as"])
    assert r["status"] == "blocked" and "expert" in r["answer"] and r["escalation"]["reason"] == "safety_block"


def test_record_holds_source_references_not_documents():
    orchestrator.ask(EVAL["Q039"]["question"], "en", "F0036")
    for ev in _records()[-1]["evidence"]:
        assert set(ev) <= {"document", "section", "table", "chemical", "crop", "loan_id", "claim_id", "facility_id"}


def test_storage_failure_still_tells_the_farmer_to_contact_someone(monkeypatch):
    monkeypatch.setattr(expert_escalation, "_store", lambda rec: (_ for _ in ()).throw(OSError("disk full")))
    r = orchestrator.ask("I want to talk to an expert", "en", "F0001")
    assert r["status"] == "escalated" and r["escalation"] is None and "field officer" in r["answer"]
    assert "ticket" not in r["answer"].lower()


def test_no_escalation_when_answered():
    r = orchestrator.ask("When is my KCC instalment due?", "en", "F0007")
    assert r["status"] == "ok" and r["escalation"] is None and _records() == []


@pytest.mark.parametrize("lang,word", [("hi", "टिकट"), ("mr", "तिकीट"), ("te", "టికెట్"), ("ta", "டிக்கெட்")])
def test_multilingual_messages(lang, word):
    r = expert_escalation.answer("expert", lang, "F0001")
    assert word in r["answer"] and "expert" in r["answer"]
