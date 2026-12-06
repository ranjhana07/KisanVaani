"""Hindi words for everything in a Hindi answer, so the Hindi voice reads it end to end.

tts.py sends any Latin text in an answer to the English voice, so a Hindi answer used to switch voice
for every number ("80%"), unit ("ml"), date, order ID ("O90001"), acronym ("DAP") and product name
("Tebucarb 25 EC"). Here all of those become Devanagari before the voice sees them:

    "80%"            -> "अस्सी प्रतिशत"
    "Rs 5400"        -> "पाँच हज़ार चार सौ रुपये"
    "2026-12-08"     -> "आठ दिसंबर दो हज़ार छब्बीस"
    "O90001"         -> "ओ नौ शून्य शून्य शून्य एक"
    "DAP", "EC"      -> "डी ए पी", "ई सी"
    "Tebucarb"       -> "टेबुकार्ब"  (spelled by sound: see latin_word)

Used only for speech (tts.synthesize, Hindi and Hinglish answers); the text on screen is unchanged.
Hindi numbers below 100 are irregular (इक्यावन, उनसठ), so all 100 are listed. The word lists and the
spelling-by-sound rules were written by the AI for this project: a native speaker should check them.
Nukta letters are written as letter + "़" (ज़), the form the MMS Hindi voice knows.
"""
from __future__ import annotations

import re
import unicodedata

N = "़"  # nukta, as a separate mark
BELOW_100 = (
    "शून्य एक दो तीन चार पाँच छह सात आठ नौ "
    "दस ग्यारह बारह तेरह चौदह पंद्रह सोलह सत्रह अठारह उन्नीस "
    "बीस इक्कीस बाईस तेईस चौबीस पच्चीस छब्बीस सत्ताईस अट्ठाईस उनतीस "
    "तीस इकतीस बत्तीस तैंतीस चौंतीस पैंतीस छत्तीस सैंतीस अड़तीस उनतालीस "
    "चालीस इकतालीस बयालीस तैंतालीस चवालीस पैंतालीस छियालीस सैंतालीस अड़तालीस उनचास "
    "पचास इक्यावन बावन तिरपन चौवन पचपन छप्पन सत्तावन अट्ठावन उनसठ "
    "साठ इकसठ बासठ तिरसठ चौंसठ पैंसठ छियासठ सड़सठ अड़सठ उनहत्तर "
    "सत्तर इकहत्तर बहत्तर तिहत्तर चौहत्तर पचहत्तर छिहत्तर सतहत्तर अठहत्तर उनासी "
    "अस्सी इक्यासी बयासी तिरासी चौरासी पचासी छियासी सत्तासी अट्ठासी नवासी "
    "नब्बे इक्यानवे बानवे तिरानवे चौरानवे पचानवे छियानवे सत्तानवे अट्ठानवे निन्यानवे"
).split()
assert len(BELOW_100) == 100
MONTHS = ["जनवरी", "फ़रवरी", "मार्च", "अप्रैल", "मई", "जून", "जुलाई", "अगस्त", "सितंबर", "अक्टूबर", "नवंबर",
          "दिसंबर"]
THOUSAND, LAKH, CRORE = f"हज{N}ार", "लाख", f"करोड{N}"


def number(n: int) -> str:
    """Whole number -> Hindi words, Indian grouping (हज़ार, लाख, करोड़)."""
    if n < 0:
        return "माइनस " + number(-n)
    if n < 100:
        return BELOW_100[n]
    parts = []
    for size, word in ((10_000_000, CRORE), (100_000, LAKH), (1000, THOUSAND), (100, "सौ")):
        count, n = divmod(n, size)
        if count:
            parts.append(f"{number(count)} {word}")
    if n:
        parts.append(BELOW_100[n])
    return " ".join(parts)


def decimal(whole: str, fraction: str | None) -> str:
    """"16", "1" -> "सोलह दशमलव एक" (digits after the point are read one by one)."""
    words = number(int(whole.replace(",", "")))
    if fraction:
        words += " दशमलव " + " ".join(BELOW_100[int(d)] for d in fraction)
    return words


def _date(m: re.Match) -> str:
    year, month, day = int(m.group(1)), int(m.group(2)), int(m.group(3))
    if not (1 <= month <= 12 and 1 <= day <= 31):
        return m.group(0)
    return f" {number(day)} {MONTHS[month - 1]} {number(year)} "


def _time(hour: int, minute: int) -> str:
    if hour > 23 or minute > 59:
        return f" {number(hour)} {number(minute)} "
    return f" {number(hour)} बजे " if not minute else f" {number(hour)} बजकर {number(minute)} मिनट "


# ---- Latin text -> Devanagari ---------------------------------------------------------------------

LETTERS = {"a": "ए", "b": "बी", "c": "सी", "d": "डी", "e": "ई", "f": f"एफ{N}", "g": "जी", "h": "एच", "i": "आई",
           "j": "जे", "k": "के", "l": "एल", "m": "एम", "n": "एन", "o": "ओ", "p": "पी", "q": "क्यू", "r": "आर",
           "s": "एस", "t": "टी", "u": "यू", "v": "वी", "w": "डब्ल्यू", "x": "एक्स", "y": "वाई", "z": f"ज{N}ेड"}
# English words that appear in answers (templates, item names, ledger descriptions). Anything else is
# spelled by sound.
WORDS = {"order": "ऑर्डर", "orders": "ऑर्डर", "member": "मेंबर", "credit": "क्रेडिट", "bag": "बैग", "bags": "बैग",
         "on": "ऑन", "of": "ऑफ़", "and": "एंड", "the": "द", "for": "फ़ॉर", "to": "टू", "in": "इन", "at": "ऐट",
         "rust": "रस्ट", "kg": "किलो", "rs": "रुपये", "co": "को", "op": "ऑप", "cold": "कोल्ड", "store": "स्टोर",
         "storage": "स्टोरेज", "chain": "चेन", "agri": "एग्री", "multi": "मल्टी", "commodity": "कमोडिटी",
         "produce": "प्रोड्यूस", "warehouse": "वेयरहाउस", "godown": "गोदाम", "grain": "ग्रेन", "banana": "बनाना",
         "onion": "अनियन", "urea": "यूरिया", "seed": "सीड", "seeds": "सीड", "trap": "ट्रैप", "traps": "ट्रैप",
         "pheromone": "फ़ेरोमोन", "spray": "स्प्रे", "payment": "पेमेंट", "pending": "पेंडिंग", "loan": "लोन",
         "kcc": "के सी सी", "upi": "यू पी आई", "mandi": "मंडी", "yellow": "येलो", "mosaic": "मोज़ेक",
         "girdle": "गर्डल", "beetle": "बीटल", "stem": "स्टेम", "fly": "फ़्लाई", "pink": "पिंक",
         "bollworm": "बॉलवर्म", "whitefly": "व्हाइटफ़्लाई", "blast": "ब्लास्ट", "brown": "ब्राउन",
         "plant": "प्लांट", "hopper": "हॉपर", "thrips": "थ्रिप्स", "office": "ऑफ़िस", "officer": "ऑफ़िसर",
         "field": "फ़ील्ड", "expert": "एक्सपर्ट", "ticket": "टिकट", "drip": "ड्रिप", "subsidy": "सब्सिडी"}
WORDS = {k: unicodedata.normalize("NFD", v) for k, v in WORDS.items()}  # nukta as a separate mark

CONSONANTS = {"b": "ब", "c": "क", "d": "ड", "f": "फ" + N, "g": "ग", "h": "ह", "j": "ज", "k": "क", "l": "ल",
              "m": "म", "n": "न", "p": "प", "q": "क", "r": "र", "s": "स", "t": "ट", "v": "व", "w": "व",
              "y": "य", "z": "ज" + N}
DIGRAPHS = {"sh": "श", "ch": "च", "th": "थ", "ph": "फ" + N, "kh": "ख", "gh": "घ", "bh": "भ", "dh": "ध",
            "ck": "क", "qu": "क्व", "ng": "ंग", "wh": "व"}
# (independent vowel, vowel sign); longest first
VOWELS = [("ee", "ई", "ी"), ("ea", "ई", "ी"), ("oo", "ऊ", "ू"), ("ai", "ऐ", "ै"), ("ay", "ए", "े"),
          ("au", "औ", "ौ"), ("aw", "ऑ", "ॉ"), ("ou", "औ", "ौ"), ("oa", "ओ", "ो"), ("ie", "आई", "ाइ"),
          ("a", "आ", "ा"), ("e", "ए", "े"), ("i", "इ", "ि"), ("o", "ओ", "ो"), ("u", "उ", "ु")]


def latin_word(word: str) -> str:
    """An English or Latin-script word (a product name, a facility name) spelled by sound in
    Devanagari: "Tebucarb" -> "टेबुकार्ब", "Florimectin" -> "फ्लोरिमेक्टिन". Approximate by design;
    words the answers use often are in WORDS instead."""
    w = word.lower()
    if w in WORDS:
        return WORDS[w]
    w = re.sub(r"(.)\1", r"\1", w)  # double letters: one sound
    if len(w) > 3 and w.endswith("e") and w[-2] not in "aeiou":
        w = w[:-1]  # silent final e (Endovane, Hexaprozole)
    out, i, prev_consonant = [], 0, False
    while i < len(w):
        rest = w[i:]
        vowel = next((v for v in VOWELS if rest.startswith(v[0])), None)
        if rest[0] == "y" and (i == len(w) - 1 or (prev_consonant and rest[1:2] not in "aeiou")):
            vowel = ("y", "ई", "ी")  # y as a vowel: "safety", "fly"
        if rest.startswith("tion"):
            vowel = None
        if vowel:
            out.append(vowel[2] if prev_consonant else vowel[1])
            i += len(vowel[0])
            prev_consonant = False
            continue
        two = rest[:2]
        if rest.startswith("tion"):
            sound, step = "शन", 4  # "solution" -> सोलुशन
        elif two in DIGRAPHS:
            sound, step = DIGRAPHS[two], 2
        elif rest[0] == "c" and rest[1:2] in ("e", "i", "y"):
            sound, step = "स", 1  # soft c: "cell", "Paracloride" keeps hard c before l
        elif rest[0] == "x":
            sound, step = "क्स", 1
        elif rest[0] in CONSONANTS:
            sound, step = CONSONANTS[rest[0]], 1
        else:
            i += 1
            continue
        if prev_consonant and not sound.startswith("ं"):
            out.append("्")
        out.append(sound)
        i += step
        prev_consonant = True
    return "".join(out)


def _latin(m: re.Match) -> str:
    token = m.group(0)
    if token.lower() in WORDS:
        return WORDS[token.lower()]
    if token.isupper() and len(token) <= 5:  # acronyms and formulation codes: DAP, EC, SG, KCC
        return " ".join(LETTERS[c] for c in token.lower())
    return latin_word(token)


def _code(m: re.Match) -> str:
    """IDs that mix letters and digits (O90001, F0001, ESC-7DBF12AB): one character at a time."""
    return " " + " ".join(BELOW_100[int(c)] if c.isdigit() else LETTERS[c.lower()] for c in m.group(0)
                          if c.isalnum()) + " "


# ---- the whole answer -----------------------------------------------------------------------

_NUM = r"(\d+(?:,\d+)*(?:\.\d+)?)"
_UNITS = [  # (pattern, replacement), applied before plain numbers; the number is converted afterwards
    (rf"{_NUM}\s*(?:किमी|कि\.मी\.|km)\s*/\s*(?:घंटा|घं|hour|hr|h)(?![A-Za-z])", r"\1 किलोमीटर प्रति घंटा"),
    (rf"(?:₹|Rs\.?|रु\.?)\s*{_NUM}", r"\1 रुपये"),
    (r"%", " प्रतिशत"),
    (r"°\s*C(?![A-Za-z])", " डिग्री सेल्सियस"),
    (r"°", " डिग्री"),
    (r"(?<=\d)\s*(?:मिमी|मि\.मी\.|mm)(?![A-Za-zऀ-ॣ])", " मिलीमीटर"),
    (r"(?<=\d)\s*(?:सेमी|से\.मी\.|cm)(?![A-Za-zऀ-ॣ])", " सेंटीमीटर"),
    (r"(?<=\d)\s*(?:किमी|कि\.मी\.|km)(?![A-Za-zऀ-ॣ])", " किलोमीटर"),
    (r"(?<=\d)\s*(?:मिली|मि\.ली\.|ml)(?![A-Za-zऀ-ॣ])", " मिलीलीटर"),
    (r"(?<=\d)\s*(?:किग्रा|कि\.ग्रा\.|kg)(?![A-Za-zऀ-ॣ])", " किलोग्राम"),
    (r"(?<=\d)\s*(?:ग्रा|g)(?![A-Za-zऀ-ॣ])", " ग्राम"),
    (r"(?<=\d)\s*[lL](?![A-Za-z])", " लीटर"),
]


def words(text: str) -> str:
    """Everything in `text` that the Hindi voice cannot read -> Hindi words in Devanagari."""
    t = unicodedata.normalize("NFD", text)  # nukta letters as letter + mark (the voice's form)
    t = re.sub(r"https?://\S+", " ", t)  # links and citation tags are not read out (as in tts.normalize)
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
    return re.sub(r"[ \t]+", " ", t)
