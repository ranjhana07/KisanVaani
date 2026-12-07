"""Streamlit frontend: "Read the answer aloud" plays the answer's audio in both the typed and the
voice-question flows, and the text answer and sources stay visible. Fake backend, no model."""
import base64
import io
import wave
from types import SimpleNamespace

import pytest
import requests

from tests.frontend_helpers import answers, app, button, chat, source_labels

SOURCES = [{"table": "mandi_prices", "date": "2026-12-01"}]


def _wav() -> str:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1), w.setsampwidth(2), w.setframerate(16000), w.writeframes(b"\x00\x00" * 1600)
    return base64.b64encode(buf.getvalue()).decode()


@pytest.fixture
def backend(monkeypatch):
    state = SimpleNamespace(calls=[], audio_error=None)

    def post(url, json=None, **kw):
        state.calls.append((url.rsplit("/", 1)[-1], json))
        body = {"answer": "Soybean modal price Rs 4,850", "sources": SOURCES, "status": "ok"}
        if json and json.get("speak"):
            body["audio"] = None if state.audio_error else {
                "base64": _wav(), "mime_type": "audio/wav", "warnings": [], "format": "wav"}
            body["audio_error"] = state.audio_error
        return SimpleNamespace(ok=True, status_code=200, json=lambda: body, text="")
    monkeypatch.setattr(requests, "get", lambda url, **kw: SimpleNamespace(json=lambda: {"status": "ok"}))
    monkeypatch.setattr(requests, "post", post)
    return state


def _audio(at):
    return at.get("audio")


def _sources_shown(at):
    return source_labels(at) == ["📊 Mandi prices"]


def _answered(at):
    return any(a.startswith("Soybean") for a in answers(at))


def test_typed_question_with_audio(backend):
    at = app().run()
    at.checkbox[0].check().run()
    chat(at, "Indore soybean price?")
    assert backend.calls[-1] == ("ask", {"question": "Indore soybean price?", "language": "en", "speak": True})
    assert _answered(at) and _sources_shown(at) and len(_audio(at)) == 1


def test_typed_question_without_audio_unchanged(backend):
    at = app().run()
    chat(at, "Indore soybean price?")
    assert "speak" not in backend.calls[-1][1] and _sources_shown(at) and _audio(at) == []


def test_voice_question_with_audio(backend):
    at = app()
    at.session_state["transcript"] = {"text": "इंदौर सोयाबीन भाव", "language": "hi", "language_name": "Hindi",
                                      "confidence": 0.95, "warnings": []}
    at.session_state["voice_text"] = "इंदौर सोयाबीन भाव"
    at.session_state["voice_lang"] = "हिन्दी (Hindi)"
    at.run()
    at.checkbox[0].check().run()
    button(at, "Ask this question").click().run()
    assert backend.calls[-1] == ("ask", {"question": "इंदौर सोयाबीन भाव", "language": "hi", "speak": True})
    assert _answered(at) and _sources_shown(at) and len(_audio(at)) == 1


def test_audio_failure_keeps_text_and_sources(backend):
    backend.audio_error = {"code": "tts_unavailable", "message": "Audio is not available right now; please read the answer."}
    at = app().run()
    at.checkbox[0].check().run()
    chat(at, "Indore soybean price?")
    assert _answered(at) and _sources_shown(at) and _audio(at) == []
    assert any("Audio is not available" in c.value for c in at.caption)
