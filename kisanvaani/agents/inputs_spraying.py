"""Inputs & Spraying Agent: fertilisers, seed, crop protection products and spraying practice,
answered only from the knowledge pack and the chemicals / dose_limits tables.

Pipeline (each step can stop with a question or an escalation instead of an answer):

1. Safety: the shared deterministic layer (kisanvaani/safety.py) with intent inputs_spraying.
   Banned, restricted, unknown, unlisted, overdosed or mixed products are refused there; a
   dose within the limit or a "how much" question gets the table answer there. The
   orchestrator runs it first; the agent runs it again so a direct call cannot skip it.
2. Scope: a named crop must have a current guide in the manifest (cotton, paddy, soybean,
   onion). No guide (e.g. wheat) -> escalate, never guess. A fertiliser question with no crop
   -> ask which crop.
3. Evidence: sections retrieved from that crop's guides plus the Crop Protection Safety
   Policy (never the ordering policy: its "bags per acre" are purchase limits, not
   application rates), the dose_limits rows (D#) and chemicals rows (C#) for the products
   asked about or named in those sections.
4. Gemini writes the answer from that evidence only; kisanvaani/grounded.py validates it
   (citations, numbers, products, doses, per-acre units). No farmer data is used or sent.
5. Fallbacks: for a named product on a named crop, the dose_limits rows themselves (every
   number a table value); otherwise an escalation to an expert.
The orchestrator adds the weather check when the answer recommends a product or the question
is about spraying.
"""
from __future__ import annotations

import logging
from functools import lru_cache
from typing import Any

from kisanvaani import grounded, safety
from kisanvaani.agents.common import has, pick, result
from kisanvaani.agents.vocab import COMMODITIES, display, find
from kisanvaani.config import get_settings
from kisanvaani.safety import SAFETY_DOC, dose_rows, mentioned_chemicals

log = logging.getLogger(__name__)

SAFETY_DOC_ID = "KB-COOP-SAFE-EN"
FERTILISER = safety.FERTILISER_WORDS

TEXT: dict[str, dict[str, str]] = {
    "en": {
        "need_crop": "Which crop is this for? I have guides for: {crops}.",
        "no_guide": "There is no {crop} guide in the KisanVaani knowledge base, so I cannot advise on inputs or "
                    "spraying for it. Please ask a crop expert (your field officer).",
        "no_evidence": "The guides and dose tables do not cover this, so I cannot advise. Please ask a crop expert "
                       "(your field officer).",
        "failed": "I could not prepare a checked answer right now. Please ask a crop expert (your field officer).",
        "table_head": "From the cooperative's dose limits table:",
    },
    "hi": {
        "need_crop": "यह किस फसल के लिए है? मेरे पास इन फसलों की मार्गदर्शिका है: {crops}।",
        "no_guide": "KisanVaani में {crop} की कोई मार्गदर्शिका नहीं है, इसलिए मैं इसके खाद या छिड़काव पर सलाह नहीं दे "
                    "सकता। कृपया फसल विशेषज्ञ (अपने फील्ड ऑफिसर) से पूछें।",
        "no_evidence": "मार्गदर्शिकाओं और खुराक तालिका में इसकी जानकारी नहीं है, इसलिए मैं सलाह नहीं दे सकता। "
                       "कृपया फसल विशेषज्ञ (अपने फील्ड ऑफिसर) से पूछें।",
        "failed": "अभी जाँचा हुआ जवाब तैयार नहीं हो सका। कृपया फसल विशेषज्ञ (अपने फील्ड ऑफिसर) से पूछें।",
        "table_head": "सहकारी समिति की खुराक सीमा तालिका से:",
    },
    "mr": {
        "need_crop": "हे कोणत्या पिकासाठी आहे? माझ्याकडे या पिकांचे मार्गदर्शक आहेत: {crops}.",
        "no_guide": "KisanVaani मध्ये {crop} पिकाचे मार्गदर्शक नाही, त्यामुळे खत किंवा फवारणीबद्दल मी सल्ला देऊ शकत नाही. "
                    "कृपया पीक तज्ज्ञांना (तुमच्या फील्ड ऑफिसरना) विचारा.",
        "no_evidence": "मार्गदर्शक आणि मात्रा तक्त्यात याची माहिती नाही, त्यामुळे मी सल्ला देऊ शकत नाही. कृपया पीक "
                       "तज्ज्ञांना (तुमच्या फील्ड ऑफिसरना) विचारा.",
        "failed": "आत्ता तपासलेले उत्तर तयार करता आले नाही. कृपया पीक तज्ज्ञांना (तुमच्या फील्ड ऑफिसरना) विचारा.",
        "table_head": "सहकारी संस्थेच्या मात्रा मर्यादा तक्त्यातून:",
    },
    "te": {
        "need_crop": "ఇది ఏ పంట కోసం? ఈ పంటలకు మార్గదర్శకాలు ఉన్నాయి: {crops}.",
        "no_guide": "KisanVaani లో {crop} మార్గదర్శకం లేదు, కాబట్టి దాని ఎరువులు లేదా పిచికారీపై సలహా ఇవ్వలేను. "
                    "దయచేసి పంట నిపుణుడిని (మీ ఫీల్డ్ ఆఫీసర్‌ను) అడగండి.",
        "no_evidence": "మార్గదర్శకాల్లో, మోతాదు పట్టికలో దీని సమాచారం లేదు, కాబట్టి సలహా ఇవ్వలేను. దయచేసి పంట "
                       "నిపుణుడిని (మీ ఫీల్డ్ ఆఫీసర్‌ను) అడగండి.",
        "failed": "ఇప్పుడు తనిఖీ చేసిన సమాధానం తయారు చేయలేకపోయాను. దయచేసి పంట నిపుణుడిని (మీ ఫీల్డ్ ఆఫీసర్‌ను) అడగండి.",
        "table_head": "సహకార సంఘం మోతాదు పరిమితుల పట్టిక నుండి:",
    },
    "ta": {
        "need_crop": "இது எந்தப் பயிருக்கு? இந்தப் பயிர்களுக்கு வழிகாட்டிகள் உள்ளன: {crops}.",
        "no_guide": "KisanVaani இல் {crop} வழிகாட்டி இல்லை, எனவே அதன் உரம் அல்லது தெளிப்பு பற்றி ஆலோசனை கூற முடியாது. "
                    "பயிர் நிபுணரிடம் (உங்கள் கள அலுவலரிடம்) கேளுங்கள்.",
        "no_evidence": "வழிகாட்டிகளிலும் அளவு அட்டவணையிலும் இதற்குத் தகவல் இல்லை, எனவே ஆலோசனை கூற முடியாது. பயிர் "
                       "நிபுணரிடம் (உங்கள் கள அலுவலரிடம்) கேளுங்கள்.",
        "failed": "சரிபார்க்கப்பட்ட பதிலை இப்போது தயாரிக்க முடியவில்லை. பயிர் நிபுணரிடம் (உங்கள் கள அலுவலரிடம்) கேளுங்கள்.",
        "table_head": "கூட்டுறவு சங்கத்தின் அளவு வரம்பு அட்டவணையிலிருந்து:",
    },
}

SYSTEM_PROMPT = """You are the inputs and spraying assistant of a farmers' cooperative. Use ONLY the EVIDENCE sections (S#), DOSE_LIMITS rows (D#) and CHEMICALS rows (C#) given. They are synthetic training data.
Rules:
- Write entirely in {language}, short and simple (at most 7 lines), plain text, "-" bullets, no numbered lists. Translate evidence written in other languages; never copy words in another script, except product names.
- Answer about fertilisers, seed, products and spraying practice only from the evidence. If the evidence does not cover the crop and input asked about, set sufficient=false and leave answer empty.
- Give a product's dose only from its D# row with the same chemical and crop: max dose per acre, water per acre, pre-harvest interval, max sprays per season, no spray if rain within the given hours. Never give a dose for a product that has no D# row.
- Never recommend a product whose C# status is banned or restricted. Never suggest mixing products.
- Never invent products, doses, rates, frequencies or numbers. Every number you write must appear in the evidence. All limits are per acre.
- Keep product names exactly as written (Latin script).
- cited: the S#/D#/C# ids you used. uncertainty: one sentence, in {language}, on what the evidence does not say.
Return JSON only."""


@lru_cache(maxsize=1)
def guide_crops() -> dict[str, list[str]]:
    """crop -> doc_ids of the current crop documents in the manifest (pest guides and the onion guide)."""
    from kisanvaani.documents import load_manifest
    out: dict[str, list[str]] = {}
    for row in load_manifest(get_settings().data_pack).values():
        if row["is_current"] and row["crop"]:
            out.setdefault(row["crop"], []).append(row["doc_id"])
    return out


def _chem_rows(names: list[str]) -> list[dict[str, Any]]:
    return [{"chemical": c["chemical"], "status": c["status"], "notes": c["notes"]}
            for c in safety.chemicals() if c["chemical"] in names]


def _table_answer(lang: str, rows: list[dict]) -> str:
    """Deterministic fallback: the dose_limits rows in the safety layer's own wording."""
    st = safety.TEXT.get(lang, safety.TEXT["en"])
    return "\n".join([pick(TEXT, lang)["table_head"]] + [st["limits"].format(**safety._fields(r, lang)) for r in rows])


def _escalate(text: str, reason: str, sources: list[dict] | None = None) -> dict[str, Any]:
    return result(text, sources, "escalated", escalation_reason=reason)


def answer(question: str, lang: str, farmer_id: str | None = None) -> dict[str, Any]:
    """farmer_id is not used: input answers contain no farmer records."""
    t = pick(TEXT, lang)
    decision = safety.check(question, lang, "inputs_spraying")
    if decision.stops:
        return result(decision.answer, decision.sources, decision.status)

    crops = find(question, COMMODITIES)
    guided = [c for c in crops if c in guide_crops()]
    products = [c["chemical"] for c in mentioned_chemicals(question) if c["status"] == "approved"]
    if crops and not guided:  # e.g. wheat, turmeric: nothing in the pack -> never guess
        return _escalate(t["no_guide"].format(crop=display(crops[0], COMMODITIES, lang)), "unsupported_crop")
    if not crops and has(question, FERTILISER):
        names = ", ".join(display(c, COMMODITIES, lang) for c in sorted(guide_crops()))
        return result(t["need_crop"].format(crops=names), [], "needs_info")

    if guided:
        crop_filter = {"crop": guided[0]} if len(guided) == 1 else {"crop": {"$in": guided}}
        where = {"$or": [crop_filter, {"doc_id": SAFETY_DOC_ID}]}
    else:  # general spraying practice: the safety policy and the crop guides
        where = {"$or": [{"doc_id": SAFETY_DOC_ID}, {"domain": "crop_health"}]}
    try:
        from kisanvaani.vector_store import search
        hits = [h for h in search(question, k=5, where=where) if h["section"] != "Introduction"][:4]
    except Exception as e:
        log.warning("inputs retrieval failed: %s", type(e).__name__)
        hits = []

    named = products + [c["chemical"] for c in mentioned_chemicals(" ".join(h["text"] for h in hits))
                        if c["status"] == "approved" and c["chemical"] not in products]
    doses = dose_rows(guided, named) if (guided and named) else []
    chems = _chem_rows(named)
    table_only = bool(products and doses)  # a named product on a named crop can be answered from the table

    if not hits and not table_only:
        return _escalate(t["no_evidence"], "missing_evidence")
    generated = grounded.generate(SYSTEM_PROMPT, question, lang, hits, doses, chems, label="inputs") if hits else None
    reason = None
    if generated is not None and generated.sufficient:
        reason = grounded.validate(generated, hits, doses, chems, require_section=not table_only)
        if reason:
            log.warning("inputs answer rejected: %s", reason)
    if generated is not None and generated.sufficient and reason is None:
        cited = set(generated.cited)
        used = {c["chemical"] for c in mentioned_chemicals(generated.answer)}
        sources = [grounded.hit_source(h) for i, h in enumerate(hits, 1) if f"S{i}" in cited]
        sources += [safety.dose_source(r) for i, r in enumerate(doses, 1) if f"D{i}" in cited or r["chemical"] in used]
        sources += [{"table": "chemicals", "chemical": c["chemical"], "status": c["status"]}
                    for i, c in enumerate(chems, 1) if f"C{i}" in cited]
        if any(s.get("table") == "dose_limits" for s in sources):
            sources.append(safety.policy("2. Doses"))
        text = "\n".join(p for p in (grounded.clean(generated.answer), grounded.clean(generated.uncertainty)) if p)
        return result(text, sources)

    if table_only:  # Gemini unavailable, insufficient or rejected: the table rows are still exact
        rows = [r for r in doses if r["chemical"] in products]
        return result(_table_answer(lang, rows), [safety.dose_source(r) for r in rows] + [safety.policy("2. Doses")])
    hit_sources = [grounded.hit_source(h) for h in hits]
    if generated is not None and not generated.sufficient:
        return _escalate(t["no_evidence"], "missing_evidence", hit_sources)
    return _escalate(t["failed"], "generation_failed", hit_sources + [safety.policy("5. Uncertain diagnosis")])
