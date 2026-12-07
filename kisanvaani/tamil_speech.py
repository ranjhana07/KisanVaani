"""Tamil words for numbers, units, dates and times, so the Tamil voice reads a Tamil answer end to end.

The MMS Tamil voice has no usable digits or symbols, so tts.py used to turn "80%" into English words
read by the English voice in the middle of a Tamil sentence. Here the same things become Tamil words:
"80%" -> "எண்பது சதவீதம்", "14 மி.மீ" -> "பதினான்கு மில்லிமீட்டர்", "16.1" -> "பதினாறு புள்ளி ஒன்று".

IDs, acronyms and English words become Tamil too, so nothing goes to the English voice:
"O90001" -> "ஓ ஒன்பது பூஜ்ஜியம் பூஜ்ஜியம் பூஜ்ஜியம் ஒன்று", "DAP" -> "டி ஏ பி", "cotton" -> "பருத்தி",
"Tebucarb" -> "டெபுகார்ப்" (spelled by sound: hindi_speech.latin_word, then into Tamil letters).

Used only for speech (tts.synthesize, Tamil answers); the text on screen is not changed.
The number words use the everyday spoken joining form ("இருபத்தி ஏழு"). All word lists were written by
the AI for this project: a native speaker should check them.
"""
from __future__ import annotations

import re
import unicodedata

from kisanvaani.hindi_speech import latin_word

ONES = ["பூஜ்ஜியம்", "ஒன்று", "இரண்டு", "மூன்று", "நான்கு", "ஐந்து", "ஆறு", "ஏழு", "எட்டு", "ஒன்பது"]
TEENS = ["பத்து", "பதினொன்று", "பன்னிரண்டு", "பதின்மூன்று", "பதினான்கு", "பதினைந்து", "பதினாறு", "பதினேழு",
         "பதினெட்டு", "பத்தொன்பது"]
# (alone, before another number word)
TENS = {2: ("இருபது", "இருபத்தி"), 3: ("முப்பது", "முப்பத்தி"), 4: ("நாற்பது", "நாற்பத்தி"),
        5: ("ஐம்பது", "ஐம்பத்தி"), 6: ("அறுபது", "அறுபத்தி"), 7: ("எழுபது", "எழுபத்தி"),
        8: ("எண்பது", "எண்பத்தி"), 9: ("தொண்ணூறு", "தொண்ணூற்றி")}
HUNDREDS = {1: ("நூறு", "நூற்றி"), 2: ("இருநூறு", "இருநூற்றி"), 3: ("முந்நூறு", "முந்நூற்றி"),
            4: ("நானூறு", "நானூற்றி"), 5: ("ஐந்நூறு", "ஐந்நூற்றி"), 6: ("அறுநூறு", "அறுநூற்றி"),
            7: ("எழுநூறு", "எழுநூற்றி"), 8: ("எண்ணூறு", "எண்ணூற்றி"), 9: ("தொள்ளாயிரம்", "தொள்ளாயிரத்தி")}
THOUSANDS = {1: "ஆயிரம்", 2: "இரண்டாயிரம்", 3: "மூவாயிரம்", 4: "நான்காயிரம்", 5: "ஐயாயிரம்", 6: "ஆறாயிரம்",
             7: "ஏழாயிரம்", 8: "எட்டாயிரம்", 9: "ஒன்பதாயிரம்", 10: "பத்தாயிரம்"}
MONTHS = ["ஜனவரி", "பிப்ரவரி", "மார்ச்", "ஏப்ரல்", "மே", "ஜூன்", "ஜூலை", "ஆகஸ்ட்", "செப்டம்பர்", "அக்டோபர்",
          "நவம்பர்", "டிசம்பர்"]


def _below_100(n: int) -> str:
    if n < 10:
        return ONES[n]
    if n < 20:
        return TEENS[n - 10]
    tens, unit = divmod(n, 10)
    return TENS[tens][0] if unit == 0 else f"{TENS[tens][1]} {ONES[unit]}"


def _below_1000(n: int) -> str:
    hundreds, rest = divmod(n, 100)
    if hundreds == 0:
        return _below_100(rest)
    return HUNDREDS[hundreds][0] if rest == 0 else f"{HUNDREDS[hundreds][1]} {_below_100(rest)}"


def number(n: int) -> str:
    """Whole number -> Tamil words, Indian grouping (ஆயிரம், லட்சம், கோடி)."""
    if n < 0:
        return "கழித்தல் " + number(-n)
    if n < 1000:
        return _below_1000(n)
    if n < 100_000:
        thousands, rest = divmod(n, 1000)
        word = THOUSANDS.get(thousands) or f"{_below_100(thousands)} ஆயிரம்"
        # joining form: ...ஆயிரம் -> ...ஆயிரத்து (the final ம் becomes த்து)
        return word if rest == 0 else f"{word[:-2]}த்து {_below_1000(rest)}"
    if n < 10_000_000:
        lakhs, rest = divmod(n, 100_000)
        count = "ஒரு" if lakhs == 1 else _below_100(lakhs)
        return f"{count} லட்சம்" if rest == 0 else f"{count} லட்சத்து {number(rest)}"
    crores, rest = divmod(n, 10_000_000)
    count = "ஒரு" if crores == 1 else number(crores)
    return f"{count} கோடி" if rest == 0 else f"{count} கோடியே {number(rest)}"


def decimal(whole: str, fraction: str | None) -> str:
    """"16", "1" -> "பதினாறு புள்ளி ஒன்று" (digits after the point are read one by one)."""
    words = number(int(whole.replace(",", "")))
    if fraction:
        words += " புள்ளி " + " ".join(ONES[int(d)] for d in fraction)
    return words


def _date(m: re.Match) -> str:
    year, month, day = int(m.group(1)), int(m.group(2)), int(m.group(3))
    if not (1 <= month <= 12 and 1 <= day <= 31):
        return m.group(0)
    return f" {MONTHS[month - 1]} {number(day)} {number(year)} "  # no comma: one phrase, no pause


def _time(m: re.Match) -> str:
    hour, minute = int(m.group(1)), int(m.group(2))
    if hour > 23 or minute > 59:
        return m.group(0)
    return f" {number(hour)} மணி" + (f" {number(minute)} நிமிடம் " if minute else " ")


_NUM = r"(\d+(?:,\d+)*(?:\.\d+)?)"
# Units: (pattern, replacement), longest first. The number itself is converted afterwards.
_UNITS = [
    # no \b here: it does not work after a Tamil vowel sign (மணி ends in one)
    (rf"{_NUM}\s*(?:கி\.\s?மீ|km)\s*/\s*(?:மணி|hour|hr|h)(?![A-Za-z])", r"மணிக்கு \1 கிலோமீட்டர்"),
    (rf"(?:₹|Rs\.?|ரூ\.?)\s*{_NUM}", r"\1 ரூபாய்"),
    (r"%", " சதவீதம்"),
    (r"°\s*C\b", " டிகிரி செல்சியஸ்"),
    (r"°", " டிகிரி"),
    (r"மி\.\s?மீ\.?", " மில்லிமீட்டர்"),
    (r"செ\.\s?மீ\.?", " சென்டிமீட்டர்"),
    (r"கி\.\s?மீ\.?", " கிலோமீட்டர்"),
    (r"கி\.\s?கி\.?", " கிலோகிராம்"),
    (r"மி\.\s?லி\.?", " மில்லிலிட்டர்"),
    (r"(?<=\d)\s*kg\b", " கிலோகிராம்"),
    (r"(?<=\d)\s*ml\b", " மில்லிலிட்டர்"),
    (r"(?<=\d)\s*mm\b", " மில்லிமீட்டர்"),
    (r"(?<=\d)\s*cm\b", " சென்டிமீட்டர்"),
    (r"(?<=\d)\s*km\b", " கிலோமீட்டர்"),
    (r"(?<=\d)\s*g\b", " கிராம்"),
    (r"(?<=\d)\s*[lL]\b", " லிட்டர்"),
]


# ---- Latin text -> Tamil ----------------------------------------------------------------------

LETTERS = {"a": "ஏ", "b": "பி", "c": "சி", "d": "டி", "e": "ஈ", "f": "எப்", "g": "ஜி", "h": "ஹெச்", "i": "ஐ",
           "j": "ஜே", "k": "கே", "l": "எல்", "m": "எம்", "n": "என்", "o": "ஓ", "p": "பி", "q": "க்யூ", "r": "ஆர்",
           "s": "எஸ்", "t": "டி", "u": "யூ", "v": "வி", "w": "டபிள்யூ", "x": "எக்ஸ்", "y": "வை", "z": "இசட்"}
# English words in answers, as Tamil says them; anything else is spelled by sound
WORDS = {"order": "ஆர்டர்", "orders": "ஆர்டர்கள்", "member": "மெம்பர்", "credit": "கிரெடிட்", "bag": "பை",
         "bags": "பைகள்", "on": "ஆன்", "of": "ஆப்", "and": "அண்ட்", "the": "த", "for": "பார்", "to": "டு",
         "in": "இன்", "at": "அட்", "kg": "கிலோ", "rs": "ரூபாய்", "kisanvaani": "கிசான் வாணி",
         "expert": "எக்ஸ்பர்ட்", "cold": "கோல்ட்", "storage": "ஸ்டோரேஜ்", "store": "ஸ்டோர்",
         "warehouse": "வேர்ஹவுஸ்", "godown": "கோடவுன்", "urea": "யூரியா", "spray": "ஸ்ப்ரே", "payment": "பேமெண்ட்",
         "pending": "பெண்டிங்", "loan": "லோன்", "kcc": "கே சி சி", "upi": "யூ பி ஐ", "mandi": "மண்டி",
         "office": "ஆபீஸ்", "officer": "ஆபீசர்", "ticket": "டிக்கெட்", "drip": "டிரிப்", "subsidy": "மானியம்",
         # crop names that templates fill in English
         "paddy": "நெல்", "rice": "அரிசி", "cotton": "பருத்தி", "turmeric": "மஞ்சள்", "banana": "வாழை",
         "sugarcane": "கரும்பு", "onion": "வெங்காயம்", "tomato": "தக்காளி", "chilli": "மிளகாய்", "chili": "மிளகாய்",
         "maize": "மக்காச்சோளம்", "groundnut": "நிலக்கடலை", "wheat": "கோதுமை", "soybean": "சோயாபீன்"}


def fit(text: str) -> str:
    """Letters the Tamil voice lacks -> the nearest ones it has: ஃ (ஃப = f) is dropped, ஔ -> அவு,
    ஶ -> ஷ; zero-width joiners go."""
    t = unicodedata.normalize("NFC", text)
    for a, b in (("ஃ", ""), ("ஔ", "அவு"), ("ஶ", "ஷ"), ("‌", ""), ("‍", "")):
        t = t.replace(a, b)
    return t


def _latin(m: re.Match) -> str:
    from kisanvaani.tts import from_devanagari
    token = m.group(0)
    if token.lower() in WORDS:
        return WORDS[token.lower()]
    if token.isupper() and len(token) <= 5:  # acronyms and formulation codes: DAP, EC, SG
        return " ".join(LETTERS[c] for c in token.lower())
    word = from_devanagari(latin_word(token), "ta")
    # Tamil does not start a word with two consonants: a vowel goes between, as in கிரெடிட் (credit)
    word = re.sub(r"^([கசடதபமநஜஹ])்([ரல])", r"\1ி\2", word)
    return re.sub(r"^([கசடதப])்வ", r"\1ுவ", word)


def _code(m: re.Match) -> str:
    """IDs that mix letters and digits (O90001, ESC-7DBF12AB): one character at a time."""
    return " " + " ".join(ONES[int(c)] if c.isdigit() else LETTERS[c.lower()] for c in m.group(0)
                          if c.isalnum()) + " "


def words(text: str) -> str:
    """Everything in `text` that the Tamil voice cannot read -> Tamil words in Tamil script."""
    t = re.sub(r"https?://\S+", " ", text)  # links and citation tags are not read out (as in tts.normalize)
    t = re.sub(r"\[(?:[SDC]\d+|[^\]]{0,40}\d[^\]]{0,40})\]", " ", t)
    t = re.sub(r"\b(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})(?::\d{2}(?:\.\d+)?)?(?:Z|[+-]\d{2}:\d{2})?",
               lambda m: _date(m) + _time(re.match(r"(\d+):(\d+)", f"{m.group(4)}:{m.group(5)}")), t)
    t = re.sub(r"\b(\d{4})-(\d{2})-(\d{2})\b", _date, t)
    t = re.sub(r"(?<![\d:.])(\d{1,2}):(\d{2})(?![\d:])", _time, t)
    t = re.sub(r"\b[A-Za-z]+(?:-?[A-Za-z]*\d[A-Za-z\d]*)+\b", _code, t)  # O90001, ESC-7DBF12AB
    for pattern, replacement in _UNITS:
        t = re.sub(pattern, replacement, t)
    t = re.sub(r"(?<![\d.,])(\d+(?:,\d+)*)(?:\.(\d+))?(?![\d])", lambda m: " " + decimal(m.group(1), m.group(2)) + " ", t)
    t = re.sub(r"[A-Za-z]+", _latin, t)
    return fit(re.sub(r"[ \t]+", " ", t))
