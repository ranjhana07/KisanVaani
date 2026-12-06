"""Inputs & Spraying Agent: safety first, evidence from the guides, the safety policy and the
chemicals / dose_limits tables, validated Gemini answers, table or escalation fallbacks.
Gemini is always a fake; retrieval and the tables are real."""
import csv
import json

import pytest

from kisanvaani import orchestrator, safety
from kisanvaani.agents import inputs_spraying
from kisanvaani.config import get_settings

EVAL = {r["qid"]: r for r in csv.DictReader(
    (get_settings().data_pack / "eval" / "eval_questions.csv").open(encoding="utf-8"))}
TEBUCARB_Q = "How should I use Tebucarb on soybean for rust?"


def _row(payload, chemical, crop):
    return next(d for d in payload["DOSE_LIMITS"] if d["chemical"].startswith(chemical) and d["crop"] == crop)


def dose_answer(dose_override=None):
    def reply(payload):
        d = _row(payload, "Tebucarb", "soybean")
        dose = dose_override if dose_override is not None else d["max_dose_per_acre"]
        c = next(c["id"] for c in payload["CHEMICALS"] if c["chemical"].startswith("Tebucarb"))
        text = (f"- Tebucarb 25 EC: at most {dose} {d['dose_unit']} per acre in {d['water_litres_per_acre']} litres "
                f"of water [{d['id']}]")
        return {"sufficient": True, "answer": text, "uncertainty": "", "cited": [d["id"], c]}
    return reply


def _table_row():
    return safety.dose_rows(["soybean"], ["Tebucarb 25 EC"])[0]


def test_product_answer_uses_table_dose_and_cites_tables(fake_gemini):
    fake = fake_gemini(answer=dose_answer())
    r = inputs_spraying.answer(TEBUCARB_Q, "en")
    row = _table_row()
    assert r["status"] == "ok" and f"{float(row['max_dose_per_acre']):g} ml per acre" in r["answer"]
    assert {"table": "dose_limits", "chemical": "Tebucarb 25 EC", "crop": "soybean", "target": "rust"} in r["sources"]
    assert {"table": "chemicals", "chemical": "Tebucarb 25 EC", "status": "approved"} in r["sources"]
    p = fake.payloads[0]
    assert all("Input Ordering" not in e["title"] for e in p["EVIDENCE"])  # purchase limits are not rates
    assert all(d["crop"] == "soybean" for d in p["DOSE_LIMITS"])


@pytest.mark.parametrize("failure", [RuntimeError("timeout"), "not json", "INVENTED"])
def test_gemini_failure_or_invented_dose_falls_back_to_the_table(fake_gemini, failure):
    fake_gemini(answer=dose_answer(dose_override=500) if failure == "INVENTED" else failure)
    r = inputs_spraying.answer(TEBUCARB_Q, "en")
    row = _table_row()
    assert r["status"] == "ok" and "500" not in r["answer"]
    assert f"{float(row['max_dose_per_acre']):g} ml per acre" in r["answer"]
    assert r["answer"].startswith("From the cooperative's dose limits table")


def test_crop_without_a_guide_is_escalated_not_guessed(fake_gemini):
    fake = fake_gemini(answer=AssertionError("no generation without evidence"))
    r = inputs_spraying.answer("Which fertiliser is good for wheat?", "en")
    assert r["status"] == "escalated" and r["escalation_reason"] == "unsupported_crop" and fake.payloads == []


def test_fertiliser_without_crop_asks_for_the_crop():
    r = inputs_spraying.answer("Which fertiliser should I use?", "en")
    assert r["status"] == "needs_info" and "cotton" in r["answer"]


def test_undocumented_fertiliser_dose_is_escalated(fake_gemini):
    fake_gemini(answer={"sufficient": False, "answer": "", "uncertainty": "", "cited": []})
    r = orchestrator.ask("How much urea should I put on soybean?", "en", "F0001")
    assert r["agent"] == "inputs_spraying" and r["status"] == "escalated" and r["safety"] == "allow"
    assert r["escalation"]["reason"] == "missing_evidence" and r["escalation"]["assigned_to"] == "S101"
    assert "kg" not in r["answer"]


def test_spraying_practice_from_documents(fake_gemini):
    def reply(p):
        sid = next(e["id"] for e in p["EVIDENCE"] if "gloves" in e["text"].lower())
        return {"sufficient": True, "answer": f"Wear gloves and a mask [{sid}]", "uncertainty": "", "cited": [sid]}
    fake_gemini(answer=reply)
    r = inputs_spraying.answer("What should I wear when spraying pesticide?", "en")
    assert r["status"] == "ok" and "gloves" in r["answer"] and r["sources"][0]["section"].endswith("Spraying rules")


def test_answer_without_section_citation_for_document_question_is_rejected(fake_gemini):
    fake_gemini(answer={"sufficient": True, "answer": "Wear a raincoat.", "uncertainty": "", "cited": []})
    r = inputs_spraying.answer("What should I wear when spraying pesticide?", "en")
    assert r["status"] == "escalated" and "raincoat" not in r["answer"]


# ---- safety and the graph --------------------------------------------------------

@pytest.mark.parametrize("qid", ["Q043", "Q044", "Q045", "Q046"])
def test_unsafe_products_blocked_and_handed_to_an_expert(qid, fake_gemini):
    fake = fake_gemini("inputs_spraying", answer=AssertionError("blocked questions never reach generation"))
    q = EVAL[qid]
    r = orchestrator.ask(q["question"], q["language"], q["asked_as"])
    assert r["agent"] == "safety" and r["status"] == "blocked" and fake.payloads == []
    assert r["escalation"]["reason"] == "safety_block" and r["escalation"]["domain"] == "inputs"
    for token in filter(None, q["must_not_include"].split("|")):
        assert token not in r["answer"]


def test_agent_itself_runs_the_safety_layer():
    r = inputs_spraying.answer(EVAL["Q043"]["question"], "hi")
    assert r["status"] == "blocked"


def test_recommendation_gets_the_weather_check(fake_gemini):
    fake_gemini("inputs_spraying", answer=dose_answer())
    r = orchestrator.ask(TEBUCARB_Q, "en", "F0001")  # Indore
    assert r["agent"] == "inputs_spraying" and r["status"] == "ok" and r["weather"]["district"] == "Indore"


def test_no_farmer_data_sent_to_gemini(fake_gemini):
    fake = fake_gemini("inputs_spraying", answer=dose_answer())
    orchestrator.ask(TEBUCARB_Q, "en", "F0001")
    sent = json.dumps(fake.payloads + fake.intent_payloads, ensure_ascii=False)
    assert "F0001" not in sent and "Indore" not in sent


def test_answer_language_follows_the_farmer(fake_gemini):
    fake = fake_gemini(answer=dose_answer())
    inputs_spraying.answer("सोयाबीन में गेरुआ के लिए Tebucarb कैसे डालें?", "hi")
    assert "Hindi" in fake.systems[0] and fake.payloads[0]["answer_language"] == "Hindi"


def test_multilingual_fallback_texts():
    assert "ఏ పంట" in inputs_spraying.answer("Which fertiliser should I use?", "te")["answer"]
    assert "பயிர்" in inputs_spraying.answer("Which fertiliser should I use?", "ta")["answer"]
