"""Tamil number, unit, date and time words (kisanvaani/tamil_speech.py), and that a Tamil answer is
read by the Tamil voice only. The voices are fakes; text preparation is real."""
import re

import pytest

from kisanvaani import tamil_speech, tts

# The single characters in the MMS Tamil voice's vocabulary (facebook/mms-tts-tam vocab.json), minus digits.
TAMIL_VOICE_LETTERS = set("அஆஇஈஉஊஎஏஐஒஓகஙசஜஞடணதநனபமயரறலளழவஷஸஹாிீுூெேைொோௌ்")

WEATHER = ("Nashik வானிலை முன்னறிவிப்பு (2026-12-01T21:00:00+05:30, mock_weather_api (synthetic)):\n"
           "2026-12-02: மழை வாய்ப்பு 80%, மழை 14 மி.மீ, வெப்பநிலை 16.1 முதல் 27.9 °C, ஈரப்பதம் 85%, "
           "காற்று 8 கி.மீ/மணி.\n"
           "2026-12-02 அன்று தெளிக்க வேண்டாம்: மழை வாய்ப்பு 85% (விதி: 50% அல்லது அதிகமானால் தெளிக்கக் கூடாது).")


@pytest.mark.parametrize("n,expected", [
    (0, "பூஜ்ஜியம்"), (8, "எட்டு"), (14, "பதினான்கு"), (19, "பத்தொன்பது"), (20, "இருபது"), (27, "இருபத்தி ஏழு"),
    (50, "ஐம்பது"), (80, "எண்பது"), (85, "எண்பத்தி ஐந்து"), (99, "தொண்ணூற்றி ஒன்பது"), (100, "நூறு"),
    (105, "நூற்றி ஐந்து"), (200, "இருநூறு"), (250, "இருநூற்றி ஐம்பது"), (900, "தொள்ளாயிரம்"),
    (1000, "ஆயிரம்"), (2026, "இரண்டாயிரத்து இருபத்தி ஆறு"), (2290, "இரண்டாயிரத்து இருநூற்றி தொண்ணூறு"),
    (13590, "பதின்மூன்று ஆயிரத்து ஐந்நூற்றி தொண்ணூறு"), (100000, "ஒரு லட்சம்"),
    (125000, "ஒரு லட்சத்து இருபத்தி ஐந்து ஆயிரம்"), (10000000, "ஒரு கோடி")])
def test_number_words(n, expected):
    assert tamil_speech.number(n) == expected


def test_every_number_uses_only_letters_the_tamil_voice_has():
    for n in [*range(0, 2100), 9999, 54321, 999999, 12345678]:
        assert set(tamil_speech.number(n)) <= TAMIL_VOICE_LETTERS | {" "}, n


@pytest.mark.parametrize("text,expected", [
    ("மழை வாய்ப்பு 80%", "மழை வாய்ப்பு எண்பது சதவீதம்"),
    ("மழை 14 மி.மீ", "மழை பதினான்கு மில்லிமீட்டர்"),
    ("16.1 முதல் 27.9 °C", "பதினாறு புள்ளி ஒன்று முதல் இருபத்தி ஏழு புள்ளி ஒன்பது டிகிரி செல்சியஸ்"),
    ("காற்று 8 கி.மீ/மணி.", "காற்று மணிக்கு எட்டு கிலோமீட்டர்."),
    ("விலை ₹2,290", "விலை இரண்டாயிரத்து இருநூற்றி தொண்ணூறு ரூபாய்"),
    ("ஏக்கருக்கு 80 g, நீர் 200 l", "ஏக்கருக்கு எண்பது கிராம், நீர் இருநூறு லிட்டர்"),
    ("2026-12-09 அன்று", "டிசம்பர் ஒன்பது இரண்டாயிரத்து இருபத்தி ஆறு அன்று"),
    ("காலை 9:30 மணிக்கு", "காலை ஒன்பது மணி முப்பது நிமிடம் மணிக்கு")])
def test_units_dates_and_times(text, expected):
    assert tamil_speech.words(text).strip() == expected


def test_plain_tamil_text_is_left_alone():
    assert tamil_speech.words("நாளை மழை வருமா") == "நாளை மழை வருமா"


@pytest.mark.parametrize("text, spoken", [
    ("ஆர்டர் O00012", "ஆர்டர் ஓ பூஜ்ஜியம் பூஜ்ஜியம் பூஜ்ஜியம் ஒன்று இரண்டு"),
    ("டிக்கெட் ESC-7DBFBD05", "டிக்கெட் ஈ எஸ் சி ஏழு டி பி எப் பி டி பூஜ்ஜியம் ஐந்து"),
])
def test_codes_are_read_one_character_at_a_time_in_tamil(text, spoken):
    assert " ".join(tamil_speech.words(text).split()) == spoken


def _spoken(text, lang):
    spoken = tts.speak_names(tts.for_listening(text, lang), lang)
    return tts.normalize(tamil_speech.words(spoken) if lang == "ta" else spoken)


def test_weather_answer_has_no_english_or_digits_left():
    spoken = _spoken(WEATHER, "ta")
    assert not re.search(r"[A-Za-z0-9%°]", spoken), spoken
    assert spoken.startswith("நாசிக் வானிலை முன்னறிவிப்பு") and "நாளை" in spoken
    assert "எண்பது சதவீதம்" in spoken and "மணிக்கு எட்டு கிலோமீட்டர்" in spoken


def test_weather_answer_is_read_by_the_tamil_voice_only():
    runs = [voice for sentence in tts.segments(_spoken(WEATHER, "ta"), "ta") for voice, _ in sentence]
    assert runs and set(runs) == {"ta"}


def test_other_languages_keep_their_number_reading():
    assert "eighty" in _spoken("बारिश की संभावना 80%", "hi")
