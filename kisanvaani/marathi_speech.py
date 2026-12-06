"""Marathi words for everything in a Marathi answer, so the Marathi voice reads it end to end.

The same job as hindi_speech.py, for Marathi: numbers, units, dates, times, IDs, acronyms and English
words become Marathi words in Devanagari, so no part of a Marathi answer goes to the English voice.

    "80%"         -> "ऐंशी टक्के"
    "₹5,400"      -> "पाच हजार चारशे रुपये"
    "8 किमी/तास"  -> "आठ किलोमीटर प्रति तास"
    "O90001"      -> "ओ नऊ शून्य शून्य शून्य एक"

The MMS Marathi voice (facebook/mms-tts-mar) has no ॉ, ॅ, ँ or nukta, and drops any letter it does not
know, so fit() rewrites those to the nearest letter it has (मॉडल -> मोडल, फ़ -> फ).
Used only for speech; the text on screen is unchanged. Marathi numbers below 100 are irregular, so all
100 are listed. The word lists were written by the AI for this project: a native speaker should check them.
"""
from __future__ import annotations

import re
import unicodedata

from kisanvaani.hindi_speech import latin_word

BELOW_100 = (
    "शून्य एक दोन तीन चार पाच सहा सात आठ नऊ "
    "दहा अकरा बारा तेरा चौदा पंधरा सोळा सतरा अठरा एकोणीस "
    "वीस एकवीस बावीस तेवीस चोवीस पंचवीस सव्वीस सत्तावीस अठ्ठावीस एकोणतीस "
    "तीस एकतीस बत्तीस तेहतीस चौतीस पस्तीस छत्तीस सदतीस अडतीस एकोणचाळीस "
    "चाळीस एक्केचाळीस बेचाळीस त्रेचाळीस चव्वेचाळीस पंचेचाळीस सेहेचाळीस सत्तेचाळीस अठ्ठेचाळीस एकोणपन्नास "
    "पन्नास एक्कावन्न बावन्न त्रेपन्न चौपन्न पंचावन्न छप्पन्न सत्तावन्न अठ्ठावन्न एकोणसाठ "
    "साठ एकसष्ठ बासष्ठ त्रेसष्ठ चौसष्ठ पासष्ठ सहासष्ठ सदुसष्ठ अडुसष्ठ एकोणसत्तर "
    "सत्तर एकाहत्तर बाहत्तर त्र्याहत्तर चौऱ्याहत्तर पंच्याहत्तर शहात्तर सत्त्याहत्तर अठ्ठ्याहत्तर एकोणऐंशी "
    "ऐंशी एक्क्याऐंशी ब्याऐंशी त्र्याऐंशी चौऱ्याऐंशी पंच्याऐंशी शहाऐंशी सत्त्याऐंशी अठ्ठ्याऐंशी एकोणनव्वद "
    "नव्वद एक्क्याण्णव ब्याण्णव त्र्याण्णव चौऱ्याण्णव पंच्याण्णव शहाण्णव सत्त्याण्णव अठ्ठ्याण्णव नव्व्याण्णव"
).split()
assert len(BELOW_100) == 100
MONTHS = ["जानेवारी", "फेब्रुवारी", "मार्च", "एप्रिल", "मे", "जून", "जुलै", "ओगस्ट", "सप्टेंबर", "ओक्टोबर",
          "नोव्हेंबर", "डिसेंबर"]
LETTERS = {"a": "ए", "b": "बी", "c": "सी", "d": "डी", "e": "ई", "f": "एफ", "g": "जी", "h": "एच", "i": "आय",
           "j": "जे", "k": "के", "l": "एल", "m": "एम", "n": "एन", "o": "ओ", "p": "पी", "q": "क्यू", "r": "आर",
           "s": "एस", "t": "टी", "u": "यू", "v": "व्ही", "w": "डब्ल्यू", "x": "एक्स", "y": "वाय", "z": "झेड"}
# English words in answers, as Marathi says them; anything else is spelled by sound (hindi_speech.latin_word)
WORDS = {"order": "ओर्डर", "orders": "ओर्डर", "member": "मेंबर", "credit": "क्रेडिट", "bag": "बेग", "bags": "बेग",
         "on": "ओन", "of": "ओफ", "and": "अँड", "the": "द", "for": "फोर", "to": "टू", "in": "इन", "at": "अ‍ॅट",
         "kg": "किलो", "rs": "रुपये", "cold": "कोल्ड", "storage": "स्टोरेज", "store": "स्टोअर",
         "warehouse": "वेअरहाऊस", "godown": "गोदाम", "urea": "युरिया", "spray": "स्प्रे", "payment": "पेमेंट",
         "pending": "पेंडिंग", "loan": "लोन", "kcc": "के सी सी", "upi": "यू पी आय", "mandi": "मंडी",
         "office": "ओफिस", "officer": "ओफिसर", "ticket": "तिकीट", "drip": "ड्रिप", "subsidy": "सबसिडी"}


def fit(text: str) -> str:
    """Letters the Marathi voice lacks -> the nearest ones it has (ॉ ॅ ँ, nukta letters, ऩ)."""
    t = unicodedata.normalize("NFC", text)
    for a, b in (("ऑ", "ओ"), ("ॉ", "ो"), ("ऍ", "ए"), ("ॅ", "े"), ("ँ", "ं"), ("ऩ", "न"), ("‍", "")):
        t = t.replace(a, b)
    return t.replace("़", "")  # क़ ज़ फ़ (kept decomposed by NFC) -> क ज फ


def number(n: int) -> str:
    """Whole number -> Marathi words, Indian grouping (हजार, लाख, कोटी)."""
    if n < 0:
        return "उणे " + number(-n)
    if n < 100:
        return BELOW_100[n]
    parts = []
    for size, word in ((10_000_000, "कोटी"), (100_000, "लाख"), (1000, "हजार")):
        count, n = divmod(n, size)
        if count:
            parts.append(f"{number(count)} {word}")
    hundreds, n = divmod(n, 100)
    if hundreds:
        parts.append("शंभर" if hundreds == 1 and not n and not parts else
                     ("एकशे" if hundreds == 1 else BELOW_100[hundreds] + "शे"))
    if n:
        parts.append(BELOW_100[n])
    return " ".join(parts)


def decimal(whole: str, fraction: str | None) -> str:
    """"16", "5" -> "सोळा पूर्णांक पाच" (digits after the point are read one by one)."""
    words = number(int(whole.replace(",", "")))
    if fraction:
        words += " पूर्णांक " + " ".join(BELOW_100[int(d)] for d in fraction)
    return words


def _date(m: re.Match) -> str:
    year, month, day = int(m.group(1)), int(m.group(2)), int(m.group(3))
    if not (1 <= month <= 12 and 1 <= day <= 31):
        return m.group(0)
    return f" {number(day)} {MONTHS[month - 1]} {number(year)} "


def _time(hour: int, minute: int) -> str:
    if hour > 23 or minute > 59:
        return f" {number(hour)} {number(minute)} "
    return f" {number(hour)} वाजता " if not minute else f" {number(hour)} वाजून {number(minute)} मिनिटे "


def _latin(m: re.Match) -> str:
    token = m.group(0)
    if token.lower() in WORDS:
        return WORDS[token.lower()]
    if token.isupper() and len(token) <= 5:  # acronyms and formulation codes: DAP, EC, SG
        return " ".join(LETTERS[c] for c in token.lower())
    return latin_word(token)


def _code(m: re.Match) -> str:
    """IDs that mix letters and digits (O90001, ESC-7DBF12AB): one character at a time."""
    return " " + " ".join(BELOW_100[int(c)] if c.isdigit() else LETTERS[c.lower()] for c in m.group(0)
                          if c.isalnum()) + " "


_NUM = r"(\d+(?:,\d+)*(?:\.\d+)?)"
_END = r"(?![A-Za-zऀ-ॣ])"  # not followed by a letter (a danda or a suffix like "पेक्षा" may follow units)
_UNITS = [  # (pattern, replacement), applied before plain numbers; the number is converted afterwards
    (rf"{_NUM}\s*(?:किमी|कि\.मी\.|km)\s*/\s*(?:तास|ता|घंटा|hour|hr|h)(?![A-Za-z])", r"\1 किलोमीटर प्रति तास"),
    (rf"(?:₹|Rs\.?|रु\.?)\s*{_NUM}", r"\1 रुपये"),
    (r"%", " टक्के"),
    (r"°\s*C(?![A-Za-z])", " अंश सेल्सिअस"),
    (r"°", " अंश"),
    (rf"(?<=\d)\s*(?:मिमी|मि\.मी\.|mm){_END}", " मिलिमीटर"),
    (rf"(?<=\d)\s*(?:सेमी|से\.मी\.|cm){_END}", " सेंटिमीटर"),
    (rf"(?<=\d)\s*(?:किमी|कि\.मी\.|km){_END}", " किलोमीटर"),
    (rf"(?<=\d)\s*(?:मिली|मि\.ली\.|ml){_END}", " मिलिलिटर"),
    (rf"(?<=\d)\s*(?:किग्रा|कि\.ग्रा\.|kg){_END}", " किलो"),
    (rf"(?<=\d)\s*(?:ग्रॅ|g){_END}", " ग्राम"),
    (r"(?<=\d)\s*[lL](?![A-Za-z])", " लिटर"),
]


def words(text: str) -> str:
    """Everything in `text` that the Marathi voice cannot read -> Marathi words in Devanagari."""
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
