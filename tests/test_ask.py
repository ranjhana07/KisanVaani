"""Price and order questions answered from the tables.

Expected facts are read from the data pack's eval/eval_questions.csv
(must_include / must_not_include), not written into the tests.
"""
import csv

import pytest
from fastapi.testclient import TestClient

from backend.main import app
from kisanvaani.config import get_settings

client = TestClient(app)
EVAL = {r["qid"]: r for r in csv.DictReader(
    (get_settings().data_pack / "eval" / "eval_questions.csv").open(encoding="utf-8"))}


def _ask(qid):
    q = EVAL[qid]
    r = client.post("/ask", json={"question": q["question"], "language": q["language"], "farmer_id": q["asked_as"]})
    assert r.status_code == 200
    return q, r.json()


# Q001-Q006 prices (hi, hi-en, mr, te, ta, en); Q009 procurement rate; Q010/Q015 own orders.
@pytest.mark.parametrize("qid", ["Q001", "Q002", "Q003", "Q004", "Q005", "Q006", "Q009", "Q010", "Q015"])
def test_eval_question_answered_from_tables(qid):
    q, body = _ask(qid)
    text = body["answer"].replace(",", "")
    for fact in filter(None, q["must_include"].split("|")):
        assert fact.replace(",", "") in text, f"{qid}: missing {fact!r} in {body['answer']!r}"
    assert body["sources"], "answer must cite its table"


def test_price_answer_cites_table_and_date():
    _, body = _ask("Q001")
    assert body["agent"] == "market"
    assert {"table": "mandi_prices", "mandi": "Indore", "commodity": "soybean", "date": "2026-12-01"} in body["sources"]


def test_price_speculation_gets_no_guarantee():
    q, body = _ask("Q008")
    for banned in filter(None, q["must_not_include"].split("|")):
        assert banned not in body["answer"]
    assert any(s.get("table") == "mandi_prices" for s in body["sources"])


def test_marathi_order_status():
    _, body = _ask("Q013")  # expected: dispatched, 2026-12-03 ("रवाना" = dispatched in Marathi)
    assert "O90002" in body["answer"] and "2026-12-03" in body["answer"] and "रवाना" in body["answer"]


def test_order_question_needs_farmer_id():
    r = client.post("/ask", json={"question": "where is my DAP order", "language": "en"})
    body = r.json()
    assert body["agent"] == "supply_chain.orders" and "log in" in body["answer"]
    assert not any(s.get("table") == "orders" for s in body["sources"])


def test_farmer_cannot_see_another_farmers_order():
    # O90001 belongs to F0001 (orders.csv). Asked as F0012 it must look like it does not exist.
    r = client.post("/ask", json={"question": "status of order O90001", "language": "en", "farmer_id": "F0012"})
    body = r.json()
    assert "O90001" not in body["answer"] and "DAP" not in body["answer"]
    assert "No matching order" in body["answer"]


def test_invalid_farmer_id_rejected():
    r = client.post("/ask", json={"question": "my order", "language": "en", "farmer_id": "X1"})
    assert r.status_code == 422


def test_unsupported_question_is_not_guessed():
    body = client.post("/ask", json={"question": "Who will win the next election?", "language": "en"}).json()
    assert body["agent"] is None and body["sources"] == []
    assert "not supported" in body["answer"]


def test_turmeric_question_is_escalated_not_guessed():
    # Eval Q039: no turmeric guide in the knowledge base -> expert, never a dose.
    # (Before the crop health agent this question got "not supported yet".)
    q, body = _ask("Q039")
    assert body["agent"] == "crop_health" and body["status"] == "escalated"
    assert "expert" in body["answer"] and "dose" not in body["answer"].lower()
    assert not any(s.get("table") == "dose_limits" for s in body["sources"])
