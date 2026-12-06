"""Speech service: speech to text and text to speech, as its own microservice.

Why it is separate from the API service: the speech models are the heavy part of this system
(IndicConformer ~2.6 GB on disk and ~3 GB of RAM, the MMS-TTS voices ~139 MB each, and torch,
onnxruntime and PyAV with them), while the API service needs none of that. Splitting them lets
the API container stay small and restart quickly, lets this one be given the memory it needs,
and lets either be scaled on its own: most questions are typed, and a spoken one needs a model
for a second or two.

Endpoints:
  GET  /health      which voice languages are on, and whether a model is loaded yet
  POST /transcribe  audio file + language -> text (same JSON and status codes as the API's own)
  POST /speak       {text, language} -> {audio, audio_error}; audio.base64 holds the MP3 or WAV

Policy lives in the API service, not here: it decides whether a language's voice is on and
whether an answer may be read aloud at all. This service only runs the models.

Run:  uvicorn services.speech.main:app --port 8100
"""
import base64

from fastapi import FastAPI, File, Form, UploadFile
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from kisanvaani.config import get_settings

app = FastAPI(title="KisanVaani speech service", version="1.0.0")


@app.get("/health")
def health() -> dict:
    from kisanvaani import indic_asr, tts
    return {"status": "ok", "service": "kisanvaani-speech",
            "voice_languages": sorted(get_settings().voice_on),
            "stt_loaded": indic_asr.loaded(), "tts_voices_loaded": tts.loaded_voices()}


@app.post("/transcribe")
def transcribe(audio: UploadFile = File(...), language: str = Form(...)) -> JSONResponse:
    from kisanvaani import speech
    data = audio.file.read(get_settings().stt_max_bytes + 1)  # never more than the limit + 1 byte
    try:
        result = speech.transcribe(data, audio.filename, language)
    except speech.SpeechError as e:
        return JSONResponse({"error": e.code, "message": e.message}, status_code=e.http_status)
    return JSONResponse(result.as_dict())


class SpeakRequest(BaseModel):
    text: str = Field(max_length=4000)
    language: str = "en"


@app.post("/speak")
def speak(req: SpeakRequest) -> dict:
    """The answer text as audio. A failure is reported in `audio_error`, never as an HTTP error:
    the caller already has the text answer and must still be able to show it."""
    from kisanvaani import tts
    try:
        sp = tts.synthesize(req.text, req.language)
    except tts.TTSError as e:
        return {"audio": None, "audio_error": {"code": e.code, "message": e.message}}
    return {"audio": {"format": sp.format, "mime_type": sp.mime_type, "sample_rate": sp.sample_rate,
                      "duration_s": round(sp.duration_s, 2), "voices": sp.voices,
                      "warnings": sp.warnings, "load_s": round(sp.load_s, 3),
                      "synth_s": round(sp.synth_s, 3),
                      "base64": base64.b64encode(sp.data).decode("ascii")},
            "audio_error": None}
