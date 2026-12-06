"""Voice is switched on for Tamil only (the default VOICE_LANGUAGES=ta): other languages' recordings
are refused with a clear message, and their answers are not read out. Fake models only."""
from pathlib import Path
from types import SimpleNamespace

import pytest
import requests
from fastapi.testclient import TestClient
from streamlit.testing.v1 import AppTest

from backend.main import app
from kisanvaani import speech, tts
from kisanvaani.config import Settings, get_settings
from tests.test_speech import wav

client = TestClient(app)
APP = str(Path(__file__).resolve().parent.parent / "frontend" / "app.py")


@pytest.fixture
def tamil_only(monkeypatch):
    monkeypatch.setattr(get_settings(), "voice_languages", "ta")
    monkeypatch.setenv("VOICE_LANGUAGES", "ta")


def test_default_is_tamil_only():
    assert Settings.model_fields["voice_languages"].default == "ta"


@pytest.mark.parametrize("lang", ["en", "hi", "mr", "te", "hi-en"])
def test_other_languages_cannot_be_transcribed(tamil_only, monkeypatch, lang):
    monkeypatch.setattr(speech, "transcribe", lambda *a: pytest.fail("no model may run"))
    r = client.post("/transcribe", files={"audio": ("q.wav", wav())}, data={"language": lang})
    assert r.status_code == 422 and r.json()["error"] == "unsupported_language" and "Tamil" in r.json()["message"]


def test_tamil_is_transcribed(tamil_only, monkeypatch):
    monkeypatch.setattr(speech, "transcribe", lambda data, name, lang: speech.Transcript("நாளை மழை வருமா", lang, 2.0))
    r = client.post("/transcribe", files={"audio": ("q.wav", wav())}, data={"language": "ta"})
    assert r.status_code == 200 and r.json()["language"] == "ta"


def test_only_tamil_answers_are_spoken(tamil_only, monkeypatch):
    spoken = []
    monkeypatch.setattr(tts, "synthesize", lambda text, lang: spoken.append(lang) or tts.Speech(
        data=b"x", duration_s=1.0, voices=["tam"], load_s=0.0, synth_s=0.1, warnings=[], format="mp3",
        sample_rate=16000))
    hi = client.post("/ask", json={"question": "इंदौर मंडी में सोयाबीन का भाव", "language": "hi", "speak": True}).json()
    ta = client.post("/ask", json={"question": "தஞ்சாவூர் நெல் விலை", "language": "ta", "speak": True}).json()
    assert hi["audio"] is None and hi["audio_error"]["code"] == "voice_off" and hi["answer"]
    assert ta["audio"] is not None and spoken == ["ta"]


@pytest.fixture
def backend(monkeypatch):
    calls = []

    def post(url, json=None, files=None, data=None, **kw):
        path = url.rsplit("/", 1)[-1]
        calls.append((path, data if path == "transcribe" else json))
        body = ({"text": "நாளை மழை வருமா", "language": "ta", "language_name": "Tamil", "confidence": 0.9,
                 "warnings": []} if path == "transcribe" else {"answer": "ok", "sources": []})
        return SimpleNamespace(ok=True, status_code=200, json=lambda: body, text="",
                               headers={"content-type": "application/json"})
    monkeypatch.setattr(requests, "get", lambda url, **kw: SimpleNamespace(json=lambda: {"status": "ok"}))
    monkeypatch.setattr(requests, "post", post)
    return calls


def test_speak_tab_records_tamil_whatever_the_page_language(tamil_only, backend):
    at = AppTest.from_file(APP, default_timeout=30).run()  # page language English
    assert any("Tamil only for now" in c.value for c in at.caption)
    at.audio_input[0].upload("q.wav", b"RIFF-fake").run()
    assert backend == [("transcribe", {"language": "ta"})]
    assert at.selectbox[-1].value == "தமிழ் (Tamil)"  # answered in Tamil, so it can be read out


def test_read_aloud_only_requested_for_tamil(tamil_only, backend):
    at = AppTest.from_file(APP, default_timeout=30).run()
    assert "Tamil answers only" in at.checkbox[0].label
    at.checkbox[0].check().run()
    at.text_area[0].input("Indore soybean price?")
    at.button[0].click().run()
    assert "speak" not in backend[-1][1]  # English question: no audio requested
    at.selectbox[0].select("தமிழ் (Tamil)").run()
    at.text_area[0].input("தஞ்சாவூர் நெல் விலை")
    at.button[0].click().run()
    assert backend[-1][1]["speak"] is True
