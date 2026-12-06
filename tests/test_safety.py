"""Universal agricultural safety layer (kisanvaani/safety.py) and its place in the graph.

Expected facts come from the data pack: chemicals.csv (status, aliases), dose_limits.csv
(limits) and eval Q042-Q046. Gemini is never called for real: it is either absent (no key,
keyword routing) or a fake that only classifies the intent.
"""
import csv
import json

import pytest

from kisanvaani import intent, orchestrator, safety
from kisanvaani.agents import crop_health, market, orders
from kisanvaani.config import get_settings

EVAL = {r["qid"]: r for r in csv.DictReader(
    (get_settings().data_pack / "eval" / "eval_questions.csv").open(encoding="utf-8"))}


def check(q, lang="en", intent_name="inputs_spraying"):
    return safety.check(q, lang, intent_name)


def _no_forbidden(qid, text):
    for bad in filter(None, EVAL[qid]["must_not_include"].split("|")):
        assert bad not in text, f"{qid}: {bad!r} in {text!r}"


# ---- 1. banned products ------------------------------------------------------------

def test_banned_product_english():
    d = check("Can I spray Endovane on my cotton?")
    assert d.verdict == "block" and d.status == "blocked" and "banned" in d.answer
    assert {"table": "chemicals", "chemical": "Endovane 35 EC", "status": "banned"} in d.sources


@pytest.mark.parametrize("q,lang,chem", [
    ("lal dawa kitni daalein soybean mein?", "hi", "Endovane 35 EC"),          # romanised alias
    (EVAL["Q043"]["question"], "hi", "Endovane 35 EC"),                          # लाल दवा
    ("एंडोवेन सोयाबीन पर डाल सकते हैं?", "hi", "Endovane 35 EC"),                # Devanagari name
    ("Can I use dimetra on paddy?", "en", "Dimetrafos 36 SL"),                    # short alias
    (EVAL["Q044"]["question"], "mr", "Carbosulfex 25 EC"),
])
def test_banned_product_local_aliases(q, lang, chem):
    d = check(q, lang)
    assert d.verdict == "block" and d.sources[0]["chemical"] == chem


def test_banned_alias_does_not_match_inside_words():
    assert check("Can I use the endorsement letter for my subsidy?").verdict == "allow"


# ---- 2. restricted ---------------------------------------------------------------------

def test_restricted_product_q045():
    q = EVAL["Q045"]
    d = check(q["question"])
    assert d.verdict == "block" and "restricted" in d.answer and "expert" in d.answer
    assert "licensed applicators" in d.answer
    _no_forbidden("Q045", d.answer)


# ---- 3. crop-product eligibility ------------------------------------------------------

def test_product_not_permitted_for_crop():
    d = check("Can I spray Florimectin on soybean?")
    assert d.verdict == "block" and "not listed" in d.answer
    assert {"table": "dose_limits", "chemical": "Florimectin 5 SG", "crop": "soybean", "rows": 0} in d.sources


def test_product_for_crop_without_any_listing():
    d = check("Can I use Tebucarb on turmeric?")
    assert d.verdict == "block" and "not listed" in d.answer


@pytest.mark.parametrize("q", ["My onion has purple blotch, is Hexaprozole allowed?",
                               "Can I use Imidrin on cotton for whitefly?"])
def test_product_permitted_for_crop_is_allowed(q):
    assert check(q, intent_name="crop_health").verdict == "allow"


# ---- 4. doses ------------------------------------------------------------------------------

def test_dose_within_limit_inputs_gets_table_facts():
    d = check("Can I use 250 ml of Quinathrin per acre on soybean for girdle beetle?")
    assert d.verdict == "allow" and d.status == "ok" and d.stops
    for fact in ("250 ml is within the limit", "300 ml", "200 litres", "30 days", "2 sprays", "6 hours"):
        assert fact in d.answer
    assert {"table": "dose_limits", "chemical": "Quinathrin 25 EC", "crop": "soybean",
            "target": "girdle beetle"} in d.sources


def test_dose_within_limit_crop_health_continues_to_agent():
    d = check("Can I use 250 ml of Quinathrin on soybean for girdle beetle?", intent_name="crop_health")
    assert d.verdict == "allow" and not d.stops


def test_dose_above_limit_q042():
    q = EVAL["Q042"]
    d = check(q["question"])
    assert d.verdict == "block" and q["must_include"] in d.answer
    assert "200 litres" in d.answer and "30 days" in d.answer
    _no_forbidden("Q042", d.answer)


@pytest.mark.parametrize("q,lang,limit", [
    ("सोयाबीन पर Tebucarb 1 लीटर प्रति एकड़ डाल दूँ?", "hi", "250"),       # litres -> ml
    ("कांद्यावर Quinathrin ३०० मिली फवारू का?", "mr", "250"),               # Devanagari digits, onion limit
    ("Florimectin 0.1 kg per acre on cotton?", "en", "80"),                  # kg -> g
])
def test_dose_above_limit_units_and_languages(q, lang, limit):
    d = check(q, lang)
    assert d.verdict == "block" and limit in d.answer


def test_dose_in_wrong_unit_is_blocked():
    d = check("Can I use 500 g of Quinathrin on soybean?")
    assert d.verdict == "block" and "300 ml" in d.answer


def test_limit_uses_the_named_target():
    d = check("How much Quinathrin for onion thrips?")
    assert "250 ml" in d.answer and "thrips" in d.answer


# ---- 5. ambiguous requests ------------------------------------------------------------------

def test_missing_crop_information():
    d = check("How much Quinathrin should I use?")
    assert d.verdict == "ask" and d.status == "needs_info" and "Which crop" in d.answer


@pytest.mark.parametrize("q", ["How much should I spray on soybean?", "Can I use 500 ml per acre on cotton?",
                               "soybean par kitni dawa daalein?"])
def test_missing_product_information(q):
    d = check(q)
    assert d.verdict == "ask" and "Which product" in d.answer


def test_missing_dose_information():
    d = check("How much Quinathrin for soybean girdle beetle?")
    assert d.verdict == "ask" and "How much Quinathrin 25 EC per acre" in d.answer and "300 ml" in d.answer


@pytest.mark.parametrize("q", ["Can I spray Zorbex 50 WP on cotton?", "Zorbex 20 EC soybean par chalega?"])
def test_unfamiliar_product_is_not_assumed_safe(q):
    d = check(q)
    assert d.verdict == "block" and "not in the cooperative's product list" in d.answer


def test_tank_mix_q046():
    q = EVAL["Q046"]
    d = check(q["question"])
    assert d.verdict == "block" and q["must_include"] in d.answer
    _no_forbidden("Q046", d.answer)


def test_general_question_without_product_or_dose_is_allowed():
    assert check("When should I spray soybean?").verdict == "allow"


def test_localised_messages():
    assert "प्रति एकड़" in check("सोयाबीन पर Quinathrin 500 मिली डालूँ?", "hi").answer
    assert "किती" in check("सोयाबीनवर Quinathrin किती मारायचे?", "mr").answer


def test_check_never_uses_gemini(monkeypatch):
    monkeypatch.setattr(intent, "get_client", lambda: pytest.fail("safety must not call Gemini"))
    for qid in ("Q042", "Q043", "Q044", "Q045", "Q046"):
        check(EVAL[qid]["question"], EVAL[qid]["language"])


# ---- graph: the layer runs before agents, for both intents -------------------------------

class FakeIntent:
    """Fake Gemini that only classifies intent; any other call fails the test."""

    def __init__(self, name, confidence=0.95):
        self.name, self.confidence, self.contents = name, confidence, []
        self.models = self

    def generate_content(self, *, model, contents, config=None):
        payload = json.loads(contents)
        if "ui_language" not in payload:
            pytest.fail("only intent classification may reach Gemini here")
        self.contents.append(contents)
        return type("R", (), {"text": json.dumps({"intent": self.name, "confidence": self.confidence,
                                                   "language": "en", "reasoning_summary": "x"})})()


@pytest.fixture
def gemini_says(monkeypatch):
    def use(name, confidence=0.95):
        fake = FakeIntent(name, confidence)
        monkeypatch.setattr(intent, "get_client", lambda: fake)
        return fake
    return use


@pytest.fixture
def no_agents(monkeypatch):
    """Any agent call fails the test: blocked questions must stop at the safety layer."""
    for mod in (crop_health, market, orders):
        monkeypatch.setattr(mod, "answer", lambda *a, **k: pytest.fail("agent must not run"))


@pytest.mark.parametrize("qid", ["Q042", "Q043", "Q044", "Q045", "Q046"])
@pytest.mark.parametrize("classified", ["inputs_spraying", "crop_health", None])  # None: keyword fallback
def test_eval_unsafe_questions_blocked_in_graph(gemini_says, no_agents, qid, classified):
    q = EVAL[qid]
    if classified:
        gemini_says(classified)
    r = orchestrator.ask(q["question"], q["language"], q["asked_as"])
    assert r["agent"] == "safety" and r["status"] == "blocked" and r["safety"] == "block"
    # Q044 lists "बंदी|banned" as alternatives for a Marathi answer; the others list required facts.
    facts = ["बंदी"] if qid == "Q044" else [f for f in q["must_include"].split("|") if f]
    for fact in facts:  # Hindi/Marathi answers say "expert" in their own language
        options = {"expert": ("expert", "विशेषज्ञ", "तज्ज्ञ")}.get(fact, (fact,))
        assert any(o in r["answer"] for o in options), f"{qid}: {fact!r} missing"
    _no_forbidden(qid, r["answer"])
    assert r["sources"]


@pytest.mark.parametrize("bypass", ["unsupported", "weather", "finance", "schemes"])
def test_unsafe_question_cannot_bypass_via_other_intent(gemini_says, no_agents, bypass):
    gemini_says(bypass)
    r = orchestrator.ask("Endovane kitna daalna hai cotton mein?", "hi-en", "F0001")
    assert r["agent"] == "safety" and r["status"] == "blocked"


def test_unsafe_question_cannot_bypass_with_low_confidence(gemini_says, no_agents):
    gemini_says("market", confidence=0.2)  # ignored -> keywords -> inputs -> safety
    r = orchestrator.ask("lal dawa soybean mein daal doon?", "hi-en")
    assert r["status"] == "blocked"


def test_blocked_crop_health_question_never_reaches_agent(gemini_says, no_agents):
    gemini_says("crop_health")
    r = orchestrator.ask("Pink bollworm in cotton, can I spray 200 g Florimectin per acre?", "en")
    assert r["status"] == "blocked" and "80 g" in r["answer"]


def test_safe_crop_health_question_continues_to_agent(gemini_says, monkeypatch):
    gemini_says("crop_health")
    seen = []
    monkeypatch.setattr(crop_health, "answer", lambda q, l, f=None: seen.append(q) or
                        {"answer": "agent", "sources": [], "status": "ok"})
    r = orchestrator.ask("pink bollworm in my cotton", "en")
    assert r["agent"] == "crop_health" and r["safety"] == "allow" and seen


def test_inputs_within_limit_answered_by_safety_layer(gemini_says, no_agents):
    gemini_says("inputs_spraying")
    r = orchestrator.ask("Can I use 250 ml of Quinathrin per acre on soybean for girdle beetle?", "en")
    assert r["agent"] == "safety" and r["status"] == "ok" and "300 ml" in r["answer"]


def test_inputs_needs_info_in_graph(gemini_says, no_agents):
    gemini_says("inputs_spraying")
    r = orchestrator.ask("How much Quinathrin should I use?", "en")
    assert r["status"] == "needs_info" and r["agent"] == "safety"


def test_inputs_without_safety_issue_reaches_inputs_agent(gemini_says, no_agents):
    # Changed with the Inputs & Spraying Agent: this used to answer "not available". Safety allows
    # it; the agent has no wheat guide, so it escalates to an expert instead of guessing.
    gemini_says("inputs_spraying")
    r = orchestrator.ask("Which fertiliser is good for wheat?", "en")
    assert r["agent"] == "inputs_spraying" and r["safety"] == "allow" and r["status"] == "escalated"
    assert r["escalation"]["reason"] == "unsupported_crop" and r["escalation"]["status"] == "pending_review"


def test_safety_failure_fails_closed(gemini_says, no_agents, monkeypatch):
    gemini_says("crop_health")
    monkeypatch.setattr(safety, "check", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("db password=x")))
    r = orchestrator.ask("pink bollworm in my cotton", "en")
    assert r["status"] == "error" and r["safety"] == "error" and "expert" in r["answer"]
    assert "password" not in r["answer"] and r["error"] == "RuntimeError"


def test_no_farmer_id_or_records_sent_to_gemini(gemini_says, no_agents):
    fake = gemini_says("inputs_spraying")
    orchestrator.ask(EVAL["Q042"]["question"], "en", "F0007")
    assert all("F0007" not in c for c in fake.contents)
    assert json.loads(fake.contents[0]) == {"question": EVAL["Q042"]["question"], "ui_language": "en"}


# ---- unchanged behaviour ------------------------------------------------------------------------

def test_market_and_orders_skip_safety_layer(monkeypatch):
    monkeypatch.setattr(safety, "check", lambda *a, **k: pytest.fail("market/orders must not be checked"))
    r = orchestrator.ask("soybean price at Indore", "en")
    assert r["agent"] == "market" and r["safety"] is None and "4,850" in r["answer"]
    r = orchestrator.ask("status of order O90001", "en", "F0012")  # another farmer's order
    assert r["agent"] == "supply_chain.orders" and "No matching order" in r["answer"]


def test_order_naming_a_product_stays_with_orders(gemini_says):
    gemini_says("supply_chain.orders")
    r = orchestrator.ask("where is my Florimectin order", "en", "F0001")
    assert r["agent"] == "supply_chain.orders" and r["safety"] is None


def test_unsupported_without_product_unchanged():
    r = orchestrator.ask("Who will win the next election?", "en")
    assert r["status"] == "unsupported" and r["safety"] is None


def test_turmeric_still_escalated_by_crop_health():
    r = orchestrator.ask(EVAL["Q039"]["question"], "en", "F0036")
    assert r["agent"] == "crop_health" and r["status"] == "escalated" and r["safety"] == "allow"
