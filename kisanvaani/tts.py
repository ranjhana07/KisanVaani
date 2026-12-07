"""Text to speech for the final answer (Meta MMS-TTS, one small VITS voice per language, local CPU).

Kept apart from the agents and the LangGraph graph: the backend calls `synthesize()` on the
`answer` text that /ask already produced. Sources, intent reasoning and errors are never spoken.

The MMS voices only know the letters of their own script (the Indic voices have no Latin letters,
and no voice has usable digits or punctuation), so the text is prepared first:
  - markdown marks, citation tags and URLs are removed;
  - known place names written in Latin (Indore, Warangal, ...) are rewritten in the answer's script,
    so the answer's own voice says them (spellings from vocab.py);
  - numbers, dates, money and units become English words ("4,850" -> "four thousand eight hundred
    fifty"), because there is no reliable number-to-words for Hindi, Marathi or Tamil here;
  - each sentence is split into runs of the answer's own script and Latin runs; native runs use the
    language's voice, Latin runs (product names, numbers, units, English template text) the English voice.
Voices are loaded once, on first use, from the local Hugging Face cache, and reused.
"""
from __future__ import annotations

import io
import logging
import re
import threading
import time
import unicodedata
import wave
from dataclasses import dataclass, field

import numpy as np

from kisanvaani.config import get_settings

log = logging.getLogger(__name__)

VOICES = {"en": "facebook/mms-tts-eng", "hi": "facebook/mms-tts-hin", "mr": "facebook/mms-tts-mar",
          "te": "facebook/mms-tts-tel", "ta": "facebook/mms-tts-tam"}
LANGUAGE_ALIASES = {"hi-en": "hi"}  # Hinglish questions get Hindi answers
SCRIPTS = {"hi": "DEVANAGARI", "mr": "DEVANAGARI", "te": "TELUGU", "ta": "TAMIL"}
SAMPLE_RATE = 16000
MIME = {"mp3": "audio/mpeg", "wav": "audio/wav"}
# Pauses are added by us, at sentence and clause ends. The voices' own silence (about 0.35 s at each
# end of every piece, and 0.35-0.6 s at arbitrary places inside long pieces; measured 5 Dec) is removed.
SENTENCE_PAUSE_S = 0.35
CLAUSE_PAUSE_S = 0.25      # after a comma, colon or bracket (7 Dec: a pause at every comma)
RUN_PAUSE_S = 0.05         # between two voices inside a clause
EDGE_KEEP_S = 0.02         # silence kept at each end of a piece, so words are not clipped
INNER_SILENCE_MAX_S = 0.18  # longer silences inside a piece are shortened to this
MIN_CLAUSE_CHARS = 3       # only a stray letter or two is joined to the next clause; every
                           # comma, colon and bracket gets its pause (7 Dec: "doesn't pause at commas")


class TTSError(Exception):
    def __init__(self, code: str, message: str, http_status: int = 422):
        super().__init__(message)
        self.code, self.message, self.http_status = code, message, http_status


@dataclass
class Speech:
    data: bytes              # encoded audio (MP3 by default, WAV as setting or fallback)
    duration_s: float
    voices: list[str]
    load_s: float            # time spent loading voices for this request (0 when already loaded)
    synth_s: float
    warnings: list[str] = field(default_factory=list)
    format: str = "wav"
    sample_rate: int = SAMPLE_RATE

    @property
    def mime_type(self) -> str:
        return MIME[self.format]


# ---- voices: one instance per language, loaded lazily and shared -----------------------

_voices: dict[str, tuple] = {}
_load_lock = threading.Lock()
_run_lock = threading.Lock()
load_seconds: dict[str, float] = {}


def _classes():
    from transformers import AutoTokenizer, VitsModel
    return VitsModel, AutoTokenizer


def _load_voice(lang: str):
    VitsModel, AutoTokenizer = _classes()
    s = get_settings()
    name = VOICES[lang]
    model = VitsModel.from_pretrained(name, local_files_only=s.tts_local_files_only)
    model.eval()
    tokenizer = AutoTokenizer.from_pretrained(name, local_files_only=s.tts_local_files_only)
    return model, tokenizer


def get_voice(lang: str) -> tuple[tuple, float]:
    """(model, tokenizer) for `lang`, and the seconds spent loading it now (0.0 if already loaded)."""
    if lang in _voices:
        return _voices[lang], 0.0
    with _load_lock:
        if lang in _voices:
            return _voices[lang], 0.0
        start = time.perf_counter()
        try:
            _voices[lang] = _load_voice(lang)
        except Exception as e:  # files missing from the cache, bad config, missing package
            raise TTSError("tts_unavailable", "Audio is not available right now; please read the answer.", 503) from e
        took = time.perf_counter() - start
        load_seconds[lang] = took
        log.info("TTS voice %s loaded in %.2f s", VOICES[lang], took)
        return _voices[lang], took


def loaded_voices() -> list[str]:
    """Languages whose voice is in memory already (for the speech service's /health)."""
    return sorted(_voices)


def reset() -> None:
    """Drop the loaded voices (tests)."""
    _voices.clear()
    load_seconds.clear()


# ---- text preparation ---------------------------------------------------------------------

_ONES = ("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen "
         "sixteen seventeen eighteen nineteen").split()
_TENS = "_ _ twenty thirty forty fifty sixty seventy eighty ninety".split()
_MONTHS = ("January February March April May June July August September October November December").split()
_UNITS = [(r"₹\s*|\bRs\.?\s*", "rupees "), (r"%", " percent"), (r"\bkm/h\b|\bkmph\b", " kilometres per hour"),
          (r"°\s*C\b", " degrees"), (r"\bml\b", " millilitres"), (r"\bkg\b", " kilograms"),
          (r"\bmm\b", " millimetres"), (r"\bg\b", " grams"), (r"\bL\b", " litres"), (r"/", " per "),
          (r"\bqtl\b|\bquintals?\b", " quintal")]


def _below_100(n: int) -> str:
    return _ONES[n] if n < 20 else _TENS[n // 10] + ("" if n % 10 == 0 else " " + _ONES[n % 10])


def _below_1000(n: int) -> str:
    h, r = divmod(n, 100)
    return " ".join(p for p in ((_ONES[h] + " hundred") if h else "", _below_100(r) if r else "") if p)


def number_words(n: int) -> str:
    """Indian grouping: 1,25,000 -> one lakh twenty five thousand."""
    if n == 0:
        return "zero"
    parts = []
    for size, word in ((10**7, "crore"), (10**5, "lakh"), (1000, "thousand")):
        q, n = divmod(n, size)
        if q:
            parts.append((number_words(q) if q >= 1000 else _below_1000(q)) + " " + word)
    if n:
        parts.append(_below_1000(n))
    return " ".join(parts)


def _decimal(m: re.Match) -> str:
    whole, frac = m.group(1).replace(",", ""), m.group(2)
    words = number_words(int(whole))
    if frac and frac.strip("0"):
        words += " point " + " ".join(_ONES[int(d)] for d in frac.rstrip("0"))
    return f" {words} "


def _date(m: re.Match) -> str:
    y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
    if not 1 <= mo <= 12:
        return m.group(0)
    return f" {number_words(d)} {_MONTHS[mo - 1]} {number_words(y)} "


def _code(m: re.Match) -> str:
    """IDs such as O00012 or F0001 are read character by character."""
    return " " + " ".join(_ONES[int(c)] if c.isdigit() else c for c in m.group(0)) + " "


def normalize(text: str) -> str:
    t = unicodedata.normalize("NFC", text)
    t = re.sub(r"https?://\S+", " ", t)
    t = re.sub(r"\[(?:[SDC]\d+|[^\]]{0,40}\d[^\]]{0,40})\]", " ", t)  # citation tags like [S1] / [D2]
    t = re.sub(r"[*_#`>|]+", " ", t)                                     # markdown marks
    t = re.sub(r"(?m)^\s*[-•]\s+", "", t)                                # bullets
    t = re.sub(r"\b(\d{4}-\d{2}-\d{2})T(\d{2}:\d{2})(?::\d{2}(?:\.\d+)?)?(?:Z|[+-]\d{2}:\d{2})?",
               r"\1 \2", t)  # ISO timestamps: date and hh:mm only
    t = re.sub(r"\b(\d{4})-(\d{2})-(\d{2})\b", _date, t)
    t = re.sub(r"\b(\d{1,2}):(\d{2})\b", lambda m: f" {number_words(int(m.group(1)))} {_below_100(int(m.group(2))) if int(m.group(2)) else 'hundred'} ", t)
    t = re.sub(r"\b[A-Za-z]+\d[A-Za-z\d]*\b", _code, t)
    for pattern, word in _UNITS:
        t = re.sub(pattern, word, t)
    t = re.sub(r"(\d+(?:,\d+)*)(?:\.(\d+))?", _decimal, t)  # a comma only between digits: "5000, rent" keeps its comma
    t = re.sub(r"(?<=\w)-(?=\w)", " ", t)
    return re.sub(r"[ \t]+", " ", t).strip()


# ---- place names in the answer's own script (spoken by its own voice) ----------
# Hindi, Marathi and some Telugu/Tamil spellings come from vocab.py. Missing Telugu/Tamil
# spellings are converted from the Hindi spelling letter by letter (the scripts share one layout;
# Tamil has no aspirated or voiced stops, so those fold into its plain letters).

_TA_FOLD = {"ख": "क", "ग": "क", "घ": "क", "छ": "च", "झ": "ज", "ठ": "ट", "ड": "ट", "ढ": "ट",
            "थ": "त", "द": "त", "ध": "त", "फ": "प", "ब": "प", "भ": "प"}
_DEV_CONSONANTS = {chr(c) for c in range(0x0915, 0x093A)}
_VIRAMA = {"te": "్", "ta": "்"}


def _drop_inner_schwa(chars: list[str]) -> list[str]:
    """Hindi does not say the inherent vowel of a consonant between a vowel and a consonant that
    carries a vowel sign: जलगांव = jal-gaon, नलगोंडा = nal-gonda. Make that explicit with a virama."""
    out = []
    for i, ch in enumerate(chars):
        out.append(ch)
        if (ch in _DEV_CONSONANTS and 0 < i and chars[i - 1] != "्" and i + 2 < len(chars)
                and chars[i + 1] in _DEV_CONSONANTS and "ा" <= chars[i + 2] <= "ौ"):
            out.append("्")
    return out


def from_devanagari(word: str, lang: str) -> str:
    out = []
    chars = _drop_inner_schwa([c for c in unicodedata.normalize("NFD", word) if c != "़"])  # no nukta
    for i, ch in enumerate(chars):
        nxt = chars[i + 1] if i + 1 < len(chars) else ""
        if ch in "ॅॉ":
            ch = "े" if ch == "ॅ" else "ो"
        if lang == "ta":
            if ch in "ंँ":  # nasal: takes the place of the next consonant; nasalised vowel before व etc.
                n = _TA_FOLD.get(nxt, nxt)
                if n and n in "यरलवशषसह":
                    continue
                out.append("ங்" if n in "कङ" else "ம்" if n in "पम" else "ண்" if n in "टण" else "ன்")
                continue
            if ch == "न" and out:  # Tamil writes the inner/final n as ன
                out.append("ன")
                continue
            ch = _TA_FOLD.get(ch, ch)
            mapped = chr(ord(ch) - 0x0900 + 0x0B80) if "ऀ" <= ch <= "ॿ" else ch
        else:
            mapped = chr(ord(ch) + 0x300) if "ऀ" <= ch <= "ॿ" else ch
        try:
            unicodedata.name(mapped)
        except ValueError:
            continue  # no such letter in the target script
        out.append(mapped)
    if chars and chars[-1] in _DEV_CONSONANTS:  # Hindi drops the final vowel: "वरंगल" = varangal
        out.append(_VIRAMA[lang])
    return unicodedata.normalize("NFC", "".join(out))


_name_cache: dict[str, dict[str, str]] = {}


def native_names(lang: str) -> dict[str, str]:
    """{latin name (lower case): spelling in `lang`'s script} for districts, places and mandis."""
    if lang not in _name_cache:
        from kisanvaani.agents import vocab
        names = {}
        # Place names only: a name's spelling can be carried across scripts, but a crop word cannot
        # (गेहूं in Tamil letters is not the Tamil word for wheat), and the crop aliases are search stems.
        for table in vocab.PLACE_TABLES:
            for name, entry in table.items():
                if lang in ("hi", "mr"):
                    native = entry.get(lang)
                else:
                    native = next((a for a in entry.get("aliases", []) if a and _script(a[0]) == SCRIPTS[lang]),
                                  None) or (from_devanagari(entry["hi"], lang) if entry.get("hi") else None)
                if native:
                    names[name.lower()] = native
        _name_cache[lang] = names
    return _name_cache[lang]


def speak_names(text: str, lang: str) -> str:
    """Latin place names -> the answer's script, so its own voice says them."""
    if lang not in SCRIPTS:
        return text
    names = native_names(lang)
    for latin in sorted(names, key=len, reverse=True):
        text = re.sub(rf"(?<![A-Za-z]){re.escape(latin)}(?![A-Za-z])", names[latin], text, flags=re.IGNORECASE)
    return text


def _script(ch: str) -> str | None:
    if "a" <= ch.lower() <= "z":
        return "LATIN"
    try:
        name = unicodedata.name(ch)
    except ValueError:
        return None
    for s in ("DEVANAGARI", "TELUGU", "TAMIL"):
        if name.startswith(s):
            return s
    return None


# A sentence ends at . ! ? । ॥ … followed by a space, at a new line, or at a semicolon.
SENTENCE_END = r"(?<=[.!?।॥…])\s+|\n+|;\s*"


def segments(text: str, lang: str) -> list[list[tuple[str, str]]]:
    """Sentences, each a list of (voice language, text run) in reading order: the answer
    language's script -> its voice; Latin -> the English voice; other scripts are not read."""
    native = SCRIPTS.get(lang)
    out = []
    for sentence in re.split(SENTENCE_END, text):
        runs: list[tuple[str, str]] = []
        current, buf = None, []
        for ch in sentence:
            s = _script(ch)
            voice = lang if (native and s == native) else "en" if s == "LATIN" else None
            if voice and voice != current and any(c.isalpha() for c in buf):
                runs.append((current, "".join(buf).strip()))
                buf = []
            if voice:
                current = voice
            buf.append(ch)
        if current and any(c.isalpha() for c in buf):
            runs.append((current, "".join(buf).strip()))
        # keep letters (incl. Indic vowel signs, which are not \w) and spaces; drop punctuation the voices lack
        runs = [(v, re.sub(r"\s+", " ", "".join(c if (_script(c) or c in " '") else " " for c in r)).strip())
                for v, r in runs]
        runs = [(v, r) for v, r in runs if r]
        if runs:
            out.append(runs)
    return out


def chunks(text: str, lang: str) -> list[tuple[list[tuple[str, str]], float]]:
    """What is spoken in one go, with the pause that follows: [(runs, pause seconds)].

    A sentence is split at commas, colons, dashes and brackets, so pauses fall where a reader would
    pause and no piece is long (long pieces get random pauses from the voice). Only fragments shorter
    than MIN_CLAUSE_CHARS (a stray letter) are spoken with the next one. `text` is already normalized:
    no digits are left, so a comma or a decimal point is never inside a number ("29.7" is already
    "twenty nine point seven"); and a full stop ends a sentence only when a space follows it."""
    out: list[tuple[list[tuple[str, str]], float]] = []
    for sentence in re.split(SENTENCE_END, text):
        clauses: list[str] = []
        for clause in re.split(r"[,:()\[\]—–]+", sentence):
            if not any(c.isalpha() for c in clause):
                continue
            if clauses and len(clauses[-1].strip()) < MIN_CLAUSE_CHARS:
                clauses[-1] += " " + clause
            else:
                clauses.append(clause)
        if len(clauses) > 1 and len(clauses[-1].strip()) < MIN_CLAUSE_CHARS:
            clauses[-2:] = [clauses[-2] + " " + clauses[-1]]
        spoken = [runs for c in clauses for runs in segments(c, lang)]
        for i, runs in enumerate(spoken):
            out.append((runs, SENTENCE_PAUSE_S if i == len(spoken) - 1 else CLAUSE_PAUSE_S))
    return out


def tighten(audio: np.ndarray) -> np.ndarray:
    """Remove the voice's own silence: trim both ends (keeping EDGE_KEEP_S) and shorten silences
    inside the piece to INNER_SILENCE_MAX_S. The pauses a listener needs are added by synthesize()."""
    if len(audio) == 0:
        return audio
    window = SAMPLE_RATE // 100
    level = np.sqrt(np.convolve(audio.astype(np.float64) ** 2, np.ones(window) / window, mode="same"))
    peak = float(level.max())
    if peak <= 0:
        return audio[:0]
    loud = level > 0.02 * peak
    edges = np.flatnonzero(np.diff(np.concatenate(([False], loud, [False])).astype(np.int8)))
    starts, ends = edges[::2], edges[1::2]  # loud stretches: [start, end)
    keep, most = int(EDGE_KEEP_S * SAMPLE_RATE), int(INNER_SILENCE_MAX_S * SAMPLE_RATE)
    pieces = [audio[max(0, starts[0] - keep):ends[0]]]
    for previous_end, start, end in zip(ends[:-1], starts[1:], ends[1:]):
        pieces.append(audio[previous_end:start][:most])  # the silence between two loud stretches
        pieces.append(audio[start:end])
    pieces.append(audio[ends[-1]:ends[-1] + keep])
    return np.concatenate(pieces).astype(np.float32)


# ---- synthesis ------------------------------------------------------------------------------

def _wav_bytes(audio: np.ndarray) -> bytes:
    pcm = (np.clip(audio, -1.0, 1.0) * 32767).astype("<i2")
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SAMPLE_RATE)
        w.writeframes(pcm.tobytes())
    return buf.getvalue()


def _mp3_bytes(audio: np.ndarray, kbps: int) -> bytes:
    """MP3 via PyAV: about 8x smaller than WAV at 32 kbps mono."""
    import av
    pcm = (np.clip(audio, -1.0, 1.0) * 32767).astype(np.int16).reshape(1, -1)
    buf = io.BytesIO()
    with av.open(buf, "w", format="mp3") as container:
        stream = container.add_stream("mp3", rate=SAMPLE_RATE)
        stream.layout = "mono"
        stream.bit_rate = kbps * 1000
        frame = av.AudioFrame.from_ndarray(pcm, format="s16", layout="mono")
        frame.sample_rate = SAMPLE_RATE
        for packet in stream.encode(frame):
            container.mux(packet)
        for packet in stream.encode(None):
            container.mux(packet)
    return buf.getvalue()


def encode(audio: np.ndarray, fmt: str, warnings: list[str]) -> tuple[bytes, str]:
    if fmt == "mp3":
        try:
            return _mp3_bytes(audio, get_settings().tts_mp3_kbps), "mp3"
        except Exception:
            log.exception("MP3 encoding failed; sending WAV")
            warnings.append("wav_fallback")
    return _wav_bytes(audio), "wav"


def _run(model, tokenizer, text: str) -> np.ndarray:
    import torch
    inputs = tokenizer(text, return_tensors="pt")
    if inputs["input_ids"].shape[-1] == 0:
        return np.zeros(0, dtype=np.float32)
    with torch.inference_mode():
        out = model(**inputs).waveform
    return out[0].detach().cpu().numpy().astype(np.float32)


# ---- shorter for the ear: what the screen shows but a listener does not need ------------
# The on-screen answer is unchanged; only the spoken copy drops the bracketed forecast time and
# feed name ("(2026-12-01T21:00:00+05:30, mock_weather_api (synthetic))", still in the sources) and
# says "tomorrow" instead of "2026-12-02" for dates next to the data's "now" (1 Dec 2026).

DAY_WORDS = {  # today, tomorrow, day after tomorrow
    "en": ("today", "tomorrow", "day after tomorrow"), "hi": ("आज", "कल", "परसों"),
    "mr": ("आज", "उद्या", "परवा"), "te": ("ఈరోజు", "రేపు", "ఎల్లుండి"), "ta": ("இன்று", "நாளை", "நாளை மறுநாள்"),
}
_STAMP_PAREN = re.compile(r"\s*\((?:[^()]|\([^()]*\))*\d{4}-\d{2}-\d{2}T(?:[^()]|\([^()]*\))*\)")


def for_listening(text: str, lang: str) -> str:
    from datetime import date

    from kisanvaani.agents import DATA_AS_OF
    t = _STAMP_PAREN.sub("", text)
    words = DAY_WORDS.get(lang, DAY_WORDS["en"])

    def day(m: re.Match) -> str:
        try:
            offset = (date.fromisoformat(m.group(0)) - DATA_AS_OF).days
        except ValueError:
            return m.group(0)
        return words[offset] if 0 <= offset < len(words) else m.group(0)
    t = re.sub(r"\b\d{4}-\d{2}-\d{2}\b(?!T)", day, t)
    if lang == "ta":
        t = re.sub(r"(இன்று|நாளை|மறுநாள்) அன்று", r"\1", t)  # "நாளை அன்று" -> "நாளை"
    if lang == "en":
        t = re.sub(r"\bon (today|tomorrow|day after tomorrow)\b", r"\1", t)  # "on tomorrow" -> "tomorrow"
    return t


# A temperature range written with a dash ("18.3–29.7 °C") is one phrase: the dash becomes the
# language's word for "to", so no clause break (and pause) falls inside it. Only temperatures: other
# dashes are left as written. Dates and IDs are kept whole by the *_speech converters.
RANGE_WORD = {"en": "to", "hi": "से", "mr": "ते", "te": "నుండి", "ta": "முதல்"}
_TEMP_UNIT = r"(?=\s*(?:°|degrees?\b|डिग्री|अंश|డిగ్రీ|டிகிரி))"
_TEMP_RANGE = re.compile(r"(?<![\d.,-])(\d+(?:\.\d+)?)\s*(?:[–—]|-)\s*(\d+(?:\.\d+)?)" + _TEMP_UNIT)


def ranges(text: str, lang: str) -> str:
    """"18.3–29.7 °C" -> "18.3 to 29.7 °C" (in the answer's language)."""
    word = RANGE_WORD.get(lang, "to")
    return _TEMP_RANGE.sub(lambda m: f"{m.group(1)} {word} {m.group(2)}", text)


def synthesize(text: str, language: str) -> Speech:
    """Answer text -> 16 kHz mono speech, MP3 (default) or WAV. Raises TTSError for empty text, an unsupported
    language, a voice that cannot be loaded, or a synthesis failure."""
    lang = LANGUAGE_ALIASES.get(language, language)
    if lang not in VOICES:
        raise TTSError("unsupported_language", f"Audio is available in: {', '.join(VOICES)}.")
    if not text or not text.strip():
        raise TTSError("empty_text", "There is no answer text to read out.")
    s = get_settings()
    warnings = []
    if len(text) > s.tts_max_chars:
        cut = text[: s.tts_max_chars]
        text = cut[: max(cut.rfind("\n"), cut.rfind(". "), cut.rfind("।"), s.tts_max_chars // 2)]
        warnings.append("audio_truncated")
    spoken = ranges(speak_names(for_listening(text, lang), lang), lang)
    if lang == "ta":  # numbers, units, dates and times as Tamil words, so the Tamil voice reads them
        from kisanvaani import tamil_speech
        spoken = tamil_speech.words(spoken)
    elif lang == "hi":  # the same for Hindi, plus IDs, acronyms and English words in Devanagari
        from kisanvaani import hindi_speech
        spoken = hindi_speech.words(spoken)
    elif lang == "mr":  # and for Marathi, fitted to the letters the Marathi voice has
        from kisanvaani import marathi_speech
        spoken = marathi_speech.words(spoken)
    elif lang == "te":
        from kisanvaani import telugu_speech
        spoken = telugu_speech.words(spoken)
    elif lang == "en":  # acronyms, IDs, times, ordinals; Indian-script words in Latin letters
        from kisanvaani import english_speech
        spoken = english_speech.words(spoken)
    parts = chunks(normalize(spoken), lang)
    if not parts:
        raise TTSError("nothing_to_say", "This answer has no words that can be read out.")
    needed = sorted({v for runs, _ in parts for v, _ in runs})
    if lang != "en" and needed == ["en"]:
        warnings.append("english_voice")  # e.g. a Telugu answer whose template text is still English
    load = 0.0
    voices = {}
    for v in needed:
        voices[v], took = get_voice(v)
        load += took
    start = time.perf_counter()
    pieces = []
    try:
        with _run_lock:
            for runs, pause in parts:
                for i, (v, run) in enumerate(runs):
                    model, tokenizer = voices[v]
                    pieces.append(tighten(_run(model, tokenizer, run)))
                    gap = pause if i == len(runs) - 1 else RUN_PAUSE_S
                    pieces.append(np.zeros(int(gap * SAMPLE_RATE), dtype=np.float32))
    except Exception as e:
        raise TTSError("synthesis_failed", "The answer could not be read out; please read the text.", 503) from e
    audio = np.concatenate(pieces) if pieces else np.zeros(0, dtype=np.float32)
    if not np.any(audio):
        raise TTSError("nothing_to_say", "This answer has no words that can be read out.")
    synth = time.perf_counter() - start
    log.info("TTS %s: %d chars -> %.1f s audio in %.2f s (+%.2f s loading)", lang, len(text),
             len(audio) / SAMPLE_RATE, synth, load)
    data, fmt = encode(audio, s.tts_audio_format, warnings)
    return Speech(data=data, duration_s=len(audio) / SAMPLE_RATE, voices=needed,
                  load_s=load, synth_s=synth, warnings=warnings, format=fmt)
