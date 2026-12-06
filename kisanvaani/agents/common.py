"""Small helpers shared by the record-based agents (finance, schemes, supply chain,
weather, escalation): localised text lookup, source dicts, money formatting and the
caller's own farmer record. Nothing here calls an LLM."""
from __future__ import annotations

import re
from typing import Any

from kisanvaani.db import connect

LANGS = ("en", "hi", "mr", "te", "ta")

LOGIN = {
    "en": "Please log in with your farmer ID to see your own records.",
    "hi": "अपने रिकॉर्ड देखने के लिए अपनी किसान आईडी से लॉग इन करें।",
    "mr": "तुमच्या नोंदी पाहण्यासाठी शेतकरी आयडीने लॉग इन करा.",
    "te": "మీ రికార్డులు చూడటానికి మీ రైతు ఐడీతో లాగిన్ అవ్వండి.",
    "ta": "உங்கள் பதிவுகளைப் பார்க்க உங்கள் விவசாயி ஐடியுடன் உள்நுழையவும்.",
}
UNKNOWN_FARMER = {
    "en": "Farmer ID not found.", "hi": "किसान आईडी नहीं मिली।", "mr": "शेतकरी आयडी सापडला नाही.",
    "te": "రైతు ఐడీ కనబడలేదు.", "ta": "விவசாயி ஐடி கிடைக்கவில்லை.",
}


def pick(table: dict[str, Any], lang: str) -> Any:
    """Entry for the language (hi-en is mapped to hi by the orchestrator), else English."""
    return table.get(lang, table["en"])


def doc(path: str, section: str, **extra) -> dict[str, Any]:
    return {"document": path, "section": section, **extra}


def table(name: str, **keys) -> dict[str, Any]:
    return {"table": name, **keys}


def num(v) -> str:
    """Table number as written: 46200, 7, 2.5 (no trailing .0)."""
    return f"{float(v):g}" if v is not None else ""


def rs(v, commas: bool = False) -> str:
    """Rupees from a table value. commas=True gives Indian grouping (99,000; 1,20,000)."""
    n = float(v)
    if not commas or n != int(n):
        return f"Rs {num(n)}"
    s = str(int(n))
    if len(s) > 3:
        head, tail = s[:-3], s[-3:]
        groups = []
        while len(head) > 2:
            groups.insert(0, head[-2:])
            head = head[:-2]
        s = ",".join(([head] if head else []) + groups + [tail])
    return f"Rs {s}"


def farmer(farmer_id: str | None) -> dict[str, Any] | None:
    """The caller's own farmers row (no name or phone), or None."""
    if not farmer_id:
        return None
    with connect() as conn, conn.cursor() as cur:
        cur.execute("SELECT farmer_id, state, district, village, preferred_language, land_acres, category, crops, "
                    "field_officer_id FROM kv.farmers WHERE farmer_id = %s", (farmer_id,))
        row = cur.fetchone()
        cols = [d.name for d in cur.description]
    return dict(zip(cols, row)) if row else None


def has(text: str, words: list[str]) -> bool:
    t = text.lower()
    return any(w.lower() in t for w in words)


def result(answer: str, sources: list[dict] | None = None, status: str = "ok", **extra) -> dict[str, Any]:
    return {"answer": answer, "sources": sources or [], "status": status, **extra}


# "weather in Pune", "Pune depot": a Latin-script place name the question gives that is not in
# our vocab. Agents answer "no record for that place" instead of using the caller's own place.
PLACE_RE = re.compile(r"\b(?:in|at|for|of|near)\s+([A-Z][a-z]{2,})\b|"
                      r"\b([A-Z][a-z]{2,})\s+(?:weather|forecast|rain|depot|cold|storage|store|godown)\b")
NOT_PLACES = {"the", "this", "next", "today", "tomorrow", "week", "my", "our", "what", "will", "how", "is", "can",
              "any", "your", "urea", "dap", "mop", "npk", "onion", "soybean", "cotton", "paddy"}


def unknown_place(question: str, known: list[str]) -> str | None:
    """First capitalised place-like word that is not a known place name (known: lower-case aliases)."""
    for m in PLACE_RE.finditer(question):
        word = m.group(1) or m.group(2)
        w = word.lower()
        if w not in NOT_PLACES and not any(w in k or k in w for k in known):
            return word
    return None
