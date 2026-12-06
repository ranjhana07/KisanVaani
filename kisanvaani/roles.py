"""Staff roles (staff.csv): who may read whose records. Deterministic, no LLM, before the graph.

Farmers see only their own records (privacy.py). Staff callers pass `staff_id` to /ask:

- field_officer: may ask about a farmer **in their own district**, named by ID in the question
  (eval Q052). A farmer from another district is refused (Q051). With no farmer named, they get
  public answers (prices, documents, weather) like anyone else.
- expert: receives escalated hand-offs (data/escalations); no farmer-record access here.
- admin (S900) and unknown IDs: public answers only. Assumption (README): the brief scopes
  record access to "their district" for officers and "escalated questions" for experts; nothing
  grants admin record access, so none is given.

`resolve(staff_id, question)` -> (farmer_id to act as or None, refusal reason or None).
No name or ID is logged.
"""
from __future__ import annotations

from functools import lru_cache

from kisanvaani.db import connect
from kisanvaani.privacy import ID_RE

TEXT = {
    "en": "You can only view records of farmers in your own district. This farmer is outside it, "
          "so please ask that district's field officer.",
    "hi": "आप केवल अपने ज़िले के किसानों के रिकॉर्ड देख सकते हैं। यह किसान आपके ज़िले से बाहर है, "
          "कृपया उस ज़िले के फील्ड ऑफिसर से पूछें।",
    "mr": "तुम्ही फक्त तुमच्या जिल्ह्यातील शेतकऱ्यांच्या नोंदी पाहू शकता. हा शेतकरी तुमच्या जिल्ह्याबाहेरचा आहे, "
          "कृपया त्या जिल्ह्याच्या फील्ड ऑफिसरना विचारा.",
    "te": "మీరు మీ జిల్లా రైతుల రికార్డులను మాత్రమే చూడగలరు. ఈ రైతు మీ జిల్లా బయట ఉన్నారు, "
          "దయచేసి ఆ జిల్లా ఫీల్డ్ ఆఫీసర్‌ను అడగండి.",
    "ta": "உங்கள் மாவட்ட விவசாயிகளின் பதிவுகளை மட்டுமே நீங்கள் பார்க்க முடியும். இந்த விவசாயி உங்கள் "
          "மாவட்டத்திற்கு வெளியே உள்ளார்; அந்த மாவட்ட கள அலுவலரிடம் கேளுங்கள்.",
}


@lru_cache(maxsize=1)
def _staff() -> dict[str, tuple[str, str | None]]:
    with connect() as conn, conn.cursor() as cur:
        cur.execute("SELECT staff_id, role, district FROM kv.staff")
        return {sid: (role, district) for sid, role, district in cur.fetchall()}


def _farmer_district(farmer_id: str) -> str | None:
    with connect() as conn, conn.cursor() as cur:
        cur.execute("SELECT district FROM kv.farmers WHERE farmer_id = %s", (farmer_id,))
        row = cur.fetchone()
        return row[0] if row else None


def resolve(staff_id: str, question: str) -> tuple[str | None, str | None]:
    """(farmer_id the staff member may act as, refusal reason). Both None: public answers only."""
    role, district = _staff().get(staff_id.upper(), (None, None))
    named = [m.group(1).upper() for m in ID_RE.finditer(question) if m.group(1).upper().startswith("F")]
    if not named:
        return None, None
    if role == "field_officer" and len(set(named)) == 1 and _farmer_district(named[0]) == district:
        return named[0], None
    return None, "outside_district" if role == "field_officer" else "no_record_access"


def refusal(lang: str) -> str:
    return TEXT.get(lang, TEXT["en"])
