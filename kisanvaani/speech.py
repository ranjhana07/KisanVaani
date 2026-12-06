"""Speech to text for farmer questions, run locally on CPU.

Hindi, Marathi, Telugu and Tamil: AI4Bharat IndicConformer. English: faster-whisper `small`
(IndicConformer has no English); it is loaded only when English is first spoken.
No language detection: the farmer's chosen language is used (Hinglish -> Hindi).
Kept apart from the agents: this module only turns audio into text. The farmer reviews and
corrects the transcript in the frontend, and only the confirmed text goes to /ask.

Steps: check the upload (size, file type) -> decode with PyAV -> check the signal (length,
silence, clipping) -> IndicConformer (kisanvaani/indic_asr.py) or Whisper -> flag low confidence ->
correct near-miss place names. Nothing is sent to an external service, and no audio is stored.
"""
from __future__ import annotations

import io
import re
import threading
import unicodedata
from dataclasses import dataclass, field

import numpy as np

from kisanvaani.config import get_settings

SAMPLE_RATE = 16000
LANGUAGES = ("en", "hi", "mr", "te", "ta")
INDIC_LANGUAGES = ("hi", "mr", "te", "ta")
LANGUAGE_NAMES = {"en": "English", "hi": "Hindi", "mr": "Marathi", "te": "Telugu", "ta": "Tamil"}
ALIASES = {"hi-en": "hi"}  # Hinglish speech is transcribed as Hindi
FORMATS = {".wav", ".mp3", ".m4a", ".ogg", ".oga", ".webm", ".flac", ".aac", ".mp4"}
MODEL_NAME = "indic-conformer-600m"
ENGLISH_MODEL_NAME = "whisper-small"

MAX_CHARS = 500            # the /ask question limit
MIN_SECONDS = 0.5
SILENCE_RMS = 0.003        # below this the recording is treated as silence
QUIET_RMS = 0.01           # quiet but usable: warn
CLIPPED_SHARE = 0.01       # more than 1% of samples at full scale: distorted
LOW_CONFIDENCE = 0.6       # mean CTC token probability below this: ask the farmer to check the words
LOW_ENGLISH_LOGPROB = -1.0  # Whisper average log-probability below this: same warning
HIGH_NO_SPEECH = 0.6

UNSUPPORTED_LANGUAGE = ("Voice questions work in English, Hindi, Marathi, Telugu and Tamil. "
                        "Please choose one of these languages, or type your question.")


class SpeechError(Exception):
    """A problem the farmer can fix (or a service failure). `code` is stable for the API and UI."""

    def __init__(self, code: str, message: str, http_status: int = 422):
        super().__init__(message)
        self.code, self.message, self.http_status = code, message, http_status


@dataclass
class Transcript:
    text: str
    language: str                       # one of LANGUAGES (the farmer's choice)
    duration_s: float
    confidence: float | None = None     # mean CTC token probability (None for RNN-T decoding and English)
    warnings: list[str] = field(default_factory=list)
    corrections: list[dict] = field(default_factory=list)  # [{"heard", "corrected"}] place-name fixes
    model: str = MODEL_NAME

    def as_dict(self) -> dict:
        return {"text": self.text, "language": self.language, "language_name": LANGUAGE_NAMES[self.language],
                "confidence": None if self.confidence is None else round(self.confidence, 3),
                "duration_s": round(self.duration_s, 2), "warnings": self.warnings,
                "corrections": self.corrections, "model": self.model, "needs_review": True}


def supported(language: str | None) -> bool:
    return ALIASES.get(language, language) in LANGUAGES


# ---- models: one shared instance each, loaded lazily -----------------------------------

_run_lock = threading.Lock()  # one transcription at a time on the shared CPU models
_english = None
_english_lock = threading.Lock()


class EnglishASR:
    """faster-whisper for English, with the same transcribe() shape as IndicASR plus a
    low-confidence flag from Whisper's own scores."""

    def __init__(self, model):
        self.model = model

    def transcribe(self, audio, lang="en", decoding=None):
        segments, _ = self.model.transcribe(audio, language="en", beam_size=5, vad_filter=True,
                                            condition_on_previous_text=False)
        segments = list(segments)
        text = " ".join(s.text.strip() for s in segments)
        low = any(s.avg_logprob < LOW_ENGLISH_LOGPROB or s.no_speech_prob > HIGH_NO_SPEECH for s in segments)
        return text, None, low


def _load_english() -> EnglishASR:
    from faster_whisper import WhisperModel
    s = get_settings()
    return EnglishASR(WhisperModel(s.stt_english_model, device="cpu", compute_type="int8", local_files_only=True))


def get_model(language: str = "hi"):
    """The shared recogniser for `language`: Whisper for English, IndicConformer otherwise."""
    global _english
    try:
        if language == "en":
            if _english is None:
                with _english_lock:
                    if _english is None:
                        _english = _load_english()
            return _english
        from kisanvaani import indic_asr
        return indic_asr.get_model()
    except Exception as e:  # model files not in the cache, missing package, out of memory
        raise SpeechError("stt_unavailable",
                          "Speech recognition is not available right now. Please type your question.", 503) from e


def reset_model() -> None:
    """Drop the shared models (tests)."""
    global _english
    from kisanvaani import indic_asr
    indic_asr.reset()
    _english = None


# ---- audio checks ----------------------------------------------------------------------

def _suffix(filename: str | None) -> str:
    name = (filename or "").lower()
    return name[name.rfind("."):] if "." in name else ""


def _pyav_decode(data: bytes) -> np.ndarray:
    """Any container/codec PyAV (FFmpeg) reads -> mono float32 at 16 kHz."""
    import av
    resampler = av.audio.resampler.AudioResampler(format="s16", layout="mono", rate=SAMPLE_RATE)
    chunks = []
    with av.open(io.BytesIO(data), mode="r") as container:
        for frame in container.decode(audio=0):
            chunks.extend(f.to_ndarray() for f in resampler.resample(frame))
        chunks.extend(f.to_ndarray() for f in resampler.resample(None))
    if not chunks:
        return np.zeros(0, dtype=np.float32)
    return (np.concatenate(chunks, axis=1).reshape(-1).astype(np.float32) / 32768.0)


def decode(data: bytes, filename: str | None = None) -> np.ndarray:
    """Upload bytes -> mono float32 at 16 kHz. Raises SpeechError for empty, too large or unreadable files."""
    if not data:
        raise SpeechError("empty_audio", "The recording is empty. Please record your question again.")
    if len(data) > get_settings().stt_max_bytes:
        raise SpeechError("too_large", "The file is too large. Please send a shorter recording.", 413)
    suffix = _suffix(filename)
    if filename and suffix not in FORMATS:
        raise SpeechError("unsupported_format",
                          f"Unsupported file type. Use one of: {', '.join(sorted(FORMATS))}.", 415)
    try:
        audio = _pyav_decode(data)
    except Exception as e:  # PyAV cannot read it: wrong format or a damaged file
        raise SpeechError("unsupported_format",
                          "This audio file could not be read. Please record again or use WAV or MP3.", 415) from e
    if len(audio) == 0:
        raise SpeechError("empty_audio", "The recording has no sound. Please record your question again.")
    return audio


def check_signal(audio: np.ndarray) -> list[str]:
    """Reject recordings with nothing to transcribe; return warnings for poor but usable audio."""
    seconds = len(audio) / SAMPLE_RATE
    if seconds < MIN_SECONDS:
        raise SpeechError("too_short", "The recording is too short. Please hold the button and speak your question.")
    if seconds > get_settings().stt_max_seconds:
        raise SpeechError("too_long",
                          f"The recording is longer than {get_settings().stt_max_seconds:g} seconds. "
                          "Please ask one short question.", 413)
    rms = float(np.sqrt(np.mean(np.square(audio))))
    if rms < SILENCE_RMS:
        raise SpeechError("silent_audio", "No voice was heard. Please speak closer to the microphone.")
    warnings = []
    if rms < QUIET_RMS:
        warnings.append("quiet_audio")
    if float(np.mean(np.abs(audio) >= 0.99)) > CLIPPED_SHARE:
        warnings.append("distorted_audio")
    return warnings


# ---- place names: fix near misses ---------------------------------------------------------
# Speech recognition can spell place names a letter off ("Tanjavur", "தன்சாவூர்"), and the agents match
# names exactly, so the farmer would get "no records". A transcript word one or two letters away
# from a known district, village or mandi name (vocab.py, any script) is replaced by that name;
# endings such as Tamil -இல் are kept. The farmer sees the change and can still edit it.

def _distance(a: str, b: str, limit: int) -> int:
    """Levenshtein distance, stopping early once it exceeds `limit`."""
    if abs(len(a) - len(b)) > limit:
        return limit + 1
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        if min(cur) > limit:
            return limit + 1
        prev = cur
    return prev[-1]


_names_cache: list[tuple[str, str]] | None = None


def _place_names() -> list[tuple[str, str]]:
    """[(spelling to match, spelling to write)], longest first. Latin names are matched in lower
    case and written as the canonical name ("Thanjavur"); other scripts as written in vocab.py."""
    global _names_cache
    if _names_cache is None:
        from kisanvaani.agents import vocab
        names = {}
        for table in vocab.PLACE_TABLES:
            for canonical, entry in table.items():
                for alias in {canonical.lower(), *entry.get("aliases", []), entry.get("hi"), entry.get("mr")}:
                    if alias and len(alias) >= 5:
                        names[alias.lower()] = canonical if alias.isascii() else alias
        _names_cache = sorted(names.items(), key=lambda x: -len(x[0]))
    return _names_cache


MIN_NAME = 6     # shorter names (e.g. பவானி) are too close to ordinary words (வானிலை, "weather")
MAX_SUFFIX = 5   # case endings such as -இல், -ला, -లో


def _is_mark(ch: str) -> bool:
    return unicodedata.category(ch).startswith("M")


def correct_place_names(text: str) -> tuple[str, list[dict]]:
    names = [(n, w) for n, w in _place_names() if len(n) >= MIN_NAME]
    exact = [n for n, _ in _place_names()]
    corrections, out = [], []
    for token in re.split(r"(\s+)", text):
        core = token.strip(".,?!।;:\"'()")
        word = core.lower()
        if len(word) < MIN_NAME - 1 or any(word.startswith(n) for n in exact):
            out.append(token)
            continue
        best = None
        for name, written in names:
            if name.isascii() != word.isascii():
                continue
            limit = 1 if len(name) < 8 else 2
            forms = [(name, written, False)]
            if _is_mark(name[-1]):  # தஞ்சாவூர் -> stem தஞ்சாவூர, for endings that start with a vowel sign (-இல் = ில்)
                forms.append((name[:-1], written[:-1], True))
            for form, out_form, stem in forms:
                for cut in range(len(form) - limit, min(len(form) + limit, len(word)) + 1):
                    rest = word[cut:]
                    if rest and word.isascii():
                        continue  # Latin names: whole words only
                    if len(rest) > MAX_SUFFIX or bool(rest and _is_mark(rest[0])) != stem:
                        continue  # a stem needs a vowel-sign ending; a full name must not split a letter from one
                    d = _distance(word[:cut], form, limit)
                    if d <= limit and (best is None or (d, len(rest)) < best[:2]):
                        best = (d, len(rest), cut, out_form)
        if best:
            _, _, cut, written = best
            fixed = written + core[cut:]
            if fixed != core:
                corrections.append({"heard": core, "corrected": fixed})
                token = token.replace(core, fixed, 1)
        out.append(token)
    return "".join(out), corrections


# ---- recognition -----------------------------------------------------------------------

def transcribe(data: bytes, filename: str | None = None, language: str | None = None) -> Transcript:
    """Audio bytes -> Transcript in `language` (en/hi/mr/te/ta, or hi-en as Hindi)."""
    lang = ALIASES.get(language, language)
    if lang not in LANGUAGES:
        raise SpeechError("unsupported_language", UNSUPPORTED_LANGUAGE)
    audio = decode(data, filename)
    warnings = check_signal(audio)
    model = get_model(lang)
    try:
        with _run_lock:
            text, confidence, *low = model.transcribe(audio, lang, get_settings().stt_indic_decoding)
    except Exception as e:
        raise SpeechError("recognition_failed",
                          "Speech recognition failed. Please try again or type your question.", 503) from e
    text = (text or "").strip()
    if not text:
        raise SpeechError("no_speech", "No words were recognised. Please speak clearly and try again.")
    if (confidence is not None and confidence < LOW_CONFIDENCE) or any(low):
        warnings.append("low_confidence")
    text, corrections = correct_place_names(text)
    if len(text) > MAX_CHARS:
        warnings.append("transcript_truncated")
    return Transcript(text=text[:MAX_CHARS], language=lang, duration_s=len(audio) / SAMPLE_RATE,
                      confidence=confidence, warnings=warnings, corrections=corrections,
                      model=ENGLISH_MODEL_NAME if lang == "en" else MODEL_NAME)
