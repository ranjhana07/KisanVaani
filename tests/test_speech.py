"""Speech to text (kisanvaani/speech.py and POST /transcribe).

The IndicConformer and Whisper models are always fakes: no model is loaded and nothing is downloaded. Audio
decoding is real (PyAV) on WAV bytes generated here.
"""
import io
import wave
from types import SimpleNamespace

import numpy as np
import pytest
from fastapi.testclient import TestClient

from backend.main import app
from kisanvaani import indic_asr, speech
from kisanvaani.config import get_settings

client = TestClient(app)


def wav(seconds=2.0, amplitude=0.2, rate=16000) -> bytes:
    t = np.arange(int(seconds * rate)) / rate
    samples = (np.clip(amplitude * np.sin(2 * np.pi * 220 * t), -1, 1) * 32767).astype("<i2")
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1), w.setsampwidth(2), w.setframerate(rate), w.writeframes(samples.tobytes())
    return buf.getvalue()


class FakeIndic:
    """Stands in for indic_asr.IndicASR: transcribe returns (text, confidence) or raises `error`."""

    def __init__(self, text="इंदौर मंडी में सोयाबीन का भाव क्या है", confidence=0.9, error=None):
        self.text, self.confidence, self.error, self.calls = text, confidence, error, []

    def transcribe(self, audio, lang, decoding="ctc"):
        self.calls.append((lang, decoding))
        if self.error:
            raise self.error
        return self.text, self.confidence


@pytest.fixture
def fake_model(monkeypatch):
    def use(**kw):
        fake = FakeIndic(**kw)
        monkeypatch.setattr(indic_asr, "_model", fake)
        return fake
    yield use
    speech.reset_model()


# ---- recognition ----------------------------------------------------------------------

def test_transcribes_hindi(fake_model):
    fake = fake_model()
    r = speech.transcribe(wav(), "question.wav", "hi").as_dict()
    assert r["text"].startswith("इंदौर") and r["language"] == "hi" and r["language_name"] == "Hindi"
    assert r["confidence"] == 0.9 and r["needs_review"] is True and r["warnings"] == []
    assert r["model"] == "indic-conformer-600m" and fake.calls == [("hi", "ctc")]


@pytest.mark.parametrize("given,used", [("hi", "hi"), ("mr", "mr"), ("te", "te"), ("ta", "ta"), ("hi-en", "hi")])
def test_the_chosen_language_is_used(fake_model, given, used):
    fake = fake_model(text="q")
    r = speech.transcribe(wav(), "q.wav", given)
    assert r.language == used and fake.calls == [(used, "ctc")]


@pytest.mark.parametrize("lang", ["auto", None, "fr", "ur"])
def test_languages_without_a_speech_model_are_rejected(fake_model, lang):
    fake = fake_model()
    with pytest.raises(speech.SpeechError) as e:
        speech.transcribe(wav(), "q.wav", lang)
    assert e.value.code == "unsupported_language" and "type" in e.value.message and fake.calls == []


class FakeWhisperModel:
    """Stands in for faster_whisper.WhisperModel."""

    def __init__(self, text="What is the soybean price in Indore?", avg_logprob=-0.3, no_speech_prob=0.05):
        self.text, self.avg, self.nsp, self.calls = text, avg_logprob, no_speech_prob, []

    def transcribe(self, audio, **kw):
        self.calls.append(kw)
        segs = [SimpleNamespace(text=" " + self.text, avg_logprob=self.avg, no_speech_prob=self.nsp)] if self.text else []
        return iter(segs), None


@pytest.fixture
def fake_english(monkeypatch):
    def use(**kw):
        fake = FakeWhisperModel(**kw)
        monkeypatch.setattr(speech, "_english", speech.EnglishASR(fake))
        return fake
    yield use
    speech.reset_model()


def test_english_uses_whisper_not_indicconformer(fake_english, fake_model):
    whisper, indic = fake_english(), fake_model()
    r = speech.transcribe(wav(), "q.wav", "en").as_dict()
    assert r["text"] == "What is the soybean price in Indore?" and r["language_name"] == "English"
    assert r["model"] == "whisper-small" and r["confidence"] is None and r["warnings"] == []
    assert whisper.calls[0]["language"] == "en" and indic.calls == []


def test_indic_languages_never_load_whisper(fake_model, monkeypatch):
    fake_model()
    monkeypatch.setattr(speech, "_load_english", lambda: pytest.fail("Whisper must not load"))
    assert speech.transcribe(wav(), "q.wav", "ta").model == "indic-conformer-600m"


@pytest.mark.parametrize("kw", [{"avg_logprob": -1.4}, {"no_speech_prob": 0.8}])
def test_english_low_confidence_flagged(fake_english, kw):
    fake_english(**kw)
    assert "low_confidence" in speech.transcribe(wav(), "q.wav", "en").warnings


def test_english_place_name_corrected(fake_english):
    fake_english(text="Will it rain in Tanjavur tomorrow?")
    r = speech.transcribe(wav(), "q.wav", "en")
    assert r.text == "Will it rain in Thanjavur tomorrow?" and r.corrections


def test_english_model_loads_once_from_the_local_cache_only(monkeypatch):
    seen = []

    class Recorder:
        def __init__(self, name, **kw):
            seen.append({"name": name, **kw})
    import faster_whisper
    monkeypatch.setattr(faster_whisper, "WhisperModel", Recorder)
    speech.reset_model()
    try:
        assert speech.get_model("en") is speech.get_model("en")
        assert seen == [{"name": "small", "device": "cpu", "compute_type": "int8", "local_files_only": True}]
    finally:
        speech.reset_model()


def test_missing_english_model_is_unavailable(monkeypatch):
    speech.reset_model()
    monkeypatch.setattr(speech, "_load_english", lambda: (_ for _ in ()).throw(OSError("missing")))
    with pytest.raises(speech.SpeechError) as e:
        speech.transcribe(wav(), "q.wav", "en")
    assert e.value.code == "stt_unavailable" and e.value.http_status == 503
    speech.reset_model()


def test_rnnt_decoding_setting_is_passed_and_has_no_confidence(fake_model, monkeypatch):
    fake = fake_model(confidence=None)
    monkeypatch.setattr(get_settings(), "stt_indic_decoding", "rnnt")
    r = speech.transcribe(wav(), "q.wav", "ta")
    assert fake.calls == [("ta", "rnnt")] and r.confidence is None and "low_confidence" not in r.warnings


def test_low_confidence_flagged_for_review(fake_model):
    fake_model(confidence=0.3)
    assert "low_confidence" in speech.transcribe(wav(), "q.wav", "hi").warnings


def test_long_transcript_truncated_to_ask_limit(fake_model):
    fake_model(text="a" * 700)
    r = speech.transcribe(wav(), "q.wav", "hi")
    assert len(r.text) == 500 and "transcript_truncated" in r.warnings


def test_no_words_recognised(fake_model):
    fake_model(text="")
    with pytest.raises(speech.SpeechError) as e:
        speech.transcribe(wav(), "q.wav", "te")
    assert e.value.code == "no_speech"


def test_recognition_failure_is_503(fake_model):
    fake_model(error=RuntimeError("onnxruntime crashed"))
    with pytest.raises(speech.SpeechError) as e:
        speech.transcribe(wav(), "q.wav", "hi")
    assert e.value.code == "recognition_failed" and e.value.http_status == 503


# ---- audio checks (real decoding) ---------------------------------------------------

@pytest.mark.parametrize("data,name,code", [
    (b"", "q.wav", "empty_audio"),
    (b"not audio at all" * 50, "q.wav", "unsupported_format"),
    (b"RIFF....", "notes.txt", "unsupported_format"),
])
def test_bad_uploads(fake_model, data, name, code):
    fake = fake_model()
    with pytest.raises(speech.SpeechError) as e:
        speech.transcribe(data, name, "hi")
    assert e.value.code == code and fake.calls == []


@pytest.mark.parametrize("seconds,amplitude,code", [(0.2, 0.2, "too_short"), (2.0, 0.0, "silent_audio"),
                                                    (2.0, 0.0005, "silent_audio")])
def test_unusable_signal(fake_model, seconds, amplitude, code):
    fake_model()
    with pytest.raises(speech.SpeechError) as e:
        speech.transcribe(wav(seconds, amplitude), "q.wav", "hi")
    assert e.value.code == code


def test_too_long(fake_model, monkeypatch):
    fake_model()
    monkeypatch.setattr(get_settings(), "stt_max_seconds", 1.0)
    with pytest.raises(speech.SpeechError) as e:
        speech.transcribe(wav(2.0), "q.wav", "hi")
    assert e.value.code == "too_long"


def test_too_large(fake_model, monkeypatch):
    fake_model()
    monkeypatch.setattr(get_settings(), "stt_max_bytes", 1000)
    with pytest.raises(speech.SpeechError) as e:
        speech.transcribe(wav(), "q.wav", "hi")
    assert e.value.code == "too_large" and e.value.http_status == 413


@pytest.mark.parametrize("amplitude,warning", [(0.008, "quiet_audio"), (1.5, "distorted_audio")])
def test_poor_quality_is_a_warning_not_a_failure(fake_model, amplitude, warning):
    fake_model()
    assert warning in speech.transcribe(wav(amplitude=amplitude), "q.wav", "hi").warnings


# ---- model loading -------------------------------------------------------------------

def test_missing_model_is_unavailable_not_a_crash(monkeypatch):
    speech.reset_model()
    monkeypatch.setattr(indic_asr, "_load", lambda: (_ for _ in ()).throw(OSError("model files missing")))
    with pytest.raises(speech.SpeechError) as e:
        speech.get_model()
    assert e.value.code == "stt_unavailable" and e.value.http_status == 503
    speech.reset_model()


def test_unsupported_language_never_loads_the_model(monkeypatch):
    speech.reset_model()
    monkeypatch.setattr(indic_asr, "_load", lambda: pytest.fail("the model must not load"))
    with pytest.raises(speech.SpeechError):
        speech.transcribe(wav(), "q.wav", "fr")


# ---- API -----------------------------------------------------------------------------

def test_api_returns_text_and_language(fake_model):
    fake_model(text="நாளை மழை வருமா?")
    r = client.post("/transcribe", files={"audio": ("q.wav", wav(), "audio/wav")}, data={"language": "ta"})
    assert r.status_code == 200
    body = r.json()
    assert body["text"] == "நாளை மழை வருமா?" and body["language"] == "ta" and body["language_name"] == "Tamil"
    assert body["needs_review"] is True and body["model"] == "indic-conformer-600m"


def test_api_requires_a_language(fake_model):
    fake_model()
    assert client.post("/transcribe", files={"audio": ("q.wav", wav())}).status_code == 422


def test_api_english(fake_english):
    fake_english()
    r = client.post("/transcribe", files={"audio": ("q.wav", wav())}, data={"language": "en"})
    assert r.status_code == 200 and r.json()["language"] == "en" and r.json()["model"] == "whisper-small"


def test_api_unsupported_language(fake_model):
    fake_model()
    r = client.post("/transcribe", files={"audio": ("q.wav", wav())}, data={"language": "fr"})
    assert r.status_code == 422 and r.json()["error"] == "unsupported_language"


@pytest.mark.parametrize("data,name,status,code", [
    (b"", "q.wav", 422, "empty_audio"), (b"hello", "q.txt", 415, "unsupported_format"),
    (b"garbage" * 100, "q.mp3", 415, "unsupported_format")])
def test_api_errors(fake_model, data, name, status, code):
    fake_model()
    r = client.post("/transcribe", files={"audio": (name, data)}, data={"language": "hi"})
    assert r.status_code == status and r.json()["error"] == code and r.json()["message"]


def test_api_model_unavailable(monkeypatch):
    speech.reset_model()
    monkeypatch.setattr(indic_asr, "_load", lambda: (_ for _ in ()).throw(OSError("missing")))
    r = client.post("/transcribe", files={"audio": ("q.wav", wav())}, data={"language": "hi"})
    assert r.status_code == 503 and r.json()["error"] == "stt_unavailable"
    speech.reset_model()


def test_api_requires_a_file():
    assert client.post("/transcribe", data={"language": "hi"}).status_code == 422


def test_confirmed_transcript_goes_to_ask_unchanged(fake_model):
    """The reviewed text is asked like typed text (market question, no farmer data)."""
    fake_model(text="इंदौर मंडी में आज सोयाबीन का भाव क्या है?")
    t = client.post("/transcribe", files={"audio": ("q.wav", wav())}, data={"language": "hi"}).json()
    r = client.post("/ask", json={"question": t["text"], "language": t["language"]})
    assert r.status_code == 200 and r.json()["agent"] == "market" and r.json()["question"] == t["text"]


# ---- place names heard a letter off ---------------------------------------------------------

@pytest.mark.parametrize("heard,fixed", [
    ("Tanjavur weather tomorrow?", "Thanjavur weather tomorrow?"),   # 5 Dec browser test
    ("indor mandi soybean", "Indore mandi soybean"), ("Warangle rain", "Warangal rain"),
    ("Lasalgav onion price", "Lasalgaon onion price"),
    ("தன்சாவூரில் நாளை மழை வருமா?", "தஞ்சாவூரில் நாளை மழை வருமா?"),  # ending kept
    ("தன்சாவூர் மழை", "தஞ்சாவூர் மழை")])
def test_near_miss_place_names_are_corrected(heard, fixed):
    text, corrections = speech.correct_place_names(heard)
    assert text == fixed and len(corrections) == 1


@pytest.mark.parametrize("text", ["நாளை மழை வருமா?", "வானிலை", "தஞ்சாவூரில் மழை", "Thanjavur",
                                  "What is the price of soybean in Indore Mundi today?",
                                  "I want to talk to an expert about my cotton crop", "कल नाशिक में बारिश"])
def test_correct_names_and_ordinary_words_are_left_alone(text):
    assert speech.correct_place_names(text) == (text, [])


def test_transcript_reports_the_correction(fake_model):
    fake_model(text="கன்சாவூரில் நாளை மழை வருமா")  # heard by IndicConformer on a test clip
    r = speech.transcribe(wav(), "q.wav", "ta").as_dict()
    assert r["text"] == "தஞ்சாவூரில் நாளை மழை வருமா"
    assert r["corrections"] == [{"heard": "கன்சாவூரில்", "corrected": "தஞ்சாவூரில்"}]


def test_inflected_tamil_place_name_reaches_the_weather_agent():
    from kisanvaani.orchestrator import ask
    r = ask("தஞ்சாவூரில் நாளை மழை வருமா?", "ta", None)
    assert r["agent"] == "weather" and r["status"] == "ok" and r["weather"]["district"] == "Thanjavur"
