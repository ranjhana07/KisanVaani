"""Government Schemes Agent: scheme information, the caller's own estimate, and the caller's
own application status.

Data:
  - kv.schemes: which document is current for each scheme and which are superseded.
  - kv.subsidy_applications, kv.farmers: the caller's own rows only (farmer_id filter).
  - The scheme documents in the Chroma index. Current documents by default; a superseded
    circular (e.g. the 2025 drip circular) only when the question asks for the old one, and
    the answer then says it is superseded.

Three kinds of answer, kept apart so general information is never presented as the
farmer's own status:
  1. Application status (own rows): status, amount and note exactly as in the table.
  2. Own estimate for the drip scheme: rate and per-acre cap read deterministically from the
     current circular's "Subsidy rates" and "Area limit" sections, the farmer's category and
     land from their own record (or the acres they state), then rate x cap x acres. Always
     labelled an estimate, never a guarantee: eligibility and approval are decided on inspection.
  3. General information: drip rates from the same parsed sections; anything else (documents,
     eligibility, process) via the grounded document answer, with a quoted-excerpt fallback.
No farmer record is sent to Gemini.
"""
from __future__ import annotations

import logging
import re
from functools import lru_cache
from typing import Any

from kisanvaani import grounded
from kisanvaani.agents.common import LOGIN, UNKNOWN_FARMER, doc, farmer, has, pick, result, rs, table
from kisanvaani.config import get_settings
from kisanvaani.db import connect

log = logging.getLogger(__name__)

SCHEME_WORDS = {
    "SCH-DRIP": ["drip", "sprinkler", "ड्रिप", "ठिबक", "तुषार", "स्प्रिंकलर", "डिप", "డ్రిప్", "బిందు", "సూక్ష్మ",
                 "சொட்டு", "டிரிப்"],
    "SCH-INS": ["insurance", "pmfby", "bima", "बीमा", "विमा", "బీమా", "காப்பீ"],
    "SCH-KCC": ["kcc", "kisan credit", "केसीसी", "किसान क्रेडिट", "కిసాన్ క్రెడిట్", "கிசான் கடன் அட்டை"],
}
KEYWORDS = ["scheme", "subsidy", "yojana", "योजना", "सब्सिडी", "अनुदान", "అనుదానం", "సబ్సిడీ", "పథకం",
            "மானியம்", "திட்டம்"] + SCHEME_WORDS["SCH-DRIP"]
STATUS_WORDS = ["application", "applied", "status", "when will i get", "when will i receive", "आवेदन", "स्थिति",
                "अर्ज", "दरखास्त", "कब मिल", "कधी मिळ", "दरख्वास्त", "దరఖాస్తు", "స్థితి", "ఎప్పుడు వస్తుంది",
                "விண்ணப்ப", "எப்போது கிடைக்கும்"]
OWN_AMOUNT = ["can i get", "will i get for", "for my", "मुझे कितनी", "मुझे कितना", "मला किती", "माझ्या",
              "నాకు ఎంత", "எனக்கு எவ்வளவு"]
ACRE_RE = re.compile(r"(\d+(?:\.\d+)?)\s*(?:acres?|एकड़|एकड|एकर|ఎకరా|ఎకరాల|ஏக்கர்)", re.I)
OLD_WORDS = ["2025", "old circular", "previous circular", "earlier circular", "superseded", "पुराना", "पुराने",
             "पुरानी", "जुने", "जुन्या", "పాత", "பழைய"]
RATE_WORDS = ["how much", "kitni", "kitna", "कितनी", "कितना", "किती", "rate", "percent", "%", "ఎంత", "எவ்வளவு"]

TEXT: dict[str, dict[str, str]] = {
    "en": {
        "app": "Your application {id} for {scheme} (applied {date}, {area} acres): status {status}.",
        "app_amount": "Approved subsidy: {amount}.",
        "app_paid": "Paid on {date}.",
        "app_note": "Note from the record: {note}.",
        "no_app": "You have no scheme application on record.",
        "terms": "{title} (effective {eff}): small and marginal farmers (up to {small_limit} acres) get {small}% of the "
                 "unit cost; other farmers {other}%. The unit cost is capped at {cap} per acre, for up to {area} acres "
                 "per farmer.",
        "estimate": "Estimate under {title}: your record shows {land} acres, category {category}, so the rate is "
                    "{pct}% of the unit cost, capped at {cap} per acre. For {acres} acres: {pct}% x {cap} x {acres} = {total}.",
        "capped": "The subsidy covers at most {area} acres per farmer, so {acres} acres are counted.",
        "not_guaranteed": "This is the most the circular allows, not a guarantee: eligibility and the final amount are "
                          "decided after the field inspection and approval.",
        "old": "Note: this circular is superseded. It was replaced by {new} from {eff}; new applications use the "
               "current circular.",
        "which": "Which scheme do you mean? Schemes on record: {names}.",
        "no_docs": "The scheme documents do not answer this, so I cannot say. Please ask your field officer.",
    },
    "hi": {
        "app": "{scheme} के लिए आपका आवेदन {id} ({date} को, {area} एकड़): स्थिति {status}।",
        "app_amount": "स्वीकृत सब्सिडी: {amount}।",
        "app_paid": "{date} को भुगतान हुआ।",
        "app_note": "रिकॉर्ड में टिप्पणी: {note}।",
        "no_app": "आपका कोई योजना आवेदन रिकॉर्ड में नहीं है।",
        "terms": "{title} ({eff} से लागू): छोटे और सीमांत किसान ({small_limit} एकड़ तक) को इकाई लागत का {small}%, "
                 "अन्य किसानों को {other}%। इकाई लागत अधिकतम {cap} प्रति एकड़ मानी जाती है, प्रति किसान अधिकतम {area} एकड़।",
        "estimate": "{title} के अनुसार अनुमान: आपके रिकॉर्ड में {land} एकड़, श्रेणी {category}, इसलिए दर इकाई लागत का "
                    "{pct}% है, अधिकतम {cap} प्रति एकड़। {acres} एकड़ के लिए: {pct}% x {cap} x {acres} = {total}।",
        "capped": "सब्सिडी प्रति किसान अधिकतम {area} एकड़ पर मिलती है, इसलिए {acres} एकड़ गिने गए।",
        "not_guaranteed": "यह परिपत्र के अनुसार अधिकतम राशि है, पक्की नहीं: पात्रता और अंतिम राशि खेत निरीक्षण और "
                          "स्वीकृति के बाद तय होती है।",
        "old": "ध्यान दें: यह परिपत्र अब लागू नहीं है (superseded)। इसकी जगह {eff} से {new} लागू है; नए आवेदन "
               "वर्तमान परिपत्र से होते हैं।",
        "which": "आप कौन सी योजना के बारे में पूछ रहे हैं? रिकॉर्ड में योजनाएँ: {names}।",
        "no_docs": "योजना दस्तावेज़ों में इसका जवाब नहीं है, इसलिए मैं नहीं बता सकता। कृपया अपने फील्ड ऑफिसर से पूछें।",
    },
    "mr": {
        "app": "{scheme} साठी तुमचा अर्ज {id} ({date} रोजी, {area} एकर): स्थिती {status}.",
        "app_amount": "मंजूर अनुदान: {amount}.",
        "app_paid": "{date} रोजी जमा झाले.",
        "app_note": "नोंदीतील टीप: {note}.",
        "no_app": "तुमचा कोणताही योजना अर्ज नोंदीत नाही.",
        "terms": "{title} ({eff} पासून लागू): अल्प व अत्यल्प शेतकऱ्यांना ({small_limit} एकरपर्यंत) युनिट खर्चाच्या {small}%, "
                 "इतर शेतकऱ्यांना {other}%. युनिट खर्चाची कमाल मर्यादा {cap} प्रति एकर, प्रति शेतकरी {area} एकरपर्यंत.",
        "estimate": "{title} नुसार अंदाज: तुमच्या नोंदीत {land} एकर, वर्ग {category}, म्हणून दर युनिट खर्चाच्या {pct}% "
                    "आहे, कमाल {cap} प्रति एकर. {acres} एकरसाठी: {pct}% x {cap} x {acres} = {total}.",
        "capped": "अनुदान प्रति शेतकरी जास्तीत जास्त {area} एकरसाठी मिळते, म्हणून {acres} एकर धरले.",
        "not_guaranteed": "ही परिपत्रकानुसार कमाल रक्कम आहे, खात्री नाही: पात्रता आणि अंतिम रक्कम शेत तपासणी व "
                          "मंजुरीनंतर ठरते.",
        "old": "लक्षात घ्या: हे परिपत्रक आता लागू नाही (superseded). त्याऐवजी {eff} पासून {new} लागू आहे; नवीन अर्ज "
               "सध्याच्या परिपत्रकानुसार होतात.",
        "which": "कोणत्या योजनेबद्दल विचारत आहात? नोंदीतील योजना: {names}.",
        "no_docs": "योजना दस्तऐवजांमध्ये याचे उत्तर नाही, त्यामुळे मी सांगू शकत नाही. कृपया फील्ड ऑफिसरना विचारा.",
    },
    "te": {
        "app": "{scheme} కోసం మీ దరఖాస్తు {id} ({date} న, {area} ఎకరాలు): స్థితి {status}.",
        "app_amount": "ఆమోదించిన సబ్సిడీ: {amount}.",
        "app_paid": "{date} న చెల్లించారు.",
        "app_note": "రికార్డులోని గమనిక: {note}.",
        "no_app": "మీ పేరున ఏ పథకం దరఖాస్తూ రికార్డులో లేదు.",
        "terms": "{title} ({eff} నుండి అమలు): చిన్న, సన్నకారు రైతులకు ({small_limit} ఎకరాల వరకు) యూనిట్ ఖర్చులో {small}%, "
                 "ఇతర రైతులకు {other}%. యూనిట్ ఖర్చు ఎకరాకు గరిష్ఠంగా {cap}, ఒక్కో రైతుకు {area} ఎకరాల వరకు.",
        "estimate": "{title} ప్రకారం అంచనా: మీ రికార్డులో {land} ఎకరాలు, వర్గం {category}, కాబట్టి రేటు యూనిట్ ఖర్చులో "
                    "{pct}%, ఎకరాకు గరిష్ఠంగా {cap}. {acres} ఎకరాలకు: {pct}% x {cap} x {acres} = {total}.",
        "capped": "సబ్సిడీ ఒక్కో రైతుకు గరిష్ఠంగా {area} ఎకరాలకే, కాబట్టి {acres} ఎకరాలు లెక్కించాం.",
        "not_guaranteed": "ఇది సర్క్యులర్ ప్రకారం గరిష్ఠ మొత్తం మాత్రమే, హామీ కాదు: అర్హత, తుది మొత్తం క్షేత్ర తనిఖీ "
                          "మరియు ఆమోదం తర్వాతే నిర్ణయిస్తారు.",
        "old": "గమనిక: ఈ సర్క్యులర్ ఇప్పుడు అమలులో లేదు (superseded). దీని స్థానంలో {eff} నుండి {new} అమలులో ఉంది.",
        "which": "ఏ పథకం గురించి అడుగుతున్నారు? రికార్డులోని పథకాలు: {names}.",
        "no_docs": "పథకం పత్రాల్లో దీనికి సమాధానం లేదు. దయచేసి మీ ఫీల్డ్ ఆఫీసర్‌ను అడగండి.",
    },
    "ta": {
        "app": "{scheme} க்கான உங்கள் விண்ணப்பம் {id} ({date} அன்று, {area} ஏக்கர்): நிலை {status}.",
        "app_amount": "அனுமதிக்கப்பட்ட மானியம்: {amount}.",
        "app_paid": "{date} அன்று செலுத்தப்பட்டது.",
        "app_note": "பதிவில் உள்ள குறிப்பு: {note}.",
        "no_app": "உங்கள் பெயரில் திட்ட விண்ணப்பம் எதுவும் பதிவில் இல்லை.",
        "terms": "{title} ({eff} முதல் அமல்): சிறு, குறு விவசாயிகளுக்கு ({small_limit} ஏக்கர் வரை) அலகுச் செலவில் {small}%, "
                 "மற்ற விவசாயிகளுக்கு {other}%. அலகுச் செலவு ஏக்கருக்கு அதிகபட்சம் {cap}, ஒரு விவசாயிக்கு {area} ஏக்கர் வரை.",
        "estimate": "{title} படி மதிப்பீடு: உங்கள் பதிவில் {land} ஏக்கர், வகை {category}, எனவே விகிதம் அலகுச் செலவில் "
                    "{pct}%, ஏக்கருக்கு அதிகபட்சம் {cap}. {acres} ஏக்கருக்கு: {pct}% x {cap} x {acres} = {total}.",
        "capped": "மானியம் ஒரு விவசாயிக்கு அதிகபட்சம் {area} ஏக்கருக்கு மட்டுமே, எனவே {acres} ஏக்கர் கணக்கிடப்பட்டது.",
        "not_guaranteed": "இது சுற்றறிக்கைப்படி அதிகபட்சத் தொகை மட்டுமே, உறுதி அல்ல: தகுதியும் இறுதித் தொகையும் கள ஆய்வு "
                          "மற்றும் அனுமதிக்குப் பிறகே முடிவாகும்.",
        "old": "குறிப்பு: இந்தச் சுற்றறிக்கை இப்போது செல்லாது (superseded). இதற்குப் பதிலாக {eff} முதல் {new} அமலில் உள்ளது.",
        "which": "எந்தத் திட்டம் பற்றிக் கேட்கிறீர்கள்? பதிவில் உள்ள திட்டங்கள்: {names}.",
        "no_docs": "திட்ட ஆவணங்களில் இதற்குப் பதில் இல்லை. உங்கள் கள அலுவலரிடம் கேளுங்கள்.",
    },
}


def can_handle(question: str) -> bool:
    return has(question, KEYWORDS)


# ---- reference data -----------------------------------------------------------

@lru_cache(maxsize=1)
def schemes() -> dict[str, dict[str, Any]]:
    with connect() as conn, conn.cursor() as cur:
        cur.execute("SELECT scheme_id, name, domain, current_document, superseded_documents FROM kv.schemes")
        return {sid: {"scheme_id": sid, "name": n, "domain": d, "current": cur_doc,
                      "superseded": [p for p in (sup or "").split("|") if p]}
                for sid, n, d, cur_doc, sup in cur.fetchall()}


@lru_cache(maxsize=1)
def _manifest() -> dict[str, dict]:
    from kisanvaani.documents import load_manifest
    return load_manifest(get_settings().data_pack)


def _sections(path: str) -> dict[str, str]:
    """section title -> text of one document, read from the existing Chroma index."""
    from kisanvaani.vector_store import get_collection
    r = get_collection().get(where={"doc_id": _manifest()[path]["doc_id"]}, include=["documents", "metadatas"])
    return {m["section"]: d for d, m in zip(r["documents"], r["metadatas"])}


def _n(s: str) -> float:
    return float(s.replace(",", ""))


@lru_cache(maxsize=4)
def drip_terms(path: str | None = None) -> dict[str, Any] | None:
    """Rates and caps parsed from the circular's own text (current one by default).
    None if the sections cannot be parsed: the agent then quotes the document instead."""
    path = path or schemes()["SCH-DRIP"]["current"]
    text = " ".join(_sections(path).values())
    small = re.search(r"marginal\s*\(up to (\d+) acres\)[\s/]*(\d+)\s*%", text, re.I)
    other = re.search(r"Other farmers[\s/]*(\d+)\s*%", text, re.I)
    cap = re.search(r"capped at Rs\s*([\d,]+)\s*per acre", text, re.I)
    area = re.search(r"up to (\d+) acres per farmer", text, re.I)
    if not (small and other and cap and area):
        log.warning("drip circular terms could not be parsed from %s", path)
        return None
    m = _manifest()[path]
    return {"small_limit": _n(small.group(1)), "small": _n(small.group(2)), "other": _n(other.group(1)),
            "cap": _n(cap.group(1)), "area": _n(area.group(1)), "title": m["title"].split(" — ")[0],
            "effective_from": m["effective_from"], "path": path}


def _rates_source(terms: dict) -> list[dict]:
    return [doc(terms["path"], "1. Subsidy rates"), doc(terms["path"], "2. Area limit")]


# ---- answers ------------------------------------------------------------------

def _scheme_of(question: str) -> str | None:
    found = [sid for sid, words in SCHEME_WORDS.items() if has(question, words)]
    return found[0] if found else None


def _status(lang: str, farmer_id: str, scheme_id: str | None) -> dict[str, Any]:
    t = pick(TEXT, lang)
    with connect() as conn, conn.cursor() as cur:
        cur.execute("SELECT application_id, scheme_id, applied_on, area_acres, status, subsidy_rs, paid_on, note "
                    "FROM kv.subsidy_applications WHERE farmer_id = %s ORDER BY applied_on DESC", (farmer_id,))
        rows = cur.fetchall()
    if scheme_id:
        rows = [r for r in rows if r[1] == scheme_id] or rows
    if not rows:
        return result(t["no_app"], [table("subsidy_applications", farmer_id="self", rows=0)])
    lines, sources = [], []
    for aid, sid, applied, area, status, subsidy, paid_on, note in rows:
        lines.append(t["app"].format(id=aid, scheme=schemes()[sid]["name"], date=applied.isoformat(),
                                     area=f"{float(area):g}", status=status))
        if subsidy is not None:
            lines.append(t["app_amount"].format(amount=rs(subsidy, commas=True)))
        if paid_on:
            lines.append(t["app_paid"].format(date=paid_on.isoformat()))
        if note:
            lines.append(t["app_note"].format(note=note))
        sources.append(table("subsidy_applications", application_id=aid))
        if sid == "SCH-DRIP":
            sources.append(doc(schemes()[sid]["current"], "5. Process and timeline"))
    return result("\n".join(lines), sources)


def _estimate(question: str, lang: str, farmer_id: str) -> dict[str, Any] | None:
    t = pick(TEXT, lang)
    terms = drip_terms()
    me = farmer(farmer_id)
    if terms is None or me is None:
        return None
    land = float(me["land_acres"])
    small = me["category"] in ("small", "marginal") and land <= terms["small_limit"]
    pct = terms["small"] if small else terms["other"]
    m = ACRE_RE.search(question)
    acres = float(m.group(1)) if m else land
    counted = min(acres, terms["area"])
    total = pct / 100 * terms["cap"] * counted
    lines = [t["estimate"].format(title=terms["title"], land=f"{land:g}", category=me["category"], pct=f"{pct:g}",
                                  cap=rs(terms["cap"], True), acres=f"{counted:g}", total=rs(round(total), True))]
    if counted < acres:
        lines.append(t["capped"].format(area=f"{terms['area']:g}", acres=f"{counted:g}"))
    lines.append(t["not_guaranteed"])
    sources = [table("farmers", farmer_id="self", fields="land_acres, category")] + _rates_source(terms) + \
        [doc(terms["path"], "3. Eligibility")]
    return result("\n".join(lines), sources)


def _terms(lang: str, path: str | None = None) -> dict[str, Any] | None:
    terms = drip_terms(path)
    if terms is None:
        return None
    t = pick(TEXT, lang)
    text = t["terms"].format(title=terms["title"], eff=terms["effective_from"], small_limit=f"{terms['small_limit']:g}",
                             small=f"{terms['small']:g}", other=f"{terms['other']:g}", cap=rs(terms["cap"], True),
                             area=f"{terms['area']:g}")
    return result(text + "\n" + t["not_guaranteed"], _rates_source(terms))


def _old_note(lang: str, old_path: str) -> str:
    m = _manifest()[old_path]
    new = next((r for r in _manifest().values() if r["doc_id"] == m["superseded_by"]), None)
    if new is None:
        return ""
    return pick(TEXT, lang)["old"].format(new=new["title"].split(" — ")[0], eff=new["effective_from"])


def _documents(question: str, lang: str, scheme_id: str | None, old: bool) -> dict[str, Any]:
    t = pick(TEXT, lang)
    s = schemes()
    if old:
        paths = (s[scheme_id]["superseded"] if scheme_id else [p for r in s.values() for p in r["superseded"]])
    else:
        paths = [s[scheme_id]["current"]] if scheme_id else [r["current"] for r in s.values()]
    if not paths:
        return result(t["no_docs"], [], "escalated", escalation_reason="missing_evidence")
    ids = [_manifest()[p]["doc_id"] for p in paths]
    where = {"doc_id": ids[0]} if len(ids) == 1 else {"doc_id": {"$in": ids}}
    text, hits, cited = grounded.doc_answer(question, lang, where, include_superseded=old, label="schemes")
    if not hits:
        return result(t["no_docs"], [], "escalated", escalation_reason="missing_evidence")
    if text is None:  # Gemini unavailable or reply rejected: quote the best section as written
        text, cited = grounded.excerpt(hits, lang, n=2), hits[:2]
    sources = [{**grounded.hit_source(h), "current": h["is_current"]} for h in cited]
    if old:
        note = _old_note(lang, cited[0]["path"] if cited else paths[0])
        text = "\n".join(p for p in (text, note) if p)
    return result(text, sources)


def answer(question: str, lang: str, farmer_id: str | None = None) -> dict[str, Any]:
    t = pick(TEXT, lang)
    scheme_id = _scheme_of(question)
    old = has(question, OLD_WORDS)

    own_status = has(question, STATUS_WORDS) and not old
    own_amount = (bool(ACRE_RE.search(question)) or has(question, OWN_AMOUNT)) and not old and not own_status
    if own_status or own_amount:
        if not farmer_id:
            return result(pick(LOGIN, lang), [], "needs_login")
        if farmer(farmer_id) is None:
            return result(pick(UNKNOWN_FARMER, lang), [], "needs_login")
        if own_status:
            return _status(lang, farmer_id, scheme_id)
        if scheme_id in (None, "SCH-DRIP"):
            est = _estimate(question, lang, farmer_id)
            if est is not None:
                return est

    if scheme_id is None and not old:
        names = ", ".join(r["name"] for r in schemes().values())
        return result(t["which"].format(names=names), [table("schemes")], "needs_info")
    if scheme_id == "SCH-DRIP" and not old and has(question, RATE_WORDS):
        general = _terms(lang)
        if general is not None:
            return general
    return _documents(question, lang, scheme_id, old)
