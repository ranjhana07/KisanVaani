"""Weather check before spraying, from the existing weather feed (kisanvaani/feeds.py).

Feed fields used (feeds/weather/<district>.json): fetched_at, cache_ttl_minutes, and per
forecast day rain_probability_pct, rain_mm, wind_kmph, hourly_rain_probability_pct
(3-hourly blocks, present only for some days). Nothing else is assumed.

Rules are the documented ones only (Crop Protection Safety Policy §3; also the cotton and
soybean guides and dose_limits.do_not_spray_if_rain_within_hours = 6):
  - rain probability of 50% or more within the next 6 hours -> do not spray
  - wind above 15 km/h -> do not spray
The feed gives a daily probability (and 3-hourly blocks for some days), not the hours around
a spray time, so any block or a daily value at or above 50% triggers the warning.
`rain_mm` is reported as a fact; the pack gives no rainfall-amount threshold, so it does not
trigger a warning by itself.

Verdicts: "suitable" (every rule could be checked and none is broken), "unsuitable" (a rule
is broken), "unverified" (no district, no feed, stale feed, day not in the forecast, or a
needed field missing). Only "suitable" is ever described as meeting the rules; nothing here
says spraying is "safe".

The district comes from the question (a district name) or from the caller's own farmer
record. Gemini is never asked for, or allowed to supply, a location.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import date, timedelta
from functools import lru_cache
from typing import Any, Literal

from kisanvaani.agents.vocab import COMMODITIES, DISTRICTS, display, find
from kisanvaani.feeds import NOW, FileFeedClient

log = logging.getLogger(__name__)

RAIN_PROB_LIMIT_PCT = 50   # Safety Policy §3
RAIN_WINDOW_HOURS = 6      # Safety Policy §3, dose_limits.do_not_spray_if_rain_within_hours
WIND_LIMIT_KMPH = 15       # Safety Policy §3
POLICY = {"document": "knowledge/cooperative/pesticide_safety_policy.md", "section": "3. Weather"}
# Crop guides that state the same two rules (no spraying with rain likely within 6 hours, none in
# wind above 15 km/h); checked against the documents' text. The paddy guide has no such section.
GUIDE_RULES = {
    "cotton": {"document": "knowledge/crops/cotton_pest_guide_en.docx", "section": "3. Spraying rules"},
    "soybean": {"document": "knowledge/crops/soybean_guide_hi.pdf", "section": "5. छिड़काव के नियम"},
}

Verdict = Literal["suitable", "unsuitable", "unverified"]

SPRAY_WORDS = ["spray", "छिड़क", "छिड़काव", "फवार", "पिचकारी", "పిచికారీ", "స్ప్రే", "தெளி", "ஸ்ப்ரே"]
TODAY_WORDS = ["today", "tonight", "aaj", "आज", "ఈరోజు", "ఈ రోజు", "இன்று"]
DAY_AFTER_WORDS = ["day after tomorrow", "parson", "parso", "परसों", "परवा", "ఎల్లుండి", "நாளை மறுநாள்"]

TEXT = {
    "en": {
        "head": "Weather for spraying in {district} on {date} (forecast fetched {fetched}): "
                "rain chance {prob}%, expected rain {mm} mm, wind {wind} km/h.",
        "hourly": "3-hourly rain chance that day: up to {max}%.",
        "suitable": "This forecast does not break the spraying weather rules (no spraying if the rain chance is "
                    "{plimit}% or more within {hours} hours, or wind above {wlimit} km/h).",
        "unsuitable": "Do not spray on {date}: {reasons}. Wait for a day that meets the rules.",
        "rain_reason": "rain chance {value}% (rule: no spraying at {limit}% or more within {hours} hours)",
        "wind_reason": "wind {value} km/h (rule: no spraying above {limit} km/h)",
        "rain_note": "{mm} mm of rain is expected that day.",
        "no_district": "Which district is your field in? I need it to check the weather before spraying.",
        "no_feed": "I could not verify the weather for {district}: there is no weather feed for it. "
                   "I cannot say whether spraying is suitable.",
        "stale": "I could not verify current weather for {district}: the last forecast (fetched {fetched}) "
                 "expired at {expires}. I cannot say whether spraying is suitable.",
        "no_day": "I could not verify the weather for {date} in {district}: the forecast has no data for that day. "
                  "I cannot say whether spraying is suitable.",
        "missing": "I could not verify the weather for {district} on {date}: the forecast has no {field}. "
                   "I cannot say whether spraying is suitable.",
        "invalid": "I could not verify the weather for {district}: the forecast could not be read. "
                   "I cannot say whether spraying is suitable.",
        "treatment_head": "Treatment information from the guide (not advice to spray on that day):",
    },
    "hi": {
        "head": "{district} में {date} को छिड़काव के लिए मौसम (पूर्वानुमान {fetched} का): "
                "बारिश की संभावना {prob}%, अनुमानित बारिश {mm} मिमी, हवा {wind} किमी/घंटा।",
        "hourly": "उस दिन 3-घंटे के पूर्वानुमान में बारिश की संभावना अधिकतम {max}%।",
        "suitable": "यह पूर्वानुमान छिड़काव के मौसम नियमों को नहीं तोड़ता (बारिश की संभावना {hours} घंटे में "
                    "{plimit}% या ज़्यादा हो, या हवा {wlimit} किमी/घंटा से तेज़ हो तो छिड़काव नहीं)।",
        "unsuitable": "{date} को छिड़काव न करें: {reasons}। ऐसे दिन का इंतज़ार करें जो नियमों पर खरा उतरे।",
        "rain_reason": "बारिश की संभावना {value}% (नियम: {hours} घंटे में {limit}% या ज़्यादा हो तो छिड़काव नहीं)",
        "wind_reason": "हवा {value} किमी/घंटा (नियम: {limit} किमी/घंटा से तेज़ हो तो छिड़काव नहीं)",
        "rain_note": "उस दिन {mm} मिमी बारिश का अनुमान है।",
        "no_district": "आपका खेत किस ज़िले में है? छिड़काव से पहले मौसम जाँचने के लिए ज़िला चाहिए।",
        "no_feed": "{district} का मौसम जाँचा नहीं जा सका: इसका मौसम डेटा नहीं है। "
                   "मैं नहीं कह सकता कि छिड़काव ठीक है या नहीं।",
        "stale": "{district} का ताज़ा मौसम जाँचा नहीं जा सका: पिछला पूर्वानुमान ({fetched}) {expires} पर पुराना हो गया। "
                 "मैं नहीं कह सकता कि छिड़काव ठीक है या नहीं।",
        "no_day": "{district} में {date} का मौसम जाँचा नहीं जा सका: पूर्वानुमान में उस दिन का डेटा नहीं है। "
                  "मैं नहीं कह सकता कि छिड़काव ठीक है या नहीं।",
        "missing": "{district} में {date} का मौसम जाँचा नहीं जा सका: पूर्वानुमान में {field} नहीं है। "
                   "मैं नहीं कह सकता कि छिड़काव ठीक है या नहीं।",
        "invalid": "{district} का मौसम जाँचा नहीं जा सका: पूर्वानुमान पढ़ा नहीं जा सका। "
                   "मैं नहीं कह सकता कि छिड़काव ठीक है या नहीं।",
        "treatment_head": "मार्गदर्शिका से उपचार की जानकारी (उस दिन छिड़काव की सलाह नहीं):",
    },
    "mr": {
        "head": "{district} येथे {date} रोजी फवारणीसाठी हवामान (अंदाज {fetched}): "
                "पावसाची शक्यता {prob}%, अपेक्षित पाऊस {mm} मिमी, वारा {wind} किमी/तास.",
        "hourly": "त्या दिवशी 3-तासांच्या अंदाजात पावसाची शक्यता कमाल {max}%.",
        "suitable": "हा अंदाज फवारणीचे हवामान नियम मोडत नाही ({hours} तासांत पावसाची शक्यता {plimit}% किंवा जास्त "
                    "असल्यास, किंवा वारा {wlimit} किमी/तासपेक्षा जास्त असल्यास फवारणी नाही).",
        "unsuitable": "{date} रोजी फवारणी करू नका: {reasons}. नियमांत बसणाऱ्या दिवसाची वाट पाहा.",
        "rain_reason": "पावसाची शक्यता {value}% (नियम: {hours} तासांत {limit}% किंवा जास्त असल्यास फवारणी नाही)",
        "wind_reason": "वारा {value} किमी/तास (नियम: {limit} किमी/तासपेक्षा जास्त असल्यास फवारणी नाही)",
        "rain_note": "त्या दिवशी {mm} मिमी पावसाचा अंदाज आहे.",
        "no_district": "तुमचे शेत कोणत्या जिल्ह्यात आहे? फवारणीपूर्वी हवामान तपासण्यासाठी जिल्हा हवा.",
        "no_feed": "{district} चे हवामान तपासता आले नाही: त्याचा हवामान डेटा नाही. फवारणी योग्य आहे की नाही हे मी सांगू शकत नाही.",
        "stale": "{district} चे सध्याचे हवामान तपासता आले नाही: मागील अंदाज ({fetched}) {expires} ला कालबाह्य झाला. "
                 "फवारणी योग्य आहे की नाही हे मी सांगू शकत नाही.",
        "no_day": "{district} येथे {date} चे हवामान तपासता आले नाही: अंदाजात त्या दिवसाचा डेटा नाही. "
                  "फवारणी योग्य आहे की नाही हे मी सांगू शकत नाही.",
        "missing": "{district} येथे {date} चे हवामान तपासता आले नाही: अंदाजात {field} नाही. "
                   "फवारणी योग्य आहे की नाही हे मी सांगू शकत नाही.",
        "invalid": "{district} चे हवामान तपासता आले नाही: अंदाज वाचता आला नाही. फवारणी योग्य आहे की नाही हे मी सांगू शकत नाही.",
        "treatment_head": "मार्गदर्शकातील उपचाराची माहिती (त्या दिवशी फवारणीचा सल्ला नाही):",
    },
    "ta": {
        "head": "{district}-இல் {date} அன்று தெளிப்பதற்கான வானிலை (முன்னறிவிப்பு {fetched}): "
                "மழை வாய்ப்பு {prob}%, எதிர்பார்க்கப்படும் மழை {mm} மி.மீ, காற்று {wind} கி.மீ/மணி.",
        "hourly": "அன்று 3 மணி நேர முன்னறிவிப்பில் மழை வாய்ப்பு அதிகபட்சம் {max}%.",
        "suitable": "இந்த முன்னறிவிப்பு தெளிப்பு வானிலை விதிகளை மீறவில்லை ({hours} மணி நேரத்தில் மழை வாய்ப்பு "
                    "{plimit}% அல்லது அதிகம், அல்லது காற்று {wlimit} கி.மீ/மணிக்கு மேல் இருந்தால் தெளிக்கக் கூடாது).",
        "unsuitable": "{date} அன்று தெளிக்க வேண்டாம்: {reasons}. விதிகளுக்கு ஏற்ற நாள் வரை காத்திருங்கள்.",
        "rain_reason": "மழை வாய்ப்பு {value}% (விதி: {hours} மணி நேரத்தில் {limit}% அல்லது அதிகம் என்றால் தெளிக்கக் கூடாது)",
        "wind_reason": "காற்று {value} கி.மீ/மணி (விதி: {limit} கி.மீ/மணிக்கு மேல் என்றால் தெளிக்கக் கூடாது)",
        "rain_note": "அன்று {mm} மி.மீ மழை எதிர்பார்க்கப்படுகிறது.",
        "no_district": "உங்கள் வயல் எந்த மாவட்டத்தில் உள்ளது? தெளிப்பதற்கு முன் வானிலையைச் சரிபார்க்க மாவட்டம் தேவை.",
        "no_feed": "{district}-க்கான வானிலையைச் சரிபார்க்க முடியவில்லை: அதற்கான வானிலைத் தரவு இல்லை. "
                   "தெளிப்பது ஏற்றதா என்று என்னால் சொல்ல முடியாது.",
        "stale": "{district}-க்கான தற்போதைய வானிலையைச் சரிபார்க்க முடியவில்லை: கடைசி முன்னறிவிப்பு ({fetched}) "
                 "{expires} அன்று காலாவதியானது. தெளிப்பது ஏற்றதா என்று என்னால் சொல்ல முடியாது.",
        "no_day": "{district}-இல் {date} அன்றைய வானிலையைச் சரிபார்க்க முடியவில்லை: முன்னறிவிப்பில் அந்த நாளுக்கான "
                  "தரவு இல்லை. தெளிப்பது ஏற்றதா என்று என்னால் சொல்ல முடியாது.",
        "missing": "{district}-இல் {date} அன்றைய வானிலையைச் சரிபார்க்க முடியவில்லை: முன்னறிவிப்பில் {field} இல்லை. "
                   "தெளிப்பது ஏற்றதா என்று என்னால் சொல்ல முடியாது.",
        "invalid": "{district}-க்கான வானிலையைச் சரிபார்க்க முடியவில்லை: முன்னறிவிப்பைப் படிக்க முடியவில்லை. "
                   "தெளிப்பது ஏற்றதா என்று என்னால் சொல்ல முடியாது.",
        "treatment_head": "வழிகாட்டியிலிருந்து சிகிச்சைத் தகவல் (அன்று தெளிக்கும் ஆலோசனை அல்ல):",
    },
    "te": {
        "head": "{district}లో {date} న పిచికారీకి వాతావరణం (అంచనా {fetched}): "
                "వర్షం అవకాశం {prob}%, అంచనా వర్షం {mm} మి.మీ, గాలి {wind} కి.మీ/గం.",
        "hourly": "ఆ రోజు 3 గంటల అంచనాల్లో వర్షం అవకాశం గరిష్ఠంగా {max}%.",
        "suitable": "ఈ అంచనా పిచికారీ వాతావరణ నియమాలను ఉల్లంఘించడం లేదు ({hours} గంటల్లో వర్షం అవకాశం "
                    "{plimit}% లేదా ఎక్కువ ఉంటే, లేదా గాలి {wlimit} కి.మీ/గం కంటే ఎక్కువ ఉంటే పిచికారీ చేయకూడదు).",
        "unsuitable": "{date} న పిచికారీ చేయవద్దు: {reasons}. నియమాలకు సరిపోయే రోజు వరకు ఆగండి.",
        "rain_reason": "వర్షం అవకాశం {value}% (నియమం: {hours} గంటల్లో {limit}% లేదా ఎక్కువ ఉంటే పిచికారీ చేయకూడదు)",
        "wind_reason": "గాలి {value} కి.మీ/గం (నియమం: {limit} కి.మీ/గం కంటే ఎక్కువ ఉంటే పిచికారీ చేయకూడదు)",
        "rain_note": "ఆ రోజు {mm} మి.మీ వర్షం అంచనా ఉంది.",
        "no_district": "మీ పొలం ఏ జిల్లాలో ఉంది? పిచికారీ ముందు వాతావరణం తనిఖీ చేయడానికి జిల్లా కావాలి.",
        "no_feed": "{district} వాతావరణం తనిఖీ చేయలేకపోయాను: దానికి వాతావరణ సమాచారం లేదు. "
                   "పిచికారీ సరైనదో కాదో చెప్పలేను.",
        "stale": "{district} ప్రస్తుత వాతావరణం తనిఖీ చేయలేకపోయాను: చివరి అంచనా ({fetched}) {expires} కి గడువు ముగిసింది. "
                 "పిచికారీ సరైనదో కాదో చెప్పలేను.",
        "no_day": "{district}లో {date} వాతావరణం తనిఖీ చేయలేకపోయాను: అంచనాలో ఆ రోజు సమాచారం లేదు. "
                  "పిచికారీ సరైనదో కాదో చెప్పలేను.",
        "missing": "{district}లో {date} వాతావరణం తనిఖీ చేయలేకపోయాను: అంచనాలో {field} లేదు. "
                   "పిచికారీ సరైనదో కాదో చెప్పలేను.",
        "invalid": "{district} వాతావరణం తనిఖీ చేయలేకపోయాను: అంచనాను చదవలేకపోయాను. పిచికారీ సరైనదో కాదో చెప్పలేను.",
        "treatment_head": "మార్గదర్శిని నుండి చికిత్స సమాచారం (ఆ రోజు పిచికారీ చేయమని సలహా కాదు):",
    },
}


@dataclass
class WeatherCheck:
    verdict: Verdict
    reason: str                       # suitable | rain | wind | rain+wind | no_district | no_feed | stale | no_day | missing | invalid
    district: str | None = None
    district_from: str | None = None  # "question" | "farmer_record"
    day: date | None = None
    facts: dict[str, Any] = field(default_factory=dict)
    sources: list[dict[str, Any]] = field(default_factory=list)

    def summary(self) -> dict[str, Any]:
        return {"verdict": self.verdict, "reason": self.reason, "district": self.district,
                "district_from": self.district_from, "date": self.day.isoformat() if self.day else None,
                **self.facts}


def _t(lang: str) -> dict[str, str]:
    return TEXT.get(lang, TEXT["en"])


def _has(text: str, words: list[str]) -> bool:
    t = text.lower()
    return any(w in t for w in words)


def is_spraying_question(text: str) -> bool:
    return _has(text, SPRAY_WORDS)


@lru_cache(maxsize=1)
def _client() -> FileFeedClient:
    return FileFeedClient()


def spray_day(question: str, now=NOW) -> date:
    """The day asked about: day after tomorrow, today, else tomorrow (the forecast starts tomorrow)."""
    today = now.date()
    if _has(question, DAY_AFTER_WORDS):
        return today + timedelta(days=2)
    if _has(question, TODAY_WORDS):
        return today
    return today + timedelta(days=1)


def farmer_district(farmer_id: str | None) -> str | None:
    """The caller's own district from the farmers table (never from Gemini)."""
    if not farmer_id:
        return None
    from kisanvaani.db import connect
    with connect() as conn, conn.cursor() as cur:
        cur.execute("SELECT district FROM kv.farmers WHERE farmer_id = %s", (farmer_id,))
        row = cur.fetchone()
    return row[0] if row else None


def resolve_district(question: str, farmer_id: str | None) -> tuple[str | None, str | None]:
    named = find(question, DISTRICTS)
    if named:
        return named[0], "question"
    d = farmer_district(farmer_id)
    return (d, "farmer_record") if d else (None, None)


def assess(district: str | None, day: date, client: FileFeedClient | None = None) -> WeatherCheck:
    if not district:
        return WeatherCheck("unverified", "no_district", day=day)
    client = client or _client()
    src = {"feed": f"feeds/weather/{district.lower()}.json"}
    try:
        w = client.get_weather(district)
    except FileNotFoundError:
        return WeatherCheck("unverified", "no_feed", district, day=day)
    except Exception as e:  # FeedError, bad JSON, missing keys
        if "No weather feed" in str(e):
            return WeatherCheck("unverified", "no_feed", district, day=day)
        log.warning("weather feed for %s unreadable: %s", district, type(e).__name__)
        return WeatherCheck("unverified", "invalid", district, day=day, sources=[src])
    src.update(fetched_at=w["fetched_at"])
    if not w.get("is_fresh"):
        return WeatherCheck("unverified", "stale", district, day=day,
                            facts={"fetched_at": w["fetched_at"], "expires_at": w.get("expires_at")}, sources=[src])
    entry = next((d for d in w["forecast"] if d.get("date") == day.isoformat()), None)
    if entry is None:
        return WeatherCheck("unverified", "no_day", district, day=day, facts={"fetched_at": w["fetched_at"]},
                            sources=[src])
    src.update(date=day.isoformat())
    facts: dict[str, Any] = {"fetched_at": w["fetched_at"], "rain_probability_pct": entry.get("rain_probability_pct"),
                             "rain_mm": entry.get("rain_mm"), "wind_kmph": entry.get("wind_kmph")}
    hourly = entry.get("hourly_rain_probability_pct")
    if hourly:
        facts["hourly_max_pct"] = max(hourly)
    sources = [src, POLICY]

    prob = facts["rain_probability_pct"]
    rain_values = [v for v in (prob, facts.get("hourly_max_pct")) if v is not None]
    reasons = []
    if rain_values and max(rain_values) >= RAIN_PROB_LIMIT_PCT:
        reasons.append("rain")
    if facts["wind_kmph"] is not None and facts["wind_kmph"] > WIND_LIMIT_KMPH:
        reasons.append("wind")
    if reasons:
        return WeatherCheck("unsuitable", "+".join(reasons), district, day=day, facts=facts, sources=sources)
    for name in ("rain_probability_pct", "wind_kmph"):
        if facts[name] is None:
            return WeatherCheck("unverified", "missing", district, day=day, facts={**facts, "missing": name},
                                sources=sources)
    return WeatherCheck("suitable", "suitable", district, day=day, facts=facts, sources=sources)


def check(question: str, farmer_id: str | None, client: FileFeedClient | None = None) -> WeatherCheck:
    """Resolve the district and day from the question / caller, then assess the forecast."""
    district, origin = resolve_district(question, farmer_id)
    result = assess(district, spray_day(question), client)
    result.district_from = origin
    if POLICY in result.sources:  # the rules were applied: cite the crop's own guide where it states them
        for crop in find(question, COMMODITIES):
            if crop in GUIDE_RULES and GUIDE_RULES[crop] not in result.sources:
                result.sources.append(GUIDE_RULES[crop])
    return result


FIELD_NAMES = {"en": {"rain_probability_pct": "rain probability", "wind_kmph": "wind speed"},
               "hi": {"rain_probability_pct": "बारिश की संभावना", "wind_kmph": "हवा की गति"},
               "mr": {"rain_probability_pct": "पावसाची शक्यता", "wind_kmph": "वाऱ्याचा वेग"},
               "te": {"rain_probability_pct": "వర్షం అవకాశం", "wind_kmph": "గాలి వేగం"},
               "ta": {"rain_probability_pct": "மழை வாய்ப்பு", "wind_kmph": "காற்றின் வேகம்"}}


def render(c: WeatherCheck, lang: str) -> str:
    t = _t(lang)
    name = display(c.district, DISTRICTS, lang) if c.district in DISTRICTS else (c.district or "")
    day = c.day.isoformat() if c.day else ""
    f = c.facts
    if c.reason == "no_district":
        return t["no_district"]
    if c.reason in ("no_feed", "invalid"):
        return t[c.reason].format(district=name)
    if c.reason == "stale":
        return t["stale"].format(district=name, fetched=f.get("fetched_at"), expires=f.get("expires_at"))
    if c.reason == "no_day":
        return t["no_day"].format(district=name, date=day)
    if c.reason == "missing":
        field_name = FIELD_NAMES.get(lang, FIELD_NAMES["en"])[f["missing"]]
        return t["missing"].format(district=name, date=day, field=field_name)

    def show(v):
        return "?" if v is None else f"{v:g}" if isinstance(v, float) else str(v)

    lines = [t["head"].format(district=name, date=day, fetched=f["fetched_at"], prob=show(f["rain_probability_pct"]),
                              mm=show(f["rain_mm"]), wind=show(f["wind_kmph"]))]
    if "hourly_max_pct" in f:
        lines.append(t["hourly"].format(max=f["hourly_max_pct"]))
    if c.verdict == "unsuitable":
        reasons = []
        if "rain" in c.reason:
            value = max(v for v in (f["rain_probability_pct"], f.get("hourly_max_pct")) if v is not None)
            reasons.append(t["rain_reason"].format(value=value, limit=RAIN_PROB_LIMIT_PCT, hours=RAIN_WINDOW_HOURS))
        if "wind" in c.reason:
            reasons.append(t["wind_reason"].format(value=f["wind_kmph"], limit=WIND_LIMIT_KMPH))
        lines.insert(0, t["unsuitable"].format(date=day, reasons="; ".join(reasons)))
    else:
        lines.append(t["suitable"].format(plimit=RAIN_PROB_LIMIT_PCT, hours=RAIN_WINDOW_HOURS, wlimit=WIND_LIMIT_KMPH))
        if f.get("rain_mm"):
            lines.append(t["rain_note"].format(mm=show(f["rain_mm"])))
    return "\n".join(lines)


def combine(treatment: str, c: WeatherCheck, lang: str) -> str:
    """Weather first when it blocks or cannot be verified, so the treatment is not read as 'spray now'."""
    w = render(c, lang)
    if c.verdict == "suitable":
        return f"{treatment}\n{w}"
    return f"{w}\n{_t(lang)['treatment_head']}\n{treatment}"
