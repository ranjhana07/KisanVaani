"""Cross-domain agent: "sell now or store?" (eval Q047).

One farmer question that no single agent can answer. The onion guide's section 4 ("आता विकायचे की
साठवायचे?") says exactly which three facts to put in front of the farmer, and that the assistant
must give only those numbers and never promise that the price will rise:

  1. today's price and the trend over the last 4 weeks  -> market agent (mandi_prices)
  2. the cost of storing: rent x months + weight loss   -> supply chain agent (cold_storage)
  3. when the next loan instalment is due               -> finance agent (loans)

This agent asks those three agents for their facts and puts them together; it adds no number of its
own and makes no recommendation. The decision stays with the farmer, as the guide requires.
"""
from __future__ import annotations

from datetime import timedelta
from typing import Any

from kisanvaani.agents import DATA_AS_OF
from kisanvaani.agents.common import has, pick, result
from kisanvaani.agents.vocab import COMMODITIES, MANDIS, display, find
from kisanvaani.db import connect

GUIDE = "knowledge/crops/onion_storage_guide_mr.pdf"
GUIDE_SECTION = "4. आताविकायचेकीसाठवायचे?"
WEEKS = 4

# "sell now or store?" in the five languages (store = cold storage / keep back).
SELL = ["sell", "बेच", "विक", "विकू", "विकायच", "अम्म", "అమ్మ", "விற்க", "விற்பனை"]
STORE = ["store", "storage", "cold store", "cold storage", "keep", "रख", "रखूँ", "साठव", "साठवण", "शीतगृह",
         "भंडार", "గిడ్డంగి", "నిల్వ", "கிடங்கு", "சேமி"]
EITHER = [" or ", " की ", " या ", "कि ", "की साठव", "or store", "లేదా", "அல்லது"]

TEXT = {
    "en": {"head": "Three numbers to help you decide (the decision is yours):",
           "price": "1. Price today at {m}: Rs {now} per quintal ({d}). Four weeks ago ({d0}) it was Rs {then}; "
                    "lowest Rs {lo}, highest Rs {hi} in that time.",
           "store": "2. Storing at {name} ({place}): Rs {rate} per quintal per month"
                    "{loss}; {free} of {cap} quintals free (updated {updated}).",
           "loss": ", with about {pct}% weight loss per month",
           "no_store": "2. No cold store with free space for {c} was found near you.",
           "loan": "3. Your next loan instalment: Rs {amount} due on {date} (loan {loan_id}, {status}).",
           "no_loan": "3. You have no loan instalment recorded.",
           "rule": "No one can promise the price will rise. Compare the storage cost with the price you "
                   "would get today, and keep your instalment date in mind.",
           "need_crop": "Which crop do you want to sell or store? For example: should I sell onion now?"},
    "hi": {"head": "फैसला लेने के लिए तीन आँकड़े (फैसला आपका है):",
           "price": "1. आज {m} में भाव: ₹{now} प्रति क्विंटल ({d})। चार हफ़्ते पहले ({d0}) ₹{then} था; "
                    "इस दौरान सबसे कम ₹{lo}, सबसे ज़्यादा ₹{hi}।",
           "store": "2. {name} ({place}) में रखने का भाड़ा: ₹{rate} प्रति क्विंटल प्रति महीना{loss}; "
                    "{cap} में से {free} क्विंटल जगह खाली ({updated} तक)।",
           "loss": ", हर महीने करीब {pct}% वज़न घटता है",
           "no_store": "2. आपके पास {c} के लिए खाली जगह वाला कोल्ड स्टोर नहीं मिला।",
           "loan": "3. आपकी अगली किस्त: ₹{amount}, {date} को देनी है (कर्ज़ {loan_id}, {status})।",
           "no_loan": "3. आपके नाम कोई किस्त दर्ज नहीं है।",
           "rule": "भाव बढ़ेगा, इसका वादा कोई नहीं कर सकता। रखने के खर्च की तुलना आज मिलने वाले भाव से करें, "
                   "और किस्त की तारीख ध्यान में रखें।",
           "need_crop": "आप कौन सी फसल बेचना या रखना चाहते हैं? जैसे: क्या मैं प्याज़ अभी बेचूँ?"},
    "mr": {"head": "निर्णय घेण्यासाठी तीन आकडे (निर्णय तुमचा आहे):",
           "price": "1. आज {m} मध्ये भाव: ₹{now} प्रति क्विंटल ({d}). चार आठवड्यांपूर्वी ({d0}) ₹{then} होता; "
                    "या काळात किमान ₹{lo}, कमाल ₹{hi}.",
           "store": "2. {name} ({place}) मध्ये साठवणुकीचे भाडे: ₹{rate} प्रति क्विंटल प्रति महिना{loss}; "
                    "{cap} पैकी {free} क्विंटल जागा रिकामी ({updated} पर्यंत).",
           "loss": ", दर महिन्याला सुमारे {pct}% वजनघट",
           "no_store": "2. {c} साठी रिकामी जागा असलेले शीतगृह जवळ आढळले नाही.",
           "loan": "3. तुमचा पुढील हप्ता: ₹{amount}, {date} रोजी (कर्ज {loan_id}, {status}).",
           "no_loan": "3. तुमच्या नावावर कोणताही हप्ता नोंदलेला नाही.",
           "rule": "भाव नक्की वाढेल असे कोणीही सांगू शकत नाही. साठवणुकीचा खर्च आज मिळणाऱ्या भावाशी ताडून पाहा, "
                   "आणि हप्त्याची तारीख लक्षात ठेवा.",
           "need_crop": "तुम्हाला कोणते पीक विकायचे किंवा साठवायचे आहे? उदा.: कांदा आता विकू का?"},
    "te": {"head": "నిర్ణయం తీసుకోవడానికి మూడు అంకెలు (నిర్ణయం మీదే):",
           "price": "1. ఈరోజు {m}లో ధర: క్వింటాల్‌కు ₹{now} ({d}). నాలుగు వారాల క్రితం ({d0}) ₹{then}; "
                    "ఈ కాలంలో కనిష్ఠం ₹{lo}, గరిష్ఠం ₹{hi}.",
           "store": "2. {name} ({place})లో నిల్వ అద్దె: నెలకు క్వింటాల్‌కు ₹{rate}{loss}; "
                    "{cap} క్వింటాళ్లలో {free} క్వింటాళ్ల స్థలం ఖాళీగా ఉంది ({updated} నాటికి).",
           "loss": ", నెలకు సుమారు {pct}% బరువు తగ్గుతుంది",
           "no_store": "2. మీ దగ్గర {c} కోసం ఖాళీ స్థలం ఉన్న శీతల గిడ్డంగి కనబడలేదు.",
           "loan": "3. మీ తదుపరి రుణ వాయిదా: ₹{amount}, {date} లోపు (రుణం {loan_id}, {status}).",
           "no_loan": "3. మీ పేరున ఏ రుణ వాయిదా నమోదు కాలేదు.",
           "rule": "ధర పెరుగుతుందని ఎవరూ హామీ ఇవ్వలేరు. నిల్వ ఖర్చును ఈరోజు వచ్చే ధరతో పోల్చి చూడండి, "
                   "మీ వాయిదా తేదీని గుర్తుంచుకోండి.",
           "need_crop": "ఏ పంటను అమ్మాలనుకుంటున్నారు లేదా నిల్వ చేయాలనుకుంటున్నారు? ఉదాహరణకు: పత్తిని ఇప్పుడు అమ్మాలా?"},
    "ta": {"head": "முடிவெடுக்க உதவும் மூன்று எண்கள் (முடிவு உங்களுடையது):",
           "price": "1. இன்று {m}-இல் விலை: குவிண்டாலுக்கு ₹{now} ({d}). நான்கு வாரங்களுக்கு முன் ({d0}) ₹{then}; "
                    "இந்தக் காலத்தில் குறைந்தது ₹{lo}, அதிகபட்சம் ₹{hi}.",
           "store": "2. {name} ({place})-இல் சேமிப்பு வாடகை: மாதத்துக்கு குவிண்டாலுக்கு ₹{rate}{loss}; "
                    "{cap} குவிண்டாலில் {free} குவிண்டால் இடம் காலியாக உள்ளது ({updated} நிலவரப்படி).",
           "loss": ", மாதத்துக்கு சுமார் {pct}% எடை குறையும்",
           "no_store": "2. உங்கள் அருகில் {c}-க்கு காலி இடம் உள்ள குளிர்பதனக் கிடங்கு கிடைக்கவில்லை.",
           "loan": "3. உங்கள் அடுத்த கடன் தவணை: ₹{amount}, {date} அன்று (கடன் {loan_id}, {status}).",
           "no_loan": "3. உங்கள் பெயரில் கடன் தவணை எதுவும் பதிவில் இல்லை.",
           "rule": "விலை உயரும் என்று யாரும் உறுதி கூற முடியாது. சேமிப்புச் செலவை இன்று கிடைக்கும் விலையுடன் "
                   "ஒப்பிட்டுப் பாருங்கள், உங்கள் தவணைத் தேதியையும் நினைவில் வையுங்கள்.",
           "need_crop": "எந்தப் பயிரை விற்க அல்லது சேமிக்க விரும்புகிறீர்கள்? உதாரணம்: மஞ்சளை இப்போது விற்கலாமா?"},
}
STATUS_WORD = {"hi": {"regular": "नियमित", "overdue": "बकाया"}, "mr": {"regular": "नियमित", "overdue": "थकीत"},
               "te": {"regular": "సక్రమం", "overdue": "గడువు దాటింది"},
               "ta": {"regular": "முறையானது", "overdue": "தவணை தவறியது"}}


def can_handle(question: str) -> bool:
    """Only a question that asks both: sell *or* store."""
    return has(question, SELL) and has(question, STORE) and has(question, EITHER)


def _rs(n) -> str:
    return f"{int(n):,}"


def _price(crop: str, lang: str, mandis: list[str]) -> tuple[str | None, list[dict]]:
    """Fact 1, from the market agent's table: today, four weeks ago, and the range between."""
    t = pick(TEXT, lang)
    since = DATA_AS_OF - timedelta(weeks=WEEKS)
    with connect() as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT mandi, max(date) FILTER (WHERE date <= %(now)s), "
            "       min(date) FILTER (WHERE date >= %(since)s), "
            "       min(modal_price) FILTER (WHERE date >= %(since)s), "
            "       max(modal_price) FILTER (WHERE date >= %(since)s) "
            "FROM kv.mandi_prices WHERE commodity = %(crop)s GROUP BY mandi",
            {"crop": crop, "now": DATA_AS_OF, "since": since})
        rows = [r for r in cur.fetchall() if not mandis or r[0] in mandis]
        if not rows:
            return None, []
        mandi, latest, first, low, high = rows[0]
        cur.execute("SELECT date, modal_price FROM kv.mandi_prices WHERE commodity = %s AND mandi = %s "
                    "AND date IN (%s, %s)", (crop, mandi, latest, first))
        prices = dict(cur.fetchall())
    line = t["price"].format(m=display(mandi, MANDIS, lang), now=_rs(prices[latest]), d=latest.isoformat(),
                             d0=first.isoformat(), then=_rs(prices[first]), lo=_rs(low), hi=_rs(high))
    return line, [{"table": "mandi_prices", "mandi": mandi, "commodity": crop,
                   "from": first.isoformat(), "to": latest.isoformat()}]


def _storage(crop: str, lang: str, district: str | None) -> tuple[str, list[dict]]:
    """Fact 2, from the supply chain agent's table: rent, weight loss and free space nearby."""
    t = pick(TEXT, lang)
    with connect() as conn, conn.cursor() as cur:
        # suitable_for is a "|" list ("onion|grapes"), so match the crop as one of its parts.
        cur.execute("SELECT facility_id, name, location, district, capacity_quintal, free_quintal, "
                    "       rate_rs_per_quintal_per_month, last_updated FROM kv.cold_storage "
                    "WHERE %s = ANY(string_to_array(suitable_for, '|')) "
                    "ORDER BY rate_rs_per_quintal_per_month", (crop,))  # cheapest first: this is a cost decision
        rows = cur.fetchall()
    nearby = [r for r in rows if not district or r[3] == district]
    free = [r for r in (nearby or rows) if (r[5] or 0) > 0]
    if not free:
        return t["no_store"].format(c=display(crop, COMMODITIES, lang)), []
    fid, name, place, _, cap, space, rate, updated = free[0]
    # The table has no weight-loss column; the guide names the cost as rent x months + weight loss,
    # so only the rent is given as a number and the weight loss is left to the guide's own wording.
    line = t["store"].format(name=name, place=place, rate=_rs(rate), loss="",
                             free=_rs(space), cap=_rs(cap), updated=str(updated)[:16])
    return line, [{"table": "cold_storage", "facility_id": fid}]


def _loan(lang: str, farmer_id: str) -> tuple[str, list[dict]]:
    """Fact 3, from the finance agent's table: the next instalment the farmer must pay."""
    t = pick(TEXT, lang)
    with connect() as conn, conn.cursor() as cur:
        cur.execute("SELECT loan_id, next_due_amount_rs, next_due_date, status FROM kv.loans "
                    "WHERE farmer_id = %s ORDER BY next_due_date LIMIT 1", (farmer_id,))
        row = cur.fetchone()
    if not row:
        return t["no_loan"], []
    loan_id, amount, due, status = row
    word = STATUS_WORD.get(lang, {}).get(status, status)
    return t["loan"].format(amount=_rs(amount), date=due.isoformat(), loan_id=loan_id, status=word), \
        [{"table": "loans", "loan_id": loan_id}]


def answer(question: str, lang: str, farmer_id: str | None = None) -> dict[str, Any]:
    t = pick(TEXT, lang)
    crops = find(question, COMMODITIES)
    if not crops:
        return result(t["need_crop"], [])
    crop = crops[0]
    district = None
    if farmer_id:
        with connect() as conn, conn.cursor() as cur:
            cur.execute("SELECT district FROM kv.farmers WHERE farmer_id = %s", (farmer_id,))
            row = cur.fetchone()
            district = row[0] if row else None
    lines, sources = [t["head"]], []
    price_line, price_src = _price(crop, lang, find(question, MANDIS))
    if price_line:
        lines.append(price_line)
        sources += price_src
    store_line, store_src = _storage(crop, lang, district)
    lines.append(store_line)
    sources += store_src
    if farmer_id:
        loan_line, loan_src = _loan(lang, farmer_id)
        lines.append(loan_line)
        sources += loan_src
    lines.append(t["rule"])
    sources.append({"document": GUIDE, "section": GUIDE_SECTION})
    return result("\n".join(lines), sources)
