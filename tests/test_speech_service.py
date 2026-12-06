"""The speech microservice (services/speech) and the API service's calls to it.

No model is loaded in these tests: speech.transcribe and tts.synthesize are fakes. The HTTP call from
the API to the speech service is faked too (httpx.post), so no second process is started.
"""
from types import SimpleNamespace

import httpx
import pytest
from fastapi.testclient import TestClient

from backend import main as api_main
from kisanvaani import indic_asr, speech, tts
from kisanvaani.config import Settings, get_settings
from services.speech import main as speech_main

api = TestClient(api_main.app)
svc = TestClient(speech_main.app)

PRICE_Q = {"question": "What is the price of soybean in Indore mandi today?", "language": "ta"}


def fake_speech(text="வணக்கம்"):
    return SimpleNamespace(format="mp3", mime_type="audio/mpeg", sample_rate=16000, duration_s=1.234,
                           voices=["ta"], warnings=[], load_s=0.0, synth_s=0.1, data=b"ID3fake")


@pytest.fixture
def fake_models(monkeypatch):
    spoken = []

    def synth(text, language):
        spoken.append((text, language))
        return fake_speech()

    monkeypatch.setattr(tts, "synthesize", synth)
    monkeypatch.setattr(speech, "transcribe", lambda data, name, lang: SimpleNamespace(
        as_dict=lambda: {"text": "தஞ்சாவூர் நெல் விலை", "language": lang, "confidence": 0.93}))
    return spoken


# ---- the speech service itself ---------------------------------------------------------------

def test_health_never_loads_a_model(monkeypatch):
    monkeypatch.setattr(indic_asr, "get_model", lambda: pytest.fail("health must not load the model"))
    body = svc.get("/health").json()
    assert body["status"] == "ok" and body["service"] == "kisanvaani-speech"
    assert body["stt_loaded"] is False and isinstance(body["tts_voices_loaded"], list)


def test_speak_returns_base64_audio(fake_models):
    body = svc.post("/speak", json={"text": "வணக்கம்", "language": "ta"}).json()
    assert body["audio_error"] is None
    assert body["audio"]["mime_type"] == "audio/mpeg" and body["audio"]["duration_s"] == 1.23
    import base64
    assert base64.b64decode(body["audio"]["base64"]) == b"ID3fake"
    assert fake_models == [("வணக்கம்", "ta")]


def test_speak_failure_is_reported_not_raised(monkeypatch):
    def broken(text, language):
        raise tts.TTSError("tts_unavailable", "voice could not be loaded")
    monkeypatch.setattr(tts, "synthesize", broken)
    r = svc.post("/speak", json={"text": "வணக்கம்", "language": "ta"})
    assert r.status_code == 200
    assert r.json() == {"audio": None, "audio_error": {"code": "tts_unavailable",
                                                       "message": "voice could not be loaded"}}


def test_transcribe_returns_text(fake_models):
    r = svc.post("/transcribe", data={"language": "ta"}, files={"audio": ("q.wav", b"RIFF....", "audio/wav")})
    assert r.status_code == 200 and r.json()["text"] == "தஞ்சாவூர் நெல் விலை"


def test_transcribe_error_keeps_its_status(monkeypatch):
    def bad(data, name, lang):
        raise speech.SpeechError("unsupported_format", "not an audio file", 415)
    monkeypatch.setattr(speech, "transcribe", bad)
    r = svc.post("/transcribe", data={"language": "ta"}, files={"audio": ("q.txt", b"hello", "text/plain")})
    assert r.status_code == 415 and r.json()["error"] == "unsupported_format"


# ---- the API service calling it --------------------------------------------------------------

@pytest.fixture
def remote(monkeypatch):
    """Point the API at a speech service and record the HTTP calls it makes."""
    monkeypatch.setattr(get_settings(), "speech_service_url", "http://speech:8100/")
    calls = []

    def post(url, **kw):
        calls.append((url, kw))
        if url.endswith("/speak"):
            body = {"audio": {"format": "mp3", "base64": "SUQz"}, "audio_error": None}
            return httpx.Response(200, json=body, request=httpx.Request("POST", url))
        return httpx.Response(200, json={"text": "தஞ்சாவூர்", "language": "ta"},
                              request=httpx.Request("POST", url))

    monkeypatch.setattr(httpx, "post", post)
    monkeypatch.setattr(tts, "synthesize", lambda *a: pytest.fail("the API must not run TTS itself"))
    monkeypatch.setattr(speech, "transcribe", lambda *a: pytest.fail("the API must not run STT itself"))
    return calls


def test_ask_speaks_through_the_service(remote):
    body = api.post("/ask", json={**PRICE_Q, "speak": True}).json()
    assert body["audio"] == {"format": "mp3", "base64": "SUQz"} and body["audio_error"] is None
    (url, kw), = remote
    assert url == "http://speech:8100/speak"
    assert kw["json"] == {"text": body["answer"], "language": "ta"}  # only the answer text is sent


def test_voice_policy_stays_in_the_api(remote, monkeypatch):
    monkeypatch.setattr(get_settings(), "voice_languages", "ta")
    body = api.post("/ask", json={**PRICE_Q, "language": "hi", "speak": True}).json()
    assert body["audio_error"]["code"] == "voice_off"
    assert remote == []  # the service was never called for a language whose voice is off


def test_speech_service_down_keeps_the_answer(monkeypatch):
    monkeypatch.setattr(get_settings(), "speech_service_url", "http://speech:8100")

    def down(url, **kw):
        raise httpx.ConnectError("connection refused")
    monkeypatch.setattr(httpx, "post", down)
    plain = api.post("/ask", json=PRICE_Q).json()
    body = api.post("/ask", json={**PRICE_Q, "speak": True}).json()
    assert body["answer"] == plain["answer"] and body["sources"] == plain["sources"]
    assert body["audio"] is None and body["audio_error"]["code"] == "tts_unavailable"


def test_transcribe_through_the_service(remote):
    r = api.post("/transcribe", data={"language": "ta"}, files={"audio": ("q.webm", b"\x1aE\xdf\xa3", "audio/webm")})
    assert r.status_code == 200 and r.json()["text"] == "தஞ்சாவூர்"
    (url, kw), = remote
    assert url == "http://speech:8100/transcribe"
    assert kw["data"] == {"language": "ta"} and kw["files"]["audio"][0] == "q.webm"


def test_transcribe_service_down_is_503(monkeypatch):
    monkeypatch.setattr(get_settings(), "speech_service_url", "http://speech:8100")

    def down(url, **kw):
        raise httpx.ConnectError("connection refused")
    monkeypatch.setattr(httpx, "post", down)
    r = api.post("/transcribe", data={"language": "ta"}, files={"audio": ("q.wav", b"RIFF", "audio/wav")})
    assert r.status_code == 503 and r.json()["error"] == "stt_unavailable"


# ---- configuration --------------------------------------------------------------------------

def test_missing_database_settings_fail_clearly():
    s = Settings(_env_file=None, postgres_user="", postgres_password="", postgres_db="")
    with pytest.raises(RuntimeError, match="POSTGRES_USER, POSTGRES_PASSWORD, POSTGRES_DB"):
        s.conninfo


def test_speech_service_needs_no_database_settings():
    s = Settings(_env_file=None)  # what the speech container gets: no POSTGRES_* at all
    assert s.voice_on and s.speech_service_url == ""
