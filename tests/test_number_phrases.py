"""Temperatures, dates and IDs are each spoken in one piece, never split with a pause inside.

tts.chunks() cuts the spoken text at sentence and clause marks, with a pause after each piece.
A temperature ("29.7 °C", "18.3–29.7 °C"), a date ("2026-11-26") or an ID ("ESC-7DBF12AB") must not
be cut: "eighteen point three | twenty nine point seven" leaves a gap in the middle of one value.
Only temperature ranges get the "to" word; other dashes are left as written.
"""
import pytest

from kisanvaani import english_speech, hindi_speech, marathi_speech, tamil_speech, telugu_speech, tts

CONVERT = {"en": english_speech.words, "hi": hindi_speech.words, "mr": marathi_speech.words,
           "te": telugu_speech.words, "ta": tamil_speech.words}


def pieces(text: str, lang: str) -> list[str]:
    spoken = CONVERT[lang](tts.ranges(text, lang))
    return [" ".join(r for _, r in runs) for runs, _ in tts.chunks(tts.normalize(spoken), lang)]


@pytest.mark.parametrize("lang, text, phrase", [
    ("en", "Temperature 29.7 °C, humidity 64.5%.", "twenty nine point seven degrees Celsius"),
    ("en", "Temperature 18.3–29.7 °C today.", "eighteen point three to twenty nine point seven degrees Celsius"),
    ("hi", "तापमान 29.7 °C रहेगा।", "उनतीस दशमलव सात डिग्री सेल्सियस"),
    ("hi", "तापमान 18.3 – 29.7 °C रहेगा।", "अठारह दशमलव तीन से उनतीस दशमलव सात डिग्री सेल्सियस"),
    ("mr", "तापमान 18.3—29.7 °C राहील.", "अठरा पूर्णांक तीन ते एकोणतीस पूर्णांक सात अंश सेल्सिअस"),
    ("te", "ఉష్ణోగ్రత 18.3–29.7 °C ఉంటుంది.", "పద్దెనిమిది పాయింట్ మూడు నుండి ఇరవై తొమ్మిది పాయింట్ ఏడు డిగ్రీల సెల్సియస్"),
    ("ta", "வெப்பநிலை 18.3-29.7 °C இருக்கும்.", "பதினெட்டு புள்ளி மூன்று முதல் இருபத்தி ஒன்பது புள்ளி ஏழு டிகிரி செல்சியஸ்"),
])
def test_temperature_is_inside_one_piece(lang, text, phrase):
    got = pieces(text, lang)
    assert any(phrase in p for p in got), got


@pytest.mark.parametrize("lang", list(CONVERT))
@pytest.mark.parametrize("value", ["2026-11-26", "2026-12-01T21:00:00+05:30", "O90001", "ESC-7DBF12AB", "L0012"])
def test_dates_and_ids_are_one_piece(lang, value):
    assert len(pieces(f"Value {value} here", lang)) == 1


@pytest.mark.parametrize("text", ["Use 2-2.5 kg per acre.", "Order placed on 2026-11-26.", "Ticket ESC-7DBF12AB is open.",
                                  "Pages 3 - 5 of the guide."])
def test_only_temperature_ranges_get_the_to_word(text):
    assert tts.ranges(text, "en") == text


def test_range_word_in_each_language():
    assert {lang: tts.ranges("18-29 °C", lang) for lang in tts.RANGE_WORD} == {
        "en": "18 to 29 °C", "hi": "18 से 29 °C", "mr": "18 ते 29 °C", "te": "18 నుండి 29 °C",
        "ta": "18 முதல் 29 °C"}


PUNCTUATED = {  # commas, semicolon, brackets, colon, full stop / danda, question mark, decimals
    "en": "Rain 12.5 mm, wind 8.2 km/h; arrivals 1200 quintals (Lasalgaon): good. Sell now? Wait 2.5 weeks.",
    "hi": "बारिश 12.5 मिमी, हवा 8.2 किमी/घंटा; आवक 1200 क्विंटल (लासलगाँव): अच्छा। अभी बेचें? 2.5 हफ्ते रुकें॥ ठीक है",
    "mr": "पाऊस 12.5 मिमी, वारा 8.2 किमी/तास; आवक 1200 क्विंटल (लासलगाव): चांगले. आता विकावे? 2.5 आठवडे थांबा.",
    "te": "వర్షం 12.5 మి.మీ, గాలి 8.2 కి.మీ/గం; రాక 1200 క్వింటాళ్లు (లాసల్గావ్): బాగుంది. ఇప్పుడు అమ్మాలా? 2.5 వారాలు ఆగండి.",
    "ta": "மழை 12.5 மி.மீ, காற்று 8.2 கி.மீ/மணி; வரத்து 1200 குவிண்டால் (லாசல்காவ்): நல்லது. இப்போது விற்கலாமா? 2.5 வாரம் காத்திருங்கள்.",
}
POINT = {"en": "point", "hi": "दशमलव", "mr": "पूर्णांक", "te": "పాయింట్", "ta": "புள்ளி"}


@pytest.mark.parametrize("lang", list(CONVERT))
def test_every_punctuation_mark_is_a_pause_in_every_language(lang):
    """7 Dec: "for all languages I want them to follow punctuations"."""
    got = pieces(PUNCTUATED[lang], lang)
    expected = 8 if lang == "hi" else 7  # rain | wind | arrivals | place | good | sell now? | wait; Hindi: + one after ॥
    assert len(got) == expected, got


@pytest.mark.parametrize("lang", list(CONVERT))
def test_a_decimal_point_is_read_as_point_not_a_full_stop(lang):
    """7 Dec: "treat '.' in numbers as point and not a period"."""
    got = pieces(PUNCTUATED[lang], lang)
    assert sum(p.count(POINT[lang]) for p in got) == 3, got  # 12.5, 8.2 and 2.5, each inside its own piece
    assert all(not p.rstrip().endswith(POINT[lang]) for p in got), got  # never cut right after "point"
