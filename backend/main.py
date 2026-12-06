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

Not here yet: real login/roles. /ask reads records only for the farmer_id given, and
only that farmer's own rows. No endpoint lists farmer records.

Run:  uvicorn backend.main:app --port 8000
"""
from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from kisanvaani.db import check_database

app = FastAPI(title="KisanVaani API", version="0.1.0-checkpoint")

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
    # Stand-in for login (planned for the 5 Dec checkpoint): the caller's farmer ID.
    farmer_id: str | None = Field(default=None, pattern=r"^F\d{4}$")
    # Also return the answer as speech (`audio`, `audio_error`). Text and sources are unchanged.
    speak: bool = False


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
    result = ask(req.question, req.language, req.farmer_id)
    response = {"question": req.question, "language": req.language, **result}
    if req.speak:
        response.update(_speak(result, req.language))
    return response


@app.post("/transcribe")
def transcribe_audio(audio: UploadFile = File(...), language: str = Form(...)) -> JSONResponse:
    """Speech to text only. `language` is the farmer's language: en/hi/mr/te/ta, or hi-en (as Hindi).
    Errors return {"error": code, "message": text} with 413/415/422/503."""
    from kisanvaani import speech
    if {"hi-en": "hi"}.get(language, language) not in speech.get_settings().voice_on:
        return JSONResponse({"error": "unsupported_language", "message": VOICE_OFF}, status_code=422)
    limit = speech.get_settings().stt_max_bytes
    data = audio.file.read(limit + 1)  # never read more than the limit + 1 byte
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
