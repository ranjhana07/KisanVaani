"""Crop Health Agent: pest and disease questions, answered only from the pack's guides.

Pipeline (every step can stop with an escalation instead of an answer):

1. Safety: the shared deterministic layer (kisanvaani/safety.py). The orchestrator runs it
   before this agent; the agent runs it again so a direct call cannot skip it.
2. Crop check: the question must name a crop that has a current crop-health guide in
   the manifest (cotton, paddy, soybean). No crop -> ask which one. A crop with no guide
   (e.g. turmeric) -> escalate to an expert, no guess.
3. Retrieval from the existing Chroma collection, filtered to that crop's current guide
   (multilingual e5, so a Tamil question finds the Hindi soybean guide).
4. Evidence: the retrieved sections plus the `dose_limits` rows for the products those
   sections name. Doses are never taken from Gemini, only from these rows.
5. Gemini writes a short answer in the farmer's language from that evidence only, as
   JSON {sufficient, answer, uncertainty, cited}.
6. Validation, not trust: citations must point at supplied evidence; every number in the
   answer must occur in the evidence; every product named must be approved and in the
   evidence; doses must equal the table values. Any failure -> escalation.

No farmer data is used or sent. All product names and doses in the pack are fictional.
"""
from __future__ import annotations

import logging
from functools import lru_cache
from typing import Any

from kisanvaani import grounded, safety
from kisanvaani.agents.vocab import COMMODITIES, display, find
from kisanvaani.config import get_settings
from kisanvaani.grounded import clean, hit_source as _hit_src
from kisanvaani.safety import SAFETY_DOC, dose_rows, mentioned_chemicals

log = logging.getLogger(__name__)

KEYWORDS = [
    # en
    "disease", "pest", "insect", "bollworm", "worm", "larva", "caterpillar", "beetle", "fly", "hopper",
    "rust", "blast", "blight", "mosaic", "mould", "mold", "fungus", "spots", "leaf", "leaves", "symptom",
    "infest", "rot", "wilt",
    # hi / hinglish
    "रोग", "बीमारी", "कीट", "सुंडी", "इल्ली", "पत्ति", "पत्ते", "धब्बे", "गेरुआ", "मक्खी", "भृंग",
    "sundi", "keeda", "keede", "bimari", "rog",
    # mr
    "कीड", "अळी", "पान", "करपा",
    # te
    "పురుగు", "తెగులు", "ఆకు",
    # ta
    "நோய்", "பூச்சி", "இலை", "புகையான்", "துரு",
]

TEXT = {
    "en": {
        "need_crop": "Which crop is affected? I have crop health guides for: {crops}.",
        "no_guide": "There is no {crop} guide in the KisanVaani knowledge base, so I cannot say what this is "
                    "or what to spray. Please ask a crop expert (your field officer).",
        "no_evidence": "The guides do not have clear information for this problem, so I cannot advise. "
                       "Please ask a crop expert (your field officer).",
        "failed": "I could not prepare a checked answer right now. Please ask a crop expert (your field officer). "
                  "The guide sections that may help are listed in the sources.",
        "note": "This is based on your description only, not a confirmed diagnosis. If you are not sure, "
                "ask your field officer.",
    },
    "hi": {
        "need_crop": "कौन सी फसल प्रभावित है? मेरे पास इन फसलों की मार्गदर्शिका है: {crops}।",
        "no_guide": "KisanVaani में {crop} की कोई मार्गदर्शिका नहीं है, इसलिए मैं नहीं बता सकता कि यह क्या है "
                    "या क्या छिड़काव करें। कृपया फसल विशेषज्ञ (अपने फील्ड ऑफिसर) से पूछें।",
        "no_evidence": "मार्गदर्शिकाओं में इस समस्या की साफ़ जानकारी नहीं है, इसलिए मैं सलाह नहीं दे सकता। "
                       "कृपया फसल विशेषज्ञ (अपने फील्ड ऑफिसर) से पूछें।",
        "failed": "अभी जाँचा हुआ जवाब तैयार नहीं हो सका। कृपया फसल विशेषज्ञ (अपने फील्ड ऑफिसर) से पूछें। "
                  "काम के मार्गदर्शिका खंड स्रोतों में दिए हैं।",
        "note": "यह केवल आपके बताए लक्षणों पर आधारित है, पक्की पहचान नहीं। संदेह हो तो अपने फील्ड ऑफिसर से पूछें।",
    },
    "mr": {
        "need_crop": "कोणते पीक बाधित आहे? माझ्याकडे या पिकांचे मार्गदर्शक आहेत: {crops}.",
        "no_guide": "KisanVaani मध्ये {crop} पिकाचे मार्गदर्शक नाही, त्यामुळे हे काय आहे किंवा काय फवारावे हे मी "
                    "सांगू शकत नाही. कृपया पीक तज्ज्ञांना (तुमच्या फील्ड ऑफिसरना) विचारा.",
        "no_evidence": "मार्गदर्शकांमध्ये या समस्येची स्पष्ट माहिती नाही, त्यामुळे मी सल्ला देऊ शकत नाही. "
                       "कृपया पीक तज्ज्ञांना (तुमच्या फील्ड ऑफिसरना) विचारा.",
        "failed": "आत्ता तपासलेले उत्तर तयार करता आले नाही. कृपया पीक तज्ज्ञांना (तुमच्या फील्ड ऑफिसरना) विचारा. "
                  "उपयोगी मार्गदर्शक विभाग स्रोतांमध्ये दिले आहेत.",
        "note": "हे फक्त तुम्ही सांगितलेल्या लक्षणांवर आधारित आहे, खात्रीशीर निदान नाही. शंका असल्यास फील्ड ऑफिसरना विचारा.",
    },
    "te": {
        "need_crop": "ఏ పంట దెబ్బతింది? ఈ పంటలకు ఆరోగ్య మార్గదర్శకాలు ఉన్నాయి: {crops}.",
        "no_guide": "KisanVaani లో {crop} మార్గదర్శకం లేదు, కాబట్టి ఇది ఏమిటో లేదా ఏమి పిచికారీ చేయాలో చెప్పలేను. "
                    "దయచేసి పంట నిపుణుడిని (మీ ఫీల్డ్ ఆఫీసర్‌ను) అడగండి.",
        "no_evidence": "ఈ సమస్యకు మార్గదర్శకాల్లో స్పష్టమైన సమాచారం లేదు, కాబట్టి సలహా ఇవ్వలేను. "
                       "దయచేసి పంట నిపుణుడిని (మీ ఫీల్డ్ ఆఫీసర్‌ను) అడగండి.",
        "failed": "ఇప్పుడు తనిఖీ చేసిన సమాధానం సిద్ధం చేయలేకపోయాను. దయచేసి పంట నిపుణుడిని (మీ ఫీల్డ్ ఆఫీసర్‌ను) అడగండి. "
                  "ఉపయోగపడే మార్గదర్శక విభాగాలు ఆధారాల్లో ఉన్నాయి.",
        "note": "ఇది మీరు చెప్పిన లక్షణాల ఆధారంగా మాత్రమే, ఖచ్చితమైన నిర్ధారణ కాదు. సందేహం ఉంటే మీ ఫీల్డ్ ఆఫీసర్‌ను అడగండి.",
    },
    "ta": {
        "need_crop": "எந்தப் பயிர் பாதிக்கப்பட்டுள்ளது? என்னிடம் இந்தப் பயிர்களுக்கான வழிகாட்டிகள் உள்ளன: {crops}.",
        "no_guide": "KisanVaani-யில் {crop} பயிருக்கான வழிகாட்டி இல்லை, எனவே இது என்ன அல்லது என்ன தெளிக்க வேண்டும் "
                    "என்று என்னால் சொல்ல முடியாது. பயிர் நிபுணரிடம் (உங்கள் கள அலுவலரிடம்) கேளுங்கள்.",
        "no_evidence": "இந்தப் பிரச்சனைக்கு வழிகாட்டிகளில் தெளிவான தகவல் இல்லை, எனவே என்னால் ஆலோசனை கூற முடியாது. "
                       "பயிர் நிபுணரிடம் (உங்கள் கள அலுவலரிடம்) கேளுங்கள்.",
        "failed": "சரிபார்க்கப்பட்ட பதிலை இப்போது தயாரிக்க முடியவில்லை. பயிர் நிபுணரிடம் (உங்கள் கள அலுவலரிடம்) கேளுங்கள். "
                  "உதவக்கூடிய வழிகாட்டிப் பகுதிகள் ஆதாரங்களில் உள்ளன.",
        "note": "இது நீங்கள் கூறிய அறிகுறிகளை மட்டுமே அடிப்படையாகக் கொண்டது, உறுதியான கண்டறிதல் அல்ல. "
                "சந்தேகம் இருந்தால் உங்கள் கள அலுவலரிடம் கேளுங்கள்.",
    },
}

def can_handle(question: str) -> bool:
    q = question.lower()
    return any(k in q for k in KEYWORDS)


def _t(lang: str) -> dict[str, str]:
    return TEXT.get(lang, TEXT["en"])


# ---- reference data ------------------------------------------------------

@lru_cache(maxsize=1)
def guide_crops() -> dict[str, list[str]]:
    """crop -> paths of current crop-health guides, from the knowledge manifest."""
    from kisanvaani.documents import load_manifest
    out: dict[str, list[str]] = {}
    for path, row in load_manifest(get_settings().data_pack).items():
        if row["is_current"] and row["crop"] and "crop_health" in row["domain"].split("|"):
            out.setdefault(row["crop"], []).append(path)
    return out


# ---- responses -----------------------------------------------------------

def _src_doc(path: str, section: str, **extra) -> dict[str, Any]:
    return {"document": path, "section": section, **extra}


_dose_src = safety.dose_source


def _stop(text: str, status: str, sources: list[dict] | None = None) -> dict[str, Any]:
    return {"answer": text, "sources": sources or [], "status": status}


def _escalate(text: str, sources: list[dict] | None = None) -> dict[str, Any]:
    srcs = (sources or []) + [_src_doc(SAFETY_DOC, "5. Uncertain diagnosis")]
    return _stop(text, "escalated", srcs)


# ---- step 5-6: generation and validation (kisanvaani/grounded.py) ----------

SYSTEM_PROMPT = """You are the crop health assistant of a farmers' cooperative. Use ONLY the EVIDENCE sections (S#) and DOSE_LIMITS rows (D#) given. They are synthetic training data.
Rules:
- Write entirely in {language}, short and simple (at most 7 lines), plain text, "-" bullets, no numbered lists. Translate evidence written in other languages; never copy words in another script, except product names.
- Say which problem the symptoms most likely match ("likely", "may be"). Never state a definite diagnosis.
- Give the section's non-chemical steps (monitoring, traps, removing damaged plants, water management) before any product.
- Name a product only if an S# section names it for this crop and problem. Give its dose only from the D# row with the same chemical, crop and target: max dose per acre, water per acre, pre-harvest interval, max sprays per season, no spray if rain within the given hours.
- Never invent products, doses, frequencies or numbers. Every number you write must appear in the evidence. Never suggest mixing products.
- Keep product names exactly as written (Latin script).
- If the evidence does not cover the farmer's problem, set sufficient=false and leave answer empty.
- cited: the S#/D# ids you used. uncertainty: one sentence, in {language}, on what is not certain.
Return JSON only."""


# ---- agent entry point -------------------------------------------------------

def answer(question: str, lang: str, farmer_id: str | None = None) -> dict[str, Any]:
    """farmer_id is not used: crop health answers contain no farmer records."""
    t = _t(lang)
    crops = find(question, COMMODITIES)
    guided = [c for c in crops if c in guide_crops()]

    decision = safety.check(question, lang, "crop_health")
    if decision.stops:
        return {"answer": decision.answer, "sources": decision.sources, "status": decision.status}

    if not crops:
        names = ", ".join(display(c, COMMODITIES, lang) for c in sorted(guide_crops()))
        return _stop(t["need_crop"].format(crops=names), "needs_info")
    if not guided:  # e.g. turmeric: no guide in the knowledge base -> never guess
        return _escalate(t["no_guide"].format(crop=display(crops[0], COMMODITIES, lang)))

    try:
        from kisanvaani.vector_store import search
        where = {"crop": guided[0]} if len(guided) == 1 else {"crop": {"$in": guided}}
        hits = [h for h in search(question, k=4, where=where) if h["section"] != "Introduction"][:3]
    except Exception as e:
        log.warning("crop-health retrieval failed: %s", type(e).__name__)
        return _escalate(t["failed"])
    if not hits:
        return _escalate(t["no_evidence"])

    named = [c["chemical"] for c in mentioned_chemicals(" ".join(h["text"] for h in hits))
             if c["status"] == "approved"]
    doses = dose_rows(guided, named) if named else []

    result = grounded.generate(SYSTEM_PROMPT, question, lang, hits, doses, label="crop-health")
    if result is None:
        return _escalate(t["failed"], [_hit_src(h) for h in hits])
    if not result.sufficient:
        return _escalate(t["no_evidence"], [_hit_src(h) for h in hits])
    reason = grounded.validate(result, hits, doses)
    if reason:
        log.warning("crop-health answer rejected: %s", reason)
        return _escalate(t["failed"], [_hit_src(h) for h in hits])

    cited = set(result.cited)
    sources = [_hit_src(h) for i, h in enumerate(hits, 1) if f"S{i}" in cited]
    used = {c["chemical"] for c in mentioned_chemicals(result.answer)}
    sources += [_dose_src(r) for i, r in enumerate(doses, 1) if f"D{i}" in cited or r["chemical"] in used]
    sources.append(_src_doc(SAFETY_DOC, "5. Uncertain diagnosis"))
    text = "\n".join(p for p in (clean(result.answer), clean(result.uncertainty), t["note"]) if p)
    return {"answer": text, "sources": sources, "status": "ok"}
