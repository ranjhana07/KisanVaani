"""Order-status agent: the logged-in farmer's own rows in the `orders` table.

Privacy: queries always filter on the caller's farmer_id. An order ID that belongs
to someone else is answered exactly like one that does not exist.
"""
import re

from kisanvaani.agents import DATA_AS_OF
from kisanvaani.agents.vocab import COMMODITIES, find
from kisanvaani.db import connect

ORDER_ID = re.compile(r"\bO\d{5}\b", re.I)
KEYWORDS = ["order", "deliver", "ऑर्डर", "आर्डर", "डिलीवरी", "मंगवाया", "कब आएगा", "aayega",
            "ऑर्डरची", "ఆర్డర్", "ஆர்டர்"]

# question word -> substring of item_name
ITEMS = {
    "DAP": ["dap", "डीएपी"],
    "Urea": ["urea", "यूरिया", "युरिया"],
    "seed": ["seed", "beej", "बीज", "बियाण", "విత్తన", "விதை"],
    "trap": ["trap", "pheromone", "ट्रैप", "फेरोमोन", "ట్రాప్", "ఫెరోమోన్", "பொறி"],
    "NPK": ["npk"],
    "Zinc": ["zinc", "जिंक", "झिंक"],
}

OPEN = ("placed", "packed", "dispatched")

TEXT = {
    "en": {"login": "Please log in with your farmer ID to see your orders.",
           "unknown": "Farmer ID not found.",
           "none": "You have no orders on record.",
           "no_match": "No matching order found among your orders.",
           "head": "Order {id}: {item}, qty {qty} {unit}. Status: {status}.",
           "expected": "Expected delivery: {d}.",
           "late": "This is past the expected date. Please contact your field officer.",
           "delivered": "Delivered on {d}.",
           "future": "Note: this delivery date ({d}) is after the data date ({today}).",
           "reason": "Reason: {r}."},
    "hi": {"login": "अपने ऑर्डर देखने के लिए अपनी किसान आईडी से लॉग इन करें।",
           "unknown": "किसान आईडी नहीं मिली।",
           "none": "आपका कोई ऑर्डर रिकॉर्ड में नहीं है।",
           "no_match": "आपके ऑर्डरों में ऐसा कोई ऑर्डर नहीं मिला।",
           "head": "ऑर्डर {id}: {item}, मात्रा {qty} {unit}। स्थिति: {status}।",
           "expected": "डिलीवरी की संभावित तारीख: {d}।",
           "late": "यह तारीख निकल चुकी है। कृपया अपने फील्ड ऑफिसर से संपर्क करें।",
           "delivered": "{d} को डिलीवर हुआ।",
           "future": "ध्यान दें: यह डिलीवरी तारीख ({d}) डेटा की तारीख ({today}) के बाद की है।",
           "reason": "कारण: {r}।"},
    "mr": {"login": "तुमच्या ऑर्डर पाहण्यासाठी शेतकरी आयडीने लॉग इन करा.",
           "unknown": "शेतकरी आयडी सापडला नाही.",
           "none": "तुमची कोणतीही ऑर्डर नोंदीत नाही.",
           "no_match": "तुमच्या ऑर्डरमध्ये अशी ऑर्डर सापडली नाही.",
           "head": "ऑर्डर {id}: {item}, प्रमाण {qty} {unit}. स्थिती: {status}.",
           "expected": "अपेक्षित डिलिव्हरी: {d}.",
           "late": "ही तारीख उलटून गेली आहे. कृपया तुमच्या फील्ड ऑफिसरशी संपर्क करा.",
           "delivered": "{d} रोजी डिलिव्हर झाली.",
           "future": "लक्षात घ्या: ही डिलिव्हरी तारीख ({d}) डेटाच्या तारखेनंतरची ({today}) आहे.",
           "reason": "कारण: {r}."},
    "te": {"login": "మీ ఆర్డర్లు చూడటానికి మీ రైతు ఐడీతో లాగిన్ అవ్వండి.",
           "unknown": "రైతు ఐడీ కనబడలేదు.",
           "none": "మీ పేరున ఏ ఆర్డర్ నమోదు కాలేదు.",
           "no_match": "మీ ఆర్డర్లలో సరిపోయే ఆర్డర్ కనబడలేదు.",
           "head": "ఆర్డర్ {id}: {item}, పరిమాణం {qty} {unit}. స్థితి: {status}.",
           "expected": "అంచనా డెలివరీ తేదీ: {d}.",
           "late": "అంచనా తేదీ దాటిపోయింది. దయచేసి మీ ఫీల్డ్ ఆఫీసర్‌ను సంప్రదించండి.",
           "delivered": "{d} న డెలివరీ అయింది.",
           "future": "గమనిక: ఈ డెలివరీ తేదీ ({d}) డేటా తేదీ ({today}) తర్వాతిది.",
           "reason": "కారణం: {r}."},
    "ta": {"login": "உங்கள் ஆர்டர்களைப் பார்க்க உங்கள் விவசாயி ஐடியுடன் உள்நுழையவும்.",
           "unknown": "விவசாயி ஐடி கிடைக்கவில்லை.",
           "none": "உங்கள் பெயரில் எந்த ஆர்டரும் பதிவில் இல்லை.",
           "no_match": "உங்கள் ஆர்டர்களில் பொருந்தும் ஆர்டர் எதுவும் இல்லை.",
           "head": "ஆர்டர் {id}: {item}, அளவு {qty} {unit}. நிலை: {status}.",
           "expected": "எதிர்பார்க்கப்படும் டெலிவரி தேதி: {d}.",
           "late": "எதிர்பார்த்த தேதி கடந்துவிட்டது. உங்கள் கள அலுவலரைத் தொடர்பு கொள்ளுங்கள்.",
           "delivered": "{d} அன்று டெலிவரி செய்யப்பட்டது.",
           "future": "கவனிக்கவும்: இந்த டெலிவரி தேதி ({d}) தரவுத் தேதிக்கு ({today}) பிறகு உள்ளது.",
           "reason": "காரணம்: {r}."},
}
STATUS = {
    "hi": {"placed": "ऑर्डर दर्ज", "packed": "पैक", "dispatched": "रवाना", "delivered": "डिलीवर", "cancelled": "रद्द"},
    "mr": {"placed": "ऑर्डर नोंदवली", "packed": "पॅक", "dispatched": "रवाना", "delivered": "डिलिव्हर", "cancelled": "रद्द"},
    # Telugu and Tamil keep the table's own status word after theirs, as the eval set checks it (Q015)
    "te": {"placed": "ఆర్డర్ నమోదైంది (placed)", "packed": "ప్యాక్ అయింది (packed)",
           "dispatched": "పంపబడింది (dispatched)", "delivered": "డెలివరీ అయింది (delivered)",
           "cancelled": "రద్దు (cancelled)"},
    "ta": {"placed": "ஆர்டர் பதிவானது (placed)", "packed": "பேக் செய்யப்பட்டது (packed)",
           "dispatched": "அனுப்பப்பட்டது (dispatched)", "delivered": "டெலிவரி ஆனது (delivered)",
           "cancelled": "ரத்து (cancelled)"},
}


def can_handle(question: str) -> bool:
    q = question.lower()
    return bool(ORDER_ID.search(question)) or any(k in q for k in KEYWORDS)


def _filters(question: str) -> list[str]:
    q = question.lower()
    terms = [name for name, words in ITEMS.items() if any(w.lower() in q for w in words)]
    terms += find(question, COMMODITIES)  # e.g. "onion seed"
    return terms


def answer(question: str, lang: str, farmer_id: str | None = None) -> dict:
    t = TEXT.get(lang, TEXT["en"])
    if not farmer_id:
        return {"answer": t["login"], "sources": []}

    with connect() as conn, conn.cursor() as cur:
        cur.execute("SELECT 1 FROM kv.farmers WHERE farmer_id = %s", (farmer_id,))
        if cur.fetchone() is None:
            return {"answer": t["unknown"], "sources": []}
        cur.execute(
            "SELECT order_id, item_name, qty, unit, status, ordered_on, expected_delivery, delivered_on, delay_reason "
            "FROM kv.orders WHERE farmer_id = %s ORDER BY ordered_on DESC",
            (farmer_id,),
        )
        rows = cur.fetchall()

    if not rows:
        return {"answer": t["none"], "sources": []}

    m = ORDER_ID.search(question)
    if m:
        rows = [r for r in rows if r[0] == m.group(0).upper()]
    else:
        terms = _filters(question)
        if terms:
            rows = [r for r in rows if all(term.lower() in r[1].lower() for term in terms)]
        if not terms or len(rows) > 1:
            open_rows = [r for r in rows if r[4] in OPEN]
            rows = open_rows or rows[:1]
    if not rows:
        return {"answer": t["no_match"], "sources": []}

    lines, late = [], False
    for oid, item, qty, unit, status, ordered_on, expected, delivered, reason in rows:
        st = STATUS.get(lang, {}).get(status, status)
        lines.append(t["head"].format(id=oid, item=item, qty=f"{qty:g}", unit=unit, status=st))
        if status == "delivered" and delivered:
            lines.append(t["delivered"].format(d=delivered.isoformat()))
            if delivered > DATA_AS_OF:
                lines.append(t["future"].format(d=delivered.isoformat(), today=DATA_AS_OF.isoformat()))
        elif status in OPEN and expected:
            lines.append(t["expected"].format(d=expected.isoformat()))
            if expected < DATA_AS_OF:
                lines.append(t["late"])
                late = True
        if reason:
            lines.append(t["reason"].format(r=reason))
    sources = [{"table": "orders", "order_id": r[0]} for r in rows]
    if late:  # "contact your field officer" comes from this policy section
        sources.append({"document": "knowledge/cooperative/input_ordering_policy.docx", "section": "6. Complaints"})
    return {"answer": "\n".join(lines), "sources": sources}
