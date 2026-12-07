"""Retrieval benchmark: does search() find the right document for questions asked in different ways?

40 questions written by hand for this check (not taken from the question bank, which would be
circular): everyday wording, local pest names, romanised Hindi, and all five app languages, each with
the document that answers it. Reports hit@1 and hit@3 by document, single-query vs multi-query.

    python scripts/retrieval_benchmark.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

COT, SOY, PAD = "KB-CROP-COT-EN", "KB-CROP-SOY-HI", "KB-CROP-PAD-EN"
INS, KCC, ONI = "KB-FIN-INS-EN", "KB-FIN-KCC-EN", "KB-CROP-ONI-MR"
DRIP, ORD, PAY = "KB-SCH-DRIP-2026", "KB-COOP-ORD-EN", "KB-COOP-PAY-EN"
SAFE, CS = "KB-COOP-SAFE-EN", "KB-COOP-CS-EN"

CASES = [
    ("en", "my cotton bolls have small holes and pink worms inside", COT),
    ("hi-en", "kapas me gulabi sundi lag gayi, kya karu", COT),
    ("hi", "कपास में गुलाबी सुंडी का इलाज बताओ", COT),
    ("te", "పత్తి కాయల్లో గులాబీ పురుగు వస్తే ఏం చేయాలి", COT),
    ("mr", "कापसाच्या बोंडात गुलाबी अळी दिसते आहे", COT),
    ("en", "tiny white flies sitting under the cotton leaves", COT),
    ("hi", "सोयाबीन के पत्तों पर भूरे नारंगी धब्बे, हाथ लगाओ तो पाउडर जैसा", SOY),
    ("ta", "சோயாபீன் இலையில் துரு நோய் வந்துவிட்டது", SOY),
    ("hi-en", "soybean ke patte peele pad rahe hai beech me", SOY),
    ("hi", "सोयाबीन में गेरुआ लग गया", SOY),
    ("en", "paddy leaves have eye shaped spots with grey centre", PAD),
    ("ta", "நெல் பயிரில் குலை நோய் அறிகுறி", PAD),
    ("te", "వరి పంటలో తెగులు మచ్చలు వచ్చాయి", PAD),
    ("en", "how long after crop damage do I have to tell the insurance people", INS),
    ("hi", "फसल खराब हो गई, बीमा का पैसा कैसे मिलेगा", INS),
    ("ta", "பயிர் காப்பீடு கோரிக்கை எப்படி செய்வது", INS),
    ("mr", "पीक विम्यासाठी नुकसान किती दिवसात कळवायचे", INS),
    ("en", "what interest do I pay on kisan credit card if I pay back on time", KCC),
    ("hi", "केसीसी पर ब्याज में छूट कब मिलती है", KCC),
    ("te", "కిసాన్ క్రెడిట్ కార్డ్ మీద వడ్డీ ఎంత", KCC),
    ("hi-en", "KCC loan ki kist late ho gayi to kitna extra lagega", KCC),
    ("mr", "कांदा साठवणुकीत सडू नये म्हणून काय करावे", ONI),
    ("hi", "प्याज़ को कई महीने तक खराब हुए बिना कैसे रखें", ONI),
    ("en", "how much subsidy can a small farmer get for drip irrigation", DRIP),
    ("hi", "ड्रिप सिंचाई पर सरकार कितनी सब्सिडी देती है", DRIP),
    ("ta", "சொட்டு நீர் பாசனத்துக்கு மானியம் எவ்வளவு", DRIP),
    ("en", "my fertiliser order is late, who do I complain to", ORD),
    ("hi", "खाद का ऑर्डर देर से आए तो शिकायत कहाँ करें", ORD),
    ("en", "is the money taken from my account before the DAP is delivered", ORD),
    ("en", "when does the cooperative pay me after it buys my produce", PAY),
    ("hi", "सोसाइटी को फसल बेचने के बाद पैसा खाते में कब आता है", PAY),
    ("en", "can I spray if it might rain in a few hours", SAFE),
    ("hi", "दो दवाइयाँ एक साथ मिलाकर छिड़क सकते हैं क्या", SAFE),
    ("te", "రెండు మందులు కలిపి పిచికారీ చేయవచ్చా", SAFE),
    ("mr", "पाऊस येणार असेल तर फवारणी करावी का", SAFE),
    ("ta", "மழை வருவதற்கு முன் மருந்து தெளிக்கலாமா", SAFE),
    ("hi-en", "cold storage booking ke liye advance kitna dena padta hai", CS),
    ("te", "కోల్డ్ స్టోరేజ్ బుకింగ్ కి కనీసం ఎంత సరుకు కావాలి", CS),
    ("en", "smallest amount of produce I can book in the cold store", CS),
    ("ta", "குளிர்பதனக் கிடங்கில் முன்பதிவு செய்ய முன்பணம் எவ்வளவு", CS),
]


def run(multi: bool) -> tuple[int, int, list[str]]:
    from kisanvaani.vector_store import search
    top1 = top3 = 0
    misses = []
    for lang, q, doc in CASES:
        ids = [h["doc_id"] for h in search(q, k=3, multi=multi)]
        top1 += ids[:1] == [doc]
        top3 += doc in ids
        if doc not in ids:
            misses.append(f"  [{lang}] {q} -> expected {doc}, got {ids}")
    return top1, top3, misses


def main() -> None:
    n = len(CASES)
    for multi in (False, True):
        top1, top3, misses = run(multi)
        print(f"{'multi-query ' if multi else 'single-query'}: hit@1 {top1}/{n} ({top1 / n:.0%}), "
              f"hit@3 {top3}/{n} ({top3 / n:.0%})")
        for m in misses:
            print(m)


if __name__ == "__main__":
    main()
