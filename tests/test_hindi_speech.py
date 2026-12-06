"""Hindi answers are read end to end by the Hindi voice (kisanvaani/hindi_speech.py).

Numbers, units, dates, times, IDs, acronyms and English words become Devanagari before synthesis,
so no part of a Hindi answer goes to the English voice. The MMS voices are fakes (no model loaded).
"""
import pytest

from kisanvaani import hindi_speech as h
from kisanvaani import tts
from tests.test_tts import voices  # noqa: F401  (fake-voice fixture)

# Characters the MMS Hindi voice (facebook/mms-tts-hin) knows; anything else is silently dropped.
HIN_VOCAB = set("' -_ँंःअआइईउऊएऐऑओऔकखगघचछजझञटठडढणतथदधनपफबभमयरलवशषसह़ािीुूृॅेैॉोौ्‍")


@pytest.mark.parametrize("n, words", [
    (0, "शून्य"), (5, "पाँच"), (11, "ग्यारह"), (51, "इक्यावन"), (59, "उनसठ"), (99, "निन्यानवे"),
    (100, "एक सौ"), (250, "दो सौ पचास"), (5400, "पाँच हज़ार चार सौ"), (1720, "एक हज़ार सात सौ बीस"),
    (100000, "एक लाख"), (1234567, "बारह लाख चौंतीस हज़ार पाँच सौ सड़सठ"), (20000000, "दो करोड़"),
])
def test_numbers(n, words):
    assert h.number(n) == tts.unicodedata.normalize("NFD", words)


@pytest.mark.parametrize("text, spoken", [
    ("0%", "शून्य प्रतिशत"),
    ("0 मिमी", "शून्य मिलीमीटर"),
    ("11 किमी/घंटा", "ग्यारह किलोमीटर प्रति घंटा"),
    ("Rs 5400", "पाँच हज़ार चार सौ रुपये"),
    ("₹1,720", "एक हज़ार सात सौ बीस रुपये"),
    ("250 ml", "दो सौ पचास मिलीलीटर"),
    ("16.5°C", "सोलह दशमलव पाँच डिग्री सेल्सियस"),
    ("07:30", "सात बजकर तीस मिनट"),
    ("2026-12-08", "आठ दिसंबर दो हज़ार छब्बीस"),
    ("O90001", "ओ नौ शून्य शून्य शून्य एक"),
    ("DAP", "डी ए पी"),
    ("4 bags", "चार बैग"),
    ("member credit", "मेंबर क्रेडिट"),
    ("Tebucarb", "टेबुकार्ब"),
    ("Quinathrin", "क्विनाथ्रिन"),
    ("बारिश 5 मिमी।", "बारिश पाँच मिलीमीटर।"),
])
def test_spoken_forms(text, spoken):
    assert " ".join(h.words(text).split()) == tts.unicodedata.normalize("NFD", spoken)


ANSWERS = [
    "कल (2026-12-02) बारिश की संभावना 0%, 0 मिमी, हवा 11 किमी/घंटा। छिड़काव कर सकते हैं। [S1]",
    "आपके खाते से Rs 5400 कटे: DAP 4 bags (order O90001, on member credit), 2026-11-28 को।",
    "Tebucarb 25 EC 250 ml को 200 लीटर पानी में मिलाकर 07:30 बजे छिड़कें। ESC-7DBF12AB",
]


@pytest.mark.parametrize("answer", ANSWERS)
def test_every_character_is_one_the_hindi_voice_knows(answer):
    spoken = tts.normalize(h.words(answer))
    assert not any(c.isascii() and c.isalnum() for c in spoken)
    assert {c for c in spoken if not c.isspace() and c not in ",.।?!:;()/"} <= HIN_VOCAB


@pytest.mark.parametrize("answer", ANSWERS)
def test_hindi_answer_uses_only_the_hindi_voice(voices, answer):  # noqa: F811
    sp = tts.synthesize(answer, "hi")
    assert {lang for lang, _ in voices.runs} == {"hi"} and voices.loads == ["hi"]
    assert "english_voice" not in sp.warnings


def test_hinglish_is_read_by_the_hindi_voice_too(voices):  # noqa: F811
    tts.synthesize("Aapka order O90001 DAP 4 bags hai", "hi-en")
    assert {lang for lang, _ in voices.runs} == {"hi"}


def test_other_languages_are_unchanged(voices):  # noqa: F811
    tts.synthesize("Wind 11 km/h, order O90001", "en")
    assert {lang for lang, _ in voices.runs} == {"en"}
