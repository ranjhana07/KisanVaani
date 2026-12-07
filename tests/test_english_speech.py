"""English answers: what the English voice would misread or skip (kisanvaani/english_speech.py).

The MMS voices are fakes (no model loaded).
"""
import pytest

from kisanvaani import english_speech as e
from kisanvaani import tts
from tests.test_tts import voices  # noqa: F401  (fake-voice fixture)


def spoken(text: str) -> str:
    return tts.normalize(e.words(tts.for_listening(text, "en")))


@pytest.mark.parametrize("text, expected", [
    ("DAP 4 bags", "dee ay pee four bags"),
    ("order O90001", "order oh nine zero zero zero one"),
    ("ticket ESC-7DBF12AB", "ticket ee ess see seven dee bee eff one two ay bee"),
    ("loan L0012", "loan el zero zero one two"),
    ("at 10:00 AM", "at ten o'clock ay em"),
    ("at 07:30", "at seven thirty"),
    ("at 07:05", "at seven oh five"),
    ("the 3rd and 21st", "the third and twenty first"),
    ("16.5°C", "sixteen point five degrees Celsius"),
    ("7% p.a.", "seven percent per year"),
    ("DO NOT spray", "DO NOT spray"),
    ("Spraying in Indore on 2026-12-02", "Spraying in Indore tomorrow"),
])
def test_spoken_forms(text, expected):
    assert " ".join(spoken(text).split()) == expected


@pytest.mark.parametrize("word, latin", [
    ("नियम", "niyam"), ("छिड़काव", "chhirakaav"), ("తంజావూరు", "tanjaavooru"), ("வரங்கல்", "varangal"),
])
def test_indian_script_words_are_spelled_in_latin_letters(word, latin):
    assert e.romanize(word) == latin


def test_english_answer_with_hindi_section_title_is_read_whole_by_the_english_voice(voices):  # noqa: F811
    sp = tts.synthesize("Source: soybean guide, section 5. छिड़काव के नियम. DAP 4 bags (order O90001).", "en")
    assert {lang for lang, _ in voices.runs} == {"en"}
    assert sum(n for _, n in voices.runs) >= 15  # the Hindi words are read, not dropped
