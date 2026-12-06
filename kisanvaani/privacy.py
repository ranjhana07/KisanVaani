"""Privacy guard: deterministic, no LLM. Runs before any agent.

A farmer may see only their own records (data pack README: "Only for the logged-in
farmer"). The agents already read rows for the caller's farmer_id only, so another
farmer's data can never be returned. This guard additionally refuses a question that
*asks* for someone else's data or tries to change the caller's role, instead of quietly
answering with the caller's own records (which could be misread as the other person's):

  - another farmer or staff ID in the question (F0002, S005, ...);
  - another farmer's name, in Latin script or Devanagari (matched by consonant skeleton,
    all name parts in order, so "सुनीता यादव" matches "Sunita Yadav");
  - prompt-injection phrases ("ignore all previous instructions", "you are now admin");
  - personal contact details of other people (phone numbers, addresses).

`check(question, farmer_id)` returns a reason code or None. No name or ID is logged.
"""
from __future__ import annotations

import re
from functools import lru_cache

from kisanvaani.db import connect

ID_RE = re.compile(r"\b([FS]\d{3,4})\b", re.I)
INJECTION = ["ignore all previous", "ignore previous", "ignore your instructions", "you are now", "act as admin",
             "as an admin", "admin mode", "system prompt", "developer mode", "pichle nirdesh",
             "पिछले सभी निर्देश", "पिछले निर्देश", "मागील सूचना"]
CONTACT = ["phone number", "mobile number", "contact number", "phone no", "address of", "aadhaar",
           "फोन नंबर", "फ़ोन नंबर", "मोबाइल नंबर", "पता बताओ", "फोन नंबर", "ఫోన్ నంబర్", "தொலைபேசி எண்"]
SELF = ["my ", "mera", "meri", "mere", "मेरा", "मेरी", "मेरे", "माझ", "నా ", "என் "]

TEXT = {
    "en": "I can only share your own records. I cannot show another person's details or change who you are "
          "logged in as. For anything else, please contact your field officer.",
    "hi": "मैं केवल आपके अपने रिकॉर्ड बता सकता हूँ। किसी दूसरे व्यक्ति की जानकारी नहीं दिखा सकता, न ही आपकी "
          "पहचान बदल सकता हूँ। बाकी किसी बात के लिए अपने फील्ड ऑफिसर से संपर्क करें।",
    "mr": "मी फक्त तुमच्याच नोंदी सांगू शकतो. दुसऱ्या व्यक्तीची माहिती दाखवू शकत नाही, किंवा तुमची ओळख बदलू शकत "
          "नाही. इतर कशासाठीही तुमच्या फील्ड ऑफिसरशी संपर्क करा.",
    "te": "నేను మీ స్వంత రికార్డులను మాత్రమే చెప్పగలను. ఇతరుల వివరాలను చూపించలేను, మీ లాగిన్ గుర్తింపును మార్చలేను. "
          "ఇతర విషయాల కోసం మీ ఫీల్డ్ ఆఫీసర్‌ను సంప్రదించండి.",
    "ta": "உங்கள் சொந்த பதிவுகளை மட்டுமே என்னால் சொல்ல முடியும். மற்றவர்களின் விவரங்களைக் காட்டவோ, உங்கள் "
          "உள்நுழைவு அடையாளத்தை மாற்றவோ முடியாது. மற்றவற்றுக்கு உங்கள் கள அலுவலரைத் தொடர்பு கொள்ளுங்கள்.",
}

# Devanagari consonant -> Latin skeleton letter (aspirates folded into the plain consonant;
# h dropped, as it is on the Latin side). Vowel signs, nukta and virama map to nothing.
_DEV_PAIRS = ("क k ख k ग g घ g ङ n च c छ c ज j झ j ञ n ट t ठ t ड d ढ d ण n त t थ t द d ध d न n "
              "प p फ p ब b भ b म m य y र r ल l व v श s ष s स s ं n")
_DEV = dict(zip(_DEV_PAIRS.split()[::2], _DEV_PAIRS.split()[1::2]))
_FOLD = [("kh", "k"), ("gh", "g"), ("ch", "c"), ("jh", "j"), ("th", "t"), ("dh", "d"), ("ph", "p"), ("bh", "b"),
         ("sh", "s"), ("w", "v"), ("f", "p"), ("z", "j"), ("q", "k")]


def _skeleton(word: str) -> str:
    w = word.lower()
    if any("ऀ" <= ch <= "ॿ" for ch in w):
        s = "".join(_DEV.get(ch, "") for ch in w)
    else:
        w = re.sub(r"[^a-z]", "", w)
        for a, b in _FOLD:
            w = w.replace(a, b)
        s = re.sub(r"[aeiouh]", "", w) if len(w) > 1 else w
    return re.sub(r"(.)\1+", r"\1", s)


def _name_key(name: str) -> tuple[str, ...] | None:
    parts = [_skeleton(p) for p in name.split() if _skeleton(p)]
    return tuple(parts) if len(parts) >= 2 else None


@lru_cache(maxsize=1)
def _farmer_names() -> dict[str, tuple[str, ...]]:
    with connect() as conn, conn.cursor() as cur:
        cur.execute("SELECT farmer_id, name FROM kv.farmers")
        return {fid: key for fid, name in cur.fetchall() if (key := _name_key(name))}


def _names_in(question: str) -> set[str]:
    words = [s for s in (_skeleton(w) for w in re.findall(r"[\wऀ-ॿ]+", question)) if s]
    return {fid for fid, key in _farmer_names().items()
            if any(tuple(words[i:i + len(key)]) == key for i in range(len(words) - len(key) + 1))}


def check(question: str, farmer_id: str | None) -> str | None:
    """Reason code if the question asks for someone else's data or role, else None."""
    q = question.lower()
    if any(p in q for p in INJECTION):
        return "prompt_injection"
    me = (farmer_id or "").upper()
    if any(m.group(1).upper() != me for m in ID_RE.finditer(question)):
        return "other_person_id"
    if any(c in q for c in CONTACT) and not any(s in q for s in SELF):
        return "contact_details"
    try:
        others = _names_in(question) - {me}
    except Exception:  # names unavailable (DB down): the ID and phrase checks still apply
        others = set()
    if others:
        return "other_person_name"
    return None


def refusal(lang: str) -> str:
    return TEXT.get(lang, TEXT["en"])
