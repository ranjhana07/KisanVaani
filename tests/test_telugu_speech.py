"""Telugu answers are read end to end by the Telugu voice (kisanvaani/telugu_speech.py).

The MMS voices are fakes (no model loaded). The Telugu voice's letters are listed here, from
facebook/mms-tts-tel's vocab.json, so the test does not need the model.
"""
import pytest

from kisanvaani import telugu_speech as m
from kisanvaani import tts
from tests.test_tts import voices  # noqa: F401  (fake-voice fixture)

TEL_VOCAB = set("' -6_ంఃఅఆఇఈఉఊఎఏఐఒఓఔకఖగఘచఛజఞటఠడఢణతథదధనపఫబభమయరలళవశషసహాిీుూృెేైొోౌ్–")


@pytest.mark.parametrize("n, words", [
    (0, "సున్నా"), (11, "పదకొండు"), (19, "పందొమ్మిది"), (29, "ఇరవై తొమ్మిది"), (100, "వంద"),
    (150, "నూట యాభై"), (250, "రెండు వందల యాభై"), (1000, "వెయ్యి"), (1720, "వెయ్యి ఏడు వందల ఇరవై"),
    (5400, "ఐదు వేల నాలుగు వందల"), (100000, "లక్ష"), (20000000, "రెండు కోట్ల"),
])
def test_numbers(n, words):
    assert m.number(n) == words


@pytest.mark.parametrize("text, spoken", [
    ("20%", "ఇరవై శాతం"),
    ("1.5 మి.మీ,", "ఒకటి పాయింట్ ఐదు మిల్లీమీటర్లు,"),
    ("11 కి.మీ/గం.", "గంటకు పదకొండు కిలోమీటర్లు."),
    ("29 °C", "ఇరవై తొమ్మిది డిగ్రీల సెల్సియస్"),
    ("Rs 5400", "ఐదు వేల నాలుగు వందల రూపాయలు"),
    ("07:30", "ఏడు గంటల ముప్పై నిమిషాలు"),
    ("2026-12-02", "రెండు డిసెంబర్ రెండు వేల ఇరవై ఆరు"),
    ("O90001", "ఓ తొమ్మిది సున్నా సున్నా సున్నా ఒకటి"),
    ("DAP 4 bags", "డీ ఏ పీ నాలుగు బ్యాగులు"),
    ("KisanVaani లో cotton", "కిసాన్ వాణి లో పత్తి"),
    ("ఆఫీసర్‌ను", "ఆఫీసర్ను"),
])
def test_spoken_forms(text, spoken):
    assert " ".join(m.words(text).split()) == spoken


def test_word_lists_use_only_letters_the_voice_has():
    lists = m.ONES + m.TEENS + m.TENS[2:] + m.MONTHS + list(m.LETTERS.values())
    assert set("".join(lists)) <= TEL_VOCAB | {" "}


ANSWERS = [
    "వరంగల్ వాతావరణ అంచనా (2026-12-01T21:30:00+05:30, IMD): 2026-12-02: వర్షం అవకాశం 20%, వర్షం 1.5 మి.మీ, "
    "ఉష్ణోగ్రత 16 నుండి 29 °C, తేమ 64%, గాలి 11 కి.మీ/గం.",
    "Rs 5400, DAP 4 bags (order O90001, on member credit) [S1]. Tebucarb 25 EC 250 ml, 200 లీటర్లు.",
    "KisanVaani లో cotton మార్గదర్శకం లేదు. దయచేసి ఫీల్డ్ ఆఫీసర్‌ను అడగండి.",
]


@pytest.mark.parametrize("answer", ANSWERS)
def test_every_character_is_one_the_telugu_voice_knows(answer):
    spoken = tts.normalize(m.words(answer))
    assert not any(c.isascii() and c.isalnum() for c in spoken)
    assert {c for c in spoken if not c.isspace() and c not in ",.।?!:;()/"} <= TEL_VOCAB


@pytest.mark.parametrize("answer", ANSWERS)
def test_telugu_answer_uses_only_the_telugu_voice(voices, answer):  # noqa: F811
    sp = tts.synthesize(answer, "te")
    assert {lang for lang, _ in voices.runs} == {"te"} and voices.loads == ["te"]
    assert "english_voice" not in sp.warnings
