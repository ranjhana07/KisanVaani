"""Orchestrator: routes a farmer's question to the right agent, as a LangGraph StateGraph.

    START -> classify_intent
      --(asks for someone else's data / role)--------> privacy ---------------------------> END
      --(market)-------------------------------------> market ----------------------------> END
      --(sell_or_store: sell now or store?)----------> sell_or_store (market + supply + finance) -> END
      --(supply_chain.orders)------------------------> supply_chain.orders ---------------> END
      --(supply_chain)-------------------------------> supply_chain --(escalated)--> expert_escalation
      --(finance)------------------------------------> finance -------(escalated)--> expert_escalation
      --(schemes)------------------------------------> schemes -------(escalated)--> expert_escalation
      --(weather, not about spraying)----------------> weather -------------------------------> END
      --(expert_escalation)--------------------------> expert_escalation ---------------------> END
      --(crop_health, inputs_spraying, a spraying question, or any question naming a product)
            -> safety_check
                 --(block)------------------------------------> expert_escalation -> END
                 --(ask: crop / product / amount needed)------> END
                 --(table answer, dose within the limit)------> weather_check -> END
                 --(allow, crop_health)-----------------------> crop_health
                 --(allow, inputs_spraying)-------------------> inputs_spraying
                 --(allow, "can I spray tomorrow?", no product)> weather_check -> END
                 --(allow, other intents)---------------------> that intent's agent
      crop_health / inputs_spraying
                 --(escalated)--> expert_escalation --(spraying involved)--> weather_check -> END
                 --(recommends a product, or spraying question)----------> weather_check -> END
      --(unsupported)--------------------------------> unsupported ---------------------------> END

- privacy: kisanvaani/privacy.py, deterministic. Another farmer's or staff ID, another
  farmer's name, prompt injection, or other people's contact details -> refusal (status
  "refused"). Agents also only ever read the caller's own rows.
- classify_intent: Gemini (kisanvaani/intent.py), validated against a schema and used only at
  confidence >= intent_min_confidence; otherwise the keyword router (each agent's
  `can_handle()`, in the order of ROUTES). Gemini only ever sees the question and UI language.
- safety_check: kisanvaani/safety.py, no LLM, before any agent that could recommend a product.
  If the check itself fails, the answer is a refusal with an expert referral (fail closed).
- weather_check: kisanvaani/weather.py, appended to every answer that involves spraying.
- expert_escalation: kisanvaani/agents/expert_escalation.py. Records a hand-off (question,
  reason, agent, assignee from staff, status pending_review) and appends a message saying that
  no one has reviewed it yet. Also answers explicit "talk to an expert" requests.
- An exception inside an agent becomes status="error" with a short localised message.
- No farmer_id is ever taken from the question or from Gemini; agents get the caller's.

`ask(question, language, farmer_id)` keeps its signature and return keys (agent, answer,
sources, status, error, intent, safety, weather) and adds `escalation` (the hand-off ticket,
or None). `agent` is the agent that answered: "safety" when the safety layer answered,
"weather" for weather answers, "privacy" for a privacy refusal, None when unsupported.
"""
from __future__ import annotations

import logging
from functools import lru_cache
from types import ModuleType
from typing import Any, Callable, Literal, TypedDict

from langgraph.graph import END, START, StateGraph

from kisanvaani import intent as intent_llm
from kisanvaani import privacy, safety, weather
from kisanvaani.agents import (crop_health, expert_escalation, finance, inputs_spraying, market, orders, schemes,
                               sell_or_store, supply_chain)
from kisanvaani.agents import weather as weather_agent
from kisanvaani.agents.common import has
from kisanvaani.config import get_settings

log = logging.getLogger(__name__)

MARKET = "market"
ORDERS = "supply_chain.orders"
SUPPLY = "supply_chain"
CROP_HEALTH = "crop_health"
INPUTS = "inputs_spraying"
WEATHER_AGENT = "weather"
FINANCE = "finance"
SCHEMES = "schemes"
SELL_OR_STORE = "sell_or_store"
EXPERT = "expert_escalation"
UNSUPPORTED_INTENT = "unsupported"
SAFETY = "safety_check"
WEATHER = "weather_check"
PRIVACY = "privacy"
Intent = intent_llm.Intent
Status = Literal["ok", "unsupported", "needs_login", "needs_info", "escalated", "blocked", "refused", "error"]
IntentSource = Literal["gemini", "keywords", "photo"]

# Keyword fallback, checked in this order: orders first, so "order" beats "rate"; schemes
# before finance, so "subsidy money" is schemes; finance before market, so "interest rate" is
# finance; crop health and inputs after the record
# agents, so existing price and order routing is unchanged.
ROUTES: list[tuple[Intent, Callable[[str], bool]]] = [
    # sell-or-store first: it needs the market, supply chain and finance agents together, and its
    # question also matches each of them alone.
    (SELL_OR_STORE, sell_or_store.can_handle), (ORDERS, orders.can_handle), (SUPPLY, supply_chain.can_handle), (SCHEMES, schemes.can_handle),
    (FINANCE, finance.can_handle), (MARKET, market.can_handle), (CROP_HEALTH, crop_health.can_handle),
    (INPUTS, safety.is_inputs_question), (WEATHER_AGENT, weather_agent.can_handle),
    (EXPERT, expert_escalation.can_handle)]
# Intents whose questions must pass the safety layer before any agent runs.
SAFETY_INTENTS = (CROP_HEALTH, INPUTS)
# Agents after which a spraying answer gets the weather check.
SPRAY_AGENTS = (CROP_HEALTH, INPUTS)
# Intent -> graph node of its agent.
AGENT_NODE = {SELL_OR_STORE: SELL_OR_STORE, MARKET: MARKET, ORDERS: ORDERS, SUPPLY: SUPPLY, CROP_HEALTH: CROP_HEALTH, INPUTS: INPUTS,
              WEATHER_AGENT: WEATHER_AGENT, FINANCE: FINANCE, SCHEMES: SCHEMES, EXPERT: EXPERT,
              UNSUPPORTED_INTENT: UNSUPPORTED_INTENT}
# "Can I spray tomorrow?": a question about the day to spray, answered by the weather check.
TIMING_WORDS = weather.TODAY_WORDS + weather.DAY_AFTER_WORDS + [
    "tomorrow", "kal ", "कल", "उद्या", "రేపు", "நாளை", "can i spray", "should i spray", "when to spray",
    "when should i spray", "कर सकता", "कर सकती", "करू का", "करावी का"]

UNSUPPORTED = {
    "en": "I can answer questions on mandi prices, orders and depot stock, cold storage, crop health, inputs and "
          "spraying, weather, loans and insurance, and government schemes. This question is not supported.",
    "hi": "मैं मंडी भाव, ऑर्डर और डिपो स्टॉक, कोल्ड स्टोरेज, फसल स्वास्थ्य, खाद और छिड़काव, मौसम, कर्ज़ और बीमा, "
          "और सरकारी योजनाओं के सवालों का जवाब दे सकता हूँ। यह सवाल समर्थित नहीं है।",
    "mr": "मी बाजारभाव, ऑर्डर आणि डेपो साठा, शीतगृह, पीक आरोग्य, खते आणि फवारणी, हवामान, कर्ज आणि विमा, आणि सरकारी "
          "योजनांच्या प्रश्नांची उत्तरे देऊ शकतो. हा प्रश्न समर्थित नाही.",
    "te": "నేను మండీ ధరలు, ఆర్డర్లు, డిపో స్టాక్, శీతల గిడ్డంగి, పంట ఆరోగ్యం, ఎరువులు, పిచికారీ, వాతావరణం, రుణాలు, బీమా, "
          "ప్రభుత్వ పథకాల ప్రశ్నలకు సమాధానం ఇవ్వగలను. ఈ ప్రశ్నకు మద్దతు లేదు.",
    "ta": "மண்டி விலை, ஆர்டர், டிப்போ இருப்பு, குளிர்பதனக் கிடங்கு, பயிர் நலம், உரம், தெளிப்பு, வானிலை, கடன், காப்பீடு, "
          "அரசுத் திட்டங்கள் பற்றிய கேள்விகளுக்குப் பதில் சொல்ல முடியும். இந்தக் கேள்விக்கு ஆதரவு இல்லை.",
}

SAFETY_ERROR = {
    "en": "I could not run the safety check right now, so I cannot advise on this. Please ask a crop expert.",
    "hi": "अभी सुरक्षा जाँच नहीं हो सकी, इसलिए मैं इस पर सलाह नहीं दे सकता। कृपया फसल विशेषज्ञ से पूछें।",
    "mr": "आत्ता सुरक्षा तपासणी करता आली नाही, त्यामुळे मी यावर सल्ला देऊ शकत नाही. कृपया पीक तज्ज्ञांना विचारा.",
    "te": "ఇప్పుడు భద్రతా తనిఖీ చేయలేకపోయాను, కాబట్టి దీనిపై సలహా ఇవ్వలేను. దయచేసి పంట నిపుణుడిని అడగండి.",
    "ta": "இப்போது பாதுகாப்புச் சரிபார்ப்பைச் செய்ய முடியவில்லை, எனவே இதில் ஆலோசனை கூற முடியாது. பயிர் நிபுணரிடம் கேளுங்கள்.",
}

ERROR = {
    "en": "Sorry, I could not answer this right now. Please try again later.",
    "hi": "माफ़ कीजिए, अभी इसका जवाब नहीं दे पाया। कृपया थोड़ी देर बाद फिर कोशिश करें।",
    "mr": "माफ करा, आत्ता याचे उत्तर देता आले नाही. कृपया थोड्या वेळाने पुन्हा प्रयत्न करा.",
    "te": "క్షమించండి, ఇప్పుడు సమాధానం ఇవ్వలేకపోయాను. దయచేసి కొద్దిసేపటి తర్వాత మళ్లీ ప్రయత్నించండి.",
    "ta": "மன்னிக்கவும், இப்போது பதில் தர முடியவில்லை. சிறிது நேரம் கழித்து மீண்டும் முயற்சிக்கவும்.",
}


class OrchestratorState(TypedDict, total=False):
    user_query: str
    language: str
    farmer_id: str | None
    known_intent: Intent | None  # set by the caller when the input itself says what it is (a leaf photo)
    detected_intent: Intent
    intent_source: IntentSource
    intent_confidence: float | None
    detected_language: str | None
    reasoning_summary: str | None
    privacy: str | None         # reason code when the privacy guard refused
    safety_verdict: str | None  # block | ask | allow | error; None if the layer did not run
    safety_answered: bool
    weather: dict[str, Any] | None
    weather_answered: bool
    answered_by: str | None     # the agent whose answer this is (the `agent` field of /ask)
    escalation_reason: str | None
    escalate_to: str | None     # "field_officer" when the agent asks for the field officer
    escalation: dict[str, Any] | None
    agent_response: str
    sources: list[dict[str, Any]]
    status: Status
    error: str | None


def _lang(language: str) -> str:
    """Agents answer in hi for mixed Hindi-English, as before."""
    return "hi" if language == "hi-en" else language


def _pick(table: dict[str, str], lang: str) -> str:
    return table.get(lang, table["en"])


def _is_timing_question(q: str) -> bool:
    """'Can I spray tomorrow?' with no product or fertiliser: the weather check answers it."""
    return (weather.is_spraying_question(q) and not safety.mentions_product(q)
            and not has(q, safety.FERTILISER_WORDS) and has(q, TIMING_WORDS))


# ---- nodes ---------------------------------------------------------------

def keyword_intent(question: str) -> Intent:
    """Deterministic fallback: the agents' own keyword checks."""
    for name, can_handle in ROUTES:
        if can_handle(question):
            return name
    return UNSUPPORTED_INTENT


def classify_intent(state: OrchestratorState) -> dict[str, Any]:
    q = state["user_query"]
    if state.get("known_intent"):
        # Only classification is skipped: the privacy guard, the safety layer and routing all still run.
        return {"detected_intent": state["known_intent"], "intent_source": "photo",
                "intent_confidence": None, "detected_language": None, "reasoning_summary": None}
    # Only the question and UI language go to Gemini; it never sees or sets farmer_id.
    llm = intent_llm.classify(q, state["language"])
    if llm is not None and llm.confidence >= get_settings().intent_min_confidence:
        return {"detected_intent": llm.intent, "intent_source": "gemini",
                "intent_confidence": llm.confidence, "detected_language": llm.language,
                "reasoning_summary": llm.reasoning_summary}
    return {"detected_intent": keyword_intent(q), "intent_source": "keywords",
            "intent_confidence": None, "detected_language": None, "reasoning_summary": None}


def route(state: OrchestratorState) -> str:
    q, i = state["user_query"], state["detected_intent"]
    if privacy.check(q, state.get("farmer_id")):
        return PRIVACY
    if i in (MARKET, ORDERS, EXPERT):
        return i  # never through the safety layer
    if i in SAFETY_INTENTS or weather.is_spraying_question(q):
        return SAFETY  # any spraying question: safety first, then the weather check
    try:
        names_product = safety.mentions_product(q)
    except Exception:  # cannot tell: fail closed, let the safety node decide (and refuse)
        names_product = True
    return SAFETY if names_product else AGENT_NODE.get(i, UNSUPPORTED_INTENT)


def privacy_node(state: OrchestratorState) -> dict[str, Any]:
    reason = privacy.check(state["user_query"], state.get("farmer_id"))
    return {"privacy": reason, "agent_response": privacy.refusal(state["language"]), "sources": [],
            "status": "refused", "answered_by": PRIVACY, "error": None}


def safety_node(state: OrchestratorState) -> dict[str, Any]:
    lang, i = state["language"], state["detected_intent"]
    try:
        decision = safety.check(state["user_query"], lang, i if i in SAFETY_INTENTS else INPUTS)
    except Exception as e:  # fail closed: no advice without a completed safety check
        log.exception("safety check failed")
        return {"safety_verdict": "error", "safety_answered": True, "agent_response": _pick(SAFETY_ERROR, lang),
                "sources": [safety.policy("5. Uncertain diagnosis")], "status": "error", "error": type(e).__name__,
                "answered_by": "safety"}
    if decision.stops:
        return {"safety_verdict": decision.verdict, "safety_answered": True, "agent_response": decision.answer,
                "sources": decision.sources, "status": decision.status, "error": None, "answered_by": "safety",
                "escalation_reason": "safety_block" if decision.verdict == "block" else None}
    return {"safety_verdict": "allow", "safety_answered": False}


def route_after_safety(state: OrchestratorState) -> str:
    if state.get("safety_answered"):
        if state.get("status") == "ok":  # a table answer that confirms a dose: check the weather
            return WEATHER
        if state.get("safety_verdict") == "block":  # blocked: hand off to an expert
            return EXPERT
        return END
    i, q = state["detected_intent"], state["user_query"]
    if i == CROP_HEALTH:
        return CROP_HEALTH
    if _is_timing_question(q):  # "can I spray tomorrow?", whatever the classifier said
        return WEATHER
    if i == INPUTS or weather.is_spraying_question(q):  # spraying practice, even if classified elsewhere
        return INPUTS
    return AGENT_NODE.get(i, UNSUPPORTED_INTENT)


def route_after_agent(state: OrchestratorState) -> str:
    """Escalated -> expert hand-off. Spray agents: weather check when the answer recommends a
    product or the farmer asks about spraying."""
    status = state.get("status")
    if status == "escalated":
        return EXPERT
    if state.get("answered_by") in SPRAY_AGENTS and status not in ("blocked", "error", "needs_login"):
        recommends = status == "ok" and any(s.get("table") == "dose_limits" for s in state.get("sources", []))
        if recommends or weather.is_spraying_question(state["user_query"]):
            return WEATHER
    return END


def route_after_expert(state: OrchestratorState) -> str:
    """After a hand-off from a spray agent, the weather facts still help a spraying question."""
    if (state.get("answered_by") in SPRAY_AGENTS and state.get("status") == "escalated"
            and weather.is_spraying_question(state["user_query"])):
        return WEATHER
    return END


def weather_node(state: OrchestratorState) -> dict[str, Any]:
    lang = state["language"]
    try:
        # farmer_id is used only to read the caller's own district; nothing is sent to Gemini.
        check = weather.check(state["user_query"], state.get("farmer_id"))
    except Exception as e:  # e.g. database down while reading the district
        log.warning("weather check failed: %s", type(e).__name__)
        check = weather.WeatherCheck("unverified", "invalid", day=weather.spray_day(state["user_query"]))
    summary = check.summary()
    if state.get("agent_response"):  # append to the treatment / dose answer
        text = (weather.combine(state["agent_response"], check, lang) if state.get("status") == "ok"
                else state["agent_response"] + "\n" + weather.render(check, lang))  # no treatment to label
        return {"agent_response": text,
                "sources": list(state.get("sources", [])) + check.sources, "weather": summary}
    return {"agent_response": weather.render(check, lang), "sources": check.sources, "weather": summary,
            "weather_answered": True, "answered_by": WEATHER_AGENT,
            "status": "needs_info" if check.reason == "no_district" else "ok", "error": None}


def _run_agent(agent: ModuleType, state: OrchestratorState, name: str, farmer_id: str | None = None) -> dict[str, Any]:
    lang = state["language"]
    try:
        result = agent.answer(state["user_query"], lang, farmer_id)
    except Exception as e:  # never let an agent failure crash /ask
        log.exception("agent %s failed", agent.__name__)
        return {"agent_response": _pick(ERROR, lang), "sources": [], "status": "error",
                "error": type(e).__name__, "answered_by": name}
    out = {"agent_response": result["answer"], "sources": result.get("sources", []),
           "status": result.get("status", "ok"), "error": None, "answered_by": name,
           "escalation_reason": result.get("escalation_reason"), "escalate_to": result.get("escalate_to")}
    if "weather" in result:
        out["weather"] = result["weather"]
    if "escalation" in result:
        out["escalation"] = result["escalation"]
    return out


def market_node(state: OrchestratorState) -> dict[str, Any]:
    return _run_agent(market, state, MARKET)


def sell_or_store_node(state: OrchestratorState) -> dict[str, Any]:
    """Cross-domain: asks the market, supply chain and finance agents for their facts."""
    return _run_agent(sell_or_store, state, SELL_OR_STORE, state.get("farmer_id"))


def crop_health_node(state: OrchestratorState) -> dict[str, Any]:
    # No farmer_id is passed: crop health answers use no farmer records.
    return _run_agent(crop_health, state, CROP_HEALTH)


def inputs_node(state: OrchestratorState) -> dict[str, Any]:
    # No farmer_id is passed: input answers use no farmer records.
    return _run_agent(inputs_spraying, state, INPUTS)


def orders_node(state: OrchestratorState) -> dict[str, Any]:
    # Privacy guard: no farmer_id, no query against the orders table at all.
    if not state.get("farmer_id"):
        return {"agent_response": _pick(orders.TEXT, state["language"])["login"],
                "sources": [], "status": "needs_login", "error": None, "answered_by": ORDERS}
    return _run_agent(orders, state, ORDERS, state.get("farmer_id"))


def supply_chain_node(state: OrchestratorState) -> dict[str, Any]:
    return _run_agent(supply_chain, state, SUPPLY, state.get("farmer_id"))


def finance_node(state: OrchestratorState) -> dict[str, Any]:
    return _run_agent(finance, state, FINANCE, state.get("farmer_id"))


def schemes_node(state: OrchestratorState) -> dict[str, Any]:
    return _run_agent(schemes, state, SCHEMES, state.get("farmer_id"))


def weather_agent_node(state: OrchestratorState) -> dict[str, Any]:
    return _run_agent(weather_agent, state, WEATHER_AGENT, state.get("farmer_id"))


def expert_node(state: OrchestratorState) -> dict[str, Any]:
    if not state.get("agent_response"):  # the farmer asked for an expert
        return _run_agent(expert_escalation, state, EXPERT, state.get("farmer_id"))
    agent = state.get("answered_by") or EXPERT
    reason = state.get("escalation_reason") or "missing_evidence"
    try:
        out = expert_escalation.escalate(state["user_query"], state["language"], state.get("farmer_id"), agent,
                                         reason, state.get("sources"), to=state.get("escalate_to"))
    except Exception as e:  # the agent's own answer already tells the farmer to ask a person
        log.warning("escalation failed: %s", type(e).__name__)
        return {"escalation": None}
    return {"agent_response": state["agent_response"] + "\n" + out["message"], "escalation": out["ticket"]}


def unsupported_node(state: OrchestratorState) -> dict[str, Any]:
    return {"agent_response": _pick(UNSUPPORTED, state["language"]), "sources": [],
            "status": "unsupported", "error": None, "answered_by": None}


# ---- graph ---------------------------------------------------------------

def build_graph():
    g = StateGraph(OrchestratorState)
    g.add_node("classify_intent", classify_intent)
    nodes: dict[str, Callable] = {
        PRIVACY: privacy_node, MARKET: market_node, ORDERS: orders_node, SUPPLY: supply_chain_node,
        CROP_HEALTH: crop_health_node, INPUTS: inputs_node, WEATHER_AGENT: weather_agent_node,
        FINANCE: finance_node, SCHEMES: schemes_node, EXPERT: expert_node, UNSUPPORTED_INTENT: unsupported_node,
        SAFETY: safety_node, WEATHER: weather_node, SELL_OR_STORE: sell_or_store_node}
    for name, fn in nodes.items():
        g.add_node(name, fn)
    g.add_edge(START, "classify_intent")
    entry = (PRIVACY, MARKET, ORDERS, SUPPLY, CROP_HEALTH, INPUTS, WEATHER_AGENT, FINANCE, SCHEMES, EXPERT,
             UNSUPPORTED_INTENT, SAFETY, SELL_OR_STORE)
    g.add_conditional_edges("classify_intent", route, {n: n for n in entry})
    after_safety = (END, WEATHER, EXPERT, CROP_HEALTH, INPUTS, SUPPLY, FINANCE, SCHEMES, WEATHER_AGENT, MARKET,
                    ORDERS, UNSUPPORTED_INTENT)
    g.add_conditional_edges(SAFETY, route_after_safety, {n: n for n in after_safety})
    for node in (CROP_HEALTH, INPUTS, SUPPLY, FINANCE, SCHEMES):
        g.add_conditional_edges(node, route_after_agent, {END: END, EXPERT: EXPERT, WEATHER: WEATHER})
    g.add_conditional_edges(EXPERT, route_after_expert, {END: END, WEATHER: WEATHER})
    for node in (PRIVACY, MARKET, ORDERS, WEATHER_AGENT, UNSUPPORTED_INTENT, WEATHER, SELL_OR_STORE):
        g.add_edge(node, END)
    return g.compile()


@lru_cache(maxsize=1)
def get_graph():
    return build_graph()


def ask(question: str, language: str = "en", farmer_id: str | None = None,
        staff_id: str | None = None, known_intent: Intent | None = None) -> dict:
    """known_intent: only for inputs that say what they are by themselves (photo.py passes
    "crop_health" for a leaf photo). It replaces classification and nothing else."""
    lang = _lang(language)
    if staff_id and not farmer_id:
        # Staff roles (kisanvaani/roles.py): a field officer may act for a farmer in their own
        # district named in the question; anyone else gets public answers or a scope refusal.
        from kisanvaani import roles
        try:
            farmer_id, refused = roles.resolve(staff_id, question)
        except Exception as e:  # staff table unreadable: fail closed, public answers only
            log.warning("role lookup failed: %s", type(e).__name__)
            farmer_id, refused = None, None
        if refused:
            return {"agent": "privacy", "answer": roles.refusal(lang), "sources": [],
                    "status": "refused", "error": refused, "intent": None, "safety": None,
                    "weather": None, "escalation": None}
    try:
        final = get_graph().invoke({"user_query": question, "language": lang, "farmer_id": farmer_id,
                                    "known_intent": known_intent})
    except Exception as e:  # graph-level failure: still answer, never raise
        log.exception("orchestrator graph failed")
        return {"agent": None, "answer": _pick(ERROR, lang), "sources": [],
                "status": "error", "error": type(e).__name__, "intent": None, "escalation": None}
    intent = final.get("detected_intent")
    return {
        "agent": final.get("answered_by"),
        "answer": final["agent_response"],
        "sources": final.get("sources", []),
        "status": final.get("status"),
        "error": final.get("error"),
        "intent": {"name": intent, "source": final.get("intent_source"),
                   "confidence": final.get("intent_confidence"),
                   "detected_language": final.get("detected_language"),
                   "reasoning_summary": final.get("reasoning_summary")},
        "safety": final.get("safety_verdict"),
        "weather": final.get("weather"),
        "escalation": final.get("escalation"),
    }
