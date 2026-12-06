"""Tests never call the real Gemini API.

The key in .env is blanked for every test, so /ask uses keyword routing unless a
test injects a fake client (see test_intent_gemini.py). Expert hand-off records are
written to a per-test temporary file, never to data/escalations/.
"""
import pytest
from pydantic import SecretStr

from kisanvaani import grounded, intent
from kisanvaani.config import get_settings


@pytest.fixture(autouse=True)
def no_real_gemini(monkeypatch, tmp_path):
    monkeypatch.setattr(get_settings(), "gemini_api_key", SecretStr(""))
    monkeypatch.setattr(get_settings(), "escalations_file", tmp_path / "handoffs.jsonl")
    # The speech and TTS modules are tested in all five languages; test_voice_tamil_only.py checks the
    # default (Tamil only).
    monkeypatch.setattr(get_settings(), "voice_languages", "en,hi,mr,te,ta")
    monkeypatch.setenv("VOICE_LANGUAGES", "en,hi,mr,te,ta")
    # A failed generation call is retried once after a pause; no pause in tests.
    monkeypatch.setattr(grounded, "RETRY_AFTER_S", 0.0)
    intent.clear_cache()
    yield
    intent.clear_cache()


class FakeGemini:
    """Fake Gemini client for the agents' tests (no network, ever).

    Intent calls (payload with "ui_language") get `intent` as the classified intent, or a
    confidence-0 reply (keyword fallback) when intent is None. Generation calls get `answer`:
    a dict, raw text, an Exception (raised), or a function(payload) -> dict.
    """

    def __init__(self, intent_name=None, answer=None):
        self.intent_name, self.answer = intent_name, answer
        self.payloads: list[dict] = []
        self.systems: list[str] = []
        self.intent_payloads: list[dict] = []
        self.models = self

    def generate_content(self, *, model, contents, config=None):
        import json
        payload = json.loads(contents)
        if "ui_language" in payload:
            self.intent_payloads.append(payload)
            name = self.intent_name or "unsupported"
            conf = 0.95 if self.intent_name else 0.0
            text = json.dumps({"intent": name, "confidence": conf, "language": "en", "reasoning_summary": "test"})
            return type("Resp", (), {"text": text})()
        self.payloads.append(payload)
        self.systems.append(config.system_instruction if config else "")
        r = self.answer(payload) if callable(self.answer) else self.answer
        if isinstance(r, Exception):
            raise r
        if r is None:
            raise AssertionError("unexpected Gemini generation call")
        text = json.dumps(r, ensure_ascii=False) if isinstance(r, dict) else r
        return type("Resp", (), {"text": text})()


@pytest.fixture
def fake_gemini(monkeypatch):
    """use(intent_name=None, answer=None) installs a FakeGemini and returns it."""
    def use(intent_name=None, answer=None):
        fake = FakeGemini(intent_name, answer)
        monkeypatch.setattr(intent, "get_client", lambda: fake)
        return fake
    return use


def cite(payload, word, extra=""):
    """A grounded fake answer: cites the evidence section whose section/text contains `word`."""
    for e in payload["EVIDENCE"]:
        if word.lower() in (e["section"] + " " + e["text"]).lower():
            return {"sufficient": True, "answer": f"{word} {extra}[{e['id']}]".strip(), "uncertainty": "",
                    "cited": [e["id"]]}
    raise AssertionError(f"{word!r} not in evidence {[e['section'] for e in payload['EVIDENCE']]}")
