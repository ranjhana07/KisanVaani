"""Marathi answers are read end to end by the Marathi voice (kisanvaani/marathi_speech.py).

The MMS voices are fakes (no model loaded). The Marathi voice's letters are listed here, from
facebook/mms-tts-mar's vocab.json, so the test does not need the model.
"""
import pytest

from kisanvaani import marathi_speech as m
from kisanvaani import tts
from tests.test_tts import voices  # noqa: F401  (fake-voice fixture)

MAR_VOCAB = set("' -_ʇʈंःअआइईउऊऋएऐओऔकखगघङचछजझञटठडढणतथदधनपफबभमयरऱलळऴवशषसहािीुूृेैोौ्0124679")


@pytest.mark.parametrize("n, words", [
    (0, "शून्य"), (9, "नऊ"), (16, "सोळा"), (45, "पंचेचाळीस"), (99, "नव्व्याण्णव"), (100, "शंभर"),
    (150, "एकशे पन्नास"), (250, "दोनशे पन्नास"), (1720, "एक हजार सातशे वीस"), (100000, "एक लाख"),
    (20000000, "दोन कोटी"),
])
def test_numbers(n, words):
    assert m.number(n) == words


@pytest.mark.parametrize("text, spoken", [
    ("0%", "शून्य टक्के"),
    ("0 मिमी,", "शून्य मिलिमीटर,"),
    ("8 किमी/तास.", "आठ किलोमीटर प्रति तास."),
    ("15 किमी/तासपेक्षा", "पंधरा किलोमीटर प्रति तासपेक्षा"),
    ("₹1,720", "एक हजार सातशे वीस रुपये"),
    ("16.5°C", "सोळा पूर्णांक पाच अंश सेल्सिअस"),
    ("07:30", "सात वाजून तीस मिनिटे"),
    ("2026-12-02", "दोन डिसेंबर दोन हजार सव्वीस"),
    ("O90001", "ओ नऊ शून्य शून्य शून्य एक"),
    ("DAP 4 bags", "डी ए पी चार बेग"),
    ("मॉडल भाव", "मोडल भाव"),
    ("फ़सल", "फसल"),
])
def test_spoken_forms(text, spoken):
    assert " ".join(m.words(text).split()) == spoken


def test_number_words_use_only_letters_the_voice_has():
    assert set("".join(m.BELOW_100 + m.MONTHS + list(m.LETTERS.values()))) <= MAR_VOCAB


ANSWERS = [
    "इंदूर येथे 2026-12-02 रोजी फवारणीसाठी हवामान (अंदाज 2026-12-01T21:30:00+05:30): पावसाची शक्यता 0%, "
    "अपेक्षित पाऊस 0 मिमी, वारा 8 किमी/तास.",
    "बाजार: लासलगाव, पीक: कांदा (2026-12-01) - मॉडल भाव ₹1,720 प्रति क्विंटल (किमान ₹1,500, कमाल ₹2,105).",
    "Rs 5400, DAP 4 bags (order O90001, on member credit) [S1]. Tebucarb 25 EC 250 ml, 200 लिटर.",
]


@pytest.mark.parametrize("answer", ANSWERS)
def test_every_character_is_one_the_marathi_voice_knows(answer):
    spoken = tts.normalize(m.words(answer))
    assert not any(c.isascii() and c.isalnum() for c in spoken)
    assert {c for c in spoken if not c.isspace() and c not in ",.।?!:;()/"} <= MAR_VOCAB


@pytest.mark.parametrize("answer", ANSWERS)
def test_marathi_answer_uses_only_the_marathi_voice(voices, answer):  # noqa: F811
    sp = tts.synthesize(answer, "mr")
    assert {lang for lang, _ in voices.runs} == {"mr"} and voices.loads == ["mr"]
    assert "english_voice" not in sp.warnings
