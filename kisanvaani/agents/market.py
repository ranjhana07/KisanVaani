"""Market agent: latest mandi price from the `mandi_prices` table."""
from kisanvaani.agents import DATA_AS_OF
from kisanvaani.agents.vocab import COMMODITIES, MANDIS, display, find
from kisanvaani.db import connect

KEYWORDS = ["price", "rate", "bhav", "bhaav", "daam", "mandi", "market",
            "भाव", "दर", "कीमत", "किंमत", "मंडी", "बाजार",
            "ధర", "మార్కెట్", "விலை", "சந்தை"]

TEXT = {
    "en": {"line": "{c} at {m} mandi on {d}: modal price Rs {modal} per quintal (lowest Rs {lo}, highest Rs {hi}).",
           "old": "Note: this is the latest price available, from {d}, not today ({today}).",
           "feed_stale": "The live price feed for {c} at {m} has not updated since {d} ({days} days old), "
                         "so I am using the cooperative's own table above. Please check at the mandi "
                         "before you sell.",
           "need_crop": "Which crop's price do you want? For example: soybean price at Indore.",
           "none": "No price data for {c} at {m}. Prices for {c} are available at: {where}.",
           "none_at_all": "No price data for {c} in the mandi_prices table."},
    "hi": {"line": "{m} मंडी में {c} का भाव ({d}): मॉडल भाव ₹{modal} प्रति क्विंटल (न्यूनतम ₹{lo}, अधिकतम ₹{hi})।",
           "old": "ध्यान दें: यह {d} का सबसे नया उपलब्ध भाव है, आज ({today}) का नहीं।",
           "feed_stale": "{m} में {c} का लाइव प्राइस फ़ीड {d} से अपडेट नहीं हुआ है ({days} दिन पुराना), "
                         "इसलिए ऊपर सहकारी समिति की अपनी तालिका का भाव दिया है। बेचने से पहले मंडी में पता कर लें।",
           "need_crop": "किस फसल का भाव चाहिए? जैसे: इंदौर मंडी में सोयाबीन का भाव।",
           "none": "{m} में {c} का भाव उपलब्ध नहीं है। {c} का भाव यहाँ उपलब्ध है: {where}।",
           "none_at_all": "{c} का भाव mandi_prices तालिका में नहीं है।"},
    "mr": {"line": "बाजार: {m}, पीक: {c} ({d}) - मॉडल भाव ₹{modal} प्रति क्विंटल (किमान ₹{lo}, कमाल ₹{hi}).",
           "old": "लक्षात घ्या: हा {d} रोजीचा सर्वात नवीन उपलब्ध भाव आहे, आजचा ({today}) नाही.",
           "feed_stale": "बाजार: {m}, पीक: {c} - लाइव्ह प्राइस फीड {d} पासून अपडेट झालेले नाही ({days} दिवस जुने), "
                         "म्हणून वरचा भाव सहकारी संस्थेच्या तक्त्यातील आहे. विकण्यापूर्वी बाजारात खात्री करा.",
           "need_crop": "कोणत्या पिकाचा भाव हवा आहे? उदा.: लासलगाव बाजारात कांद्याचा भाव.",
           "none": "बाजार: {m}, पीक: {c} - भाव उपलब्ध नाही. या पिकाचा भाव येथे उपलब्ध आहे: {where}.",
           "none_at_all": "पीक: {c} - mandi_prices तक्त्यात भाव नाही."},
    "te": {"line": "{m} మండీలో {c} ధర ({d}): మోడల్ ధర క్వింటాల్‌కు ₹{modal} (కనిష్ఠం ₹{lo}, గరిష్ఠం ₹{hi}).",
           "old": "గమనిక: ఇది {d} నాటి తాజా అందుబాటులో ఉన్న ధర, ఈరోజు ({today}) ధర కాదు.",
           "feed_stale": "{m}లో {c} లైవ్ ధరల ఫీడ్ {d} నుండి అప్‌డేట్ కాలేదు ({days} రోజుల పాతది), "
                         "కాబట్టి పైన సహకార సంఘం స్వంత పట్టికలోని ధర ఇచ్చాను. అమ్మే ముందు మండీలో ధర తెలుసుకోండి.",
           "need_crop": "ఏ పంట ధర కావాలి? ఉదాహరణకు: వరంగల్ మండీలో పత్తి ధర.",
           "none": "{m}లో {c} ధర సమాచారం లేదు. {c} ధరలు ఇక్కడ అందుబాటులో ఉన్నాయి: {where}.",
           "none_at_all": "mandi_prices పట్టికలో {c} ధర సమాచారం లేదు."},
    "ta": {"line": "{m} மண்டியில் {c} விலை ({d}): மாடல் விலை குவிண்டாலுக்கு ₹{modal} (குறைந்தது ₹{lo}, அதிகபட்சம் ₹{hi}).",
           "old": "கவனிக்கவும்: இது {d} அன்றைய சமீபத்திய விலை, இன்றைய ({today}) விலை அல்ல.",
           "feed_stale": "{m}-இல் {c} நேரலை விலைத் தரவு {d} முதல் புதுப்பிக்கப்படவில்லை ({days} நாள் பழையது), "
                         "எனவே மேலே கூட்டுறவுச் சங்கத்தின் சொந்த அட்டவணையின் விலையைத் தந்துள்ளேன். "
                         "விற்கும் முன் மண்டியில் விலையைச் சரிபாருங்கள்.",
           "need_crop": "எந்தப் பயிரின் விலை வேண்டும்? உதாரணம்: ஈரோடு மண்டியில் மஞ்சள் விலை.",
           "none": "{m}-இல் {c} விலைத் தரவு இல்லை. {c} விலை இங்கு கிடைக்கும்: {where}.",
           "none_at_all": "mandi_prices அட்டவணையில் {c} விலைத் தரவு இல்லை."},
}


PROCUREMENT = ["procurement", "procure", "msp", "support price", "cooperative rate", "co-op rate",
               "खरीद दर", "समर्थन मूल्य", "एमएसपी", "खरेदी दर", "हमीभाव"]
FORECAST = ["will rise", "will increase", "will go up", "will fall", "next month", "guarantee",
            "बढ़ेगा", "बढ़ेंगे", "घटेगा", "अगले महीने", "पक्का", "वाढेल", "पुढच्या महिन्यात"]

TEXT_EXTRA = {
    "en": {"forecast": "No one can guarantee future prices. Here is the price trend from the mandi_prices table:",
           "trend": "{c} at {m}: Rs {old} on {d0} -> Rs {new} on {d1} (modal, per quintal).",
           "msp": "{c} ({season}): support price (MSP) Rs {msp} per quintal; cooperative procurement rate {coop}.",
           "msp_no": "not procured by the cooperative",
           "msp_none": "No procurement rate for this crop in the msp_procurement table."},
    "hi": {"forecast": "भविष्य के भाव की कोई गारंटी नहीं दे सकता। mandi_prices तालिका से भाव का रुझान:",
           "trend": "{m} मंडी में {c}: {d0} को ₹{old} -> {d1} को ₹{new} (मॉडल भाव, प्रति क्विंटल)।",
           "msp": "{c} ({season}): समर्थन मूल्य (MSP) ₹{msp} प्रति क्विंटल; सहकारी खरीद दर {coop}।",
           "msp_no": "सहकारी समिति खरीद नहीं करती",
           "msp_none": "इस फसल की खरीद दर msp_procurement तालिका में नहीं है।"},
    "mr": {"forecast": "भविष्यातील भावाची कोणीही खात्री देऊ शकत नाही. mandi_prices तक्त्यातील भावाचा कल:",
           "trend": "बाजार: {m}, पीक: {c} - {d0} रोजी ₹{old} -> {d1} रोजी ₹{new} (मॉडल भाव, प्रति क्विंटल).",
           "msp": "पीक: {c} ({season}) - हमीभाव (MSP) ₹{msp} प्रति क्विंटल; सहकारी खरेदी दर {coop}.",
           "msp_no": "सहकारी संस्था खरेदी करत नाही",
           "msp_none": "या पिकाचा खरेदी दर msp_procurement तक्त्यात नाही."},
    "te": {"forecast": "భవిష్యత్ ధరలకు ఎవరూ హామీ ఇవ్వలేరు. mandi_prices పట్టిక నుండి ధరల ధోరణి:",
           "trend": "{m}లో {c}: {d0} న ₹{old} -> {d1} న ₹{new} (మోడల్ ధర, క్వింటాల్‌కు).",
           "msp": "{c} ({season}): మద్దతు ధర (MSP) క్వింటాల్‌కు ₹{msp}; సహకార సంఘం కొనుగోలు ధర {coop}.",
           "msp_no": "సహకార సంఘం కొనుగోలు చేయదు",
           "msp_none": "ఈ పంట కొనుగోలు ధర msp_procurement పట్టికలో లేదు."},
    "ta": {"forecast": "எதிர்கால விலைக்கு யாரும் உத்தரவாதம் தர முடியாது. mandi_prices அட்டவணையின் விலைப் போக்கு:",
           "trend": "{m}-இல் {c}: {d0} அன்று ₹{old} -> {d1} அன்று ₹{new} (மாடல் விலை, குவிண்டாலுக்கு).",
           "msp": "{c} ({season}): ஆதரவு விலை (MSP) குவிண்டாலுக்கு ₹{msp}; கூட்டுறவுக் கொள்முதல் விலை {coop}.",
           "msp_no": "கூட்டுறவுச் சங்கம் கொள்முதல் செய்வதில்லை",
           "msp_none": "இந்தப் பயிரின் கொள்முதல் விலை msp_procurement அட்டவணையில் இல்லை."},
}


def can_handle(question: str) -> bool:
    q = question.lower()
    return any(k in q for k in KEYWORDS + PROCUREMENT + FORECAST)


def _procurement(crops: list[str], lang: str) -> dict:
    tx = TEXT_EXTRA.get(lang, TEXT_EXTRA["en"])
    with connect() as conn, conn.cursor() as cur:
        cur.execute("SELECT commodity, season, msp_rs_per_quintal, coop_procurement_rate_rs_per_quintal, coop_procures "
                    "FROM kv.msp_procurement WHERE commodity = ANY(%s) ORDER BY commodity, season", (crops,))
        rows = cur.fetchall()
    if not rows:
        return {"answer": tx["msp_none"], "sources": []}
    lines = []
    for commodity, season, msp, coop, procures in rows:
        if procures == "yes" and coop is not None:
            coop_txt = ("Rs " if lang == "en" else "₹") + _fmt(coop)
        else:
            coop_txt = tx["msp_no"]
        lines.append(tx["msp"].format(c=display(commodity, COMMODITIES, lang), season=season,
                                      msp=_fmt(msp), coop=coop_txt))
    return {"answer": "\n".join(lines),
            "sources": [{"table": "msp_procurement", "commodity": r[0], "season": r[1]} for r in rows]}


def _trend(crops: list[str], mandis: list[str], lang: str) -> tuple[list[str], list[dict]]:
    """Oldest vs newest modal price in the table (about 30 days). Facts only, no prediction."""
    tx = TEXT_EXTRA.get(lang, TEXT_EXTRA["en"])
    with connect() as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT mandi, commodity, "
            "  (array_agg(date ORDER BY date))[1], (array_agg(modal_price ORDER BY date))[1], "
            "  max(date), (array_agg(modal_price ORDER BY date DESC))[1] "
            "FROM kv.mandi_prices WHERE commodity = ANY(%s) AND date <= %s GROUP BY mandi, commodity",
            (crops, DATA_AS_OF))
        rows = [r for r in cur.fetchall() if not mandis or r[0] in mandis]
    lines = [tx["forecast"]] + [
        tx["trend"].format(c=display(c, COMMODITIES, lang), m=display(m, MANDIS, lang),
                           old=_fmt(o), d0=d0.isoformat(), new=_fmt(n), d1=d1.isoformat())
        for m, c, d0, o, d1, n in rows]
    return lines, [{"table": "mandi_prices", "mandi": r[0], "commodity": r[1],
                    "from": r[2].isoformat(), "to": r[4].isoformat()} for r in rows]


def _fmt(n) -> str:
    return f"{int(n):,}"


def _stale_feed(selected: list, lang: str) -> tuple[list[str], list[dict]]:
    """Caveat lines for mandi/commodity pairs whose live price feed has stopped updating.

    The cooperative's own table is what we answer from (data issue 7: the feed disagrees for Erode
    groundnut). When the feed for the same pair is stale we say so and cite it, so the farmer knows
    the "live" price they may see elsewhere is old. A feed failure is never fatal: no caveat.
    """
    t = TEXT.get(lang, TEXT["en"])
    try:
        from kisanvaani.feeds import FileFeedClient
        feed = FileFeedClient().get_latest_prices()
    except Exception:
        return [], []
    wanted = {(mandi, commodity) for mandi, commodity, *_ in selected}
    lines, sources = [], []
    for r in feed["records"]:
        if (r["mandi"], r["commodity"]) in wanted and r.get("is_stale"):
            lines.append(t["feed_stale"].format(c=display(r["commodity"], COMMODITIES, lang),
                                                m=display(r["mandi"], MANDIS, lang),
                                                d=r["date"], days=r["age_days"]))
            sources.append({"feed": "feeds/prices_latest.json", "mandi": r["mandi"],
                            "commodity": r["commodity"], "feed_date": r["date"],
                            "age_days": r["age_days"], "fetched_at": feed["fetched_at"]})
    return lines, sources


def answer(question: str, lang: str, farmer_id: str | None = None) -> dict:
    t = TEXT.get(lang, TEXT["en"])
    crops, mandis = find(question, COMMODITIES), find(question, MANDIS)
    if not crops:
        return {"answer": t["need_crop"], "sources": []}
    q = question.lower()
    if any(k in q for k in PROCUREMENT):
        return _procurement(crops, lang)
    if any(k in q for k in FORECAST):
        lines, sources = _trend(crops, mandis, lang)
        # The no-guarantee rule is from the onion guide, section 4 ("never promise the price will surely rise").
        sources.append({"document": "knowledge/crops/onion_storage_guide_mr.pdf",
                        "section": "4. Sell now or store?"})
        return {"answer": "\n".join(lines), "sources": sources}

    with connect() as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT DISTINCT ON (mandi, commodity) mandi, commodity, date, min_price, max_price, modal_price "
            "FROM kv.mandi_prices WHERE commodity = ANY(%s) AND date <= %s "
            "ORDER BY mandi, commodity, date DESC",
            (crops, DATA_AS_OF),
        )
        rows = cur.fetchall()

    c_name = display(crops[0], COMMODITIES, lang)
    if not rows:
        return {"answer": t["none_at_all"].format(c=c_name), "sources": []}
    selected = [r for r in rows if not mandis or r[0] in mandis]
    if not selected:
        where = ", ".join(display(r[0], MANDIS, lang) for r in rows)
        return {"answer": t["none"].format(c=c_name, m=display(mandis[0], MANDIS, lang), where=where),
                "sources": [{"table": "mandi_prices", "as_of": str(max(r[2] for r in rows))}]}

    lines = []
    for mandi, commodity, d, lo, hi, modal in selected:
        lines.append(t["line"].format(c=display(commodity, COMMODITIES, lang), m=display(mandi, MANDIS, lang),
                                      d=d.isoformat(), modal=_fmt(modal), lo=_fmt(lo), hi=_fmt(hi)))
        if d < DATA_AS_OF:
            lines.append(t["old"].format(d=d.isoformat(), today=DATA_AS_OF.isoformat()))
    sources = [{"table": "mandi_prices", "mandi": r[0], "commodity": r[1], "date": r[2].isoformat()}
               for r in selected]
    stale_lines, stale_sources = _stale_feed(selected, lang)
    return {"answer": "\n".join(lines + stale_lines), "sources": sources + stale_sources}
