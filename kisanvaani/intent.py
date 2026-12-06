"""Gemini intent classification, with validation and a deterministic fallback.

Only the farmer's question and the UI language are sent to Gemini: no farmer_id,
no database rows. The reply must be JSON matching `IntentResult` exactly (extra
fields such as a farmer_id are rejected). Any problem (no key, timeout, API
error, bad JSON, schema mismatch) returns None and the caller uses keywords.
After an API failure Gemini is skipped for COOLDOWN_S, so an outage does not add
the timeout to every request. Only valid replies are cached.
"""
from __future__ import annotations

import json
import logging
import time
from collections import OrderedDict
from functools import lru_cache
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from kisanvaani.config import get_settings

log = logging.getLogger(__name__)

Intent = Literal["market", "supply_chain.orders", "supply_chain", "crop_health", "inputs_spraying",
                 "weather", "finance", "schemes", "sell_or_store", "expert_escalation", "unsupported"]
INTENTS: tuple[str, ...] = Intent.__args__
DetectedLanguage = Literal["en", "hi", "mr", "te", "ta", "hi-en", "other"]


class IntentResult(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    intent: Intent
    confidence: float = Field(ge=0.0, le=1.0)
    language: DetectedLanguage
    reasoning_summary: str = Field(max_length=300)


# JSON schema given to Gemini (structured output). Pydantic re-validates the reply.
RESPONSE_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "intent": {"type": "string", "enum": list(INTENTS)},
        "confidence": {"type": "number", "minimum": 0, "maximum": 1},
        "language": {"type": "string", "enum": list(DetectedLanguage.__args__)},
        "reasoning_summary": {"type": "string", "maxLength": 300},
    },
    "required": ["intent", "confidence", "language", "reasoning_summary"],
    "additionalProperties": False,
}

SYSTEM_PROMPT = """Classify a farmer's question (any of en, hi, mr, te, ta, or Hindi-English mix) into one intent:
market: mandi prices, MSP, procurement rates, price trends
supply_chain.orders: the farmer's own input orders / delivery status
supply_chain: depot stock and restock dates, cold storage space, rent and bookings
crop_health: pests, diseases, crop symptoms, and what to do or spray against a named pest or disease
inputs_spraying: fertilisers, seed, a named product's dose or safety, banned products, spray timing, tank mixing
weather: rain, forecast, temperature, humidity, wind
finance: the farmer's loan / KCC, instalments, interest, member account and ledger, insurance claims, loan advice or waivers
schemes: government schemes, subsidies (e.g. drip), eligibility, documents, subsidy applications
sell_or_store: whether to sell the harvest now or keep it in cold storage (needs price, storage cost and loan date together)
expert_escalation: the farmer asks to talk to an expert or a person
unsupported: anything else, or too unclear
Return JSON only. confidence is 0-1; use below 0.6 when unsure. language is the question's language.
reasoning_summary: one short sentence, no personal data."""

_CACHE_MAX = 512
MIN_TIMEOUT_MS = 10_000  # Gemini API: "Minimum allowed deadline is 10s"
COOLDOWN_S = 60.0  # after a failed call, skip Gemini this long instead of waiting on every request
_cache: OrderedDict[tuple[str, str], IntentResult] = OrderedDict()
_skip_until = 0.0


@lru_cache(maxsize=1)
def _make_client(api_key: str, timeout_ms: int):
    from google import genai
    from google.genai import types
    return genai.Client(api_key=api_key, http_options=types.HttpOptions(
        timeout=timeout_ms, retry_options=types.HttpRetryOptions(attempts=1)))


def get_client():
    """Gemini client, or None when no API key is configured."""
    s = get_settings()
    key = s.gemini_api_key.get_secret_value().strip()
    if not key:
        return None
    return _make_client(key, max(MIN_TIMEOUT_MS, int(s.gemini_timeout_s * 1000)))


def available() -> bool:
    """False during the cooldown after a failed Gemini call (shared by all Gemini users)."""
    return time.monotonic() >= _skip_until


def mark_failure() -> None:
    global _skip_until
    _skip_until = time.monotonic() + COOLDOWN_S


def parse(text: str | None) -> IntentResult | None:
    """Validate Gemini's raw reply. Anything not matching the schema is rejected."""
    if not text:
        return None
    try:
        return IntentResult.model_validate(json.loads(text))
    except (json.JSONDecodeError, ValidationError, TypeError) as e:
        log.warning("Gemini intent reply rejected: %s", type(e).__name__)
        return None


def classify(question: str, language: str) -> IntentResult | None:
    """Gemini classification (cached per question+language), or None to fall back."""
    key = (question.strip(), language)
    if key in _cache:
        _cache.move_to_end(key)
        return _cache[key]
    if not available():
        return None
    client = get_client()
    if client is None:
        return None
    from google.genai import types
    try:
        resp = client.models.generate_content(
            model=get_settings().gemini_model,
            contents=json.dumps({"question": question, "ui_language": language}, ensure_ascii=False),
            config=types.GenerateContentConfig(
                system_instruction=SYSTEM_PROMPT,
                temperature=0.0,
                response_mime_type="application/json",
                response_json_schema=RESPONSE_SCHEMA,
            ),
        )
        text = resp.text
    except Exception as e:  # timeout, network, auth, quota, server error
        log.warning("Gemini intent call failed: %s %s; keyword routing for %.0f s", type(e).__name__,
                    getattr(e, "code", "") or "", COOLDOWN_S)
        mark_failure()
        return None
    result = parse(text)
    if result is not None:  # cache successes only, so a transient failure is retried
        _cache[key] = result
        if len(_cache) > _CACHE_MAX:
            _cache.popitem(last=False)
    return result


def clear_cache() -> None:
    global _skip_until
    _cache.clear()
    _skip_until = 0.0
