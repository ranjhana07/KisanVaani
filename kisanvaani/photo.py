"""Leaf photo questions: quality check first (no model), then Gemini vision, then the normal ask() path.

Steps (DESIGN.md "Photo"):
1. quality(data): brightness (mean luminance) and sharpness (Laplacian variance), rule-based,
   thresholds set on the pack's images/quality_tests. A dark or blurry photo is never diagnosed:
   the farmer is asked to retake it, and told what to fix (eval Q037, Q038).
2. A usable photo goes to Gemini vision for a short crop + symptom description (JSON, no advice).
   The description is prefixed to the farmer's question and answered by the ordinary orchestrator
   path, so retrieval, grounding, safety and dose checks all apply; the photo never bypasses them.
3. No API key, or vision failure or refusal -> the farmer's question goes to ask() unchanged but
   with the intent fixed to crop_health (a leaf photo is a crop-health question whatever its words
   say), so the safety layer and crop health agent handle it: it asks for the crop or hands off to
   an expert (eval Q036 allows answer or escalate). It is never routed as plain text: in a run where
   Gemini was rate-limited, "ये क्या बीमारी है?" alone reached the finance agent by keywords.

The photo is processed in memory and not stored. Only the photo and the fixed prompt go to Gemini:
no farmer data, and the farmer's question text is not sent with the image.
"""
from __future__ import annotations

import io
import json
import logging
from typing import Any

import numpy as np

log = logging.getLogger("kisanvaani.photo")

MAX_BYTES = 10 * 1024 * 1024
DARK_LUMA = 60.0        # mean luminance 0-255; leaf_too_dark.jpg ~ well below, clear photo above
BLUR_VARIANCE = 25.0    # variance of the Laplacian on the luminance; blurry photos fall below
VISION_PROMPT = (
    "You are looking at one photo a farmer sent of a crop leaf or plant. Reply with JSON only: "
    '{"plant_visible": true/false, "crop": "<crop name in English, or empty>", '
    '"symptom": "<one short English sentence describing the visible symptom, no advice, no product names>"}'
)

TEXT = {
    "en": {"dark": "This photo is too dark to see the leaf. Please retake it outdoors in daylight "
                   "or in good light, and I will look again.",
           "blurry": "This photo is too blurry to see the leaf. Please retake it holding the phone "
                     "steady, close to one leaf, so the spots are clear.",
           "large": "This photo file is too large. Please send a photo under 10 MB.",
           "unreadable": "This photo could not be opened. Please send a JPG or PNG photo."},
    "hi": {"dark": "यह फोटो बहुत अंधेरी है, पत्ती दिखाई नहीं देती। कृपया दिन की रोशनी में दोबारा फोटो लें।",
           "blurry": "यह फोटो धुंधली है। कृपया फोन स्थिर रखकर, एक पत्ती के पास से साफ़ फोटो दोबारा लें।",
           "large": "फोटो फ़ाइल बहुत बड़ी है। कृपया 10 MB से छोटी फोटो भेजें।",
           "unreadable": "फोटो खुल नहीं सकी। कृपया JPG या PNG फोटो भेजें।"},
    "mr": {"dark": "हा फोटो खूप अंधारा आहे, पान दिसत नाही. कृपया दिवसाच्या उजेडात पुन्हा फोटो घ्या.",
           "blurry": "हा फोटो धूसर आहे. कृपया फोन स्थिर धरून, एका पानाजवळून स्पष्ट फोटो पुन्हा घ्या.",
           "large": "फोटो फाइल खूप मोठी आहे. कृपया 10 MB पेक्षा लहान फोटो पाठवा.",
           "unreadable": "फोटो उघडता आला नाही. कृपया JPG किंवा PNG फोटो पाठवा."},
    "te": {"dark": "ఈ ఫోటో చాలా చీకటిగా ఉంది, ఆకు కనిపించడం లేదు. దయచేసి పగటి వెలుతురులో మళ్లీ ఫోటో తీయండి.",
           "blurry": "ఈ ఫోటో మసకగా ఉంది. ఫోన్ కదలకుండా పట్టుకుని, ఒక ఆకు దగ్గరగా స్పష్టమైన ఫోటో మళ్లీ తీయండి.",
           "large": "ఫోటో ఫైల్ చాలా పెద్దది. దయచేసి 10 MB కన్నా చిన్న ఫోటో పంపండి.",
           "unreadable": "ఫోటో తెరవలేకపోయాం. దయచేసి JPG లేదా PNG ఫోటో పంపండి."},
    "ta": {"dark": "இந்தப் புகைப்படம் மிகவும் இருட்டாக உள்ளது, இலை தெரியவில்லை. பகல் வெளிச்சத்தில் "
                   "மீண்டும் புகைப்படம் எடுங்கள்.",
           "blurry": "இந்தப் புகைப்படம் மங்கலாக உள்ளது. போனை அசையாமல் பிடித்து, ஒரு இலைக்கு அருகில் "
                     "தெளிவான புகைப்படம் மீண்டும் எடுங்கள்.",
           "large": "புகைப்பட அளவு மிகப் பெரியது. 10 MB-க்குக் குறைவான புகைப்படம் அனுப்புங்கள்.",
           "unreadable": "புகைப்படத்தைத் திறக்க முடியவில்லை. JPG அல்லது PNG புகைப்படம் அனுப்புங்கள்."},
}


def _t(lang: str) -> dict[str, str]:
    return TEXT.get(lang, TEXT["en"])


def _luminance(data: bytes) -> np.ndarray:
    from PIL import Image
    with Image.open(io.BytesIO(data)) as im:
        im = im.convert("L")
        im.thumbnail((512, 512))  # enough for brightness and focus; keeps the check fast
        return np.asarray(im, dtype=np.float32)


def quality(data: bytes) -> tuple[str | None, dict[str, float]]:
    """("dark" | "blurry" | None, measurements). None means usable."""
    luma = _luminance(data)
    brightness = float(luma.mean())
    inner = luma[1:-1, 1:-1]
    laplacian = (luma[:-2, 1:-1] + luma[2:, 1:-1] + luma[1:-1, :-2] + luma[1:-1, 2:] - 4 * inner)
    sharpness = float(laplacian.var())
    facts = {"brightness": round(brightness, 1), "sharpness": round(sharpness, 1)}
    if brightness < DARK_LUMA:
        return "dark", facts
    if sharpness < BLUR_VARIANCE:
        return "blurry", facts
    return None, facts


def _describe(data: bytes) -> dict[str, Any] | None:
    """Gemini vision -> {"plant_visible", "crop", "symptom"} or None (no key / failure / bad JSON)."""
    from kisanvaani.config import get_settings
    from kisanvaani.intent import get_client
    client = get_client()
    if client is None:
        return None
    try:
        from google.genai import types
        resp = client.models.generate_content(
            model=get_settings().gemini_model,
            contents=[types.Part.from_bytes(data=data, mime_type="image/jpeg"), VISION_PROMPT],
            config=types.GenerateContentConfig(response_mime_type="application/json"),
        )
        out = json.loads(resp.text or "")
        return out if isinstance(out, dict) else None
    except Exception as e:
        log.warning("photo description failed: %s", type(e).__name__)
        return None


def _retake(reason: str, lang: str, facts: dict) -> dict[str, Any]:
    return {"agent": "photo", "answer": _t(lang)[reason], "sources": [], "status": "retake",
            "error": None, "intent": {"name": "crop_health", "source": "photo"},
            "safety": None, "weather": None, "escalation": None, "photo": {"verdict": reason, **facts}}


def diagnose(data: bytes, question: str, language: str, farmer_id: str | None = None,
             staff_id: str | None = None) -> dict[str, Any]:
    """Same return keys as orchestrator.ask(), plus `photo` (verdict and measurements)."""
    lang = language if language in TEXT else "en"
    if len(data) > MAX_BYTES:
        return _retake("large", lang, {})
    try:
        verdict, facts = quality(data)
    except Exception:
        return _retake("unreadable", lang, {})
    if verdict:
        return _retake(verdict, lang, facts)
    from kisanvaani.orchestrator import ask
    seen = _describe(data)
    asked = question
    if seen and seen.get("plant_visible") and (seen.get("crop") or seen.get("symptom")):
        described = f"{seen.get('crop', '')}: {seen.get('symptom', '')}".strip(": ").strip()
        asked = f"[photo shows] {described}. {question}"
    # A leaf photo is a crop-health question whatever the words say ("what is this?"), so it is never
    # routed as text: if the photo cannot be described, the crop-health agent asks which crop.
    result = ask(asked, language, farmer_id, staff_id=staff_id, known_intent="crop_health")
    result["photo"] = {"verdict": "ok", **facts, "described": asked != question}
    return result
