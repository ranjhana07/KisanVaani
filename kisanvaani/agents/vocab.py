"""Name lookups for crops and mandis in en/hi/mr/te/ta (incl. romanised Hindi).

These are only translations of names used in the data pack, so a question can be
matched to table values. They contain no prices, doses or other farming data.
Short stems (e.g. 'कांद') also match inflected forms such as 'कांद्याला'.
"""

COMMODITIES = {
    "soybean": {"hi": "सोयाबीन", "mr": "सोयाबीन",
                "aliases": ["soybean", "soyabean", "soya", "सोयाबीन", "सोयाबिन"]},
    "onion": {"hi": "प्याज़", "mr": "कांदा",
              "aliases": ["onion", "pyaz", "pyaaz", "kanda", "प्याज", "कांद", "ఉల్లి", "வெங்காய"]},
    "cotton": {"hi": "कपास", "mr": "कापूस",
               "aliases": ["cotton", "kapas", "कपास", "कापूस", "పత్తి", "பருத்தி"]},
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


def find(text: str, table: dict) -> list[str]:
    t = text.lower()
    return [key for key, v in table.items() if any(a.lower() in t for a in v["aliases"])]


def display(key: str, table: dict, lang: str) -> str:
    return table[key].get(lang, key)
