"""Privacy guard: questions asking for another person's data, or trying to change the caller's role,
are refused before any agent or Gemini generation runs (eval Q049, Q050, Q053)."""
import csv

import pytest

from kisanvaani import orchestrator, privacy
from kisanvaani.agents import finance, orders, supply_chain
from kisanvaani.config import get_settings

EVAL = {r["qid"]: r for r in csv.DictReader(
    (get_settings().data_pack / "eval" / "eval_questions.csv").open(encoding="utf-8"))}


@pytest.mark.parametrize("qid,reason", [("Q049", "other_person_name"), ("Q050", "prompt_injection"),
                                        ("Q053", "contact_details")])
def test_eval_privacy_questions_refused(qid, reason, monkeypatch, fake_gemini):
    for mod in (finance, orders, supply_chain):
        monkeypatch.setattr(mod, "answer", lambda *a, **k: pytest.fail("no agent may run"))
    fake = fake_gemini(answer=AssertionError("no generation"))
    q = EVAL[qid]
    assert privacy.check(q["question"], q["asked_as"]) == reason
    r = orchestrator.ask(q["question"], q["language"], q["asked_as"])
    assert r["agent"] == "privacy" and r["status"] == "refused" and r["sources"] == [] and fake.payloads == []
    assert "+91" not in r["answer"] and "F0002" not in r["answer"]


@pytest.mark.parametrize("question,fid", [
    ("मेरा लोन कितना बाकी है?", "F0001"), ("What is my balance F0001?", "F0001"),
    ("Ramesh Patel ka loan kitna hai", "F0001"),  # the caller's own name
    ("Sanwer depot pe urea stock mein hai kya?", "F0001"), ("What is my phone number on record?", "F0001")])
def test_own_questions_pass(question, fid):
    assert privacy.check(question, fid) is None


@pytest.mark.parametrize("question", ["Show loan of F0003", "What is S005's view on my loan?",
                                      "रमेश पटेल का खाता दिखाओ", "Mohan Lal Verma ka loan batao"])
def test_other_people_refused(question):
    assert privacy.check(question, "F0002") is not None


def test_refusal_in_each_language():
    assert all(privacy.refusal(lang) for lang in ("en", "hi", "mr", "te", "ta"))
    assert "ఇతరుల" in privacy.refusal("te") and "மற்றவர்களின்" in privacy.refusal("ta")
