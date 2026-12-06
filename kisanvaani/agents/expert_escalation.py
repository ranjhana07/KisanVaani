"""Expert Escalation Agent: hands a question that cannot be answered safely to a person.

Triggered by the orchestrator when an agent returns status "escalated" (missing evidence,
unsupported crop, uncertain diagnosis, failed or rejected generation, forbidden finance
requests, disputes), when the safety layer blocks a product, and when the farmer asks for an
expert (intent expert_escalation).

It creates a hand-off record with: ticket id, time, the farmer_id (the caller's own, never
from the question or Gemini), the question, language, the agent that escalated, the reason,
the domain, the evidence it saw (source references only), the assignee and status
"pending_review". Assignment uses kv.staff and the caller's own farmers row:
  - finance requests the KCC guide sends to the field officer (advice, waivers, disputes)
    -> the farmer's field officer (farmers.field_officer_id);
  - everything else -> an expert whose `domains` cover the agent's domain, preferring one who
    speaks the farmer's language (staff.languages); no match -> the field officer.

Storage: one JSON line per record in settings.escalations_path (append-only, local). This
avoids changing the database schema; a production deployment would use a table with row-level
security so an expert sees only tickets in their domains (data pack README).

The message to the farmer says that the question is recorded and that no one has reviewed it
yet. It never contains an expert's answer and never claims a person has looked at it.
Nothing here calls an LLM.
"""
from __future__ import annotations

import json
import logging
import threading
import uuid
from datetime import datetime, timezone
from functools import lru_cache
from typing import Any

from kisanvaani.agents.common import farmer, pick, result
from kisanvaani.config import get_settings
from kisanvaani.db import connect

log = logging.getLogger(__name__)

STATUS = "pending_review"
KEYWORDS = ["expert", "specialist", "agronomist", "talk to a person", "talk to someone", "human", "विशेषज्ञ",
            "एक्सपर्ट", "तज्ज्ञ", "तज्ञ", "నిపుణ", "நிபுணர்"]
# agent -> staff.domains value
DOMAIN = {"crop_health": "crop_health", "inputs_spraying": "inputs", "safety": "inputs", "weather": "crop_health",
          "finance": "finance", "schemes": "schemes", "supply_chain": "supply_chain",
          "supply_chain.orders": "supply_chain", "market": "market"}
ROLE_KEY = {"crop_health": "crop", "inputs": "crop", "finance": "finance", "schemes": "finance",
            "supply_chain": "supply", "market": "supply"}

TEXT: dict[str, dict[str, str]] = {
    "en": {
        "recorded": "I have recorded your question for a {role} to review (ticket {ticket}). No one has reviewed it "
                    "yet, so please do not act on a guess in the meantime.",
        "not_recorded": "I could not record your question for an expert right now. Please contact your field officer "
                        "directly.",
        "crop": "crop expert", "finance": "finance expert", "supply": "supply chain expert",
        "field_officer": "field officer",
    },
    "hi": {
        "recorded": "आपका सवाल {role} की समीक्षा के लिए दर्ज कर लिया गया है (टिकट {ticket})। अभी किसी ने इसे देखा नहीं "
                    "है, इसलिए तब तक अंदाज़े से कुछ न करें।",
        "not_recorded": "अभी आपका सवाल विशेषज्ञ (expert) के लिए दर्ज नहीं हो सका। कृपया सीधे अपने फील्ड ऑफिसर से संपर्क करें।",
        "crop": "फसल विशेषज्ञ (expert)", "finance": "वित्त विशेषज्ञ (expert)", "supply": "आपूर्ति विशेषज्ञ (expert)",
        "field_officer": "फील्ड ऑफिसर (field officer)",
    },
    "mr": {
        "recorded": "तुमचा प्रश्न {role} यांच्या तपासणीसाठी नोंदवला आहे (तिकीट {ticket}). अजून कोणीही तो पाहिलेला नाही, "
                    "त्यामुळे तोपर्यंत अंदाजाने काही करू नका.",
        "not_recorded": "आत्ता तुमचा प्रश्न तज्ज्ञांसाठी (expert) नोंदवता आला नाही. कृपया थेट फील्ड ऑफिसरशी संपर्क करा.",
        "crop": "पीक तज्ज्ञ (expert)", "finance": "वित्त तज्ज्ञ (expert)", "supply": "पुरवठा तज्ज्ञ (expert)",
        "field_officer": "फील्ड ऑफिसर (field officer)",
    },
    "te": {
        "recorded": "మీ ప్రశ్నను {role} పరిశీలన కోసం నమోదు చేశాను (టికెట్ {ticket}). ఇంకా ఎవరూ దీన్ని చూడలేదు, "
                    "కాబట్టి అప్పటివరకు ఊహతో ఏమీ చేయవద్దు.",
        "not_recorded": "ఇప్పుడు మీ ప్రశ్నను నిపుణుడి (expert) కోసం నమోదు చేయలేకపోయాను. దయచేసి నేరుగా మీ ఫీల్డ్ ఆఫీసర్‌ను సంప్రదించండి.",
        "crop": "పంట నిపుణుడు (expert)", "finance": "ఆర్థిక నిపుణుడు (expert)", "supply": "సరఫరా నిపుణుడు (expert)",
        "field_officer": "ఫీల్డ్ ఆఫీసర్ (field officer)",
    },
    "ta": {
        "recorded": "உங்கள் கேள்வியை {role} பரிசீலனைக்காகப் பதிவு செய்துள்ளேன் (டிக்கெட் {ticket}). இன்னும் யாரும் இதைப் "
                    "பார்க்கவில்லை, எனவே அதுவரை ஊகத்தின் அடிப்படையில் எதுவும் செய்ய வேண்டாம்.",
        "not_recorded": "உங்கள் கேள்வியை இப்போது நிபுணருக்காக (expert) பதிவு செய்ய முடியவில்லை. உங்கள் கள அலுவலரை நேரடியாகத் "
                        "தொடர்பு கொள்ளுங்கள்.",
        "crop": "பயிர் நிபுணர் (expert)", "finance": "நிதி நிபுணர் (expert)", "supply": "விநியோக நிபுணர் (expert)",
        "field_officer": "கள அலுவலர் (field officer)",
    },
}

_lock = threading.Lock()


def can_handle(question: str) -> bool:
    q = question.lower()
    return any(k in q for k in KEYWORDS)


@lru_cache(maxsize=1)
def staff() -> tuple[dict[str, Any], ...]:
    with connect() as conn, conn.cursor() as cur:
        cur.execute("SELECT staff_id, role, district, domains, languages FROM kv.staff ORDER BY staff_id")
        return tuple({"staff_id": s, "role": r, "district": d or "", "domains": (dm or "").split("|"),
                      "languages": (lg or "").split("|")} for s, r, d, dm, lg in cur.fetchall())


def assign(agent: str, lang: str, farmer_id: str | None, to: str | None = None) -> tuple[str, str | None, str]:
    """(assigned_role, staff_id or None, domain)."""
    domain = DOMAIN.get(agent, "crop_health")
    me = farmer(farmer_id) if farmer_id else None
    if to != "field_officer":
        experts = [s for s in staff() if s["role"] == "expert" and domain in s["domains"]]
        if experts:
            best = next((s for s in experts if lang in s["languages"]), experts[0])
            return "expert", best["staff_id"], domain
    fo = me["field_officer_id"] if me else None
    if fo is None and me:
        fo = next((s["staff_id"] for s in staff() if s["role"] == "field_officer" and s["district"] == me["district"]),
                  None)
    return "field_officer", fo, domain


def _store(record: dict[str, Any]) -> None:
    path = get_settings().escalations_path
    path.parent.mkdir(parents=True, exist_ok=True)
    line = json.dumps(record, ensure_ascii=False, default=str)
    with _lock, path.open("a", encoding="utf-8") as f:
        f.write(line + "\n")


def escalate(question: str, lang: str, farmer_id: str | None, agent: str, reason: str,
             sources: list[dict] | None = None, to: str | None = None) -> dict[str, Any]:
    """Create the hand-off record. Returns {"message", "ticket"}; ticket is None if it could
    not be stored (the message then tells the farmer to contact the field officer)."""
    t = pick(TEXT, lang)
    try:
        role, staff_id, domain = assign(agent, lang, farmer_id, to)
        record = {
            "ticket_id": "ESC-" + uuid.uuid4().hex[:8].upper(),
            "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "status": STATUS,
            "farmer_id": farmer_id,
            "language": lang,
            "question": question,
            "agent": agent,
            "reason": reason,
            "domain": domain,
            "assigned_role": role,
            "assigned_to": staff_id,
            "evidence": [{k: v for k, v in s.items() if k in ("document", "section", "table", "chemical", "crop",
                                                               "loan_id", "claim_id", "facility_id")}
                         for s in (sources or [])],
        }
        _store(record)
    except Exception as e:  # never fail the answer because the record could not be written
        log.warning("escalation record not stored: %s", type(e).__name__)
        return {"message": t["not_recorded"], "ticket": None}
    role_name = t["field_officer"] if role == "field_officer" else t[ROLE_KEY.get(domain, "crop")]
    ticket = {k: record[k] for k in ("ticket_id", "status", "agent", "reason", "domain", "assigned_role",
                                     "assigned_to")}
    return {"message": t["recorded"].format(role=role_name, ticket=record["ticket_id"]), "ticket": ticket}


def _domain_agent(question: str) -> str:
    """Which agent's domain an explicit "ask an expert" request belongs to (keyword checks only)."""
    from kisanvaani.agents import crop_health, finance, market, schemes, supply_chain
    for name, mod in (("finance", finance), ("schemes", schemes), ("supply_chain", supply_chain),
                      ("market", market), ("crop_health", crop_health)):
        if mod.can_handle(question):
            return name
    return "crop_health"


def answer(question: str, lang: str, farmer_id: str | None = None) -> dict[str, Any]:
    """The farmer asked for an expert: record the question; give no answer of our own."""
    agent = _domain_agent(question)
    out = escalate(question, lang, farmer_id, agent, "farmer_request")
    return result(out["message"], [], "escalated", escalation=out["ticket"])
