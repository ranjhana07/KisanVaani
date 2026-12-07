"""Tamil answers: IDs, acronyms and English words are read by the Tamil voice too (kisanvaani/tamil_speech.py).

Numbers, units, dates and times are covered in test_tamil_speech-style tests in test_tts.py; this file
covers the Latin text that used to go to the English voice. The MMS voices are fakes (no model loaded);
the Tamil voice's letters are listed from facebook/mms-tts-tam's vocab.json.
"""
import pytest

from kisanvaani import tamil_speech as m
from kisanvaani import tts
from tests.test_tts import voices  # noqa: F401  (fake-voice fixture)

TAM_VOCAB = set("' 0123456 79_aஅஆஇஈஉஊஎஏஐஒஓகஙசஜஞடணதநனபமயரறலளழவஷஸஹாிீுூெேைொோௌ்")


@pytest.mark.parametrize("text, spoken", [
    ("O90001", "ஓ ஒன்பது பூஜ்ஜியம் பூஜ்ஜியம் பூஜ்ஜியம் ஒன்று"),
    ("DAP 4 bags", "டி ஏ பி நான்கு பைகள்"),
    ("order O90001, on member credit", "ஆர்டர் ஓ ஒன்பது பூஜ்ஜியம் பூஜ்ஜியம் பூஜ்ஜியம் ஒன்று , ஆன் மெம்பர் கிரெடிட்"),
    ("Tebucarb 25 EC", "டேபுகார்ப் இருபத்தி ஐந்து ஈ சி"),
    ("5 SG", "ஐந்து எஸ் ஜி"),
    ("KisanVaani இல் cotton", "கிசான் வாணி இல் பருத்தி"),
    ("paddy, banana", "நெல், வாழை"),
    ("Quinathrin", "குவினாத்ரின்"),
    ("ஃபீல்டு", "பீல்டு"),
])
def test_spoken_forms(text, spoken):
    assert " ".join(m.words(text).split()) == spoken


def test_letter_names_and_words_use_only_letters_the_voice_has():
    assert set("".join(list(m.LETTERS.values()) + list(m.WORDS.values()))) <= TAM_VOCAB


ANSWERS = [
    "தஞ்சாவூர் வானிலை (2026-12-01T21:30:00+05:30, IMD): மழை வாய்ப்பு 80%, மழை 14 மி.மீ, காற்று 12 கி.மீ/மணி.",
    "Rs 5400, DAP 4 bags (order O90001, on member credit) [S1]. Tebucarb 25 EC 250 ml, 200 லிட்டர்.",
    "KisanVaani இல் cotton வழிகாட்டி இல்லை. Florimectin, Hexaprozole, ESC-7DBF12AB, ஃபீல்டு ஆபீசர்.",
]


@pytest.mark.parametrize("answer", ANSWERS)
def test_every_character_is_one_the_tamil_voice_knows(answer):
    spoken = tts.normalize(m.words(answer))
    assert not any(c.isascii() and c.isalnum() for c in spoken)
    assert {c for c in spoken if not c.isspace() and c not in ",.।?!:;()/"} <= TAM_VOCAB


@pytest.mark.parametrize("answer", ANSWERS)
def test_tamil_answer_uses_only_the_tamil_voice(voices, answer):  # noqa: F811
    sp = tts.synthesize(answer, "ta")
    assert {lang for lang, _ in voices.runs} == {"ta"} and voices.loads == ["ta"]
    assert "english_voice" not in sp.warnings
