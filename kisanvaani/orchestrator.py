"""Orchestrator: routes a farmer's question to one agent.

Checkpoint version: keyword routing to two agents (orders, market). On Saturday it
will be replaced by the LLM orchestrator; the /ask interface stays the same.
Questions no agent can handle get an honest "not supported yet", never a guess.
"""
from kisanvaani.agents import market, orders

AGENTS = [("supply_chain.orders", orders), ("market", market)]  # orders first: "order" beats "rate"

UNSUPPORTED = {
    "en": "Right now I can answer mandi price questions and your order status. This question is not supported yet.",
    "hi": "अभी मैं मंडी भाव और आपके ऑर्डर की स्थिति बता सकता हूँ। यह सवाल अभी समर्थित नहीं है।",
    "mr": "सध्या मी बाजारभाव आणि तुमच्या ऑर्डरची स्थिती सांगू शकतो. हा प्रश्न अजून समर्थित नाही.",
}


def ask(question: str, language: str = "en", farmer_id: str | None = None) -> dict:
    lang = "hi" if language == "hi-en" else language
    for name, agent in AGENTS:
        if agent.can_handle(question):
            result = agent.answer(question, lang, farmer_id)
            return {"agent": name, **result}
    return {"agent": None, "answer": UNSUPPORTED.get(lang, UNSUPPORTED["en"]), "sources": []}
