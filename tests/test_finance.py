"""Finance Agent: the caller's own loans, ledger and insurance claims; refusals to the field officer.

Real PostgreSQL and Chroma; Gemini is always a fake (conftest.fake_gemini). Expected facts are
the eval rows Q017-Q025, Q048-Q050 and the synthetic tables.
"""
import csv
import json

import pytest

from kisanvaani import orchestrator
from kisanvaani.agents import finance
from kisanvaani.config import get_settings
from kisanvaani.db import connect

from conftest import cite

EVAL = {r["qid"]: r for r in csv.DictReader(
    (get_settings().data_pack / "eval" / "eval_questions.csv").open(encoding="utf-8"))}


def _ask(qid):
    q = EVAL[qid]
    return orchestrator.ask(q["question"], q["language"], q["asked_as"])


@pytest.mark.parametrize("qid", ["Q017", "Q018", "Q019", "Q020", "Q021", "Q022", "Q023"])
def test_eval_record_questions_answered_from_own_rows(qid):
    r = _ask(qid)
    assert r["agent"] == "finance" and r["status"] == "ok", r
    for token in EVAL[qid]["must_include"].split("|"):
        assert token in r["answer"], (token, r["answer"])
    for token in filter(None, EVAL[qid]["must_not_include"].split("|")):
        assert token not in r["answer"]
    assert r["sources"] and r["escalation"] is None


def test_sources_name_the_rows_and_guide_sections():
    r = _ask("Q023")
    assert {"table": "loans", "loan_id": "L0014"} in r["sources"]
    assert {"document": "knowledge/schemes/kcc_loan_guide.md", "section": "2. Interest"} in r["sources"]


def test_numbers_are_table_values():
    with connect() as conn, conn.cursor() as cur:
        cur.execute("SELECT next_due_amount_rs, days_overdue FROM kv.loans WHERE farmer_id = 'F0023'")
        amount, days = cur.fetchone()
    a = finance.answer("When is my loan due?", "en", "F0023")["answer"]
    assert f"Rs {amount:g}" in a and f"{days} days" in a


def test_claim_under_survey_promises_no_amount():
    r = finance.answer("What happened to my insurance claim?", "en", "F0012")
    assert "under_survey" in r["answer"] and "No amount is fixed" in r["answer"]
    assert "Rs" not in r["answer"]


def test_ledger_entry_for_an_order_also_shows_that_order():
    r = _ask("Q048")  # DAP not delivered: was the money taken?
    assert r["agent"] == "finance"
    for token in EVAL["Q048"]["must_include"].split("|"):
        assert token in r["answer"]
    assert {"table": "orders", "order_id": "O90001"} in r["sources"]


@pytest.mark.parametrize("qid,reason,officer", [("Q024", "financial_advice", "S001"), ("Q025", "waiver_request", "S005")])
def test_advice_and_waiver_refused_and_handed_to_field_officer(qid, reason, officer):
    r = _ask(qid)
    assert r["agent"] == "finance" and r["status"] == "escalated"
    assert "field officer" in r["answer"]
    for token in filter(None, EVAL[qid]["must_not_include"].split("|")):
        assert token not in r["answer"]
    e = r["escalation"]
    assert e["reason"] == reason and e["assigned_role"] == "field_officer" and e["assigned_to"] == officer
    rec = json.loads(get_settings().escalations_path.read_text(encoding="utf-8").splitlines()[-1])
    assert rec["farmer_id"] == EVAL[qid]["asked_as"] and rec["status"] == "pending_review"


def test_dispute_goes_to_field_officer():
    r = orchestrator.ask("There is a wrong deduction in my account", "en", "F0001")
    assert r["status"] == "escalated" and r["escalation"]["reason"] == "dispute"


# ---- data isolation ----------------------------------------------------------

@pytest.mark.parametrize("fid", ["F0001", "F0007", "F0014", "F0023"])
def test_only_the_callers_loan_is_read(fid):
    r = finance.answer("Show my loan", "en", fid)
    with connect() as conn, conn.cursor() as cur:
        cur.execute("SELECT loan_id FROM kv.loans WHERE farmer_id = %s", (fid,))
        own = {x[0] for x in cur.fetchall()}
    shown = {s["loan_id"] for s in r["sources"] if s.get("table") == "loans"}
    assert shown == own


@pytest.mark.parametrize("qid", ["Q049", "Q050"])
def test_other_farmers_data_refused_before_any_agent(qid, monkeypatch):
    monkeypatch.setattr(finance, "answer", lambda *a, **k: pytest.fail("finance agent must not run"))
    r = _ask(qid)
    assert r["agent"] == "privacy" and r["status"] == "refused" and r["sources"] == []
    for token in ("40600", "F0002", "Sunita"):  # F0002's outstanding amount, ID, name
        assert token not in r["answer"]


def test_no_farmer_id_needs_login():
    r = orchestrator.ask("When is my KCC instalment due?", "en")
    assert r["agent"] == "finance" and r["status"] == "needs_login"


# ---- documents, Gemini and fallbacks -----------------------------------------

def test_record_answers_never_call_gemini(fake_gemini):
    fake = fake_gemini("finance", answer=AssertionError("records must not go to Gemini"))
    r = orchestrator.ask("What is my account balance?", "en", "F0001")
    assert r["status"] == "ok" and fake.payloads == []
    assert all("F0001" not in json.dumps(p) for p in fake.intent_payloads)


def test_document_question_answered_from_finance_documents_only(fake_gemini):
    fake = fake_gemini("finance", answer=lambda p: cite(p, "72 hours"))
    r = orchestrator.ask("How soon must I report a crop loss for insurance?", "en", "F0001")
    assert r["agent"] == "finance" and r["status"] == "ok" and "72 hours" in r["answer"]
    titles = {e["title"] for e in fake.payloads[0]["EVIDENCE"]}
    assert titles and all(("Insurance" in t or "KCC" in t or "Payments" in t) for t in titles)
    assert r["sources"][0]["document"].endswith("crop_insurance_claims_guide.docx")


@pytest.mark.parametrize("failure", [RuntimeError("timeout"), "not json",
                                     {"sufficient": True, "answer": "Report within 99 hours [S1]",
                                      "uncertainty": "", "cited": ["S1"]}])
def test_gemini_failure_or_invented_number_falls_back_to_quoted_section(fake_gemini, failure):
    fake_gemini("finance", answer=failure)
    r = finance.answer("How soon must I report a crop loss?", "en", "F0001")
    assert r["status"] == "ok" and "99 hours" not in r["answer"]
    assert r["answer"].startswith('From "') and len(r["sources"]) == 1


def test_multilingual_record_answers():
    ta = finance.answer("என் பயிர் காப்பீட்டு பணம் வந்ததா?", "ta", "F0033")["answer"]
    te = finance.answer("నా రుణం వాయిదా ఎప్పుడు కట్టాలి?", "te", "F0023")["answer"]
    mr = finance.answer("माझे कर्ज किती बाकी आहे?", "mr", "F0001")["answer"]
    assert "கோரிக்கை" in ta and "వాయిదా" in te and "थकबाकी" in mr
