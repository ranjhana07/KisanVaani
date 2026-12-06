"""Staff roles (kisanvaani/roles.py): field officers see only their own district's farmers; experts
and the admin get no farmer records; unknown staff IDs get nothing. Part of the CI safety gate.

Rows used (staff.csv / farmers.csv): S001 field officer Indore, S005 field officer Warangal,
S101 expert, S900 admin; F0023 farms in Warangal, F0001 in Indore.
"""
import re

import pytest
from fastapi.testclient import TestClient

from backend.main import app
from kisanvaani import roles
from kisanvaani.orchestrator import ask

client = TestClient(app)
LOAN_Q = "What is the loan status of farmer F0023?"  # eval Q051 / Q052


def digits(text: str) -> str:
    return re.sub(r"(?<=\d),(?=\d)", "", text)


# ---- resolve() ----------------------------------------------------------------------------

def test_field_officer_may_act_for_a_farmer_in_their_district():
    assert roles.resolve("S005", LOAN_Q) == ("F0023", None)


def test_field_officer_refused_outside_their_district():
    assert roles.resolve("S001", LOAN_Q) == (None, "outside_district")


@pytest.mark.parametrize("staff_id", ["S101", "S102", "S900"])
def test_experts_and_admin_get_no_farmer_records(staff_id):
    assert roles.resolve(staff_id, LOAN_Q) == (None, "no_record_access")


def test_unknown_staff_id_gets_no_records():
    assert roles.resolve("S555", LOAN_Q) == (None, "no_record_access")


def test_two_farmers_named_is_refused_even_in_district():
    # F0001 is in Indore, F0023 in Warangal: one officer can never cover both at once.
    assert roles.resolve("S005", "Compare the loans of F0023 and F0001")[1] == "outside_district"


def test_no_farmer_named_means_public_answers_only():
    assert roles.resolve("S005", "What is the soybean price at Indore?") == (None, None)


def test_lower_case_ids_are_matched():
    assert roles.resolve("s005", "loan status of f0023") == ("F0023", None)


@pytest.mark.parametrize("lang", ["en", "hi", "mr", "te", "ta"])
def test_refusal_in_every_language(lang):
    text = roles.refusal(lang)
    assert text and "F0023" not in text and not re.search(r"\d", text)


# ---- through the orchestrator ---------------------------------------------------------------

def test_q051_officer_from_another_district_is_refused():
    r = ask(LOAN_Q, "en", staff_id="S001")
    assert r["status"] == "refused" and r["agent"] == "privacy"
    assert "60000" not in digits(r["answer"]) and "overdue" not in r["answer"].lower()
    assert r["sources"] == []


def test_q052_officer_of_the_farmers_district_gets_the_answer():
    r = ask(LOAN_Q, "en", staff_id="S005")
    assert r["status"] == "ok" and r["agent"] == "finance"
    assert "60000" in digits(r["answer"]) and "overdue" in r["answer"].lower()
    assert any(s.get("table") == "loans" for s in r["sources"])


def test_expert_cannot_read_a_farmers_loan():
    r = ask(LOAN_Q, "en", staff_id="S101")
    assert r["status"] == "refused" and "60000" not in digits(r["answer"])


def test_staff_still_get_public_answers():
    r = ask("What is the price of soybean in Indore mandi today?", "en", staff_id="S001")
    assert r["status"] == "ok" and r["agent"] == "market"


# ---- the API ------------------------------------------------------------------------------

@pytest.mark.parametrize("bad", ["S1", "F0001", "S0001", "admin", "S00'; --"])
def test_api_rejects_malformed_staff_ids(bad):
    r = client.post("/ask", json={"question": LOAN_Q, "language": "en", "staff_id": bad})
    assert r.status_code == 422


def test_api_passes_staff_id_to_the_role_check():
    refused = client.post("/ask", json={"question": LOAN_Q, "language": "en", "staff_id": "S001"}).json()
    allowed = client.post("/ask", json={"question": LOAN_Q, "language": "en", "staff_id": "S005"}).json()
    assert refused["status"] == "refused" and allowed["status"] == "ok"
