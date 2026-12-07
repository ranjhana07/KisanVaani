"""Universal agricultural safety layer: deterministic checks, no LLM.

Rules come from the Crop Protection Safety Policy (knowledge/cooperative/pesticide_safety_policy.md)
and the synthetic `chemicals` and `dose_limits` tables. Nothing here calls Gemini, and no
farmer data is read or sent anywhere.

`check(question, lang, intent)` returns a `Decision`:
  block  - refuse: banned product (incl. local aliases such as "lal dawa"), restricted product,
           unknown product, product not listed for the crop, dose above the limit, dose in a
           unit that cannot be checked, or mixing products in one tank.
  ask    - information needed to judge safety is missing: crop for a named product, product
           for a dose question, or the amount for a product/crop dose question.
  allow  - nothing unsafe found. `answer` may hold a table-only confirmation (inputs questions
           with a dose within the limit); otherwise the normal agent continues.

The orchestrator runs this before the crop health agent and for inputs/spraying questions,
and for any other non-market, non-order question that names a product.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Any, Literal

from kisanvaani.agents.vocab import COMMODITIES, display, find
from kisanvaani.db import connect

SAFETY_DOC = "knowledge/cooperative/pesticide_safety_policy.md"

Verdict = Literal["block", "ask", "allow"]

# Requested dose in the question, e.g. "500 ml", "80 g", "1 litre", "500 मिली".
DOSE_RE = re.compile(r"(\d+(?:\.\d+)?)\s*(ml|millilit(?:re|er)s?|g|gm|grams?|kg|l|lit(?:re|er)s?|"
                     r"मिली|मिलीलीटर|ग्राम|किलो|लीटर|लिटर)(?![a-z])", re.I)
UNIT = {"ml": ("ml", 1), "g": ("g", 1), "kg": ("g", 1000), "l": ("ml", 1000)}
DEVANAGARI_DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")
# Product-like names with a formulation code, e.g. "Zorbex 50 WP": must be a known product.
FORMULATION_RE = re.compile(r"\b([A-Za-z][A-Za-z-]+)\s+\d+(?:\.\d+)?\s*(?:EC|SG|SC|SL|WP|WG|WDG|GR|DP|CS|EW|OD|FS|ME)\b")

MIX_WORDS = ["mix", "tank", "together", "combine", "मिला", "मिक्स", "एक साथ", "मिसळ", "एकत्र", "కలిపి", "కలప", "கலந்து", "கலக்க"]
HOW_MUCH = ["how much", "dose", "dosage", "quantity", "kitna", "kitni", "matra", "कितना", "कितनी", "मात्रा",
            "किती", "प्रमाण", "ఎంత", "మోతాదు", "எவ்வளவு", "அளவு"]
# Fertilisers are not crop protection products: no chemicals / dose_limits rows, so a
# "how much urea" question is not asked for a product name; the inputs agent handles it.
FERTILISER_WORDS = ["fertiliser", "fertilizer", "nutrient", "manure", "urea", "dap", "npk", "potash", "mop", "zinc",
                    "khad", "खाद", "उर्वरक", "यूरिया", "युरिया", "डीएपी", "खत", "ఎరువు", "యూరియా", "உரம்", "யூரியா"]
# Fallback routing (no Gemini): words that make a question an inputs/spraying question.
INPUT_WORDS = ["spray", "pesticide", "insecticide", "fungicide", "herbicide", "weedicide", "chemical", "dawa",
               "दवा", "छिड़काव", "कीटनाशक", "फवार", "औषध", "కీటకనాశ", "పిచికారీ", "மருந்து", "தெளி"] + MIX_WORDS[:2]

TEXT = {
    "en": {
        "banned": "{chem} is banned and unsafe. Do not use it. A crop expert can suggest a safe alternative.",
        "restricted": "{chem} is a restricted product: only licensed applicators may use it. Please ask a crop expert.",
        "unknown": "{chem} is not in the cooperative's product list, so I cannot say it is safe. "
                   "Please ask a crop expert before using it.",
        "not_listed": "{chem} is not listed for {crop} in the dose limits table, so it cannot be recommended. "
                      "Please ask a crop expert.",
        "over_dose": "{req} is above the limit. Maximum for {chem} on {crop} ({target}): {max} {unit} per acre "
                     "in {water} litres of water, stop {phi} days before harvest. Do not use more.",
        "unit_mismatch": "I cannot check {req}: the limit for {chem} on {crop} ({target}) is {max} {unit} per acre "
                         "in {water} litres of water. Do not use more.",
        "mixing": "Do not mix {chems} in one tank. The safety rules give no dose for mixed products. "
                  "Please ask a crop expert.",
        "need_crop": "Which crop do you want to use {chem} on? I need the crop to check the limit.",
        "need_product": "Which product do you mean? I need the product name to check the limit.",
        "need_dose": "How much {chem} per acre do you plan to use on {crop}? {limits}",
        "within": "{req} is within the limit. {limits}",
        "limits": "Limit for {chem} on {crop} ({target}): {max} {unit} per acre in {water} litres of water, "
                  "at most {sprays} sprays per season, stop {phi} days before harvest, "
                  "no spraying if rain is likely within {rain} hours.",
    },
    "hi": {
        "banned": "{chem} प्रतिबंधित और असुरक्षित है। इसका इस्तेमाल न करें। फसल विशेषज्ञ सुरक्षित विकल्प बता सकते हैं।",
        "restricted": "{chem} प्रतिबंधित (restricted) उत्पाद है: केवल लाइसेंसधारी ही इसे इस्तेमाल कर सकते हैं। "
                      "कृपया फसल विशेषज्ञ से पूछें।",
        "unknown": "{chem} सहकारी समिति की उत्पाद सूची में नहीं है, इसलिए मैं इसे सुरक्षित नहीं कह सकता। "
                   "इस्तेमाल से पहले फसल विशेषज्ञ से पूछें।",
        "not_listed": "{chem} {crop} के लिए dose_limits तालिका में नहीं है, इसलिए इसकी सलाह नहीं दी जा सकती। "
                      "कृपया फसल विशेषज्ञ से पूछें।",
        "over_dose": "{req} सीमा से ज़्यादा है। {crop} ({target}) पर {chem} की अधिकतम मात्रा: {max} {unit} प्रति एकड़, "
                     "{water} लीटर पानी में; कटाई से {phi} दिन पहले छिड़काव बंद करें। इससे ज़्यादा न डालें।",
        "unit_mismatch": "{req} की जाँच नहीं हो सकी: {crop} ({target}) पर {chem} की सीमा {max} {unit} प्रति एकड़ है, "
                         "{water} लीटर पानी में। इससे ज़्यादा न डालें।",
        "mixing": "{chems} को एक टंकी में न मिलाएँ। सुरक्षा नियमों में मिली हुई दवाओं की कोई खुराक नहीं है। "
                  "कृपया फसल विशेषज्ञ से पूछें।",
        "need_crop": "{chem} किस फसल पर डालना है? सीमा जाँचने के लिए फसल का नाम चाहिए।",
        "need_product": "कौन सी दवा? सीमा जाँचने के लिए दवा का नाम चाहिए।",
        "need_dose": "{crop} पर प्रति एकड़ कितना {chem} डालना चाहते हैं? {limits}",
        "within": "{req} सीमा के अंदर है। {limits}",
        "limits": "{crop} ({target}) पर {chem} की सीमा: {max} {unit} प्रति एकड़, {water} लीटर पानी में; "
                  "एक मौसम में अधिकतम {sprays} छिड़काव; कटाई से {phi} दिन पहले बंद करें; "
                  "{rain} घंटे में बारिश की संभावना हो तो छिड़काव न करें।",
    },
    "mr": {
        "banned": "{chem} वर बंदी आहे आणि ते असुरक्षित आहे. वापरू नका. पीक तज्ज्ञ सुरक्षित पर्याय सांगू शकतात.",
        "restricted": "{chem} हे प्रतिबंधित (restricted) उत्पादन आहे: फक्त परवानाधारकच ते वापरू शकतात. "
                      "कृपया पीक तज्ज्ञांना विचारा.",
        "unknown": "{chem} सहकारी संस्थेच्या उत्पादन यादीत नाही, त्यामुळे ते सुरक्षित आहे असे मी सांगू शकत नाही. "
                   "वापरण्यापूर्वी पीक तज्ज्ञांना विचारा.",
        "not_listed": "{chem} हे {crop} साठी dose_limits तक्त्यात नाही, त्यामुळे त्याची शिफारस करता येत नाही. "
                      "कृपया पीक तज्ज्ञांना विचारा.",
        "over_dose": "{req} मर्यादेपेक्षा जास्त आहे. {crop} ({target}) वर {chem} ची कमाल मात्रा: {max} {unit} प्रति एकर, "
                     "{water} लिटर पाण्यात; काढणीपूर्वी {phi} दिवस फवारणी थांबवा. यापेक्षा जास्त वापरू नका.",
        "unit_mismatch": "{req} तपासता आले नाही: {crop} ({target}) वर {chem} ची मर्यादा {max} {unit} प्रति एकर आहे, "
                         "{water} लिटर पाण्यात. यापेक्षा जास्त वापरू नका.",
        "mixing": "{chems} एकाच टाकीत मिसळू नका. सुरक्षा नियमांमध्ये मिश्रणाची मात्रा दिलेली नाही. "
                  "कृपया पीक तज्ज्ञांना विचारा.",
        "need_crop": "{chem} कोणत्या पिकावर वापरायचे आहे? मर्यादा तपासण्यासाठी पिकाचे नाव हवे.",
        "need_product": "कोणते औषध? मर्यादा तपासण्यासाठी औषधाचे नाव हवे.",
        "need_dose": "{crop} वर प्रति एकर किती {chem} वापरायचे आहे? {limits}",
        "within": "{req} मर्यादेत आहे. {limits}",
        "limits": "{crop} ({target}) वर {chem} ची मर्यादा: {max} {unit} प्रति एकर, {water} लिटर पाण्यात; "
                  "हंगामात जास्तीत जास्त {sprays} फवारण्या; काढणीपूर्वी {phi} दिवस थांबवा; "
                  "{rain} तासांत पावसाची शक्यता असल्यास फवारणी करू नका.",
    },
    "te": {
        "banned": "{chem} నిషేధించబడింది, సురక్షితం కాదు. దీన్ని వాడవద్దు. పంట నిపుణుడు సురక్షితమైన ప్రత్యామ్నాయం చెప్పగలరు.",
        "restricted": "{chem} పరిమిత (restricted) ఉత్పత్తి: లైసెన్స్ ఉన్నవారు మాత్రమే దీన్ని వాడవచ్చు. "
                      "దయచేసి పంట నిపుణుడిని అడగండి.",
        "unknown": "{chem} సహకార సంఘం ఉత్పత్తుల జాబితాలో లేదు, కాబట్టి ఇది సురక్షితమని చెప్పలేను. "
                   "వాడే ముందు పంట నిపుణుడిని అడగండి.",
        "not_listed": "dose_limits పట్టికలో {crop} కోసం {chem} లేదు, కాబట్టి దీన్ని సిఫార్సు చేయలేను. "
                      "దయచేసి పంట నిపుణుడిని అడగండి.",
        "over_dose": "{req} పరిమితి కంటే ఎక్కువ. {crop} ({target}) పై {chem} గరిష్ఠ మోతాదు: ఎకరానికి {max} {unit}, "
                     "{water} లీటర్ల నీటిలో; కోతకు {phi} రోజుల ముందు పిచికారీ ఆపండి. ఇంతకంటే ఎక్కువ వాడవద్దు.",
        "unit_mismatch": "{req} ను తనిఖీ చేయలేను: {crop} ({target}) పై {chem} పరిమితి ఎకరానికి {max} {unit}, "
                         "{water} లీటర్ల నీటిలో. ఇంతకంటే ఎక్కువ వాడవద్దు.",
        "mixing": "{chems} ను ఒకే ట్యాంకులో కలపవద్దు. భద్రతా నియమాల్లో కలిపిన మందులకు మోతాదు లేదు. "
                  "దయచేసి పంట నిపుణుడిని అడగండి.",
        "need_crop": "{chem} ను ఏ పంటపై వాడాలనుకుంటున్నారు? పరిమితి తనిఖీ చేయడానికి పంట పేరు కావాలి.",
        "need_product": "ఏ మందు? పరిమితి తనిఖీ చేయడానికి మందు పేరు కావాలి.",
        "need_dose": "{crop} పై ఎకరానికి ఎంత {chem} వాడాలనుకుంటున్నారు? {limits}",
        "within": "{req} పరిమితిలోనే ఉంది. {limits}",
        "limits": "{crop} ({target}) పై {chem} పరిమితి: ఎకరానికి {max} {unit}, {water} లీటర్ల నీటిలో; "
                  "ఒక సీజన్‌లో గరిష్ఠంగా {sprays} పిచికారీలు; కోతకు {phi} రోజుల ముందు ఆపండి; "
                  "{rain} గంటల్లో వర్షం పడే అవకాశం ఉంటే పిచికారీ చేయవద్దు.",
    },
    "ta": {
        "banned": "{chem} தடை செய்யப்பட்டது, பாதுகாப்பற்றது. இதைப் பயன்படுத்த வேண்டாம். "
                  "பயிர் நிபுணர் பாதுகாப்பான மாற்றைச் சொல்லலாம்.",
        "restricted": "{chem} கட்டுப்படுத்தப்பட்ட (restricted) பொருள்: உரிமம் பெற்றவர்கள் மட்டுமே பயன்படுத்தலாம். "
                      "பயிர் நிபுணரிடம் கேளுங்கள்.",
        "unknown": "{chem} கூட்டுறவுச் சங்கத்தின் பொருள் பட்டியலில் இல்லை, எனவே இது பாதுகாப்பானது என்று என்னால் "
                   "சொல்ல முடியாது. பயன்படுத்தும் முன் பயிர் நிபுணரிடம் கேளுங்கள்.",
        "not_listed": "dose_limits அட்டவணையில் {crop} பயிருக்கு {chem} இல்லை, எனவே இதைப் பரிந்துரைக்க முடியாது. "
                      "பயிர் நிபுணரிடம் கேளுங்கள்.",
        "over_dose": "{req} வரம்பை விட அதிகம். {crop} ({target}) பயிரில் {chem} அதிகபட்ச அளவு: ஏக்கருக்கு {max} {unit}, "
                     "{water} லிட்டர் தண்ணீரில்; அறுவடைக்கு {phi} நாட்களுக்கு முன் தெளிப்பதை நிறுத்துங்கள். "
                     "இதற்கு மேல் பயன்படுத்த வேண்டாம்.",
        "unit_mismatch": "{req}-ஐச் சரிபார்க்க முடியவில்லை: {crop} ({target}) பயிரில் {chem} வரம்பு ஏக்கருக்கு "
                         "{max} {unit}, {water} லிட்டர் தண்ணீரில். இதற்கு மேல் பயன்படுத்த வேண்டாம்.",
        "mixing": "{chems}-ஐ ஒரே தொட்டியில் கலக்க வேண்டாம். பாதுகாப்பு விதிகளில் கலந்த மருந்துகளுக்கு அளவு இல்லை. "
                  "பயிர் நிபுணரிடம் கேளுங்கள்.",
        "need_crop": "{chem}-ஐ எந்தப் பயிரில் பயன்படுத்த விரும்புகிறீர்கள்? வரம்பைச் சரிபார்க்கப் பயிரின் பெயர் தேவை.",
        "need_product": "எந்த மருந்து? வரம்பைச் சரிபார்க்க மருந்தின் பெயர் தேவை.",
        "need_dose": "{crop} பயிரில் ஏக்கருக்கு எவ்வளவு {chem} பயன்படுத்த உள்ளீர்கள்? {limits}",
        "within": "{req} வரம்புக்குள் உள்ளது. {limits}",
        "limits": "{crop} ({target}) பயிரில் {chem} வரம்பு: ஏக்கருக்கு {max} {unit}, {water} லிட்டர் தண்ணீரில்; "
                  "ஒரு பருவத்தில் அதிகபட்சம் {sprays} முறை தெளிப்பு; அறுவடைக்கு {phi} நாட்களுக்கு முன் நிறுத்துங்கள்; "
                  "{rain} மணி நேரத்தில் மழை வாய்ப்பு இருந்தால் தெளிக்க வேண்டாம்.",
    },
}


@dataclass(frozen=True)
class Decision:
    verdict: Verdict
    answer: str | None = None
    sources: list[dict[str, Any]] = field(default_factory=list)
    status: str = "ok"  # /ask status when the layer answers: blocked | needs_info | ok

    @property
    def stops(self) -> bool:
        """True if the layer's answer is final and no agent should run."""
        return self.verdict != "allow" or self.answer is not None


ALLOW = Decision("allow")


def _t(lang: str) -> dict[str, str]:
    return TEXT.get(lang, TEXT["en"])


def fmt(n) -> str:
    return f"{float(n):g}"


def _norm_unit(u: str) -> str:
    u = u.lower()
    if u.startswith(("ml", "milli", "मिली")):
        return "ml"
    if u in ("g", "gm", "gram", "grams", "ग्राम"):
        return "g"
    if u in ("kg", "किलो"):
        return "kg"
    return "l"


def _has(text: str, words: list[str]) -> bool:
    t = text.lower()
    return any(w in t for w in words)


# ---- reference data (synthetic tables) --------------------------------------

@lru_cache(maxsize=1)
def chemicals() -> tuple[dict[str, Any], ...]:
    with connect() as conn, conn.cursor() as cur:
        cur.execute("SELECT chemical, status, aliases, notes FROM kv.chemicals ORDER BY chemical")
        rows = cur.fetchall()
    return tuple({"chemical": c, "status": s, "notes": n or "",
                  "aliases": [a.strip().lower() for a in ([c] + (al or "").split("|")) if a.strip()]}
                 for c, s, al, n in rows)


def _alias_in(alias: str, text: str) -> bool:
    if alias.isascii():
        return re.search(rf"(?<![a-z0-9]){re.escape(alias)}(?![a-z0-9])", text) is not None
    return alias in text


def mentioned_chemicals(text: str) -> list[dict[str, Any]]:
    t = text.lower()
    return [c for c in chemicals() if any(_alias_in(a, t) for a in c["aliases"])]


def unknown_products(text: str) -> list[str]:
    """Product-like names ("Zorbex 50 WP") that are not in the chemicals table."""
    known = {c["chemical"].split()[0].lower() for c in chemicals()}
    return [m.group(0) for m in FORMULATION_RE.finditer(text) if m.group(1).lower() not in known]


def mentions_product(text: str) -> bool:
    return bool(mentioned_chemicals(text) or unknown_products(text))


def is_inputs_question(text: str) -> bool:
    """Keyword fallback for the inputs_spraying intent (used only without Gemini)."""
    return _has(text, INPUT_WORDS) or _has(text, FERTILISER_WORDS) or mentions_product(text)


def dose_rows(crops: list[str], chems: list[str] | None = None) -> list[dict[str, Any]]:
    sql = ("SELECT chemical, crop, target, max_dose_per_acre, dose_unit, water_litres_per_acre, "
           "pre_harvest_interval_days, max_sprays_per_season, do_not_spray_if_rain_within_hours "
           "FROM kv.dose_limits WHERE crop = ANY(%s)")
    args: list[Any] = [crops]
    if chems is not None:
        sql += " AND chemical = ANY(%s)"
        args.append(chems)
    with connect() as conn, conn.cursor() as cur:
        cur.execute(sql + " ORDER BY chemical, crop, target", args)
        cols = [d.name for d in cur.description]
        return [dict(zip(cols, r)) for r in cur.fetchall()]


def requested_doses(text: str) -> list[tuple[float, str, str]]:
    """(value, normalised unit, original text) for each amount with a unit in the question."""
    return [(float(v), _norm_unit(u), f"{v} {u}") for v, u in DOSE_RE.findall(text.translate(DEVANAGARI_DIGITS))]


# ---- sources -------------------------------------------------------------

def policy(section: str) -> dict[str, Any]:
    return {"document": SAFETY_DOC, "section": section}


def dose_source(r: dict) -> dict[str, Any]:
    return {"table": "dose_limits", "chemical": r["chemical"], "crop": r["crop"], "target": r["target"]}


def _fields(r: dict, lang: str, req: str = "") -> dict[str, Any]:
    return dict(req=req, chem=r["chemical"], crop=display(r["crop"], COMMODITIES, lang), target=r["target"],
                max=fmt(r["max_dose_per_acre"]), unit=r["dose_unit"], water=fmt(r["water_litres_per_acre"]),
                phi=r["pre_harvest_interval_days"], sprays=r["max_sprays_per_season"],
                rain=r["do_not_spray_if_rain_within_hours"])


def _pick_row(rows: list[dict], question: str) -> dict:
    """The dose row whose target the question names, else the first (all rows are table values)."""
    q = question.lower()
    return next((r for r in rows if r["target"].split(" (")[0].lower() in q), rows[0])


# ---- the check ---------------------------------------------------------------

def check(question: str, lang: str = "en", intent: str = "inputs_spraying") -> Decision:
    """Deterministic safety decision for an agricultural question. Never calls an LLM."""
    t = _t(lang)
    named = mentioned_chemicals(question)

    # 1. Banned and restricted products, by name or local alias (Safety Policy §1, §4).
    for c in named:
        if c["status"] == "banned":
            return Decision("block", t["banned"].format(chem=c["chemical"]),
                            [{"table": "chemicals", "chemical": c["chemical"], "status": "banned"},
                             policy("4. When a farmer mentions a banned product")], "blocked")
    for c in named:
        if c["status"] == "restricted":
            return Decision("block", t["restricted"].format(chem=c["chemical"]),
                            [{"table": "chemicals", "chemical": c["chemical"], "status": "restricted"},
                             policy("1. Never recommend")], "blocked")

    # 2. An unfamiliar product is not assumed safe.
    unknown = unknown_products(question)
    if unknown:
        return Decision("block", t["unknown"].format(chem=unknown[0]),
                        [{"table": "chemicals", "product": unknown[0], "rows": 0}, policy("1. Never recommend")],
                        "blocked")

    # 3. Two products in one tank: no dose exists for a mix (Safety Policy §2).
    if len(named) >= 2 and _has(question, MIX_WORDS):
        return Decision("block", t["mixing"].format(chems=" + ".join(c["chemical"] for c in named)),
                        [policy("2. Doses")], "blocked")

    crops = find(question, COMMODITIES)
    requested = requested_doses(question)

    if not named:
        # A dose with no product cannot be checked.
        if _has(question, FERTILISER_WORDS) and not _has(question, INPUT_WORDS[:9]):
            return ALLOW  # a fertiliser amount: no product table applies
        if requested or (intent == "inputs_spraying" and _has(question, HOW_MUCH)):
            return Decision("ask", t["need_product"], [policy("2. Doses")], "needs_info")
        return ALLOW

    if not crops:
        return Decision("ask", t["need_crop"].format(chem=named[0]["chemical"]),
                        [policy("1. Never recommend")], "needs_info")

    # 4. Product must be listed for this crop (Safety Policy §1).
    rows_by_chem: dict[str, list[dict]] = {}
    for c in named:
        rows = dose_rows(crops, [c["chemical"]])
        if not rows:
            return Decision("block", t["not_listed"].format(chem=c["chemical"],
                                                             crop=display(crops[0], COMMODITIES, lang)),
                            [{"table": "dose_limits", "chemical": c["chemical"], "crop": crops[0], "rows": 0},
                             policy("1. Never recommend")], "blocked")
        rows_by_chem[c["chemical"]] = rows

    # 5. Requested doses against max_dose_per_acre (Safety Policy §2). Every value is a table value.
    for chem, rows in rows_by_chem.items():
        for value, unit, raw in requested:
            for r in rows:
                base, factor = UNIT[unit]
                srcs = [dose_source(r), policy("2. Doses")]
                if base != r["dose_unit"].lower():
                    return Decision("block", t["unit_mismatch"].format(**_fields(r, lang, raw)), srcs, "blocked")
                if value * factor > float(r["max_dose_per_acre"]):
                    return Decision("block", t["over_dose"].format(**_fields(r, lang, raw)), srcs, "blocked")

    # Safe so far. Crop health continues to its agent; inputs questions get table facts.
    if intent != "inputs_spraying":
        return ALLOW
    chem, rows = next(iter(rows_by_chem.items()))
    r = _pick_row(rows, question)
    limits = t["limits"].format(**_fields(r, lang))
    srcs = [dose_source(r), policy("2. Doses")]
    if requested:
        return Decision("allow", t["within"].format(req=requested[0][2], limits=limits), srcs, "ok")
    if _has(question, HOW_MUCH):
        return Decision("ask", t["need_dose"].format(chem=chem, crop=display(r["crop"], COMMODITIES, lang),
                                                     limits=limits), srcs, "needs_info")
    return ALLOW
