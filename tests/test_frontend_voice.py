"""Streamlit frontend: the voice section (review and correct the transcript, then /ask) and the
unchanged text form. The backend is replaced by a fake `requests`; no server or model runs."""
from pathlib import Path
from types import SimpleNamespace

import pytest
import requests
from streamlit.testing.v1 import AppTest

APP = str(Path(__file__).resolve().parent.parent / "frontend" / "app.py")


@pytest.fixture
def backend(monkeypatch):
    calls = []

    def get(url, **kw):
        return SimpleNamespace(json=lambda: {"status": "ok"})

    def post(url, json=None, files=None, data=None, **kw):
        path = url.rsplit("/", 1)[-1]
        if path == "transcribe":
            calls.append((path, data))
            body = {"text": "நாளை மழை வருமா", "language": "ta", "language_name": "Tamil",
                    "confidence": 0.9, "warnings": []}
            return SimpleNamespace(ok=True, status_code=200, json=lambda: body, text="",
                                   headers={"content-type": "application/json"})
        calls.append((path, json))
        body = {"answer": "Soybean modal price ...", "sources": [{"table": "mandi_prices"}]}
        return SimpleNamespace(ok=True, status_code=200, json=lambda: body, text="")
    monkeypatch.setattr(requests, "get", get)
    monkeypatch.setattr(requests, "post", post)
    return calls


def test_text_question_still_goes_to_ask(backend):
    at = AppTest.from_file(APP, default_timeout=30).run()
    at.text_area[0].input("इंदौर मंडी में सोयाबीन का भाव?")
    at.button[0].click().run()  # "Ask" form button
    assert backend == [("ask", {"question": "इंदौर मंडी में सोयाबीन का भाव?", "language": "en"})]
    assert at.success[0].value.startswith("Soybean")


def _with_language(label):
    at = AppTest.from_file(APP, default_timeout=30).run()
    at.selectbox[0].select(label).run()
    return at


def test_speak_tab_has_a_microphone_and_nothing_is_sent_without_audio(backend):
    at = _with_language("தமிழ் (Tamil)")
    assert not at.exception
    assert [t.label for t in at.tabs] == ["⌨️ Type", "🎤 Speak"]
    assert at.audio_input[0].label == "Record your question" and not at.audio_input[0].disabled
    assert len(at.radio) == 0 and any(c.value.startswith("Speak in Tamil") for c in at.caption)
    assert backend == []


def test_english_can_be_spoken(backend):
    at = AppTest.from_file(APP, default_timeout=30).run()  # English is the default
    assert not at.audio_input[0].disabled and any(c.value.startswith("Speak in English") for c in at.caption)
    at.audio_input[0].upload("q.wav", b"RIFF-fake-recording").run()
    assert backend == [("transcribe", {"language": "en"})]
    assert at.selectbox[-1].value == "English"


def test_a_finished_recording_is_converted_once_automatically(backend):
    at = _with_language("தமிழ் (Tamil)")
    at.audio_input[0].upload("q.wav", b"RIFF-fake-recording").run()
    assert backend == [("transcribe", {"language": "ta"})]
    box = next(t for t in at.text_area if t.key == "voice_text")
    assert box.value == "நாளை மழை வருமா" and at.selectbox[-1].value == "தமிழ் (Tamil)"
    at.run()  # a rerun with the same recording does not convert it again
    assert len(backend) == 1


def test_hinglish_is_heard_as_hindi_and_answered_in_hinglish(backend):
    at = _with_language("Hinglish (Hindi + English)")
    at.audio_input[0].upload("q.wav", b"RIFF-fake-recording").run()
    assert backend == [("transcribe", {"language": "hi"})]
    assert at.selectbox[-1].value == "Hinglish (Hindi + English)"


def test_corrected_transcript_and_language_are_sent_to_ask(backend):
    at = AppTest.from_file(APP, default_timeout=30)
    at.session_state["transcript"] = {"text": "Indor mandi soyabin bhav", "language": "hi", "language_name": "Hindi",
                                      "confidence": 0.42, "warnings": ["low_confidence", "quiet_audio"]}
    at.session_state["voice_text"] = "Indor mandi soyabin bhav"
    at.session_state["voice_lang"] = "हिन्दी (Hindi)"
    at.run()
    assert any(c.value == "Language: Hindi (as selected)" for c in at.caption)
    assert len(at.warning) == 2
    box = next(t for t in at.text_area if t.key == "voice_text")
    box.input("इंदौर मंडी में सोयाबीन का भाव क्या है?")
    next(b for b in at.button if b.label == "Ask this question").click().run()
    assert backend[-1] == ("ask", {"question": "इंदौर मंडी में सोयाबीन का भाव क्या है?", "language": "hi"})
