"""Grounded Gemini answers, shared by the crop health and inputs & spraying agents.

Gemini writes a short answer in the farmer's language from evidence it is given:
  S# = retrieved document sections, D# = dose_limits rows, C# = chemicals rows.
It returns JSON {sufficient, answer, uncertainty, cited}. The reply is not trusted:
`validate` rejects it unless the citations point at supplied evidence, every number
occurs in the evidence, every product named is approved and in the evidence, doses
are table values, and units stay per acre. No farmer data is ever part of the evidence.
"""
from __future__ import annotations

import json
import logging
import re
import time
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from kisanvaani import intent as gemini
from kisanvaani import safety
from kisanvaani.config import get_settings
from kisanvaani.safety import DEVANAGARI_DIGITS, DOSE_RE, mentioned_chemicals

log = logging.getLogger(__name__)

LANG_NAME = {"en": "English", "hi": "Hindi", "mr": "Marathi", "te": "Telugu", "ta": "Tamil"}
NUM_RE = re.compile(r"\d+(?:\.\d+)?")
# Every limit in the pack is per acre; an answer that switches to hectares is wrong.
HECTARE = ("hectare", "हेक्टेयर", "हेक्टर", "हेक्टरी", "హెక్టార", "ஹெக்டேர்")
CITE_RE = re.compile(r"\s*\[(?:[SDC]\d+(?:\s*,\s*)?)+\]")

# A generation failure has no cheap fallback: the farmer's question goes to an expert. So unlike the
# intent call (which falls back to keyword routing), one transient failure is retried once before the
# shared cooldown is started. Measured: a single network blip during the eval run escalated five
# crop-health questions, because the first failure put Gemini in cooldown for the next four.
RETRY_AFTER_S = 2.0


def transient(e: Exception) -> bool:
    """Is this worth one retry? A network error, timeout, rate limit or server error is; a bad
    request or a bad key is not (retrying cannot help and only delays the answer)."""
    for attr in ("code", "status_code"):
        value = getattr(e, attr, None)
        if isinstance(value, int):
            return value == 429 or value >= 500
    return True  # no HTTP status: ConnectError, ReadTimeout, ...


class GroundedAnswer(BaseModel):
    model_config = ConfigDict(extra="forbid")

    sufficient: bool
    answer: str = Field(max_length=1500)
    uncertainty: str = Field(max_length=400)
    cited: list[str] = Field(max_length=12)


ANSWER_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "sufficient": {"type": "boolean"},
        "answer": {"type": "string", "maxLength": 1500},
        "uncertainty": {"type": "string", "maxLength": 400},
        "cited": {"type": "array", "items": {"type": "string"}, "maxItems": 12},
    },
    "required": ["sufficient", "answer", "uncertainty", "cited"],
    "additionalProperties": False,
}


def fmt(n) -> str:
    return f"{float(n):g}"


def plain(v):
    """Decimal -> int when whole (so the model writes "250", not "250.0"), else float."""
    if hasattr(v, "is_finite"):
        return int(v) if v == int(v) else float(v)
    return v


def hit_source(h: dict) -> dict[str, Any]:
    return {"document": h["path"], "title": h["title"], "section": h["section"], "doc_id": h["doc_id"],
            "version": h["version"], "language": h["language"]}


def generate(system_prompt: str, question: str, lang: str, hits: list[dict], doses: list[dict],
             chems: list[dict] | None = None, label: str = "grounded") -> GroundedAnswer | None:
    """Gemini answer from the evidence, or None (no key, cooldown, API error, invalid JSON)."""
    if not gemini.available():
        return None
    client = gemini.get_client()
    if client is None:
        return None
    from google.genai import types
    language = LANG_NAME.get(lang, "English")
    payload: dict[str, Any] = {
        "question": question,
        "answer_language": language,
        "EVIDENCE": [{"id": f"S{i}", "title": h["title"], "section": h["section"], "text": h["text"]}
                     for i, h in enumerate(hits, 1)],
        "DOSE_LIMITS": [{"id": f"D{i}", **{k: plain(v) for k, v in r.items()}} for i, r in enumerate(doses, 1)],
    }
    if chems is not None:
        payload["CHEMICALS"] = [{"id": f"C{i}", **c} for i, c in enumerate(chems, 1)]
    config = types.GenerateContentConfig(
        system_instruction=system_prompt.format(language=language),
        temperature=0.0,
        response_mime_type="application/json",
        response_json_schema=ANSWER_SCHEMA,
    )
    text = None
    for attempt in (1, 2):
        try:
            resp = client.models.generate_content(
                model=get_settings().gemini_model,
                contents=json.dumps(payload, ensure_ascii=False),
                config=config,
            )
            text = resp.text
            break
        except Exception as e:  # timeout, network, quota, server error
            retry = attempt == 1 and transient(e)
            log.warning("Gemini %s call failed: %s%s", label, type(e).__name__,
                        "; retrying once" if retry else "")
            if not retry:
                gemini.mark_failure()
                return None
            time.sleep(RETRY_AFTER_S)
    try:
        return GroundedAnswer.model_validate(json.loads(text or ""))
    except (json.JSONDecodeError, ValidationError, TypeError) as e:
        log.warning("Gemini %s reply rejected: %s", label, type(e).__name__)
        return None


def numbers(text: str) -> set[str]:
    return {fmt(n) for n in NUM_RE.findall(text.translate(DEVANAGARI_DIGITS).replace(",", ""))}


def validate(ans: GroundedAnswer, hits: list[dict], doses: list[dict],
             chems: list[dict] | None = None, require_section: bool = True) -> str | None:
    """Reason the answer is rejected, or None if it is grounded in the evidence.

    require_section: the answer must cite at least one document section (S#). Off only for
    product questions answered from the chemicals / dose_limits tables."""
    chems = chems or []
    ids = ({f"S{i}" for i in range(1, len(hits) + 1)} | {f"D{i}" for i in range(1, len(doses) + 1)}
           | {f"C{i}" for i in range(1, len(chems) + 1)})
    if not ans.answer.strip():
        return "empty answer"
    if not ans.cited or not any(c.startswith(("S", "D", "C")) for c in ans.cited):
        return "no citation"
    if require_section and not any(c.startswith("S") for c in ans.cited):
        return "no citation of a document section"
    if not set(ans.cited) <= ids:
        return "citation not in evidence"
    body = CITE_RE.sub("", ans.answer + " " + ans.uncertainty)
    evidence_text = " ".join(f"{h['title']} {h['section']} {h['text']}" for h in hits)
    table_text = " ".join(" ".join(str(v) for v in r.values()) for r in doses + chems)
    if not numbers(body) <= numbers(evidence_text + " " + table_text):
        return "number not in evidence"
    if any(h in body.lower() for h in HECTARE):
        return "per-hectare unit; all limits are per acre"
    if safety.unknown_products(body):
        return "unknown product"
    allowed = {c["chemical"] for c in mentioned_chemicals(evidence_text + " " + table_text)
               if c["status"] == "approved"}
    used = mentioned_chemicals(body)
    if any(c["chemical"] not in allowed for c in used):
        return "product not in evidence or not approved"
    # A dose written next to a unit must be a table value for a product named in the answer.
    used_names = {c["chemical"] for c in used}
    table_values = {fmt(r[k]) for r in doses if r["chemical"] in used_names
                    for k in ("max_dose_per_acre", "water_litres_per_acre")}
    chunk_numbers = numbers(evidence_text)
    for v, _u in DOSE_RE.findall(body.translate(DEVANAGARI_DIGITS)):
        if fmt(v) not in table_values and fmt(v) not in chunk_numbers:
            return "dose not from dose_limits"
    return None


def clean(text: str) -> str:
    return CITE_RE.sub("", text).strip()


# ---- document questions (no tables) -------------------------------------------

DOC_PROMPT = """You answer a member farmer's question for a farmers' cooperative using ONLY the EVIDENCE sections (S#) given. They are synthetic training documents.
Rules:
- Write entirely in {language}, short and simple (at most 6 lines), plain text, "-" bullets if needed. Translate evidence written in other languages.
- Use only facts stated in the evidence. Every number you write must appear in the evidence. Never invent amounts, dates, rates, doses, eligibility rules or timelines.
- Never promise eligibility, approval, a payment amount, a waiver, a rescheduling or a booking. Never advise taking a loan, borrowing, or skipping a payment.
- If the evidence does not answer the question, set sufficient=false and leave answer empty.
- cited: the S# ids you used. uncertainty: one sentence in {language} on what the documents do not say, or an empty string.
Return JSON only."""

EXCERPT_HEAD = {
    "en": "From \"{title}\", section \"{section}\":",
    "hi": "\"{title}\" के खंड \"{section}\" से (मूल पाठ):",
    "mr": "\"{title}\" मधील विभाग \"{section}\" (मूळ मजकूर):",
    "te": "\"{title}\" లోని విభాగం \"{section}\" (మూల పాఠం):",
    "ta": "\"{title}\" ஆவணத்தின் \"{section}\" பகுதி (மூல உரை):",
}


def doc_answer(question: str, lang: str, where: dict | None = None, *, k: int = 4,
               include_superseded: bool = False, prompt: str = DOC_PROMPT,
               label: str = "documents") -> tuple[str | None, list[dict], list[dict]]:
    """Answer a question from retrieved document sections only.

    Returns (text, hits, cited_hits). text is None when nothing was retrieved, Gemini is
    unavailable, the evidence is insufficient, or the reply fails validation; the caller
    then falls back (an excerpt of the sections, or an escalation)."""
    try:
        from kisanvaani.vector_store import search
        hits = [h for h in search(question, k=k, include_superseded=include_superseded, where=where)
                if h["section"] != "Introduction"][:3]
    except Exception as e:
        log.warning("%s retrieval failed: %s", label, type(e).__name__)
        return None, [], []
    if not hits:
        return None, [], []
    result = generate(prompt, question, lang, hits, [], label=label)
    if result is None or not result.sufficient:
        return None, hits, []
    reason = validate(result, hits, [])
    if reason:
        log.warning("%s answer rejected: %s", label, reason)
        return None, hits, []
    cited = set(result.cited)
    text = "\n".join(p for p in (clean(result.answer), clean(result.uncertainty)) if p)
    return text, hits, [h for i, h in enumerate(hits, 1) if f"S{i}" in cited]


def excerpt(hits: list[dict], lang: str, n: int = 1) -> str:
    """Deterministic fallback: the retrieved sections quoted as written (no generation)."""
    head = EXCERPT_HEAD.get(lang, EXCERPT_HEAD["en"])
    parts = []
    for h in hits[:n]:
        parts.append(head.format(title=h["title"], section=h["section"]))
        parts.append(h["text"].strip())
    return "\n".join(parts)
