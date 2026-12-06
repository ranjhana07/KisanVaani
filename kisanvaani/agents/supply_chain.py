"""Supply Chain Agent: depot stock, cold storage space and bookings, and (by delegation to the
existing Orders Agent) the caller's own orders.

Data (README "Operations"): kv.depots, kv.depot_inventory, kv.cold_storage (shared operational
data), kv.storage_bookings and kv.orders (private: the caller's own rows only), kv.farmers
(the caller's own village/district, to pick their depot or cold stores). The cold storage
booking policy gives the wording rules: the assistant can check space and rates but cannot
confirm a booking (§7); a full facility gets the facilities with space for the same crop (§5).

Order questions are passed unchanged to kisanvaani/agents/orders.py (same SQL, same privacy
filter), so nothing about orders is duplicated here. Every number is a table value; answers
are deterministic templates and nothing is sent to Gemini.
"""
from __future__ import annotations

import re
from typing import Any

from kisanvaani.agents import orders
from kisanvaani.agents.common import (LOGIN, UNKNOWN_FARMER, doc, farmer, has, num, pick, result, table,
                                      unknown_place)
from kisanvaani.agents.vocab import COMMODITIES, DISTRICTS, PLACES, find
from kisanvaani.db import connect
from kisanvaani.feeds import NOW

CS_POLICY = "knowledge/cooperative/cold_storage_booking_policy.md"
ORDER_POLICY = "knowledge/cooperative/input_ordering_policy.docx"

COLD = ["cold storage", "cold store", "coldstore", "cold-storage", "storage", "शीतगृह", "कोल्ड स्टोर", "कोल्ड स्टोरेज",
        "गोदाम", "godown", "శీతల గిడ్డంగి", "కోల్డ్ స్టోరేజ్", "గిడ్డంగి", "குளிர்பதன", "கோல்ட் ஸ்டோரேஜ்", "கிடங்கு"]
STOCK = ["stock", "depot", "available", "availability", "in store", "उपलब्ध", "स्टॉक", "डिपो", "दुकान", "मिलेगा",
         "कब तक आ", "उपलब्ध आहे", "मिळेल", "డిపో", "స్టాక్", "అందుబాటు", "டிப்போ", "இருப்பு", "கிடைக்குமா"]
BOOK = ["book", "reserve", "बुक", "आरक्षित", "బుక్", "முன்பதிவு"]
OWN_BOOKING = ["my booking", "my bookings", "booking status", "मेरी बुकिंग", "माझी बुकिंग", "माझे बुकिंग",
               "నా బుకింగ్", "என் முன்பதிவு"]
QUINTAL_RE = re.compile(r"(\d+(?:\.\d+)?)\s*(?:q\b|quintals?|qtl|क्विंटल|क्विं|క్వింటా|குவிண்டால்)", re.I)
# question word -> substring of item_name (the Orders Agent's list plus the other depot items)
ITEMS = {**orders.ITEMS, "MOP": ["mop", "potash", "पोटाश"], "sprayer": ["sprayer", "pump", "स्प्रेयर", "पंप"],
         "Trichoderma": ["trichoderma", "ट्राइकोडर्मा"], "Florimectin": ["florimectin"],
         "Quinathrin": ["quinathrin"], "Tebucarb": ["tebucarb"]}


def can_handle(question: str) -> bool:
    return has(question, COLD + STOCK + BOOK)


TEXT: dict[str, dict[str, str]] = {
    "en": {
        "in_stock": "{depot}: {item}: {qty} {unit} in stock, Rs {price} per {unit} (updated {updated}).",
        "out": "{depot}: {item}: out of stock (0 {unit}). Next restock expected on {restock} (updated {updated}).",
        "out_no_date": "{depot}: {item}: out of stock (0 {unit}). No restock date is on record.",
        "which_item": "Which item do you need? {depot} lists {n} items.",
        "no_item": "{depot} has no item matching your question in its stock list.",
        "no_depot": "I could not find a cooperative depot for that place. Depots are in: {districts}.",
        "need_place": "Which village or district? I need it to find the depot or cold store.",
        "facility": "{name} ({id}, {location}): {free} quintals free of {capacity}, rent Rs {rate} per quintal per "
                    "month, for {crops}, minimum booking {min} quintals (updated {updated}).",
        "full": "{name} ({id}) is full: {free} quintals free.",
        "alternatives": "Facilities in {district} with space for {crop}:",
        "no_alternative": "No other facility in {district} has space for {crop} on record.",
        "no_facility": "There is no cold storage facility on record for that place.",
        "cannot_book": "I can check space and rates, but I cannot book or confirm a booking. Bookings are made through "
                       "your field officer or at the facility.",
        "below_min": "Note: {qty} quintals is below the minimum booking of {min} quintals.",
        "booking": "Booking {id}: {commodity}, {qty} quintals at {facility}, {start} to {end}, status {status}, "
                   "amount due Rs {due}.",
        "no_booking": "You have no cold storage bookings on record.",
    },
    "hi": {
        "in_stock": "{depot}: {item}: {qty} {unit} स्टॉक में, Rs {price} प्रति {unit} ({updated} तक की जानकारी)।",
        "out": "{depot}: {item}: स्टॉक खत्म (0 {unit})। अगला स्टॉक {restock} को आने की उम्मीद है ({updated} तक की जानकारी)।",
        "out_no_date": "{depot}: {item}: स्टॉक खत्म (0 {unit})। अगले स्टॉक की कोई तारीख रिकॉर्ड में नहीं है।",
        "which_item": "आपको कौन सा सामान चाहिए? {depot} की सूची में {n} सामान हैं।",
        "no_item": "{depot} की स्टॉक सूची में आपके सवाल से मिलता कोई सामान नहीं है।",
        "no_depot": "उस जगह के लिए सहकारी डिपो नहीं मिला। डिपो इन ज़िलों में हैं: {districts}।",
        "need_place": "कौन सा गाँव या ज़िला? डिपो या कोल्ड स्टोर ढूँढने के लिए यह चाहिए।",
        "facility": "{name} ({id}, {location}): {capacity} में से {free} क्विंटल जगह खाली, किराया Rs {rate} प्रति क्विंटल "
                    "प्रति माह, {crops} के लिए, न्यूनतम बुकिंग {min} क्विंटल ({updated} तक की जानकारी)।",
        "full": "{name} ({id}) भरा हुआ है: {free} क्विंटल खाली।",
        "alternatives": "{district} में {crop} के लिए जगह वाले स्टोर:",
        "no_alternative": "{district} में {crop} के लिए किसी और स्टोर में जगह रिकॉर्ड में नहीं है।",
        "no_facility": "उस जगह के लिए कोई कोल्ड स्टोरेज रिकॉर्ड में नहीं है।",
        "cannot_book": "मैं जगह और किराया देख सकता हूँ, लेकिन बुकिंग नहीं कर सकता और न ही पक्की कर सकता हूँ। बुकिंग "
                       "आपके फील्ड ऑफिसर (field officer) के ज़रिए या स्टोर पर होती है।",
        "below_min": "ध्यान दें: {qty} क्विंटल न्यूनतम बुकिंग {min} क्विंटल से कम है।",
        "booking": "बुकिंग {id}: {commodity}, {qty} क्विंटल, {facility}, {start} से {end}, स्थिति {status}, "
                   "बकाया राशि Rs {due}।",
        "no_booking": "आपकी कोई कोल्ड स्टोरेज बुकिंग रिकॉर्ड में नहीं है।",
    },
    "mr": {
        "in_stock": "{depot}: {item}: {qty} {unit} साठ्यात, Rs {price} प्रति {unit} ({updated} पर्यंतची माहिती).",
        "out": "{depot}: {item}: साठा संपला (0 {unit}). पुढील साठा {restock} रोजी येणे अपेक्षित ({updated} पर्यंतची माहिती).",
        "out_no_date": "{depot}: {item}: साठा संपला (0 {unit}). पुढील साठ्याची तारीख नोंदीत नाही.",
        "which_item": "तुम्हाला कोणती वस्तू हवी आहे? {depot} च्या यादीत {n} वस्तू आहेत.",
        "no_item": "{depot} च्या साठा यादीत तुमच्या प्रश्नाशी जुळणारी वस्तू नाही.",
        "no_depot": "त्या ठिकाणासाठी सहकारी डेपो सापडला नाही. डेपो या जिल्ह्यांत आहेत: {districts}.",
        "need_place": "कोणते गाव किंवा जिल्हा? डेपो किंवा शीतगृह शोधण्यासाठी हे हवे.",
        "facility": "{name} ({id}, {location}): {capacity} पैकी {free} क्विंटल जागा रिकामी, भाडे Rs {rate} प्रति क्विंटल "
                    "प्रति महिना, {crops} साठी, किमान बुकिंग {min} क्विंटल ({updated} पर्यंतची माहिती).",
        "full": "{name} ({id}) भरलेले आहे: {free} क्विंटल रिकामे.",
        "alternatives": "{district} मध्ये {crop} साठी जागा असलेली शीतगृहे:",
        "no_alternative": "{district} मध्ये {crop} साठी इतर कोणत्याही शीतगृहात जागा नोंदीत नाही.",
        "no_facility": "त्या ठिकाणासाठी कोणतेही शीतगृह नोंदीत नाही.",
        "cannot_book": "मी जागा आणि भाडे तपासू शकतो, पण बुकिंग करू किंवा पक्की करू शकत नाही. बुकिंग तुमच्या फील्ड "
                       "ऑफिसरमार्फत (field officer) किंवा शीतगृहावर होते.",
        "below_min": "लक्षात घ्या: {qty} क्विंटल हे किमान बुकिंग {min} क्विंटलपेक्षा कमी आहे.",
        "booking": "बुकिंग {id}: {commodity}, {qty} क्विंटल, {facility}, {start} ते {end}, स्थिती {status}, "
                   "देय रक्कम Rs {due}.",
        "no_booking": "तुमचे कोणतेही शीतगृह बुकिंग नोंदीत नाही.",
    },
    "te": {
        "in_stock": "{depot}: {item}: {qty} {unit} స్టాక్‌లో ఉంది, ఒక్కో {unit}కు Rs {price} ({updated} నాటి సమాచారం).",
        "out": "{depot}: {item}: స్టాక్ లేదు (0 {unit}). తదుపరి స్టాక్ {restock} న రావచ్చు ({updated} నాటి సమాచారం).",
        "out_no_date": "{depot}: {item}: స్టాక్ లేదు (0 {unit}). తదుపరి స్టాక్ తేదీ రికార్డులో లేదు.",
        "which_item": "మీకు ఏ వస్తువు కావాలి? {depot} జాబితాలో {n} వస్తువులు ఉన్నాయి.",
        "no_item": "{depot} స్టాక్ జాబితాలో మీ ప్రశ్నకు సరిపోయే వస్తువు లేదు.",
        "no_depot": "ఆ ప్రదేశానికి సహకార డిపో కనబడలేదు. డిపోలు ఈ జిల్లాల్లో ఉన్నాయి: {districts}.",
        "need_place": "ఏ గ్రామం లేదా జిల్లా? డిపో లేదా శీతల గిడ్డంగి కనుగొనడానికి ఇది కావాలి.",
        "facility": "{name} ({id}, {location}): {capacity} లో {free} క్వింటాళ్ల స్థలం ఖాళీ, అద్దె క్వింటాకు నెలకు Rs {rate}, "
                    "{crops} కోసం, కనీస బుకింగ్ {min} క్వింటాళ్లు ({updated} నాటి సమాచారం).",
        "full": "{name} ({id}) నిండిపోయింది: {free} క్వింటాళ్లు ఖాళీ.",
        "alternatives": "{district} లో {crop} కోసం స్థలం ఉన్న గిడ్డంగులు:",
        "no_alternative": "{district} లో {crop} కోసం మరే గిడ్డంగిలోనూ స్థలం రికార్డులో లేదు.",
        "no_facility": "ఆ ప్రదేశానికి శీతల గిడ్డంగి రికార్డులో లేదు.",
        "cannot_book": "నేను స్థలం, అద్దె చూడగలను, కానీ బుకింగ్ చేయలేను, నిర్ధారించలేను. బుకింగ్ మీ ఫీల్డ్ ఆఫీసర్ "
                       "(field officer) ద్వారా లేదా గిడ్డంగి వద్ద జరుగుతుంది.",
        "below_min": "గమనిక: {qty} క్వింటాళ్లు కనీస బుకింగ్ {min} క్వింటాళ్ల కంటే తక్కువ.",
        "booking": "బుకింగ్ {id}: {commodity}, {qty} క్వింటాళ్లు, {facility}, {start} నుండి {end} వరకు, స్థితి {status}, "
                   "చెల్లించాల్సిన మొత్తం Rs {due}.",
        "no_booking": "మీ పేరున శీతల గిడ్డంగి బుకింగ్ రికార్డులో లేదు.",
    },
    "ta": {
        "in_stock": "{depot}: {item}: {qty} {unit} இருப்பில் உள்ளது, ஒரு {unit}க்கு Rs {price} ({updated} நிலவரம்).",
        "out": "{depot}: {item}: இருப்பு இல்லை (0 {unit}). அடுத்த இருப்பு {restock} அன்று வர வாய்ப்பு ({updated} நிலவரம்).",
        "out_no_date": "{depot}: {item}: இருப்பு இல்லை (0 {unit}). அடுத்த இருப்பு தேதி பதிவில் இல்லை.",
        "which_item": "உங்களுக்கு எந்தப் பொருள் வேண்டும்? {depot} பட்டியலில் {n} பொருட்கள் உள்ளன.",
        "no_item": "{depot} இருப்புப் பட்டியலில் உங்கள் கேள்விக்குப் பொருந்தும் பொருள் இல்லை.",
        "no_depot": "அந்த இடத்துக்குக் கூட்டுறவு டிப்போ இல்லை. டிப்போக்கள் உள்ள மாவட்டங்கள்: {districts}.",
        "need_place": "எந்தக் கிராமம் அல்லது மாவட்டம்? டிப்போ அல்லது குளிர்பதனக் கிடங்கைக் கண்டறிய இது தேவை.",
        "facility": "{name} ({id}, {location}): {capacity} இல் {free} குவிண்டால் இடம் காலி, வாடகை குவிண்டாலுக்கு மாதம் "
                    "Rs {rate}, {crops} க்கு, குறைந்தபட்ச முன்பதிவு {min} குவிண்டால் ({updated} நிலவரம்).",
        "full": "{name} ({id}) நிரம்பியுள்ளது: {free} குவிண்டால் காலி.",
        "alternatives": "{district} இல் {crop} க்கு இடம் உள்ள கிடங்குகள்:",
        "no_alternative": "{district} இல் {crop} க்கு வேறு எந்தக் கிடங்கிலும் இடம் பதிவில் இல்லை.",
        "no_facility": "அந்த இடத்துக்குக் குளிர்பதனக் கிடங்கு பதிவில் இல்லை.",
        "cannot_book": "இடமும் வாடகையும் என்னால் பார்க்க முடியும், ஆனால் முன்பதிவு செய்யவோ உறுதிப்படுத்தவோ முடியாது. "
                       "முன்பதிவு உங்கள் கள அலுவலர் (field officer) மூலம் அல்லது கிடங்கில் நடைபெறும்.",
        "below_min": "குறிப்பு: {qty} குவிண்டால் குறைந்தபட்ச முன்பதிவான {min} குவிண்டாலை விடக் குறைவு.",
        "booking": "முன்பதிவு {id}: {commodity}, {qty} குவிண்டால், {facility}, {start} முதல் {end} வரை, நிலை {status}, "
                   "செலுத்த வேண்டிய தொகை Rs {due}.",
        "no_booking": "உங்கள் பெயரில் குளிர்பதனக் கிடங்கு முன்பதிவு எதுவும் பதிவில் இல்லை.",
    },
}


def _rows(sql: str, args: tuple = ()) -> list[dict[str, Any]]:
    with connect() as conn, conn.cursor() as cur:
        cur.execute(sql, args)
        cols = [d.name for d in cur.description]
        return [dict(zip(cols, r)) for r in cur.fetchall()]


def _ts(v) -> str:
    """Table timestamp in IST (the data pack's time zone)."""
    if hasattr(v, "astimezone"):
        return v.astimezone(NOW.tzinfo).strftime("%Y-%m-%d %H:%M")
    return str(v)


KNOWN_PLACES = [a.lower() for v in list(DISTRICTS.values()) + list(PLACES.values()) for a in v["aliases"]]


def _place(question: str, me: dict | None) -> tuple[str | None, str | None]:
    """(village, district) named in the question, else the caller's own village and district.
    An unknown place name gives (name, None), which matches no depot or cold store."""
    villages, districts = find(question, PLACES), find(question, DISTRICTS)
    if villages or districts:
        return (villages[0] if villages else None), (districts[0] if districts else None)
    other = unknown_place(question, KNOWN_PLACES)
    if other:
        return other, None
    if me:
        return me["village"], me["district"]
    return None, None


# ---- depot stock -------------------------------------------------------------

def _items(question: str) -> list[str]:
    q = question.lower()
    terms = [name for name, words in ITEMS.items() if any(w.lower() in q for w in words)]
    if "seed" in terms:
        terms += find(question, COMMODITIES)
    return terms


def _stock(question: str, lang: str, me: dict | None) -> dict[str, Any]:
    t = pick(TEXT, lang)
    village, district = _place(question, me)
    if not (village or district):
        return result(t["need_place"], [], "needs_info")
    depots = _rows("SELECT depot_id, name, district, villages_served FROM kv.depots ORDER BY depot_id")
    depot = next((d for d in depots if village and village in d["villages_served"].split("|")), None) or \
        next((d for d in depots if district and d["district"] == district), None)
    if depot is None:
        return result(t["no_depot"].format(districts=", ".join(d["district"] for d in depots)), [table("depots")])
    stock = _rows("SELECT item_id, item_name, unit, qty_available, price_rs_per_unit, next_restock_date, last_updated "
                  "FROM kv.depot_inventory WHERE depot_id = %s ORDER BY item_id", (depot["depot_id"],))
    terms = _items(question)
    if not terms:
        return result(t["which_item"].format(depot=depot["name"], n=len(stock)),
                      [table("depot_inventory", depot_id=depot["depot_id"])], "needs_info")
    rows = [r for r in stock if all(term.lower() in r["item_name"].lower() for term in terms)]
    if not rows:
        return result(t["no_item"].format(depot=depot["name"]), [table("depot_inventory", depot_id=depot["depot_id"])])
    lines, sources = [], []
    for r in rows:
        f = dict(depot=depot["name"], item=r["item_name"], unit=r["unit"], updated=_ts(r["last_updated"]))
        if float(r["qty_available"]) > 0:
            lines.append(t["in_stock"].format(qty=num(r["qty_available"]), price=num(r["price_rs_per_unit"]), **f))
        elif r["next_restock_date"]:
            lines.append(t["out"].format(restock=r["next_restock_date"].isoformat(), **f))
        else:
            lines.append(t["out_no_date"].format(**f))
        sources.append(table("depot_inventory", depot_id=depot["depot_id"], item_id=r["item_id"]))
    if any(float(r["qty_available"]) == 0 for r in rows):
        sources.append(doc(ORDER_POLICY, "4. Delivery time"))
    return result("\n".join(lines), sources)


# ---- cold storage --------------------------------------------------------------

def _facility_line(t: dict, f: dict) -> str:
    return t["facility"].format(name=f["name"], id=f["facility_id"], location=f["location"], free=num(f["free_quintal"]),
                                capacity=num(f["capacity_quintal"]), rate=num(f["rate_rs_per_quintal_per_month"]),
                                crops=f["suitable_for"].replace("|", ", "), min=num(f["min_booking_quintal"]),
                                updated=_ts(f["last_updated"]))


def _cold_storage(question: str, lang: str, me: dict | None, booking_request: bool) -> dict[str, Any]:
    t = pick(TEXT, lang)
    all_f = _rows("SELECT * FROM kv.cold_storage ORDER BY facility_id")
    q = question.lower()
    village, district = _place(question, me)
    named = [f for f in all_f if f["location"] == village or f["name"].split()[0].lower() in q]
    chosen = named or [f for f in all_f if district and f["district"] == district]
    if not chosen:
        return result(t["no_facility"] if (village or district) else t["need_place"], [table("cold_storage")],
                      "ok" if (village or district) else "needs_info")
    crops = find(question, COMMODITIES)
    crop = crops[0] if crops else None
    if crop:
        chosen = [f for f in chosen if crop in f["suitable_for"].split("|")] or chosen

    lines, sources = [], [table("cold_storage", facility_id=f["facility_id"]) for f in chosen]
    full = [f for f in chosen if float(f["free_quintal"]) <= 0]
    for f in chosen:
        lines.append(t["full"].format(name=f["name"], id=f["facility_id"], free=num(f["free_quintal"]))
                     if f in full else _facility_line(t, f))
    if full and named:  # policy §5: point to facilities with space for the same crop
        f0 = full[0]
        want = crop or f0["suitable_for"].split("|")[0]
        alts = [f for f in all_f if f["district"] == f0["district"] and f not in chosen
                and float(f["free_quintal"]) > 0 and want in f["suitable_for"].split("|")]
        if alts:
            lines.append(t["alternatives"].format(district=f0["district"], crop=want))
            lines += [_facility_line(t, f) for f in alts]
            sources += [table("cold_storage", facility_id=f["facility_id"]) for f in alts]
        else:
            lines.append(t["no_alternative"].format(district=f0["district"], crop=want))
        sources.append(doc(CS_POLICY, "Introduction", rule=5))
    if booking_request:
        m = QUINTAL_RE.search(question)
        if m and chosen and float(m.group(1)) < float(chosen[0]["min_booking_quintal"]):
            lines.append(t["below_min"].format(qty=m.group(1), min=num(chosen[0]["min_booking_quintal"])))
        lines.append(t["cannot_book"])
        sources.append(doc(CS_POLICY, "Introduction", rule=7))
    return result("\n".join(lines), sources)


def _bookings(lang: str, farmer_id: str) -> dict[str, Any]:
    t = pick(TEXT, lang)
    rows = _rows("SELECT b.*, c.name AS facility FROM kv.storage_bookings b JOIN kv.cold_storage c "
                 "ON c.facility_id = b.facility_id WHERE b.farmer_id = %s ORDER BY b.from_date", (farmer_id,))
    if not rows:
        return result(t["no_booking"], [table("storage_bookings", farmer_id="self", rows=0)])
    lines = [t["booking"].format(id=r["booking_id"], commodity=r["commodity"], qty=num(r["quantity_quintal"]),
                                 facility=r["facility"], start=r["from_date"].isoformat(), end=r["to_date"].isoformat(),
                                 status=r["status"], due=num(r["amount_due_rs"])) for r in rows]
    return result("\n".join(lines), [table("storage_bookings", booking_id=r["booking_id"]) for r in rows])


# ---- entry point -------------------------------------------------------------------

def answer(question: str, lang: str, farmer_id: str | None = None) -> dict[str, Any]:
    me = farmer(farmer_id) if farmer_id else None
    if farmer_id and me is None:
        return result(pick(UNKNOWN_FARMER, lang), [], "needs_login")
    cold, stock = has(question, COLD), has(question, STOCK)

    if has(question, OWN_BOOKING):
        if not farmer_id:
            return result(pick(LOGIN, lang), [], "needs_login")
        return _bookings(lang, farmer_id)
    if cold or (has(question, BOOK) and not stock):
        return _cold_storage(question, lang, me, booking_request=has(question, BOOK))
    if orders.can_handle(question) and not stock:
        if not farmer_id:  # same guard as the orchestrator's orders node: no farmer_id, no orders query
            return result(pick(orders.TEXT, lang)["login"], [], "needs_login")
        r = orders.answer(question, lang, farmer_id)
        return result(r["answer"], r.get("sources", []), r.get("status", "ok"))
    return _stock(question, lang, me)
