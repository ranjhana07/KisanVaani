"""Telugu words for everything in a Telugu answer, so the Telugu voice reads it end to end.

The same job as hindi_speech.py, for Telugu: numbers, units, dates, times, IDs, acronyms and English
words become Telugu words in Telugu script, so no part of a Telugu answer goes to the English voice.

    "80%"           -> "ఎనభై శాతం"
    "Rs 5400"       -> "ఐదు వేల నాలుగు వందల రూపాయలు"
    "11 కి.మీ/గం"   -> "గంటకు పదకొండు కిలోమీటర్లు"
    "O90001"        -> "ఓ తొమ్మిది సున్నా సున్నా సున్నా ఒకటి"
    "Tebucarb"      -> "టెబుకార్బ్"  (spelled by sound in Devanagari, then carried into Telugu letters)

Used only for speech; the text on screen is unchanged. The word lists were written by the AI for this
project: a native speaker should check them.
"""
from __future__ import annotations

import re
import unicodedata

from kisanvaani.hindi_speech import latin_word

ONES = "సున్నా ఒకటి రెండు మూడు నాలుగు ఐదు ఆరు ఏడు ఎనిమిది తొమ్మిది".split()
TEENS = "పది పదకొండు పన్నెండు పదమూడు పద్నాలుగు పదిహేను పదహారు పదిహేడు పద్దెనిమిది పందొమ్మిది".split()
TENS = [None, None] + "ఇరవై ముప్పై నలభై యాభై అరవై డెబ్బై ఎనభై తొంభై".split()
MONTHS = ["జనవరి", "ఫిబ్రవరి", "మార్చి", "ఏప్రిల్", "మే", "జూన్", "జూలై", "ఆగస్టు", "సెప్టెంబర్", "అక్టోబర్",
          "నవంబర్", "డిసెంబర్"]
LETTERS = {"a": "ఏ", "b": "బీ", "c": "సీ", "d": "డీ", "e": "ఈ", "f": "ఎఫ్", "g": "జీ", "h": "హెచ్", "i": "ఐ",
           "j": "జే", "k": "కే", "l": "ఎల్", "m": "ఎం", "n": "ఎన్", "o": "ఓ", "p": "పీ", "q": "క్యూ", "r": "ఆర్",
           "s": "ఎస్", "t": "టీ", "u": "యూ", "v": "వీ", "w": "డబ్ల్యూ", "x": "ఎక్స్", "y": "వై", "z": "జెడ్"}
# English words in answers, as Telugu says them; anything else is spelled by sound
WORDS = {"order": "ఆర్డర్", "orders": "ఆర్డర్లు", "member": "మెంబర్", "credit": "క్రెడిట్", "bag": "బ్యాగ్",
         "bags": "బ్యాగులు", "on": "ఆన్", "of": "ఆఫ్", "and": "అండ్", "the": "ద", "for": "ఫర్", "to": "టు",
         "in": "ఇన్", "at": "ఎట్", "kg": "కిలో", "rs": "రూపాయలు", "kisanvaani": "కిసాన్ వాణి",
         "expert": "ఎక్స్‌పర్ట్", "cold": "కోల్డ్", "storage": "స్టోరేజ్", "store": "స్టోర్",
         "warehouse": "వేర్‌హౌస్", "godown": "గోడౌన్", "urea": "యూరియా", "spray": "స్ప్రే", "payment": "పేమెంట్",
         "pending": "పెండింగ్", "loan": "లోన్", "kcc": "కే సీ సీ", "upi": "యూ పీ ఐ", "mandi": "మండీ",
         "office": "ఆఫీస్", "officer": "ఆఫీసర్", "ticket": "టికెట్", "drip": "డ్రిప్", "subsidy": "సబ్సిడీ",
         # crop names that templates fill in English
         "cotton": "పత్తి", "paddy": "వరి", "rice": "వరి", "wheat": "గోధుమ", "soybean": "సోయాబీన్",
         "onion": "ఉల్లిపాయ", "chilli": "మిర్చి", "chili": "మిర్చి", "turmeric": "పసుపు", "maize": "మొక్కజొన్న",
         "groundnut": "వేరుశనగ", "tomato": "టమాటా", "banana": "అరటి", "sugarcane": "చెరకు"}


def fit(text: str) -> str:
    """Marks the Telugu voice does not have: zero-width joiners (ఆఫీసర్‌ను) and the half-nasal ఁ."""
    return re.sub("[‌‍ఁ]", "", unicodedata.normalize("NFC", text))


def _below_100(n: int) -> str:
    if n < 10:
        return ONES[n]
    if n < 20:
        return TEENS[n - 10]
    tens, ones = divmod(n, 10)
    return TENS[tens] + (f" {ONES[ones]}" if ones else "")


def number(n: int) -> str:
    """Whole number -> Telugu words, Indian grouping. Numbers in answers come before a noun
    (రూపాయలు, లీటర్లు), so plural groups take the joining form: రెండు వందల, ఐదు వేల; one hundred
    followed by more is నూట (నూట యాభై)."""
    if n < 0:
        return "మైనస్ " + number(-n)
    if n < 100:
        return _below_100(n)
    parts = []
    groups = ((10_000_000, "కోటి", "కోటి", "కోట్లు", "కోట్ల"), (100_000, "లక్ష", "లక్ష", "లక్షలు", "లక్షల"),
              (1000, "వెయ్యి", "వెయ్యి", "వేలు", "వేల"), (100, "వంద", "నూట", "వందలు", "వందల"))
    for size, one, one_joined, many, many_joined in groups:
        count, n = divmod(n, size)
        if count == 1:
            parts.append(one_joined if n else one)
        elif count:
            parts.append(f"{number(count)} {many_joined}")
    if n:
        parts.append(_below_100(n))
    return " ".join(parts)


def decimal(whole: str, fraction: str | None) -> str:
    """"16", "5" -> "పదహారు పాయింట్ ఐదు" (digits after the point are read one by one)."""
    words = number(int(whole.replace(",", "")))
    if fraction:
        words += " పాయింట్ " + " ".join(ONES[int(d)] for d in fraction)
    return words


def _date(m: re.Match) -> str:
    year, month, day = int(m.group(1)), int(m.group(2)), int(m.group(3))
    if not (1 <= month <= 12 and 1 <= day <= 31):
        return m.group(0)
    return f" {number(day)} {MONTHS[month - 1]} {number(year)} "


def _time(hour: int, minute: int) -> str:
    if hour > 23 or minute > 59:
        return f" {number(hour)} {number(minute)} "
    return f" {number(hour)} గంటలకు " if not minute else f" {number(hour)} గంటల {number(minute)} నిమిషాలు "


def _latin(m: re.Match) -> str:
    from kisanvaani.tts import from_devanagari
    token = m.group(0)
    if token.lower() in WORDS:
        return WORDS[token.lower()]
    if token.isupper() and len(token) <= 5:  # acronyms and formulation codes: DAP, EC, SG
        return " ".join(LETTERS[c] for c in token.lower())
    return from_devanagari(latin_word(token), "te")


def _code(m: re.Match) -> str:
    """IDs that mix letters and digits (O90001, ESC-7DBF12AB): one character at a time."""
    return " " + " ".join(ONES[int(c)] if c.isdigit() else LETTERS[c.lower()] for c in m.group(0)
                          if c.isalnum()) + " "


_NUM = r"(\d+(?:,\d+)*(?:\.\d+)?)"
_END = r"(?![A-Za-zఀ-౿])"  # not followed by a letter
_UNITS = [  # (pattern, replacement), applied before plain numbers; the number is converted afterwards
    (rf"{_NUM}\s*(?:కి\.?\s?మీ\.?|km)\s*/\s*(?:గంట|గం|hour|hr|h)(?![A-Za-zఀ-౿])",
     r"గంటకు \1 కిలోమీటర్లు"),
    (rf"(?:₹|Rs\.?|రూ\.?)\s*{_NUM}", r"\1 రూపాయలు"),
    (r"%", " శాతం"),
    (r"°\s*C(?![A-Za-z])", " డిగ్రీల సెల్సియస్"),
    (r"°", " డిగ్రీలు"),
    (r"(?<=\d)\s*(?:మి\.?\s?మీ\.?|mm)(?![A-Za-zఀ-౿])", " మిల్లీమీటర్లు"),
    (r"(?<=\d)\s*(?:సెం\.?\s?మీ\.?|cm)(?![A-Za-zఀ-౿])", " సెంటీమీటర్లు"),
    (r"(?<=\d)\s*(?:కి\.?\s?మీ\.?|km)(?![A-Za-zఀ-౿])", " కిలోమీటర్లు"),
    (r"(?<=\d)\s*(?:మి\.?\s?లీ\.?|ml)(?![A-Za-zఀ-౿])", " మిల్లీలీటర్లు"),
    (r"(?<=\d)\s*(?:కి\.?\s?గ్రా\.?|kg)(?![A-Za-zఀ-౿])", " కిలోలు"),
    (r"(?<=\d)\s*(?:గ్రా\.?|g)(?![A-Za-zఀ-౿])", " గ్రాములు"),
    (r"(?<=\d)\s*[lL](?![A-Za-z])", " లీటర్లు"),
]


def words(text: str) -> str:
    """Everything in `text` that the Telugu voice cannot read -> Telugu words in Telugu script."""
    t = re.sub(r"https?://\S+", " ", text)  # links and citation tags are not read out (as in tts.normalize)
    t = re.sub(r"\[(?:[SDC]\d+|[^\]]{0,40}\d[^\]]{0,40})\]", " ", t)
    t = re.sub(r"\b(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})(?::\d{2}(?:\.\d+)?)?(?:Z|[+-]\d{2}:\d{2})?",
               lambda m: _date(m) + _time(int(m.group(4)), int(m.group(5))), t)
    t = re.sub(r"\b(\d{4})-(\d{2})-(\d{2})\b", _date, t)
    t = re.sub(r"(?<![\d:.])(\d{1,2}):(\d{2})(?![\d:])", lambda m: _time(int(m.group(1)), int(m.group(2))), t)
    t = re.sub(r"\b[A-Za-z]+(?:-?[A-Za-z]*\d[A-Za-z\d]*)+\b", _code, t)  # O90001, ESC-7DBF12AB
    for pattern, replacement in _UNITS:
        t = re.sub(pattern, replacement, t)
    t = re.sub(r"(?<![\d.,])(\d+(?:,\d+)*)(?:\.(\d+))?(?![\d])", lambda m: " " + decimal(m.group(1), m.group(2)) + " ", t)
    t = re.sub(r"[A-Za-z]+", _latin, t)
    return fit(re.sub(r"[ \t]+", " ", t))
