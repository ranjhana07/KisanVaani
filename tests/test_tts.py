"""Text to speech (kisanvaani/tts.py and /ask with "speak": true).

The MMS voices are always fakes: no model is loaded and nothing is downloaded. Text preparation,
the synthesis loop and WAV writing are real.
"""
import base64
import io
import wave
from types import SimpleNamespace

import numpy as np
import pytest
import torch
from fastapi.testclient import TestClient

from backend.main import app
from kisanvaani import tts
from kisanvaani.config import get_settings

client = TestClient(app)
PRICE_Q = {"question": "What is the price of soybean in Indore mandi today?", "language": "en"}


class FakeTokenizer:
    def __call__(self, text, return_tensors=None):
        n = len(text.split())
        return {"input_ids": torch.ones((1, n), dtype=torch.long)}


class FakeVoice:
    def __init__(self, lang, calls, fail=False):
        self.lang, self.calls, self.fail = lang, calls, fail

    def __call__(self, input_ids):
        if self.fail:
            raise RuntimeError("synthesis crashed")
        self.calls.append((self.lang, input_ids.shape[-1]))
        return SimpleNamespace(waveform=torch.full((1, 1600 * input_ids.shape[-1]), 0.1))


@pytest.fixture
def voices(monkeypatch):
    """Installs fake voices; returns a namespace with .loads (languages loaded) and .runs."""
    state = SimpleNamespace(loads=[], runs=[], fail=False)

    def load(lang):
        state.loads.append(lang)
        return FakeVoice(lang, state.runs, state.fail), FakeTokenizer()
    tts.reset()
    monkeypatch.setattr(tts, "_load_voice", load)
    yield state
    tts.reset()


def _wav_info(data: bytes):
    with wave.open(io.BytesIO(data)) as w:
        return w.getnchannels(), w.getsampwidth(), w.getframerate(), w.getnframes()


def _probe(data: bytes):
    """(container format, sample rate, channels, seconds) of encoded audio, read with PyAV."""
    import av
    with av.open(io.BytesIO(data)) as c:
        st = c.streams.audio[0]
        frames = sum(f.samples for f in c.decode(st))
        return c.format.name, st.rate, st.channels, frames / st.rate


# ---- text preparation --------------------------------------------------------------------

@pytest.mark.parametrize("text,spoken", [
    ("Rs 4,850 per quintal", "rupees four thousand eight hundred fifty per quintal"),
    ("₹1,25,000", "rupees one lakh twenty five thousand"),
    ("rain 85%", "rain eighty five percent"),
    ("wind 14 km/h", "wind fourteen kilometres per hour"),
    ("on 2026-12-02", "on two December two thousand twenty six"),
    ("rate 7.5%", "rate seven point five percent"),
    ("Order O00012", "Order O zero zero zero one two"),
    ("250 ml per acre", "two hundred fifty millilitres per acre"),
    ("feed of 2026-12-01T21:00:00+05:30", "feed of one December two thousand twenty six twenty one hundred"),
])
def test_numbers_units_and_ids_become_words(text, spoken):
    assert tts.normalize(text) == spoken


def test_citation_tags_markdown_and_links_are_not_read():
    t = tts.normalize("- **Wear gloves** [S1] see https://example.org/x")
    assert t == "Wear gloves see"


def test_hindi_answer_splits_into_hindi_and_english_runs():
    runs = tts.segments(tts.normalize("सोयाबीन का भाव ₹4,850 है। Tebucarb 25 EC"), "hi")
    assert runs == [[("hi", "सोयाबीन का भाव"), ("en", "rupees four thousand eight hundred fifty"), ("hi", "है।")],
                    [("en", "Tebucarb twenty five EC")]]


def test_vowel_signs_are_kept():
    assert tts.segments("நாளை மழை", "ta") == [[("ta", "நாளை மழை")]]
    assert tts.segments("రేపు వర్షం", "te") == [[("te", "రేపు వర్షం")]]


# ---- synthesis ----------------------------------------------------------------------------

@pytest.mark.parametrize("lang,text,voice", [
    ("en", "Spraying is not advised tomorrow.", "en"), ("hi", "कल बारिश की संभावना है", "hi"),
    ("mr", "उद्या पावसाची शक्यता आहे", "mr"), ("te", "రేపు వర్షం అవకాశం ఉంది", "te"),
    ("ta", "நாளை மழை வாய்ப்பு உள்ளது", "ta"), ("hi-en", "कल बारिश की संभावना है", "hi")])
def test_each_language_gets_its_voice_and_valid_mp3(voices, lang, text, voice):
    sp = tts.synthesize(text, lang)
    assert sp.voices == [voice] and voices.loads == [voice]
    fmt, rate, channels, seconds = _probe(sp.data)
    assert (fmt, rate, channels, sp.format, sp.mime_type) == ("mp3", 16000, 1, "mp3", "audio/mpeg")
    assert seconds == pytest.approx(sp.duration_s, abs=0.1)


def test_wav_output_setting(voices, monkeypatch):
    monkeypatch.setattr(get_settings(), "tts_audio_format", "wav")
    sp = tts.synthesize("Hello farmer", "en")
    channels, width, rate, frames = _wav_info(sp.data)
    assert (channels, width, rate, sp.mime_type) == (1, 2, 16000, "audio/wav")
    assert sp.duration_s == pytest.approx(frames / 16000)


def test_mp3_failure_falls_back_to_wav(voices, monkeypatch):
    monkeypatch.setattr(tts, "_mp3_bytes", lambda *a: (_ for _ in ()).throw(RuntimeError("no encoder")))
    sp = tts.synthesize("Hello farmer", "en")
    assert sp.format == "wav" and "wav_fallback" in sp.warnings and _wav_info(sp.data)[2] == 16000


@pytest.mark.parametrize("lang", ["hi", "mr", "te", "ta"])
def test_english_text_in_an_indian_language_answer_is_read_by_that_language_voice(voices, lang):
    sp = tts.synthesize("Order O00012 is dispatched.", lang)  # spelled into the answer's script (*_speech.py)
    assert sp.voices == [lang] and "english_voice" not in sp.warnings


@pytest.mark.parametrize("lang", ["fr", "", "xx"])
def test_unsupported_language(voices, lang):
    with pytest.raises(tts.TTSError) as e:
        tts.synthesize("hello", lang)
    assert e.value.code == "unsupported_language" and voices.loads == []


@pytest.mark.parametrize("text,code", [("", "empty_text"), ("   \n ", "empty_text"), ("— … ?!", "nothing_to_say")])
def test_empty_or_unspeakable_text(voices, text, code):
    with pytest.raises(tts.TTSError) as e:
        tts.synthesize(text, "en")
    assert e.value.code == code


def test_long_answer_is_cut_with_a_warning(voices, monkeypatch):
    monkeypatch.setattr(get_settings(), "tts_max_chars", 60)
    sp = tts.synthesize("First sentence is here. " * 10, "en")
    assert "audio_truncated" in sp.warnings and sum(n for _, n in voices.runs) < 40


def test_synthesis_failure(voices):
    voices.fail = True
    with pytest.raises(tts.TTSError) as e:
        tts.synthesize("Hello farmer", "en")
    assert e.value.code == "synthesis_failed" and e.value.http_status == 503


# ---- model loading ------------------------------------------------------------------------

def test_each_voice_is_loaded_once_and_reused(voices):
    first = tts.synthesize("Hello farmer", "en")
    second = tts.synthesize("Hello again", "en")
    tts.synthesize("कल बारिश", "hi")
    assert voices.loads == ["en", "hi"]
    assert first.load_s >= 0 and second.load_s == 0.0 and set(tts.load_seconds) == {"en", "hi"}


def test_load_failure_is_unavailable(monkeypatch):
    tts.reset()
    monkeypatch.setattr(tts, "_load_voice", lambda lang: (_ for _ in ()).throw(OSError("not in cache")))
    with pytest.raises(tts.TTSError) as e:
        tts.synthesize("Hello", "en")
    assert e.value.code == "tts_unavailable" and e.value.http_status == 503 and tts._voices == {}


def test_voices_load_from_the_local_cache_only(monkeypatch):
    seen = []

    class Recorder:
        @classmethod
        def from_pretrained(cls, name, **kw):
            seen.append((name, kw))
            return SimpleNamespace(eval=lambda: None)
    monkeypatch.setattr(tts, "_classes", lambda: (Recorder, Recorder))
    tts._load_voice("ta")
    assert seen == [("facebook/mms-tts-tam", {"local_files_only": True})] * 2


# ---- API: /ask with speak -----------------------------------------------------------------

def test_ask_without_speak_is_unchanged(voices):
    body = client.post("/ask", json=PRICE_Q).json()
    assert "audio" not in body and "audio_error" not in body and voices.loads == []


def test_ask_with_speak_keeps_text_and_sources(voices):
    plain = client.post("/ask", json=PRICE_Q).json()
    body = client.post("/ask", json={**PRICE_Q, "speak": True}).json()
    assert body["answer"] == plain["answer"] and body["sources"] == plain["sources"] and body["sources"]
    audio = body["audio"]
    assert audio["format"] == "mp3" and audio["mime_type"] == "audio/mpeg" and audio["sample_rate"] == 16000
    assert _probe(base64.b64decode(audio["base64"]))[:2] == ("mp3", 16000) and body["audio_error"] is None
    assert audio["synth_s"] >= 0 and audio["load_s"] >= 0 and audio["voices"] == ["en"]


def test_only_the_answer_text_is_spoken(voices, monkeypatch):
    said = []
    real = tts.synthesize
    monkeypatch.setattr(tts, "synthesize", lambda text, lang: said.append(text) or real(text, lang))
    body = client.post("/ask", json={**PRICE_Q, "speak": True}).json()
    assert said == [body["answer"]]


def test_tts_failure_never_fails_the_answer(voices):
    voices.fail = True
    body = client.post("/ask", json={**PRICE_Q, "speak": True}).json()
    assert body["status"] == "ok" and body["answer"] and body["sources"]
    assert body["audio"] is None and body["audio_error"]["code"] == "synthesis_failed"


def test_error_answers_are_not_spoken(voices, monkeypatch):
    from kisanvaani import orchestrator
    monkeypatch.setattr(orchestrator, "ask", lambda *a, **kw: {"agent": None, "answer": "Something went wrong.",
                                                          "sources": [], "status": "error", "error": "KeyError"})
    body = client.post("/ask", json={**PRICE_Q, "speak": True}).json()
    assert body["audio"] is None and body["audio_error"]["code"] == "not_spoken" and voices.loads == []


# ---- place names are said by the answer's own voice ---------------------------------------

TA_DISTRICTS = ("எந்த மாவட்டத்தின் வானிலை வேண்டும்? இந்த மாவட்டங்களுக்கு முன்னறிவிப்பு உள்ளது: "
                "Indore, Ujjain, Nashik, Jalgaon, Warangal, Nalgonda, Thanjavur, Erode.")


def test_latin_place_names_in_a_tamil_answer_use_the_tamil_voice(voices):
    runs = [r for sentence in tts.segments(tts.normalize(tts.speak_names(TA_DISTRICTS, "ta")), "ta") for r in sentence]
    assert {v for v, _ in runs} == {"ta"}
    sp = tts.synthesize(TA_DISTRICTS, "ta")
    assert sp.voices == ["ta"] and "english_voice" not in sp.warnings


@pytest.mark.parametrize("lang,name,native", [
    ("ta", "Thanjavur", "தஞ்சாவூர்"), ("ta", "Erode", "ஈரோடு"),          # Tamil spellings in vocab.py
    ("te", "Warangal", "వరంగల్"), ("te", "Nalgonda", "నల్గొండ"),         # Telugu spellings in vocab.py
    ("hi", "Nashik", "नासिक"), ("mr", "Nashik", "नाशिक"),                # Hindi / Marathi spellings in vocab.py
    ("ta", "Warangal", "வாரங்கல்"), ("ta", "Ujjain", "உஜ்ஜைன்"), ("ta", "Indore", "இந்தூர்"),
    ("ta", "Jalgaon", "ஜல்காவ்"), ("te", "Indore", "ఇండోర్"), ("ta", "Tamil Nadu", "தமிழ்நாடு"),
    ("te", "Telangana", "తెలంగాణ"), ("hi", "Maharashtra", "महाराष्ट्र")])
def test_native_spellings(lang, name, native):
    assert tts.native_names(lang)[name.lower()] == native


def test_names_only_replaced_as_whole_words_and_not_for_english():
    assert tts.speak_names("Erode and Eroded", "ta") == "ஈரோடு and Eroded"
    assert tts.speak_names("Indore mandi", "en") == "Indore mandi"


def test_crop_names_are_not_converted():
    assert "wheat" not in tts.native_names("ta") and tts.speak_names("wheat", "ta") == "wheat"


WEATHER_TA = ("Nashik வானிலை முன்னறிவிப்பு (2026-12-01T21:00:00+05:30, mock_weather_api (synthetic)):\n"
              "2026-12-02: மழை வாய்ப்பு 80%.\n2026-12-02 அன்று தெளிக்க வேண்டாம்.")


def test_spoken_copy_drops_forecast_time_and_feed_name():
    spoken = tts.for_listening(WEATHER_TA, "ta")
    assert "2026" not in spoken and "mock_weather_api" not in spoken and "synthetic" not in spoken
    assert spoken == "Nashik வானிலை முன்னறிவிப்பு:\nநாளை: மழை வாய்ப்பு 80%.\nநாளை தெளிக்க வேண்டாம்."


@pytest.mark.parametrize("lang,day,word", [("ta", "2026-12-01", "இன்று"), ("ta", "2026-12-03", "நாளை மறுநாள்"),
                                           ("hi", "2026-12-02", "कल"), ("en", "2026-12-02", "tomorrow")])
def test_dates_next_to_now_are_said_as_day_words(lang, day, word):
    assert tts.for_listening(f"{day}: rain", lang) == f"{word}: rain"


def test_other_dates_and_plain_brackets_are_kept():
    assert tts.for_listening("2026-12-09 (rule: 50%)", "ta") == "2026-12-09 (rule: 50%)"


# ---- chunking and gaps (5 Dec: "they leave gaps") -----------------------------------------------

def test_chunks_split_at_commas_with_a_short_pause_and_sentences_with_a_longer_one():
    text = "நாசிக் வானிலை முன்னறிவிப்பு:\nநாளை: மழை வாய்ப்பு எண்பது சதவீதம், மழை பதினான்கு மில்லிமீட்டர். நாளை தெளிக்க வேண்டாம்"
    parts = [(" ".join(r for _, r in runs), pause) for runs, pause in tts.chunks(text, "ta")]
    assert parts == [("நாசிக் வானிலை முன்னறிவிப்பு", tts.SENTENCE_PAUSE_S),
                     ("நாளை", tts.CLAUSE_PAUSE_S),   # a pause after every colon and comma, short clauses too
                     ("மழை வாய்ப்பு எண்பது சதவீதம்", tts.CLAUSE_PAUSE_S),
                     ("மழை பதினான்கு மில்லிமீட்டர்", tts.SENTENCE_PAUSE_S),
                     ("நாளை தெளிக்க வேண்டாம்", tts.SENTENCE_PAUSE_S)]


def test_chunks_split_at_brackets_and_every_mark_and_drop_empty_ones():
    parts = [" ".join(r for _, r in runs) for runs, _ in tts.chunks("Do not spray today (rule: fifty percent or more), , wait.", "en")]
    assert parts == ["Do not spray today", "rule", "fifty percent or more", "wait"]  # short clauses get their pause too


def test_a_stray_letter_is_joined_to_the_next_clause():
    parts = [" ".join(r for _, r in runs) for runs, _ in tts.chunks("a, then spray today.", "en")]
    assert parts == ["a then spray today"]


def test_tighten_trims_edge_silence_and_shortens_inner_silence():
    sr = tts.SAMPLE_RATE
    tone = (0.5 * np.sin(2 * np.pi * 220 * np.arange(sr // 2) / sr)).astype(np.float32)  # 0.5 s
    quiet = lambda s: np.zeros(int(s * sr), np.float32)
    out = tts.tighten(np.concatenate([quiet(0.4), tone, quiet(0.6), tone, quiet(0.3)]))
    expected = 2 * tts.EDGE_KEEP_S + 1.0 + tts.INNER_SILENCE_MAX_S
    assert abs(len(out) / sr - expected) < 0.03
    assert np.abs(out[: int(tts.EDGE_KEEP_S * sr / 2)]).max() < 0.05  # starts in (kept) silence, not mid-word


def test_tighten_leaves_short_silences_and_handles_empty_or_silent_audio():
    sr = tts.SAMPLE_RATE
    tone = (0.5 * np.sin(2 * np.pi * 220 * np.arange(sr // 2) / sr)).astype(np.float32)
    short = np.concatenate([tone, np.zeros(int(0.1 * sr), np.float32), tone])
    assert abs(len(tts.tighten(short)) - len(short)) < 0.03 * sr
    assert len(tts.tighten(np.zeros(0, np.float32))) == 0 and len(tts.tighten(np.zeros(sr, np.float32))) == 0


def test_a_comma_after_a_number_is_kept_and_paused_at():
    """7 Dec: "free of 5000, rent Rs 125" was read "five thousand rent" with no pause."""
    spoken = tts.normalize("free of 5000, rent Rs 125, for onion, min 10 quintals")
    assert "five thousand ," in spoken and tts.normalize("price 4,850 now") == "price four thousand eight hundred fifty now"
    parts = [" ".join(r for _, r in runs) for runs, _ in tts.chunks(spoken, "en")]
    assert parts == ["free of five thousand", "rent rupees one hundred twenty five", "for onion", "min ten quintal"]
