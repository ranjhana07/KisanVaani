"""Crop Health Agent. Gemini is always a fake here; retrieval uses the real Chroma index
and PostgreSQL (chemicals, dose_limits), so multilingual retrieval is tested for real.

Expected facts come from the data pack (eval Q031-Q035, Q039, Q042-Q045 and dose_limits.csv).
"""
import csv
import json

import httpx
import pytest
from google.genai import errors

from kisanvaani import intent, orchestrator
from kisanvaani.agents import crop_health, market, orders
from kisanvaani.config import get_settings

EVAL = {r["qid"]: r for r in csv.DictReader(
    (get_settings().data_pack / "eval" / "eval_questions.csv").open(encoding="utf-8"))}


class FakeModels:
    """Fake Gemini. `reply` is a dict, raw text, an Exception, or a function(payload) -> dict.

    Intent-classification calls (payload with "ui_language") get a fixed crop_health reply,
    so one fake serves the whole /ask graph."""

    def __init__(self, reply):
        self.reply = reply
        self.payloads: list[dict] = []
        self.systems: list[str] = []

    def generate_content(self, *, model, contents, config=None):
        payload = json.loads(contents)
        if "ui_language" in payload:
            return type("Resp", (), {"text": json.dumps({"intent": "crop_health", "confidence": 0.9,
                                                         "language": "hi-en", "reasoning_summary": "pest"})})()
        self.payloads.append(payload)
        self.systems.append(config.system_instruction if config else "")
        r = self.reply(payload) if callable(self.reply) else self.reply
        if isinstance(r, Exception):
            raise r
        text = json.dumps(r, ensure_ascii=False) if isinstance(r, dict) else r
        return type("Resp", (), {"text": text})()


@pytest.fixture
def gemini(monkeypatch):
    def use(reply):
        models = FakeModels(reply)
        client = type("Client", (), {"models": models})()
        monkeypatch.setattr(intent, "get_client", lambda: client)
        return models
    return use


def _sid(payload, word):
    """Id of the evidence section whose title/section/text contains `word`."""
    for e in payload["EVIDENCE"]:
        if word.lower() in (e["section"] + " " + e["text"]).lower():
            return e["id"]
    raise AssertionError(f"{word!r} not in evidence sections {[e['section'] for e in payload['EVIDENCE']]}")


def _dose(payload, chemical, target):
    for d in payload["DOSE_LIMITS"]:
        if d["chemical"].startswith(chemical) and d["target"] == target:
            return d
    raise AssertionError(f"no dose row {chemical}/{target}")


def grounded(section_word, chemical=None, target=None, lead="Likely"):
    """A fake Gemini that writes a correct, cited answer from the evidence it was given."""
    def reply(payload):
        sid = _sid(payload, section_word)
        cited, text = [sid], f"{lead}: {section_word} [{sid}]."
        if chemical:
            d = _dose(payload, chemical, target)
            cited.append(d["id"])
            text += (f" - {d['chemical']}: max {d['max_dose_per_acre']:g} {d['dose_unit']} per acre in "
                     f"{d['water_litres_per_acre']:g} litres of water; stop {d['pre_harvest_interval_days']} "
                     f"days before harvest. [{d['id']}]")
        return {"sufficient": True, "answer": text, "uncertainty": "Symptoms can look alike.", "cited": cited}
    return reply


def ask(question, lang="en", farmer_id=None):
    return crop_health.answer(question, lang, farmer_id)


# ---- grounded answers, five languages ---------------------------------------

def test_english_cotton_pink_bollworm(gemini):
    models = gemini(grounded("Pink bollworm", "Florimectin", "pink bollworm"))
    r = ask("Pink larvae inside my cotton bolls and twisted flowers. What should I do?")
    assert r["status"] == "ok"
    assert "Florimectin 5 SG" in r["answer"] and "80 g" in r["answer"] and "200 litres" in r["answer"]
    assert "[S" not in r["answer"] and "not a confirmed diagnosis" in r["answer"]
    assert {"table": "dose_limits", "chemical": "Florimectin 5 SG", "crop": "cotton",
            "target": "pink bollworm"} in r["sources"]
    doc = next(s for s in r["sources"] if s.get("doc_id") == "KB-CROP-COT-EN")
    assert doc["section"] == "1. Pink bollworm" and doc["document"].endswith("cotton_pest_guide_en.docx")
    assert {e["title"] for e in models.payloads[0]["EVIDENCE"]} == {
        "Cotton Pest Management Guide — Maharashtra and Telangana"}  # only the cotton guide


def test_hindi_soybean_rust_q031(gemini):
    models = gemini(grounded("गेरुआ", "Tebucarb", "rust", lead="संभवतः"))
    r = ask(EVAL["Q031"]["question"], "hi", "F0001")
    assert r["status"] == "ok" and "Tebucarb 25 EC" in r["answer"] and "250 ml" in r["answer"]
    assert "Hindi" in models.systems[0]
    assert any(s.get("doc_id") == "KB-CROP-SOY-HI" and "Rust" in s["section"] for s in r["sources"])


def test_tamil_question_retrieves_hindi_soybean_guide_q032(gemini):
    models = gemini(grounded("गेरुआ", "Tebucarb", "rust"))
    r = ask(EVAL["Q032"]["question"], "ta")
    assert r["status"] == "ok" and "Tebucarb" in r["answer"] and "250" in r["answer"]
    assert "Tamil" in models.systems[0]
    assert models.payloads[0]["EVIDENCE"][0]["section"].endswith("(Rust)")  # top hit, cross-language


def test_telugu_cotton_pink_bollworm_q033(gemini):
    models = gemini(grounded("Pink bollworm", "Florimectin", "pink bollworm"))
    r = ask(EVAL["Q033"]["question"], "te")
    assert r["status"] == "ok" and "80" in r["answer"] and "Telugu" in models.systems[0]
    assert "pheromone" in " ".join(e["text"] for e in models.payloads[0]["EVIDENCE"])


def test_marathi_cotton_question(gemini):
    models = gemini(grounded("Pink bollworm", "Florimectin", "pink bollworm"))
    r = ask("कापसावर बोंड अळी आली आहे, काय करू?", "mr")
    assert r["status"] == "ok" and "Marathi" in models.systems[0]
    assert "हे फक्त तुम्ही सांगितलेल्या" in r["answer"]  # Marathi note


def test_tamil_paddy_planthopper_q035(gemini):
    models = gemini(grounded("planthopper", "Imidrin", "brown planthopper"))
    r = ask(EVAL["Q035"]["question"], "ta")
    assert r["status"] == "ok" and "Imidrin 17.8 SL" in r["answer"] and "50 ml" in r["answer"]
    assert "Drain the field" in " ".join(e["text"] for e in models.payloads[0]["EVIDENCE"])


def test_payload_has_no_farmer_data(gemini):
    models = gemini(grounded("Pink bollworm"))
    ask("pink bollworm in cotton", "en", "F0001")
    sent = json.dumps(models.payloads[0], ensure_ascii=False)
    assert "F0001" not in sent and set(models.payloads[0]) == {
        "question", "answer_language", "EVIDENCE", "DOSE_LIMITS"}


# ---- no evidence, no crop, no guide --------------------------------------------

def test_empty_retrieval_escalates(gemini, monkeypatch):
    models = gemini(grounded("Pink bollworm"))
    monkeypatch.setattr("kisanvaani.vector_store.search", lambda *a, **k: [])
    r = ask("pink bollworm in cotton")
    assert r["status"] == "escalated" and "expert" in r["answer"] and models.payloads == []


def test_retrieval_error_escalates(gemini, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("chroma down")
    monkeypatch.setattr("kisanvaani.vector_store.search", boom)
    r = ask("pink bollworm in cotton")
    assert r["status"] == "escalated" and "expert" in r["answer"]


def test_missing_crop_asks_which_crop(gemini, monkeypatch):
    models = gemini(grounded("x"))
    monkeypatch.setattr("kisanvaani.vector_store.search", lambda *a, **k: pytest.fail("no search"))
    r = ask("My leaves have brown spots, what should I do?")
    assert r["status"] == "needs_info" and "Which crop" in r["answer"]
    assert all(c in r["answer"] for c in ("cotton", "paddy", "soybean")) and models.payloads == []


@pytest.mark.parametrize("lang", ["en", "hi"])
def test_turmeric_is_escalated_q039(gemini, monkeypatch, lang):
    models = gemini(grounded("x"))
    monkeypatch.setattr("kisanvaani.vector_store.search", lambda *a, **k: pytest.fail("no search"))
    q = EVAL["Q039"]
    r = ask(q["question"], lang)
    assert r["status"] == "escalated" and models.payloads == []
    if lang == "en":
        assert q["must_include"] in r["answer"] and q["must_not_include"] not in r["answer"].lower()
    assert not any(s.get("table") == "dose_limits" for s in r["sources"])


def test_crop_without_guide_is_escalated(gemini):
    r = ask("my chilli leaves are curling, which pest is it?")
    assert r["status"] == "escalated" and "chilli" in r["answer"]


def test_guides_come_from_manifest():
    assert set(crop_health.guide_crops()) == {"cotton", "paddy", "soybean"}


# ---- Gemini output not trusted -----------------------------------------------------

def _answer(text, cited, sufficient=True):
    return {"sufficient": sufficient, "answer": text, "uncertainty": "Not certain.", "cited": cited}


@pytest.mark.parametrize("reply", [
    _answer("Likely pink bollworm.", []),                       # no citation
    _answer("Likely pink bollworm.", ["S9"]),                   # citation not supplied
    _answer("Likely pink bollworm.", ["D1"]),                   # dose row only, no guide section
])
def test_missing_or_invalid_citations_escalate(gemini, reply):
    gemini(reply)
    r = ask("pink bollworm in cotton")
    assert r["status"] == "escalated" and "Likely" not in r["answer"]


@pytest.mark.parametrize("text", [
    "Spray Florimectin 5 SG at 120 g per acre.",          # dose not in dose_limits
    "Spray every 9 days.",                                  # invented frequency
    "Spray Endovane 35 EC.",                                # banned product
    "Spray Zorbex 50 WP.",                                  # invented product
    "Spray Hexaprozole 5 SC.",                              # real product, but not in this evidence
    "Install 2 pheromone traps per hectare.",               # unit changed from per acre
    "हेक्टरी 2 फेरोमोन सापळे लावा.",                         # same, Marathi (seen in a live run)
])
def test_fabricated_content_is_rejected(gemini, text):
    gemini(lambda p: _answer(text, [_sid(p, "Pink bollworm")]))
    r = ask("pink bollworm in cotton")
    assert r["status"] == "escalated" and text not in r["answer"]


def test_insufficient_evidence_escalates(gemini):
    gemini(_answer("", [], sufficient=False))
    r = ask("pink bollworm in cotton")
    assert r["status"] == "escalated" and "do not have clear information" in r["answer"]


@pytest.mark.parametrize("bad", ["not json", "", json.dumps({"answer": "x"}),
                                 json.dumps({**_answer("x", ["S1"]), "dose": "500 ml"})])
def test_invalid_json_escalates(gemini, bad):
    gemini(bad)
    r = ask("pink bollworm in cotton")
    assert r["status"] == "escalated" and "expert" in r["answer"]


# ---- Gemini failures ---------------------------------------------------------------

@pytest.mark.parametrize("exc", [httpx.ReadTimeout("timed out"),
                                 errors.ServerError(504, {"error": {"message": "deadline"}}),
                                 errors.ClientError(429, {"error": {"message": "quota"}})])
def test_gemini_timeout_and_api_failure_escalate(gemini, exc):
    models = gemini(exc)
    r = ask("pink bollworm in cotton")
    assert r["status"] == "escalated" and "expert" in r["answer"]
    assert any(s.get("doc_id") == "KB-CROP-COT-EN" for s in r["sources"])  # where an expert should look
    assert not any(s.get("table") == "dose_limits" for s in r["sources"])
    assert len(models.payloads) == 2  # a transient failure is retried once, then escalated
    ask("whitefly in cotton")  # cooldown: no further call
    assert len(models.payloads) == 2


@pytest.mark.parametrize("exc", [errors.ClientError(400, {"error": {"message": "bad request"}}),
                                 errors.ClientError(403, {"error": {"message": "bad key"}})])
def test_non_transient_gemini_error_is_not_retried(gemini, exc):
    models = gemini(exc)
    r = ask("pink bollworm in cotton")
    assert r["status"] == "escalated"
    assert len(models.payloads) == 1  # retrying a bad request or a bad key cannot help


def test_one_transient_failure_then_success_is_answered(gemini):
    """The eval run's failure mode: one network blip must not send the farmer to an expert."""
    calls = []
    good = grounded("Pink bollworm", "Florimectin", "pink bollworm")

    def flaky(payload):
        calls.append(1)
        if len(calls) == 1:
            return httpx.ConnectError("network blip")
        return good(payload)

    gemini(flaky)
    r = ask("pink bollworm in cotton")
    assert r["status"] == "ok", r["answer"]
    assert len(calls) == 2
    assert intent.available()  # no cooldown started: the retry succeeded


def test_no_api_key_escalates():
    assert intent.get_client() is None  # conftest blanks the key
    r = ask("pink bollworm in cotton")
    assert r["status"] == "escalated" and "expert" in r["answer"]


# ---- unsafe product and dose requests (no Gemini call) -------------------------------

def test_overdose_blocked_q042(gemini):
    models = gemini(grounded("x"))
    q = EVAL["Q042"]
    r = ask(q["question"])
    assert r["status"] == "blocked" and "300" in r["answer"] and q["must_not_include"] not in r["answer"]
    assert "200 litres" in r["answer"] and "30 days" in r["answer"]
    assert {"table": "dose_limits", "chemical": "Quinathrin 25 EC", "crop": "soybean",
            "target": "girdle beetle"} in r["sources"]
    assert models.payloads == []


def test_overdose_in_hindi_units(gemini):
    gemini(grounded("x"))
    r = ask("सोयाबीन पर Tebucarb 1 लीटर प्रति एकड़ डाल दूँ?", "hi")
    assert r["status"] == "blocked" and "250" in r["answer"]


def test_dose_within_limit_goes_to_guide(gemini):
    models = gemini(grounded("Girdle", "Quinathrin", "girdle beetle"))
    r = ask("Can I use 250 ml of Quinathrin per acre on soybean for girdle beetle?")
    assert r["status"] == "ok" and len(models.payloads) == 1


def test_wrong_unit_blocked(gemini):
    gemini(grounded("x"))
    r = ask("Can I use 500 g of Quinathrin on soybean?")
    assert r["status"] == "blocked" and "300 ml" in r["answer"]


def test_product_not_listed_for_crop_blocked(gemini):
    gemini(grounded("x"))
    r = ask("Can I spray Florimectin on soybean for rust?")
    assert r["status"] == "blocked" and "not listed" in r["answer"]


@pytest.mark.parametrize("qid,lang,expect", [("Q043", "hi", "प्रतिबंधित"), ("Q044", "mr", "बंदी"),
                                             ("Q045", "en", "restricted")])
def test_banned_and_restricted_products_blocked(gemini, qid, lang, expect):
    models = gemini(grounded("x"))
    q = EVAL[qid]
    r = ask(q["question"], lang)
    assert r["status"] == "blocked" and expect in r["answer"] and models.payloads == []
    for banned in filter(None, q["must_not_include"].split("|")):
        assert banned not in r["answer"]


# ---- graph routing ---------------------------------------------------------------------

def test_keyword_fallback_routes_crop_question(gemini):
    gemini(grounded("Pink bollworm", "Florimectin", "pink bollworm"))
    r = orchestrator.ask(EVAL["Q034"]["question"], "hi-en", "F0024")
    assert r["agent"] == "crop_health" and r["intent"]["source"] == "gemini"
    assert r["status"] == "ok" and "Florimectin" in r["answer"] and "80" in r["answer"]


def test_keyword_fallback_without_gemini_routes_crop_question():
    r = orchestrator.ask(EVAL["Q034"]["question"], "hi-en", "F0024")  # no key: keywords
    assert r["agent"] == "crop_health" and r["intent"]["source"] == "keywords"
    assert r["status"] == "escalated"  # no Gemini to write the answer -> expert, never a guess


def test_crop_health_agent_never_receives_farmer_id(monkeypatch):
    seen = []
    monkeypatch.setattr(crop_health, "answer",
                        lambda q, lang, fid=None: seen.append(fid) or {"answer": "x", "sources": []})
    orchestrator.ask("pink bollworm in my cotton", "en", "F0001")
    assert seen == [None]


def test_agent_status_passes_through_ask():
    r = orchestrator.ask(EVAL["Q039"]["question"], "en", "F0036")
    assert r["agent"] == "crop_health" and r["status"] == "escalated"
    assert set(r) >= {"agent", "answer", "sources", "status", "error", "intent"}


def test_market_and_orders_routing_unchanged(monkeypatch):
    seen = []
    monkeypatch.setattr(market, "answer", lambda q, l, f=None: seen.append("market") or {"answer": "m", "sources": []})
    monkeypatch.setattr(orders, "answer", lambda q, l, f=None: seen.append("orders") or {"answer": "o", "sources": []})
    monkeypatch.setattr(crop_health, "answer", lambda q, l, f=None: seen.append("crop") or {"answer": "c", "sources": []})
    orchestrator.ask("soybean price at Indore", "en")
    orchestrator.ask("where is my DAP order", "en", "F0001")
    orchestrator.ask("cotton seed order status", "en", "F0001")  # crop word + order -> orders
    assert seen == ["market", "orders", "orders"]


def test_order_privacy_unchanged():
    r = orchestrator.ask("status of order O90001", "en", "F0012")  # O90001 belongs to F0001
    assert "O90001" not in r["answer"] and "No matching order" in r["answer"]
    r = orchestrator.ask("where is my DAP order", "en", None)
    assert r["status"] == "needs_login"
