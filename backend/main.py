"""KisanVaani backend - interim checkpoint (4 Dec 2026).

Endpoints:
  GET  /health   liveness + database and vector store checks (counts only)
  POST /ask      farmer question -> LangGraph orchestrator -> specialist agent (market, orders,
                 supply chain, crop health, inputs & spraying, weather, finance, schemes,
                 expert escalation)
  POST /search   semantic search over current knowledge documents, with citations
  POST /ask with "speak": true also returns the answer as audio (MMS-TTS, local; MP3 by default).
  POST /transcribe  audio upload + language (en/hi/mr/te/ta/hi-en) -> text (AI4Bharat IndicConformer;
                 English: faster-whisper; both local). The transcript is for the farmer to review; it is not sent to /ask from here.

  POST /login    role + ID -> profile (stand-in login: the data pack has no passwords)
  GET  /tickets  escalated questions the person may see (farmer: own; expert: assigned; officer: district)
  GET  /officer/farmers  a field officer's own district's farmers (no phone numbers)
  GET  /weather?district=  forecast + freshness + spraying check per day (feeds; no LLM)
  GET  /market/prices      latest mandi price per mandi/commodity, marked current or old (no LLM)

/ask reads records only for the farmer_id given, and only that farmer's own rows.

Run:  uvicorn backend.main:app --port 8000
"""
import logging
import os
import re
import time
from contextlib import asynccontextmanager

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from kisanvaani.db import check_database

log = logging.getLogger(__name__)


def warm_up() -> dict[str, float]:
    """Load what every question needs once, before the first request: the embedding model (about
    17 s on a cold start, otherwise paid by the first farmer), the knowledge index, the question
    bank and the Gemini client. Speech models are not loaded here (only voice requests use them).
    Each step is optional: a failure is logged and the request path loads it later as before."""
    from kisanvaani import intent, question_bank, vector_store
    steps = {"embedding_model": lambda: vector_store.embed(["warm up"], "query"),
             "knowledge_index": lambda: vector_store.get_collection().count(),
             "question_bank": lambda: question_bank.collection().count(),
             "gemini_client": intent.get_client}
    took: dict[str, float] = {}
    for name, step in steps.items():
        t0 = time.perf_counter()
        try:
            step()
        except Exception as e:  # never block startup on one part
            log.warning("warm-up %s failed: %s", name, type(e).__name__)
        took[name] = round(time.perf_counter() - t0, 2)
    log.info("warm-up done: %s", took)
    return took


@asynccontextmanager
async def lifespan(_app: FastAPI):
    if os.getenv("KV_WARMUP", "1") != "0":  # KV_WARMUP=0 skips it (e.g. quick local restarts)
        warm_up()
    yield


app = FastAPI(title="KisanVaani API", version="0.1.0-checkpoint", lifespan=lifespan)

SUPPORTED_LANGUAGES = {"en", "hi", "mr", "te", "ta", "hi-en"}
VOICE_OFF = "Voice works in Tamil only for now. Please type your question or read the answer."


def _check_vector_store() -> dict:
    try:
        from kisanvaani.vector_store import index_count
        return {"status": "ok", "chunks_indexed": index_count()}
    except Exception as e:
        return {"status": "error", "error": type(e).__name__}


@app.get("/health")
def health() -> dict:
    db, vs = check_database(), _check_vector_store()
    overall = "ok" if db["status"] == "ok" and vs["status"] == "ok" else "degraded"
    return {"status": overall, "service": "kisanvaani-backend", "database": db, "vector_store": vs}


class SearchRequest(BaseModel):
    question: str = Field(min_length=2, max_length=500)
    language: str = "en"
    k: int = Field(default=3, ge=1, le=10)


class AskRequest(BaseModel):
    question: str = Field(min_length=2, max_length=500)
    language: str = "en"
    # Stand-in for login: the caller is a farmer (farmer_id) or a staff member (staff_id).
    farmer_id: str | None = Field(default=None, pattern=r"^F\d{4}$")
    staff_id: str | None = Field(default=None, pattern=r"^S\d{3}$")
    # Also return the answer as speech (`audio`, `audio_error`). Text and sources are unchanged.
    speak: bool = False


def _speech_service() -> str:
    """Base URL of the speech microservice, or "" to run the models in this process."""
    from kisanvaani.config import get_settings
    return get_settings().speech_service_url.rstrip("/")


SERVICE_DOWN = "The speech service is not reachable. Please type your question."


def _speak_remote(url: str, text: str, language: str) -> dict:
    """Ask the speech service to read the answer. It returns {audio, audio_error} as built below."""
    import httpx

    from kisanvaani.config import get_settings
    try:
        r = httpx.post(f"{url}/speak", json={"text": text, "language": language},
                       timeout=get_settings().speech_service_timeout_s)
        r.raise_for_status()
        return r.json()
    except Exception as e:
        log.warning("speech service /speak failed: %s", type(e).__name__)
        return {"audio": None, "audio_error": {"code": "tts_unavailable", "message": SERVICE_DOWN}}


def _speak(result: dict, language: str) -> dict:
    """TTS on the final answer text only (never sources, intent reasoning or error details).
    A TTS failure never fails the answer: `audio` is None and `audio_error` says why."""
    import base64

    from kisanvaani import tts
    if result.get("status") == "error":
        return {"audio": None, "audio_error": {"code": "not_spoken", "message": "Error messages are not read out."}}
    from kisanvaani.config import get_settings
    if {"hi-en": "hi"}.get(language, language) not in get_settings().voice_on:
        return {"audio": None, "audio_error": {"code": "voice_off", "message": VOICE_OFF}}
    service = _speech_service()
    if service:  # the models run in the speech service, not here
        return _speak_remote(service, result.get("answer") or "", language)
    try:
        sp = tts.synthesize(result.get("answer") or "", language)
    except tts.TTSError as e:
        return {"audio": None, "audio_error": {"code": e.code, "message": e.message}}
    return {"audio": {"format": sp.format, "mime_type": sp.mime_type, "sample_rate": sp.sample_rate,
                      "duration_s": round(sp.duration_s, 2), "voices": sp.voices, "warnings": sp.warnings,
                      "load_s": round(sp.load_s, 3), "synth_s": round(sp.synth_s, 3),
                      "base64": base64.b64encode(sp.data).decode("ascii")},
            "audio_error": None}


@app.post("/ask")
def ask_question(req: AskRequest) -> dict:
    """Single entry point for farmer questions; the orchestrator picks the agent."""
    if req.language not in SUPPORTED_LANGUAGES:
        raise HTTPException(422, f"language must be one of {sorted(SUPPORTED_LANGUAGES)}")
    from kisanvaani.orchestrator import ask
    result = ask(req.question, req.language, req.farmer_id, staff_id=req.staff_id)
    response = {"question": req.question, "language": req.language, **result}
    if req.speak:
        response.update(_speak(result, req.language))
    return response


@app.post("/photo")
def photo_question(photo: UploadFile = File(...), question: str = Form(""), language: str = Form("en"),
                   farmer_id: str | None = Form(None)) -> dict:
    """Leaf photo + question -> quality check, then the normal ask() path (see kisanvaani/photo.py).
    A dark or blurry photo gets status "retake" with what to fix; the photo is never stored."""
    if language not in SUPPORTED_LANGUAGES:
        raise HTTPException(422, f"language must be one of {sorted(SUPPORTED_LANGUAGES)}")
    if farmer_id is not None and not re.fullmatch(r"F\d{4}", farmer_id):
        raise HTTPException(422, "farmer_id must look like F0001")
    from kisanvaani import photo as photo_mod
    data = photo.file.read(photo_mod.MAX_BYTES + 1)
    return {"question": question, "language": language,
            **photo_mod.diagnose(data, question, language, farmer_id)}


@app.post("/transcribe")
def transcribe_audio(audio: UploadFile = File(...), language: str = Form(...)) -> JSONResponse:
    """Speech to text only. `language` is the farmer's language: en/hi/mr/te/ta, or hi-en (as Hindi).
    Errors return {"error": code, "message": text} with 413/415/422/503."""
    from kisanvaani import speech
    if {"hi-en": "hi"}.get(language, language) not in speech.get_settings().voice_on:
        return JSONResponse({"error": "unsupported_language", "message": VOICE_OFF}, status_code=422)
    limit = speech.get_settings().stt_max_bytes
    data = audio.file.read(limit + 1)  # never read more than the limit + 1 byte
    service = _speech_service()
    if service:  # the models run in the speech service, not here
        import httpx

        from kisanvaani.config import get_settings
        try:
            r = httpx.post(f"{service}/transcribe", data={"language": language},
                           files={"audio": (audio.filename or "audio", data,
                                            audio.content_type or "application/octet-stream")},
                           timeout=get_settings().speech_service_timeout_s)
            return JSONResponse(r.json(), status_code=r.status_code)
        except Exception as e:
            log.warning("speech service /transcribe failed: %s", type(e).__name__)
            return JSONResponse({"error": "stt_unavailable", "message": SERVICE_DOWN}, status_code=503)
    try:
        result = speech.transcribe(data, audio.filename, language)
    except speech.SpeechError as e:
        return JSONResponse({"error": e.code, "message": e.message}, status_code=e.http_status)
    return JSONResponse(result.as_dict())


@app.post("/search")
def search_documents(req: SearchRequest) -> dict:
    if req.language not in SUPPORTED_LANGUAGES:
        raise HTTPException(422, f"language must be one of {sorted(SUPPORTED_LANGUAGES)}")
    from kisanvaani.vector_store import search
    hits = search(req.question, k=req.k)  # current documents only
    return {
        "question": req.question,
        "language": req.language,
        "note": "Document retrieval only. Answer generation is not implemented at this checkpoint.",
        "results": hits,
    }


# ---- Login and role views (brief, Product 3). Read-only; see kisanvaani/accounts.py ----------------

ID_PATTERN = {"farmer": r"^F\d{4}$", "field_officer": r"^S\d{3}$", "expert": r"^S\d{3}$"}


class LoginRequest(BaseModel):
    role: str
    user_id: str = Field(min_length=4, max_length=5)


def _who(role: str, user_id: str) -> tuple[str, str]:
    """Checked (role, ID); 422 for a malformed one. Login is a stand-in: no passwords in the data pack."""
    user_id = user_id.strip().upper()
    if role not in ID_PATTERN or not re.fullmatch(ID_PATTERN[role], user_id):
        raise HTTPException(422, "Choose farmer, field_officer or expert, with an ID like F0001 or S001.")
    return role, user_id


@app.post("/login")
def login(req: LoginRequest) -> dict:
    """The person's profile, if the ID exists with that role."""
    from kisanvaani import accounts
    role, user_id = _who(req.role, req.user_id)
    try:
        return accounts.profile(role, user_id)
    except accounts.NotFound:
        raise HTTPException(404, "No one with that ID and role. Please check the ID.")


@app.get("/tickets")
def list_tickets(role: str, user_id: str) -> dict:
    """Escalated questions this person may see: a farmer their own, an expert those assigned to
    them, a field officer those of their district's farmers or assigned to them."""
    from kisanvaani import accounts
    role, user_id = _who(role, user_id)
    try:
        return {"tickets": accounts.tickets(role, user_id)}
    except accounts.NotFound:
        raise HTTPException(404, "No one with that ID and role.")


@app.get("/officer/farmers")
def officer_farmers(staff_id: str) -> dict:
    """A field officer's own district's farmers (no phone numbers). Nobody else may list farmers."""
    from kisanvaani import accounts
    _, staff_id = _who("field_officer", staff_id)
    try:
        return {"farmers": accounts.district_farmers(staff_id)}
    except accounts.NotFound:
        raise HTTPException(403, "Only a field officer can list the farmers of their district.")


# ---- Weather and market screens: read-only feed and table data (kisanvaani/dashboard.py) -----------

@app.get("/weather")
def weather_forecast(district: str) -> dict:
    """The district's forecast, its freshness, and each day's spraying check. No LLM."""
    from kisanvaani import dashboard
    from kisanvaani.feeds import FeedError
    try:
        return dashboard.weather(district)
    except (FeedError, FileNotFoundError):
        raise HTTPException(404, f"No weather forecast for {district}. Forecasts exist for: "
                                 f"{', '.join(dashboard.districts())}.")


@app.get("/weather/districts")
def weather_districts() -> dict:
    from kisanvaani import dashboard
    return {"districts": dashboard.districts()}


@app.get("/market/prices")
def market_prices(commodity: str | None = None, mandi: str | None = None) -> dict:
    """Latest mandi price per mandi and commodity (public data), each marked current or old."""
    from kisanvaani import dashboard
    return dashboard.prices(commodity, mandi)
