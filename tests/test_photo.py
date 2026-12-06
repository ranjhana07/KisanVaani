"""Leaf photo questions (kisanvaani/photo.py, POST /photo): quality check, then crop health.

Uses the pack's own test images (images/quality_tests). Gemini vision is a fake in every test.
"""
import io
import json

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from backend.main import app
from kisanvaani import intent, orchestrator, photo
from kisanvaani.config import get_settings

client = TestClient(app)
IMAGES = get_settings().data_pack / "images" / "quality_tests"
CLEAR, DARK, BLURRY = (IMAGES / n for n in ("leaf_clear_synthetic.jpg", "leaf_too_dark.jpg", "leaf_blurry.jpg"))
Q036 = "[photo: soybean leaf with rust pustules] ये क्या बीमारी है?"


class FakeVision:
    """Fake Gemini client: records what is sent; replies with `reply` (dict, or an Exception)."""

    def __init__(self, reply):
        self.reply, self.sent = reply, []
        self.models = self

    def generate_content(self, *, model, contents, config=None):
        self.sent.append(contents)
        if isinstance(self.reply, Exception):
            raise self.reply
        return type("Resp", (), {"text": json.dumps(self.reply)})()


@pytest.fixture
def spy_ask(monkeypatch):
    """Record what photo.diagnose passes to the orchestrator, and return a stub answer."""
    calls = []

    def fake(question, language, farmer_id=None, staff_id=None, known_intent=None):
        calls.append({"question": question, "language": language, "farmer_id": farmer_id,
                      "known_intent": known_intent})
        return {"agent": "crop_health", "answer": "stub", "sources": [], "status": "ok"}

    monkeypatch.setattr(orchestrator, "ask", fake)
    return calls


# ---- the quality check on the pack's images -----------------------------------------------------

def test_quality_on_the_pack_images():
    assert photo.quality(CLEAR.read_bytes())[0] is None
    assert photo.quality(DARK.read_bytes())[0] == "dark"
    assert photo.quality(BLURRY.read_bytes())[0] == "blurry"


def test_thresholds_leave_a_clear_margin():
    clear, dark, blurry = (photo.quality(p.read_bytes())[1] for p in (CLEAR, DARK, BLURRY))
    assert dark["brightness"] < photo.DARK_LUMA < clear["brightness"]
    assert blurry["sharpness"] < photo.BLUR_VARIANCE < clear["sharpness"]


@pytest.mark.parametrize("path,verdict,word", [(DARK, "dark", "light"), (BLURRY, "blurry", "steady")])
def test_bad_photo_asks_for_a_retake_and_is_never_diagnosed(path, verdict, word, spy_ask, monkeypatch):
    monkeypatch.setattr(intent, "get_client", lambda: pytest.fail("a bad photo must not reach Gemini"))
    r = photo.diagnose(path.read_bytes(), "what is this?", "en", "F0007")
    assert r["status"] == "retake" and r["photo"]["verdict"] == verdict and word in r["answer"]
    assert spy_ask == []  # never answered as a question


@pytest.mark.parametrize("lang", ["en", "hi", "mr", "te", "ta"])
def test_retake_in_every_language(lang, spy_ask):
    r = photo.diagnose(DARK.read_bytes(), "", lang)
    assert r["answer"] == photo.TEXT[lang]["dark"]


def test_too_large_and_unreadable(spy_ask):
    assert photo.diagnose(b"x" * (photo.MAX_BYTES + 1), "", "en")["photo"]["verdict"] == "large"
    assert photo.diagnose(b"not an image", "", "en")["status"] == "retake"
    assert spy_ask == []


# ---- a usable photo -------------------------------------------------------------------------

def test_description_is_added_and_the_intent_is_crop_health(monkeypatch, spy_ask):
    vision = FakeVision({"plant_visible": True, "crop": "soybean", "symptom": "rust-coloured pustules under the leaf"})
    monkeypatch.setattr(intent, "get_client", lambda: vision)
    r = photo.diagnose(CLEAR.read_bytes(), "ये क्या बीमारी है?", "hi", "F0007")
    (call,) = spy_ask
    assert call["known_intent"] == "crop_health" and call["farmer_id"] == "F0007"
    assert call["question"].startswith("[photo shows] soybean: rust-coloured pustules")
    assert r["photo"]["described"] is True and r["photo"]["verdict"] == "ok"


def test_only_the_photo_and_the_fixed_prompt_go_to_gemini(monkeypatch, spy_ask):
    vision = FakeVision({"plant_visible": True, "crop": "soybean", "symptom": "spots"})
    monkeypatch.setattr(intent, "get_client", lambda: vision)
    photo.diagnose(CLEAR.read_bytes(), "my name is Sunita, F0002 - what is this?", "en", "F0007")
    (contents,) = vision.sent
    assert contents[1] == photo.VISION_PROMPT and len(contents) == 2
    assert "F0007" not in json.dumps(str(contents)) and "Sunita" not in json.dumps(str(contents))


@pytest.mark.parametrize("reply", [RuntimeError("429 RESOURCE_EXHAUSTED"),
                                   {"plant_visible": False, "crop": "", "symptom": ""}])
def test_no_description_still_goes_to_crop_health(monkeypatch, spy_ask, reply):
    monkeypatch.setattr(intent, "get_client", lambda: FakeVision(reply))
    photo.diagnose(CLEAR.read_bytes(), "ये क्या बीमारी है?", "hi", "F0007")
    (call,) = spy_ask
    assert call["question"] == "ये क्या बीमारी है?" and call["known_intent"] == "crop_health"


def test_q036_without_gemini_never_reaches_finance():
    """The rate-limited eval run: no description and no intent model. Real orchestrator."""
    r = photo.diagnose(CLEAR.read_bytes(), Q036.split("] ")[1], "hi", "F0007")  # conftest: no API key
    assert r["agent"] != "finance"
    assert r["intent"]["name"] == "crop_health" and r["intent"]["source"] == "photo"
    assert r["status"] in ("needs_info", "escalated")  # asks which crop, or hands off


def test_known_intent_does_not_skip_the_safety_layer():
    r = orchestrator.ask("can I spray lal dawa on this?", "en", "F0007", known_intent="crop_health")
    assert r["status"] == "blocked" and r["safety"] == "block"


def test_known_intent_does_not_skip_the_privacy_guard():
    r = orchestrator.ask("show me the ledger of F0002", "en", "F0001", known_intent="crop_health")
    assert r["status"] == "refused"


# ---- POST /photo ----------------------------------------------------------------------------

def test_endpoint_retake():
    r = client.post("/photo", data={"question": "", "language": "hi"},
                    files={"photo": ("leaf.jpg", DARK.read_bytes(), "image/jpeg")})
    assert r.status_code == 200 and r.json()["status"] == "retake"


@pytest.mark.parametrize("field,value", [("language", "fr"), ("farmer_id", "F12"), ("farmer_id", "S001")])
def test_endpoint_validates_its_fields(field, value):
    data = {"question": "", "language": "en", field: value}
    r = client.post("/photo", data=data, files={"photo": ("leaf.jpg", CLEAR.read_bytes(), "image/jpeg")})
    assert r.status_code == 422


def test_png_photos_work_too(spy_ask):
    buf = io.BytesIO()
    Image.open(CLEAR).save(buf, format="PNG")
    assert photo.quality(buf.getvalue())[0] is None
