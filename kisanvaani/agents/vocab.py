"""Name lookups for crops and mandis in en/hi/mr/te/ta (incl. romanised Hindi).

These are only translations of names used in the data pack, so a question can be
matched to table values. They contain no prices, doses or other farming data.
Short stems (e.g. 'कांद') also match inflected forms such as 'कांद्याला'.
"""
import re

COMMODITIES = {
    "soybean": {"hi": "सोयाबीन", "mr": "सोयाबीन",
                "aliases": ["soybean", "soyabean", "soya", "सोयाबीन", "सोयाबिन", "సోయా", "சோயா"]},
    "onion": {"hi": "प्याज़", "mr": "कांदा",
              "aliases": ["onion", "pyaz", "pyaaz", "kanda", "प्याज", "कांद", "ఉల్లి", "வெங்காய"]},
    "cotton": {"hi": "कपास", "mr": "कापूस",
               "aliases": ["cotton", "kapas", "कपास", "कापूस", "कापस", "कपाशी", "పత్తి", "பருத்தி"]},
    "paddy": {"hi": "धान", "mr": "भात",
              "aliases": ["paddy", "rice", "dhan", "धान", "भात", "వడ్లు", "వరి", "நெல்"]},
    "wheat": {"hi": "गेहूं", "mr": "गहू",
              "aliases": ["wheat", "gehu", "gehun", "गेहूं", "गेहूँ", "गहू"]},
    "gram": {"hi": "चना", "mr": "हरभरा",
             "aliases": ["gram", "chana", "चना", "हरभरा"]},
    "chilli": {"hi": "मिर्च", "mr": "मिरची",
               "aliases": ["chilli", "chili", "mirch", "मिर्च", "मिरची", "మిరప", "மிளகாய்"]},
    "turmeric": {"hi": "हल्दी", "mr": "हळद",
                 "aliases": ["turmeric", "haldi", "हल्दी", "हळद", "పసుపు", "மஞ்சள்"]},
    "groundnut": {"hi": "मूंगफली", "mr": "भुईमूग",
                  "aliases": ["groundnut", "peanut", "moongphali", "मूंगफली", "भुईमूग", "వేరుశనగ", "நிலக்கடலை"]},
}

MANDIS = {
    "Indore": {"hi": "इंदौर", "mr": "इंदूर", "aliases": ["indore", "इंदौर", "इंदूर"]},
    "Ujjain": {"hi": "उज्जैन", "mr": "उज्जैन", "aliases": ["ujjain", "उज्जैन"]},
    "Lasalgaon": {"hi": "लासलगांव", "mr": "लासलगाव", "aliases": ["lasalgaon", "लासलगाव", "लासलगांव"]},
    "Pimpalgaon": {"hi": "पिंपलगांव", "mr": "पिंपळगाव", "aliases": ["pimpalgaon", "पिंपळगाव", "पिंपलगांव"]},
    "Jalgaon": {"hi": "जलगांव", "mr": "जळगाव", "aliases": ["jalgaon", "जळगाव", "जलगांव"]},
    "Warangal": {"hi": "वरंगल", "mr": "वरंगल", "aliases": ["warangal", "वरंगल", "వరంగల్"]},
    "Miryalaguda": {"hi": "मिर्यालगुडा", "mr": "मिर्यालगुडा", "aliases": ["miryalaguda", "మిర్యాలగూడ"]},
    "Thanjavur": {"hi": "तंजावुर", "mr": "तंजावूर", "aliases": ["thanjavur", "तंजावुर", "தஞ்சாவூர்"]},
    "Erode": {"hi": "ईरोड", "mr": "ईरोड", "aliases": ["erode", "ईरोड", "ஈரோடு"]},
}


_VIRAMAS = "्్்"  # Devanagari, Telugu, Tamil
_VOWEL_SIGNS = "[ा-ौా-ౌா-ௌ]"


def _in(alias: str, text: str) -> bool:
    """Alias in text, also when an ending replaces its final virama: தஞ்சாவூர் + இல் = தஞ்சாவூரில் ("in Thanjavur")."""
    if alias in text:
        return True
    return alias[-1] in _VIRAMAS and re.search(re.escape(alias[:-1]) + _VOWEL_SIGNS, text) is not None


def find(text: str, table: dict) -> list[str]:
    t = text.lower()
    return [key for key, v in table.items() if any(_in(a.lower(), t) for a in v["aliases"])]


def display(key: str, table: dict, lang: str) -> str:
    return table[key].get(lang, key)

# Districts that have a weather feed (feeds/weather/<district>.json). Names only.
DISTRICTS = {
    "Indore": {"hi": "इंदौर", "mr": "इंदूर", "aliases": ["indore", "इंदौर", "इंदूर"]},
    "Ujjain": {"hi": "उज्जैन", "mr": "उज्जैन", "aliases": ["ujjain", "उज्जैन"]},
    "Nashik": {"hi": "नासिक", "mr": "नाशिक", "aliases": ["nashik", "nasik", "नासिक", "नाशिक"]},
    "Jalgaon": {"hi": "जलगांव", "mr": "जळगाव", "aliases": ["jalgaon", "जलगांव", "जळगाव"]},
    "Warangal": {"hi": "वरंगल", "mr": "वरंगल", "aliases": ["warangal", "वरंगल", "వరంగల్"]},
    "Nalgonda": {"hi": "नलगोंडा", "mr": "नलगोंडा", "aliases": ["nalgonda", "नलगोंडा", "నల్గొండ", "నల్లగొండ"]},
    "Thanjavur": {"hi": "तंजावुर", "mr": "तंजावूर", "aliases": ["thanjavur", "तंजावुर", "தஞ்சாவூர்"]},
    "Erode": {"hi": "ईरोड", "mr": "ईरोड", "aliases": ["erode", "ईरोड", "ஈரோடு"]},
}

# Villages / towns served by depots and cold stores (depots.csv, cold_storage.csv). Names only.
PLACES = {
    "Sanwer": {"hi": "सांवेर", "mr": "सांवेर", "aliases": ["sanwer", "सांवेर", "सांवेर", "साँवेर"]},
    "Depalpur": {"hi": "देपालपुर", "mr": "देपालपूर", "aliases": ["depalpur", "देपालपुर", "देपालपूर"]},
    "Tarana": {"hi": "तराना", "mr": "तराना", "aliases": ["tarana", "तराना"]},
    "Mahidpur": {"hi": "महिदपुर", "mr": "महिदपूर", "aliases": ["mahidpur", "महिदपुर", "महिदपूर"]},
    "Lasalgaon": {"hi": "लासलगांव", "mr": "लासलगाव", "aliases": ["lasalgaon", "लासलगाव", "लासलगांव"]},
    "Niphad": {"hi": "निफाड", "mr": "निफाड", "aliases": ["niphad", "निफाड"]},
    "Pimpalgaon": {"hi": "पिंपलगांव", "mr": "पिंपळगाव", "aliases": ["pimpalgaon", "पिंपळगाव", "पिंपलगांव"]},
    "Chopda": {"hi": "चोपड़ा", "mr": "चोपडा", "aliases": ["chopda", "चोपडा", "चोपड़ा"]},
    "Yawal": {"hi": "यावल", "mr": "यावल", "aliases": ["yawal", "यावल"]},
    "Hanamkonda": {"aliases": ["hanamkonda", "हनमकोंडा", "హనుమకొండ", "హన్మకొండ"]},
    "Parkal": {"aliases": ["parkal", "परकाल", "పరకాల"]},
    "Miryalaguda": {"aliases": ["miryalaguda", "मिर्यालगुडा", "మిర్యాలగూడ"]},
    "Devarakonda": {"aliases": ["devarakonda", "देवरकोंडा", "దేవరకొండ"]},
    "Orathanadu": {"aliases": ["orathanadu", "ஒரத்தநாடு"]},
    "Kumbakonam": {"aliases": ["kumbakonam", "கும்பகோணம்"]},
    "Gobichettipalayam": {"aliases": ["gobichettipalayam", "gobi", "கோபிசெட்டிபாளையம்"]},
    "Bhavani": {"aliases": ["bhavani", "பவானி"]},
}


# Place names as people write and say them in every app language, so a question in any script finds
# the place ("இந்தோரில் மழை" -> Indore). Several spoken spellings per script; the first one in each
# script is the one the TTS voice reads. Added to the aliases of every table that has the place.
# Spellings written for this project, not from the data pack: a native speaker should check them.
SPELLINGS = {
    "Indore": ["இந்தூர்", "இந்தோர்", "இண்டோர்", "ఇండోర్", "ఇందోర్", "ఇందౌర్"],
    "Ujjain": ["உஜ்ஜைன்", "உஜ்ஜயினி", "ఉజ్జయిని", "ఉజ్జైన్"],
    "Nashik": ["நாசிக்", "நாஷிக்", "నాసిక్", "నాశిక్"],
    "Jalgaon": ["ஜல்காவ்", "ஜல்கான்", "ஜல்காவுன்", "జల్గావ్", "జల్గాం", "జల్గాంవ్"],
    "Warangal": ["வாரங்கல்", "வரங்கல்", "వరంగల్"],
    "Nalgonda": ["நல்கொண்டா", "நல்லகொண்டா", "నల్గొండ", "నల్లగొండ"],
    "Thanjavur": ["தஞ்சாவூர்", "தஞ்சை", "తంజావూరు", "తంజావూర్"],
    "Erode": ["ஈரோடு", "ఈరోడ్", "ఈరోడు"],
    "Sanwer": ["சான்வேர்", "సాన్వేర్"],
    "Depalpur": ["தேபால்பூர்", "దేపాల్పూర్"],
    "Tarana": ["தரானா", "తరానా"],
    "Mahidpur": ["மஹித்பூர்", "மகித்பூர்", "మహిద్పూర్"],
    "Lasalgaon": ["லாசல்காவ்", "லாசல்கான்", "లాసల్గావ్", "లాసల్గాం"],
    "Niphad": ["நிபாட்", "நிஃபாட்", "నిఫాడ్", "నిఫాడ్"],
    "Pimpalgaon": ["பிம்பல்காவ்", "பிம்பல்கான்", "పింపల్గావ్", "పింపల్గాం"],
    "Chopda": ["சோப்டா", "చోప్డా"],
    "Yawal": ["யாவல்", "యావల్"],
    "Hanamkonda": ["ஹனம்கொண்டா", "ஹனுமகொண்டா", "హనుమకొండ", "హన్మకొండ"],
    "Parkal": ["பரகாலா", "பர்க்கால்", "పరకాల"],
    "Miryalaguda": ["மிரியாலகுடா", "மிர்யாலகுடா", "మిర్యాలగూడ"],
    "Devarakonda": ["தேவரகொண்டா", "దేవరకొండ"],
    "Orathanadu": ["ஒரத்தநாடு", "ఒరత్తనాడు", "ओरथनाडु", "ओरत्तनाडु"],
    "Kumbakonam": ["கும்பகோணம்", "కుంభకోణం", "కుంబకోణం", "कुंभकोणम", "कुंबकोणम"],
    "Gobichettipalayam": ["கோபிசெட்டிபாளையம்", "గోబిచెట్టిపాళయం", "गोबिचेट्टिपालयम"],
    "Bhavani": ["பவானி", "భవాని", "भवानी"],
}
# Hindi/Marathi spellings for the Telangana and Tamil Nadu villages that had none
for _name, _deva in {"Hanamkonda": ["हनमकोंडा", "हनुमकोंडा"], "Parkal": ["परकाल"], "Miryalaguda": ["मिर्यालगुडा"],
                     "Devarakonda": ["देवरकोंडा"]}.items():
    SPELLINGS[_name] += _deva

# States in the data (mandi_prices.csv, farmers.csv, the documents' `state` tag), in all five languages.
STATES = {
    "Madhya Pradesh": {"hi": "मध्य प्रदेश", "mr": "मध्य प्रदेश",
                       "aliases": ["madhya pradesh", "madhyapradesh", "मध्य प्रदेश", "मध्यप्रदेश",
                                   "மத்தியப் பிரதேசம்", "மத்திய பிரதேசம்", "மத்தியப்பிரதேசம்",
                                   "మధ్యప్రదేశ్", "మధ్య ప్రదేశ్"]},
    "Maharashtra": {"hi": "महाराष्ट्र", "mr": "महाराष्ट्र",
                    "aliases": ["maharashtra", "महाराष्ट्र", "மகாராஷ்டிரா", "மகாராஷ்டிரம்", "மஹாராஷ்டிரா",
                                "మహారాష్ట్ర"]},
    "Telangana": {"hi": "तेलंगाना", "mr": "तेलंगणा",
                  "aliases": ["telangana", "तेलंगाना", "तेलंगणा", "தெலங்கானா", "தெலுங்கானா", "తెలంగాణ", "తెలంగాణా"]},
    "Tamil Nadu": {"hi": "तमिलनाडु", "mr": "तमिळनाडू",
                   "aliases": ["tamil nadu", "tamilnadu", "तमिलनाडु", "तमिल नाडु", "तमिळनाडू", "तमिळनाडु",
                               "தமிழ்நாடு", "தமிழ் நாடு", "తమిళనాడు", "తమిళ నాడు"]},
}
DISTRICT_STATE = {"Indore": "Madhya Pradesh", "Ujjain": "Madhya Pradesh", "Nashik": "Maharashtra",
                  "Jalgaon": "Maharashtra", "Warangal": "Telangana", "Nalgonda": "Telangana",
                  "Thanjavur": "Tamil Nadu", "Erode": "Tamil Nadu"}

for _table in (DISTRICTS, PLACES, MANDIS):
    for _name, _entry in _table.items():
        for _spelling in SPELLINGS.get(_name, []):
            if _spelling not in _entry["aliases"]:
                _entry["aliases"].append(_spelling)

# Telugu and Tamil display names, so a Telugu or Tamil answer names the crop and place in its own script
# (display() falls back to the English key). Places: the first spelling in that script above.
CROP_NAMES = {"soybean": ("సోయాబీన్", "சோயாபீன்"), "onion": ("ఉల్లిపాయ", "வெங்காயம்"), "cotton": ("పత్తి", "பருத்தி"),
              "paddy": ("వరి", "நெல்"), "wheat": ("గోధుమ", "கோதுமை"), "gram": ("శనగ", "கொண்டைக்கடலை"),
              "chilli": ("మిర్చి", "மிளகாய்"), "turmeric": ("పసుపు", "மஞ்சள்"), "groundnut": ("వేరుశనగ", "நிலக்கடலை")}
for _name, (_te, _ta) in CROP_NAMES.items():
    COMMODITIES[_name].setdefault("te", _te)
    COMMODITIES[_name].setdefault("ta", _ta)
for _table in (DISTRICTS, PLACES, MANDIS):
    for _name, _entry in _table.items():
        for _lang, (_lo, _hi) in (("te", ("ఀ", "౿")), ("ta", ("஀", "௿"))):
            _native = next((a for a in SPELLINGS.get(_name, []) if _lo <= a[0] <= _hi), None)
            if _native:
                _entry.setdefault(_lang, _native)


PLACE_TABLES = (DISTRICTS, PLACES, MANDIS, STATES)


def places_in(text: str) -> list[str]:
    """English names of the places and states named in `text`, in any script, plus the state of
    each district named ("இந்தோரில் மழை" -> ["Indore", "Madhya Pradesh"]). Used to help document search."""
    names = []
    for table in PLACE_TABLES:
        for name in find(text, table):
            for n in (name, DISTRICT_STATE.get(name)):
                if n and n not in names:
                    names.append(n)
    return names


def tamil_name(name: str) -> str | None:
    """The first Tamil-script spelling of a place or state ("Madhya Pradesh" -> "மத்தியப் பிரதேசம்")."""
    for table in PLACE_TABLES:
        if name in table:
            return next((a for a in table[name]["aliases"] if "஀" <= a[0] <= "௿"), None)  # Tamil block
    return None
