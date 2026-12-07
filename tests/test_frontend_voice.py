"""Streamlit frontend: the Assistant's single chat box. Typed text goes to /ask; a recording (the
box's microphone, or an attached file) is transcribed and shown to check and correct, then /ask. The backend is replaced by a fake `requests`; no server
or model runs."""
from types import SimpleNamespace

import pytest
import requests

from tests.frontend_helpers import T, answers, app, button, chat, record


@pytest.fixture
def backend(monkeypatch):
    calls = []

    def get(url, **kw):
        return SimpleNamespace(ok=True, json=lambda: {"status": "ok"})

    def post(url, json=None, files=None, data=None, **kw):
        path = url.rsplit("/", 1)[-1]
        if path == "transcribe":
            calls.append((path, data))
            body = {"text": "நாளை மழை வருமா", "language": "ta", "language_name": "Tamil",
                    "confidence": 0.9, "warnings": []}
            return SimpleNamespace(ok=True, status_code=200, json=lambda: body, text="",
                                   headers={"content-type": "application/json"})
        calls.append((path, json))
        body = {"answer": "Soybean modal price ...", "sources": [{"table": "mandi_prices"}], "status": "ok"}
        return SimpleNamespace(ok=True, status_code=200, json=lambda: body, text="")
    monkeypatch.setattr(requests, "get", get)
    monkeypatch.setattr(requests, "post", post)
    return calls


def test_text_question_still_goes_to_ask(backend):
    at = app().run()
    chat(at, "इंदौर मंडी में सोयाबीन का भाव?")
    assert backend == [("ask", {"question": "इंदौर मंडी में सोयाबीन का भाव?", "language": "en"})]
    assert any(a.startswith("Soybean") for a in answers(at))


def _with_language(label):
    at = app().run()
    at.selectbox[0].select(label).run()
    return at


def test_one_chat_box_for_text_and_voice_and_nothing_is_sent_without_input(backend):
    at = _with_language("தமிழ் (Tamil)")
    assert not at.exception
    assert len(at.chat_input) == 1 and not at.audio_input and not at.text_area  # no separate speech section
    box = at.chat_input[0]
    assert box.proto.accept_audio and box.proto.accept_file and box.placeholder == T["ta"]["chat_ph"]
    assert len(at.radio) == 0 and any(c.value.startswith(T["ta"]["speak_in"].format(lang="Tamil")) for c in at.caption)
    assert backend == []


def test_english_can_be_spoken(backend):
    at = app().run()  # English is the default
    assert at.chat_input[0].proto.accept_audio and any(c.value.startswith("Speak in English") for c in at.caption)
    record(at)
    assert backend == [("transcribe", {"language": "en"})]
    assert at.selectbox[-1].value == "English"


def test_a_finished_recording_is_converted_once_automatically(backend):
    at = _with_language("தமிழ் (Tamil)")
    record(at)
    assert backend == [("transcribe", {"language": "ta"})]
    box = next(t for t in at.text_area if t.key == "voice_text")
    assert box.value == "நாளை மழை வருமா" and at.selectbox[-1].value == "தமிழ் (Tamil)"
    at.run()  # a rerun with the same recording does not convert it again
    assert len(backend) == 1


def test_hinglish_is_heard_as_hindi_and_answered_in_hinglish(backend):
    at = _with_language("Hinglish (Hindi + English)")
    record(at)
    assert backend == [("transcribe", {"language": "hi"})]
    assert at.selectbox[-1].value == "Hinglish (Hindi + English)"


def test_corrected_transcript_and_language_are_sent_to_ask(backend):
    at = app()
    at.session_state["transcript"] = {"text": "Indor mandi soyabin bhav", "language": "hi", "language_name": "Hindi",
                                      "confidence": 0.42, "warnings": ["low_confidence", "quiet_audio"]}
    at.session_state["voice_text"] = "Indor mandi soyabin bhav"
    at.session_state["voice_lang"] = "हिन्दी (Hindi)"
    at.run()
    assert any(c.value == "Language: Hindi (as selected)" for c in at.caption)
    assert len(at.warning) == 2
    assert not any(c[0] == "ask" for c in backend)  # never sent before the farmer confirms
    box = next(t for t in at.text_area if t.key == "voice_text")
    box.input("इंदौर मंडी में सोयाबीन का भाव क्या है?")
    button(at, "Ask this question").click().run()
    assert backend[-1] == ("ask", {"question": "इंदौर मंडी में सोयाबीन का भाव क्या है?", "language": "hi"})
