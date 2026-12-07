"""Finance Agent: the caller's own loans, member account (ledger) and insurance claims.

Data: kv.loans, kv.ledger, kv.insurance_claims, always filtered on the caller's farmer_id
(another farmer's rows are never read). Rules and wording limits come from the KCC loan
guide §5, the crop insurance guide §5 and the member payments policy:
  - may tell: limit, outstanding, next due date and amount, overdue status, interest rules,
    claim status, approved amount, payment date, account balance and ledger lines;
  - must not: advise taking a new loan, skipping a payment or borrowing elsewhere, promise a
    waiver or rescheduling, promise a claim amount before approval, or share anyone else's
    record. Such requests (and disputes) go to the field officer: status "escalated", and the
    orchestrator records a hand-off for the field officer.
Every number in an answer is a table value. Record answers are deterministic templates and
are never sent to Gemini; only general questions about the finance documents use the
grounded document answer (kisanvaani/grounded.py), with a quoted-excerpt fallback.
"""
from __future__ import annotations

import logging
from typing import Any

from kisanvaani import grounded
from kisanvaani.agents import orders
from kisanvaani.agents.common import LOGIN, UNKNOWN_FARMER, doc, farmer, has, num, pick, result, rs, table
from kisanvaani.db import connect

log = logging.getLogger(__name__)

KCC = "knowledge/schemes/kcc_loan_guide.md"
INS = "knowledge/schemes/crop_insurance_claims_guide.docx"
PAY = "knowledge/cooperative/member_payments_policy.pdf"
ORDERING = "knowledge/cooperative/input_ordering_policy.docx"
FINANCE_DOCS = ["KB-FIN-KCC-EN", "KB-FIN-INS-EN", "KB-COOP-PAY-EN"]

WAIVER = ["waive", "waiver", "maaf", "माफ़ी", "माफी", "माफ कर", "माफ़ कर", "మాఫీ", "தள்ளுபடி"]
ADVICE = ["moneylender", "money lender", "sahukar", "sahukaar", "साहूकार", "सावकार", "borrow", "udhaar", "udhar",
          "उधार", "should i take", "take a loan", "take another loan", "new loan", "le lu", "le loon", "ले लूँ", "ले लूं",
          "ले लू", "skip", "reschedul", "मुदतवाढ", "అప్పు తీసుకో", "கடன் வாங்கலாமா"]
DISPUTE = ["dispute", "appeal", "wrong deduction", "galat", "गलत", "शिकायत", "complaint", "अपील", "चुकीची", "తప్పు",
           "தவறு"]
INSURANCE = ["insurance", "claim", "bima", "beema", "बीमा", "विमा", "विम्या", "दावा", "दाव्या", "pmfby", "బీమా", "క్లెయిమ్",
             "காப்பீ", "க்ளெய்ம்"]
LEDGER = ["balance", "account", "ledger", "khata", "khate", "खाते", "खाता", "पैसा", "पैसे",
          "कट ", "कट गए", "deduct", "शिल्लक", "जमा", "ఖాతా", "బ్యాలెన్స్", "கணக்க", "இருப்பு", "பாக்கி"]
# "கணக்க" is the stem of கணக்கு ("account") and its forms: கணக்கில் ("in the account"), கணக்கை
LOAN = ["loan", "kcc", "केसीसी", "किस्त", "kist", "emi", "instal", "due", "overdue", "repay", "interest", "byaj",
        "ब्याज", "कर्ज", "लोन", "हप्ता", "व्याज", "రుణ", "వాయిదా", "వడ్డీ", "கடன்", "தவணை", "வட்டி"]
INTEREST = ["interest", "byaj", "ब्याज", "व्याज", "వడ్డీ", "வட்டி", "before the due", "on time"]


# Words that make a question about the caller's own records (else: a general document question).
SELF = ["my ", " my", "mera", "meri", "mere", "मेरा", "मेरी", "मेरे", "मुझे", "माझ", "मला", "నా ", "నాకు", "என் ",
        "எனக்கு", "என்னுடைய"]


def can_handle(question: str) -> bool:
    return has(question, WAIVER + ADVICE + DISPUTE + INSURANCE + LOAN +
               ["ledger", "account balance", "my account", "deduct", "खाते", "खाता", "ఖాతా", "கணக்க", "பாக்கி"])


TEXT: dict[str, dict[str, str]] = {
    "en": {
        "loan_head": "Your {type} ({loan_id}): limit {limit}, outstanding {outstanding}.",
        "regular": "Next instalment: {amount} due on {date}. Status: {status}.",
        "overdue": "Status: {status}, {days} days. The instalment of {amount} was due on {date}.",
        "talk_fo": "If you cannot repay, talk to your field officer. Only the bank can approve rescheduling.",
        "interest": "Interest: {rate}% a year. If the instalment is repaid on or before the due date ({date}), "
                    "the effective rate is {prompt}% a year; after the due date, {rate}% applies to the whole period.",
        "no_loan": "You have no loan on record.",
        "balance": "Your member account balance: {bal} (as of {date}).",
        "pending": "Pending: {amount} on {date} ({desc}). This has not yet been sent to your bank account.",
        "txn": "{date}: {kind} {amount}, {desc}.",
        "debit": "debit", "credit": "credit",
        "no_ledger": "There are no entries in your member account.",
        "no_match": "I found no matching entry in your member account.",
        "credit_rule": "An order on member credit is debited to your member account when you order, before "
                       "delivery, and adjusted against your next produce payment.",
        "claim_head": "Claim {id} ({crop}, {season}, cause: {cause}): status {status}.",
        "claim_paid": "Approved {amount} ({pct}% loss assessed), paid on {date}.",
        "claim_approved": "Approved {amount}; payment is pending.",
        "claim_wait": "No amount is fixed until the claim is approved.",
        "claim_rejected": "Reason: {reason}. You can appeal through your field officer.",
        "no_claims": "You have no insurance claims on record.",
        "refuse": "I cannot advise you to take or skip a loan, borrow from anyone, or promise a waiver or "
                  "rescheduling. Please talk to your field officer, who can take this to the bank.",
        "dispute": "I cannot settle disputes about payments or claims. Please raise it with your field officer.",
        "no_docs": "The finance documents do not answer this, so I cannot advise. Please ask your field officer.",
    },
    "hi": {
        "loan_head": "आपका {type} ({loan_id}): सीमा {limit}, बकाया राशि {outstanding}।",
        "regular": "अगली किस्त: {amount}, {date} तक। स्थिति: {status}।",
        "overdue": "स्थिति: {status} (किस्त की तारीख निकल चुकी), {days} दिन। {amount} की किस्त {date} को देय थी।",
        "talk_fo": "अगर आप नहीं चुका सकते तो अपने फील्ड ऑफिसर (field officer) से बात करें। किस्त आगे बढ़ाने का फ़ैसला केवल बैंक करता है।",
        "interest": "ब्याज: {rate}% सालाना। अगर किस्त देय तारीख ({date}) तक या उससे पहले चुका दें, तो प्रभावी दर "
                    "{prompt}% सालाना है; तारीख के बाद पूरी अवधि पर {rate}% लगता है।",
        "no_loan": "आपके नाम कोई कर्ज़ रिकॉर्ड में नहीं है।",
        "balance": "आपके सदस्य खाते में शेष राशि: {bal} ({date} तक)।",
        "pending": "बाकी भुगतान: {amount}, {date} ({desc})। यह अभी आपके बैंक खाते में नहीं भेजा गया है (pending)।",
        "txn": "{date}: {kind} {amount}, {desc}।",
        "debit": "कटौती", "credit": "जमा",
        "no_ledger": "आपके सदस्य खाते में कोई प्रविष्टि नहीं है।",
        "no_match": "आपके सदस्य खाते में ऐसी कोई प्रविष्टि नहीं मिली।",
        "credit_rule": "मेंबर क्रेडिट (member credit) पर दिए गए ऑर्डर का पैसा ऑर्डर करते समय, डिलीवरी से पहले, "
                       "आपके सदस्य खाते से कटता है और अगले उपज भुगतान में समायोजित होता है।",
        "claim_head": "दावा {id} ({crop}, {season}, कारण: {cause}): स्थिति {status}।",
        "claim_paid": "स्वीकृत राशि {amount} ({pct}% नुकसान आँका गया), {date} को भुगतान हुआ।",
        "claim_approved": "स्वीकृत राशि {amount}; भुगतान बाकी है।",
        "claim_wait": "दावा स्वीकृत होने तक कोई राशि तय नहीं होती।",
        "claim_rejected": "कारण: {reason}। आप अपने फील्ड ऑफिसर के ज़रिए अपील कर सकते हैं।",
        "no_claims": "आपका कोई बीमा दावा रिकॉर्ड में नहीं है।",
        "refuse": "मैं कर्ज़ लेने या किस्त छोड़ने, किसी और से उधार लेने की सलाह नहीं दे सकता, न ही माफ़ी या किस्त आगे "
                  "बढ़ाने का वादा कर सकता हूँ। कृपया अपने फील्ड ऑफिसर (field officer) से बात करें, वे बैंक तक बात पहुँचा सकते हैं।",
        "dispute": "भुगतान या दावे के विवाद मैं नहीं सुलझा सकता। कृपया अपने फील्ड ऑफिसर (field officer) को बताएँ।",
        "no_docs": "वित्त दस्तावेज़ों में इसका जवाब नहीं है, इसलिए मैं सलाह नहीं दे सकता। कृपया अपने फील्ड ऑफिसर से पूछें।",
    },
    "mr": {
        "loan_head": "तुमचे {type} ({loan_id}): मर्यादा {limit}, थकबाकी रक्कम {outstanding}.",
        "regular": "पुढील हप्ता: {amount}, {date} पर्यंत. स्थिती: {status}.",
        "overdue": "स्थिती: {status} (हप्त्याची तारीख उलटली), {days} दिवस. {amount} चा हप्ता {date} रोजी देय होता.",
        "talk_fo": "परतफेड शक्य नसल्यास तुमच्या फील्ड ऑफिसरशी (field officer) बोला. फेरनियोजनाचा निर्णय फक्त बँक घेते.",
        "interest": "व्याज: वार्षिक {rate}%. हप्ता देय तारखेपर्यंत ({date}) भरल्यास प्रभावी दर वार्षिक {prompt}% आहे; "
                    "तारखेनंतर संपूर्ण कालावधीवर {rate}% लागतो.",
        "no_loan": "तुमच्या नावावर कोणतेही कर्ज नोंदीत नाही.",
        "balance": "तुमच्या सभासद खात्यातील शिल्लक: {bal} ({date} पर्यंत).",
        "pending": "प्रलंबित: {amount}, {date} ({desc}). ही रक्कम अजून तुमच्या बँक खात्यात पाठवलेली नाही (pending).",
        "txn": "{date}: {kind} {amount}, {desc}.",
        "debit": "कपात", "credit": "जमा",
        "no_ledger": "तुमच्या सभासद खात्यात कोणतीही नोंद नाही.",
        "no_match": "तुमच्या सभासद खात्यात अशी नोंद सापडली नाही.",
        "credit_rule": "सभासद क्रेडिटवर (member credit) दिलेल्या ऑर्डरची रक्कम ऑर्डर करतानाच, डिलिव्हरीपूर्वी, "
                       "तुमच्या सभासद खात्यातून वजा होते आणि पुढील शेतमाल पेमेंटमध्ये समायोजित केली जाते.",
        "claim_head": "दावा {id} ({crop}, {season}, कारण: {cause}): स्थिती {status}.",
        "claim_paid": "मंजूर रक्कम {amount} ({pct}% नुकसान ठरले), {date} रोजी जमा झाली.",
        "claim_approved": "मंजूर रक्कम {amount}; रक्कम जमा होणे बाकी आहे.",
        "claim_wait": "दावा मंजूर होईपर्यंत कोणतीही रक्कम ठरत नाही.",
        "claim_rejected": "कारण: {reason}. तुम्ही फील्ड ऑफिसरमार्फत अपील करू शकता.",
        "no_claims": "तुमचा कोणताही विमा दावा नोंदीत नाही.",
        "refuse": "कर्ज घ्यावे किंवा हप्ता चुकवावा, कोणाकडून उसने घ्यावे असा सल्ला मी देऊ शकत नाही, किंवा माफी वा "
                  "फेरनियोजनाचे आश्वासन देऊ शकत नाही. कृपया तुमच्या फील्ड ऑफिसरशी (field officer) बोला, ते बँकेपर्यंत विषय नेऊ शकतात.",
        "dispute": "पेमेंट किंवा दाव्याचे वाद मी सोडवू शकत नाही. कृपया तुमच्या फील्ड ऑफिसरकडे (field officer) तक्रार करा.",
        "no_docs": "वित्त दस्तऐवजांमध्ये याचे उत्तर नाही, त्यामुळे मी सल्ला देऊ शकत नाही. कृपया फील्ड ऑफिसरना विचारा.",
    },
    "te": {
        "loan_head": "మీ {type} ({loan_id}): పరిమితి {limit}, బకాయి {outstanding}.",
        "regular": "తదుపరి వాయిదా: {amount}, {date} లోపు. స్థితి: {status}.",
        "overdue": "స్థితి: {status} (గడువు దాటింది), {days} రోజులు. {amount} వాయిదా {date} నాటికి చెల్లించాల్సి ఉంది.",
        "talk_fo": "చెల్లించలేకపోతే మీ ఫీల్డ్ ఆఫీసర్‌తో (field officer) మాట్లాడండి. గడువు మార్పును బ్యాంకు మాత్రమే ఆమోదించగలదు.",
        "interest": "వడ్డీ: సంవత్సరానికి {rate}%. గడువు తేదీ ({date}) లోపు వాయిదా చెల్లిస్తే వాస్తవ రేటు సంవత్సరానికి "
                    "{prompt}%; గడువు దాటితే మొత్తం కాలానికి {rate}% వర్తిస్తుంది.",
        "no_loan": "మీ పేరున ఏ రుణమూ రికార్డులో లేదు.",
        "balance": "మీ సభ్య ఖాతా నిల్వ: {bal} ({date} నాటికి).",
        "pending": "పెండింగ్: {amount}, {date} ({desc}). ఇది ఇంకా మీ బ్యాంకు ఖాతాకు పంపలేదు (pending).",
        "txn": "{date}: {kind} {amount}, {desc}.",
        "debit": "డెబిట్", "credit": "క్రెడిట్",
        "no_ledger": "మీ సభ్య ఖాతాలో ఎలాంటి నమోదులు లేవు.",
        "no_match": "మీ సభ్య ఖాతాలో అలాంటి నమోదు కనబడలేదు.",
        "credit_rule": "మెంబర్ క్రెడిట్‌పై (member credit) చేసిన ఆర్డర్ మొత్తం ఆర్డర్ చేసినప్పుడే, డెలివరీకి ముందే, "
                       "మీ సభ్య ఖాతా నుండి తీసివేయబడుతుంది; తర్వాతి పంట చెల్లింపులో సర్దుబాటు చేయబడుతుంది.",
        "claim_head": "క్లెయిమ్ {id} ({crop}, {season}, కారణం: {cause}): స్థితి {status}.",
        "claim_paid": "ఆమోదించిన మొత్తం {amount} ({pct}% నష్టం అంచనా), {date} న చెల్లించారు.",
        "claim_approved": "ఆమోదించిన మొత్తం {amount}; చెల్లింపు పెండింగ్‌లో ఉంది.",
        "claim_wait": "క్లెయిమ్ ఆమోదం పొందే వరకు ఏ మొత్తమూ నిర్ణయం కాదు.",
        "claim_rejected": "కారణం: {reason}. మీ ఫీల్డ్ ఆఫీసర్ ద్వారా అప్పీల్ చేయవచ్చు.",
        "no_claims": "మీ పేరున ఏ బీమా క్లెయిమ్ రికార్డులో లేదు.",
        "refuse": "రుణం తీసుకోమని లేదా వాయిదా మానేయమని, ఇతరుల నుండి అప్పు తీసుకోమని నేను సలహా ఇవ్వలేను; మాఫీ లేదా "
                  "గడువు మార్పు హామీ ఇవ్వలేను. దయచేసి మీ ఫీల్డ్ ఆఫీసర్‌తో (field officer) మాట్లాడండి.",
        "dispute": "చెల్లింపులు లేదా క్లెయిమ్‌ల వివాదాలను నేను పరిష్కరించలేను. దయచేసి మీ ఫీల్డ్ ఆఫీసర్‌కు (field officer) తెలియజేయండి.",
        "no_docs": "ఆర్థిక పత్రాల్లో దీనికి సమాధానం లేదు, కాబట్టి సలహా ఇవ్వలేను. మీ ఫీల్డ్ ఆఫీసర్‌ను అడగండి.",
    },
    "ta": {
        "loan_head": "உங்கள் {type} ({loan_id}): வரம்பு {limit}, நிலுவை {outstanding}.",
        "regular": "அடுத்த தவணை: {amount}, {date} க்குள். நிலை: {status}.",
        "overdue": "நிலை: {status} (கெடு தாண்டியது), {days} நாட்கள். {amount} தவணை {date} அன்று செலுத்த வேண்டியிருந்தது.",
        "talk_fo": "செலுத்த முடியாவிட்டால் உங்கள் கள அலுவலரிடம் (field officer) பேசுங்கள். கெடு மாற்றத்தை வங்கி மட்டுமே அனுமதிக்க முடியும்.",
        "interest": "வட்டி: ஆண்டுக்கு {rate}%. கெடு தேதிக்குள் ({date}) தவணை செலுத்தினால் உண்மையான வட்டி ஆண்டுக்கு "
                    "{prompt}%; கெடுவுக்குப் பிறகு முழு காலத்துக்கும் {rate}% பொருந்தும்.",
        "no_loan": "உங்கள் பெயரில் கடன் எதுவும் பதிவில் இல்லை.",
        "balance": "உங்கள் உறுப்பினர் கணக்கு இருப்பு: {bal} ({date} நிலவரப்படி).",
        "pending": "நிலுவையில்: {amount}, {date} ({desc}). இது இன்னும் உங்கள் வங்கிக் கணக்குக்கு அனுப்பப்படவில்லை (pending).",
        "txn": "{date}: {kind} {amount}, {desc}.",
        "debit": "பற்று", "credit": "வரவு",
        "no_ledger": "உங்கள் உறுப்பினர் கணக்கில் பதிவுகள் இல்லை.",
        "no_match": "உங்கள் உறுப்பினர் கணக்கில் அப்படி ஒரு பதிவு இல்லை.",
        "credit_rule": "உறுப்பினர் கடனில் (member credit) செய்த ஆர்டரின் தொகை ஆர்டர் செய்யும்போதே, டெலிவரிக்கு "
                       "முன்பே, உங்கள் உறுப்பினர் கணக்கிலிருந்து கழிக்கப்படும்; அடுத்த விளைபொருள் பணத்தில் சரிசெய்யப்படும்.",
        "claim_head": "கோரிக்கை {id} ({crop}, {season}, காரணம்: {cause}): நிலை {status}.",
        "claim_paid": "அனுமதிக்கப்பட்ட தொகை {amount} ({pct}% இழப்பு மதிப்பீடு), {date} அன்று செலுத்தப்பட்டது.",
        "claim_approved": "அனுமதிக்கப்பட்ட தொகை {amount}; பணம் இன்னும் செலுத்தப்படவில்லை.",
        "claim_wait": "கோரிக்கை அனுமதிக்கப்படும் வரை எந்தத் தொகையும் முடிவாகாது.",
        "claim_rejected": "காரணம்: {reason}. உங்கள் கள அலுவலர் மூலம் மேல்முறையீடு செய்யலாம்.",
        "no_claims": "உங்கள் பெயரில் காப்பீட்டுக் கோரிக்கை எதுவும் பதிவில் இல்லை.",
        "refuse": "கடன் வாங்கவோ தவணையைத் தவிர்க்கவோ, பிறரிடம் கடன் வாங்கவோ நான் ஆலோசனை கூற முடியாது; தள்ளுபடி அல்லது "
                  "கெடு மாற்றத்தை உறுதியளிக்க முடியாது. உங்கள் கள அலுவலரிடம் (field officer) பேசுங்கள்.",
        "dispute": "பணம் அல்லது கோரிக்கை தொடர்பான பிரச்சினைகளை என்னால் தீர்க்க முடியாது. உங்கள் கள அலுவலரிடம் (field officer) தெரிவியுங்கள்.",
        "no_docs": "நிதி ஆவணங்களில் இதற்குப் பதில் இல்லை, எனவே ஆலோசனை கூற முடியாது. உங்கள் கள அலுவலரிடம் கேளுங்கள்.",
    },
}


def _rows(sql: str, args: tuple) -> list[dict[str, Any]]:
    with connect() as conn, conn.cursor() as cur:
        cur.execute(sql, args)
        cols = [d.name for d in cur.description]
        return [dict(zip(cols, r)) for r in cur.fetchall()]


# ---- topics ---------------------------------------------------------------

def _loans(question: str, lang: str, farmer_id: str) -> dict[str, Any]:
    t = pick(TEXT, lang)
    loans = _rows("SELECT * FROM kv.loans WHERE farmer_id = %s ORDER BY loan_id", (farmer_id,))
    if not loans:
        return result(t["no_loan"], [table("loans", farmer_id="self", rows=0)])
    lines: list[str] = []
    sources: list[dict] = []
    interest = has(question, INTEREST)
    for r in loans:
        lines.append(t["loan_head"].format(type=r["type"], loan_id=r["loan_id"], limit=rs(r["sanctioned_limit_rs"]),
                                           outstanding=rs(r["outstanding_rs"])))
        due = dict(amount=rs(r["next_due_amount_rs"]), date=r["next_due_date"].isoformat(), status=r["status"])
        if r["status"] == "overdue":
            lines.append(t["overdue"].format(days=r["days_overdue"], **due))
            lines.append(t["talk_fo"])
            sources.append(doc(KCC, "4. If you cannot repay on time"))
        else:
            lines.append(t["regular"].format(**due))
        if interest:
            lines.append(t["interest"].format(rate=num(r["interest_rate_pct"]), prompt=num(r["prompt_repayment_rate_pct"]),
                                              date=r["next_due_date"].isoformat()))
        sources.insert(0, table("loans", loan_id=r["loan_id"]))
    sources.append(doc(KCC, "2. Interest" if interest else "3. Due dates"))
    return result("\n".join(lines), sources)


ITEM_WORDS = {**orders.ITEMS, "MOP": ["mop", "potash"]}


def _ledger(question: str, lang: str, farmer_id: str) -> dict[str, Any]:
    t = pick(TEXT, lang)
    rows = _rows("SELECT * FROM kv.ledger WHERE farmer_id = %s ORDER BY date, txn_id", (farmer_id,))
    if not rows:
        return result(t["no_ledger"], [table("ledger", farmer_id="self", rows=0)])

    def line(r: dict) -> str:
        amt = float(r["amount_rs"])
        return t["txn"].format(date=r["date"].isoformat(), kind=t["debit"] if amt < 0 else t["credit"],
                               amount=rs(abs(amt)), desc=r["description"])

    q = question.lower()
    items = [name for name, words in ITEM_WORDS.items() if any(w.lower() in q for w in words)]
    m = orders.ORDER_ID.search(question)
    if m or items:  # e.g. "was money taken for my DAP?"
        hits = [r for r in rows if (m and (r["reference"] or "").upper() == m.group(0).upper())
                or any(i.lower() in r["description"].lower() for i in items)]
        if not hits:
            return result(t["no_match"], [table("ledger", farmer_id="self")])
        lines = [line(r) for r in hits]
        sources = [table("ledger", txn_id=r["txn_id"]) for r in hits]
        refs = list(dict.fromkeys(r["reference"] for r in hits if r["reference"]))
        for ref in refs:
            o = orders.answer(ref, lang, farmer_id)  # the caller's own order, same privacy filter
            if o["sources"]:
                lines.append(o["answer"])
                sources += o["sources"]
        # "The item has not come, so why was money taken?" (eval Q048): an order on member credit is
        # debited when it is placed. The rule is the Input Ordering Policy's, so it is quoted and cited.
        on_credit = _rows("SELECT order_id FROM kv.orders WHERE farmer_id = %s AND order_id = ANY(%s) "
                          "AND payment_mode = 'member_credit'", (farmer_id, refs)) if refs else []
        if on_credit:
            lines.append(t["credit_rule"])
            sources.append(doc(ORDERING, "2. Payment"))
        sources.append(doc(PAY, "3. Deductions"))
        return result("\n".join(lines), sources)

    last = rows[-1]
    lines = [t["balance"].format(bal=rs(last["member_account_balance_rs"]), date=last["date"].isoformat())]
    sources = [table("ledger", txn_id=last["txn_id"]), doc(PAY, "4. Member account balance")]
    pending = [r for r in rows if "pending" in r["description"].lower()]
    for r in pending:
        lines.append(t["pending"].format(amount=rs(r["amount_rs"]), date=r["date"].isoformat(), desc=r["description"]))
        sources.append(table("ledger", txn_id=r["txn_id"]))
    if pending:
        sources.append(doc(PAY, "2. Payment timeline"))
    for r in rows[-3:]:
        if r not in pending:
            lines.append(line(r))
    return result("\n".join(lines), sources)


def _claims(lang: str, farmer_id: str) -> dict[str, Any]:
    t = pick(TEXT, lang)
    rows = _rows("SELECT * FROM kv.insurance_claims WHERE farmer_id = %s ORDER BY loss_reported_on DESC", (farmer_id,))
    if not rows:
        return result(t["no_claims"], [table("insurance_claims", farmer_id="self", rows=0)])
    lines, sources = [], []
    for r in rows:
        lines.append(t["claim_head"].format(id=r["claim_id"], crop=r["crop"], season=r["season"], cause=r["cause"],
                                            status=r["status"]))
        if r["status"] == "paid":
            lines.append(t["claim_paid"].format(amount=rs(r["approved_amount_rs"]), pct=num(r["assessed_loss_pct"]),
                                                date=r["paid_on"].isoformat() if r["paid_on"] else "?"))
        elif r["status"] == "approved":
            lines.append(t["claim_approved"].format(amount=rs(r["approved_amount_rs"])))
        elif r["status"] == "rejected":
            lines.append(t["claim_rejected"].format(reason=r["rejection_reason"] or "-"))
        else:  # submitted / under_survey: never promise an amount (insurance guide §5)
            lines.append(t["claim_wait"])
        sources.append(table("insurance_claims", claim_id=r["claim_id"]))
    sources += [doc(INS, "4. Claim statuses"), doc(INS, "5. What the assistant may and may not say")]
    return result("\n".join(lines), sources)


def _documents(question: str, lang: str) -> dict[str, Any]:
    t = pick(TEXT, lang)
    text, hits, cited = grounded.doc_answer(question, lang, {"doc_id": {"$in": FINANCE_DOCS}}, label="finance")
    if text:
        return result(text, [grounded.hit_source(h) for h in cited])
    if hits:  # Gemini unavailable or reply rejected: quote the best section as written
        return result(grounded.excerpt(hits, lang), [grounded.hit_source(hits[0])])
    return result(t["no_docs"], [], "escalated", escalation_reason="missing_evidence")


# ---- entry point --------------------------------------------------------------

def answer(question: str, lang: str, farmer_id: str | None = None) -> dict[str, Any]:
    t = pick(TEXT, lang)
    refer = [doc(KCC, "4. If you cannot repay on time"), doc(KCC, "5. What the assistant may and may not say")]
    # Requests the guides forbid answering go to the field officer, before any record is read.
    if has(question, WAIVER):
        return result(t["refuse"], refer, "escalated", escalation_reason="waiver_request", escalate_to="field_officer")
    if has(question, ADVICE):
        return result(t["refuse"], refer, "escalated", escalation_reason="financial_advice",
                      escalate_to="field_officer")
    if has(question, DISPUTE):
        return result(t["dispute"], [doc(PAY, "5. Disputes"), doc(INS, "5. What the assistant may and may not say")],
                      "escalated", escalation_reason="dispute", escalate_to="field_officer")

    topic = ("insurance" if has(question, INSURANCE) else "ledger" if has(question, LEDGER)
             else "loan" if has(question, LOAN) else None)
    # A question naming the farmer whose records we may read is a record question too: a field
    # officer asks "the loan status of farmer F0023", never "my loan" (roles.py authorised it;
    # a farmer naming another ID is refused by privacy.py before reaching any agent).
    about_records = has(question, SELF) or (farmer_id and farmer_id.lower() in question.lower())
    if topic is None or not about_records:  # general rules: from the finance documents
        return _documents(question, lang)
    if not farmer_id:
        return result(pick(LOGIN, lang), [], "needs_login")
    if farmer(farmer_id) is None:
        return result(pick(UNKNOWN_FARMER, lang), [], "needs_login")
    if topic == "insurance":
        return _claims(lang, farmer_id)
    if topic == "ledger":
        return _ledger(question, lang, farmer_id)
    return _loans(question, lang, farmer_id)
