"""KisanVaani frontend - interim checkpoint (4 Dec 2026).

Language selection + farmer question input. Submitting shows the backend's
document retrieval results with sources. No answers are generated yet.

Run:  streamlit run frontend/app.py
"""
import base64
import hashlib
import os

import requests
import streamlit as st
from dotenv import load_dotenv

load_dotenv()
BACKEND_URL = os.getenv("BACKEND_URL", "http://localhost:8000")
# Languages with voice (speech input and read-aloud answers); Tamil only for now (same setting as the backend).
VOICE_ON = [x.strip() for x in os.getenv("VOICE_LANGUAGES", "ta").split(",") if x.strip()]

LANGUAGES = {
    "English": "en",
    "हिन्दी (Hindi)": "hi",
    "मराठी (Marathi)": "mr",
    "తెలుగు (Telugu)": "te",
    "தமிழ் (Tamil)": "ta",
    "Hinglish (Hindi + English)": "hi-en",
}

st.set_page_config(page_title="KisanVaani", page_icon="🌾", layout="centered")
st.title("🌾 KisanVaani")
st.caption("Interim checkpoint: mandi prices and order status are answered from the tables; "
           "other topics have document search only.")

try:
    # First /health after backend start-up loads ChromaDB, so allow time.
    health = requests.get(f"{BACKEND_URL}/health", timeout=30).json()
    st.sidebar.write("Backend:", health.get("status"))
except requests.RequestException:
    health = None
    st.sidebar.error(f"Backend not reachable at {BACKEND_URL}. Start it, then refresh this page.")

language_label = st.selectbox("Language / भाषा", list(LANGUAGES))
# Stand-in for login (next checkpoint): needed only for "my order" questions.
farmer_id = st.text_input("Farmer ID (for your own orders)", placeholder="e.g. F0001", max_chars=5).strip().upper()
speak = st.checkbox("🔊 Read the answer aloud" + (" (Tamil answers only, for now)" if VOICE_ON == ["ta"] else ""))
type_tab, speak_tab = st.tabs(["⌨️ Type", "🎤 Speak"])
with type_tab:
    with st.form("ask"):
        question = st.text_area("Your question", max_chars=500,
                                placeholder="e.g. इंदौर मंडी में आज सोयाबीन का भाव क्या है?")
        col1, col2 = st.columns(2)
        ask_clicked = col1.form_submit_button("Ask (prices / my orders)")
        search_clicked = col2.form_submit_button("Search documents")


def _post(path: str, payload: dict):
    try:
        # The first call after start-up loads ChromaDB / the embedding model.
        return requests.post(f"{BACKEND_URL}{path}", json=payload, timeout=120)
    except requests.RequestException:
        st.error(f"Backend not reachable at {BACKEND_URL}. Is uvicorn running?")
        st.stop()


def _show_answer(r) -> None:
    if r.ok:
        data = r.json()
        st.success(data["answer"].replace("\n", "  \n"))
        if data["sources"]:
            st.caption("Sources: " + "; ".join(
                ", ".join(f"{k}={v}" for k, v in s.items()) for s in data["sources"]))
        if audio := data.get("audio"):
            st.audio(base64.b64decode(audio["base64"]), format=audio["mime_type"])
            if "english_voice" in audio["warnings"]:
                st.caption("🔊 Read in English: this answer's text is in English.")
            if "audio_truncated" in audio["warnings"]:
                st.caption("🔊 Only the first part of the answer is read out.")
        elif err := data.get("audio_error"):
            st.caption(f"🔇 {err['message']}")
    else:
        st.error(f"Ask failed ({r.status_code}): {r.text[:200]}")


def _ask(payload: dict) -> None:
    if speak and {"hi-en": "hi"}.get(payload["language"], payload["language"]) in VOICE_ON:
        payload["speak"] = True
    _show_answer(_post("/ask", payload))


with type_tab:
    if (ask_clicked or search_clicked) and len(question.strip()) < 2:
        st.warning("Please type a question.")
    elif ask_clicked:
        payload = {"question": question.strip(), "language": LANGUAGES[language_label]}
        if farmer_id:
            payload["farmer_id"] = farmer_id
        _ask(payload)
    elif search_clicked:
        r = _post("/search", {"question": question.strip(), "language": LANGUAGES[language_label], "k": 3})
        if r.ok:
            data = r.json()
            st.info(data["note"])
            for hit in data["results"]:
                with st.expander(f"{hit['title']} — {hit['section']}  (score {hit['score']})"):
                    st.write(hit["text"])
                    st.caption(f"Source: {hit['citation']}")
        else:
            st.error(f"Search failed ({r.status_code}): {r.text[:200]}")


# ---- Ask by voice: record or upload -> transcript to check and correct -> /ask ----------
AUDIO_TYPES = ["wav", "mp3", "m4a", "ogg", "oga", "webm", "flac", "aac", "mp4"]
# Spoken language = the language chosen at the top; Hinglish is heard as Hindi.
VOICE_LANGUAGES = {"en": "en", "hi": "hi", "mr": "mr", "te": "te", "ta": "ta", "hi-en": "hi"}
VOICE_NAMES = {"en": "English", "hi": "Hindi", "mr": "Marathi", "te": "Telugu", "ta": "Tamil"}
WARNINGS = {
    "quiet_audio": "The recording is quiet. Please check the words carefully.",
    "distorted_audio": "The recording is distorted. Please check the words carefully.",
    "low_confidence": "Some words may be wrong. Please read and correct the question.",
    "transcript_truncated": "The recording was long; only the first 500 characters were kept.",
}


def _transcribe(clip, lang: str) -> None:
    name = getattr(clip, "name", None) or "recording.wav"
    try:
        with st.spinner("Converting speech to text…"):
            r = requests.post(f"{BACKEND_URL}/transcribe", files={"audio": (name, clip.getvalue())},
                              data={"language": lang}, timeout=300)  # the first call loads the speech model
    except requests.RequestException:
        st.error(f"Backend not reachable at {BACKEND_URL}. Is uvicorn running?")
        st.stop()
    body = r.json() if r.headers.get("content-type", "").startswith("application/json") else {}
    if r.ok:
        st.session_state["transcript"] = body
        st.session_state["voice_text"] = body["text"]
        # answer in the chosen language (Hinglish stays Hinglish), or in the spoken one if voice is off for it
        st.session_state["voice_lang"] = (language_label if VOICE_LANGUAGES[LANGUAGES[language_label]] == lang
                                          else next(k for k, v in LANGUAGES.items() if v == lang))
    else:
        st.session_state.pop("transcript", None)
        st.error(body.get("message") or f"Speech to text failed ({r.status_code}).")


with speak_tab:
    voice_lang = VOICE_LANGUAGES[LANGUAGES[language_label]]
    if voice_lang not in VOICE_ON:  # voice is switched on for fewer languages (Tamil only for now)
        voice_lang = VOICE_ON[0]
    st.caption(f"Speak in {VOICE_NAMES[voice_lang]}"
               + (" (voice works in Tamil only for now)" if VOICE_ON == ["ta"] else "")
               + ". Press the microphone to start and again to stop.")
    recorded = st.audio_input("Record your question", key="mic")
    with st.expander("Upload a recording instead"):
        uploaded = st.file_uploader("Audio file", type=AUDIO_TYPES)
    clip = recorded or uploaded
    if clip is not None:
        # convert each new recording once, as soon as it is finished
        digest = hashlib.sha1(clip.getvalue()).hexdigest()
        if digest != st.session_state.get("clip_digest"):
            st.session_state["clip_digest"] = digest
            _transcribe(clip, voice_lang)

    if t := st.session_state.get("transcript"):
        st.caption(f"Language: {t['language_name']} (as selected)")
        for c in t.get("corrections", []):
            st.caption(f"Place name corrected: {c['heard']} → {c['corrected']}")
        for w in t["warnings"]:
            st.warning(WARNINGS.get(w, w))
        st.text_area("Check and correct your question before asking", key="voice_text", max_chars=500)
        st.selectbox("Answer language", list(LANGUAGES), key="voice_lang")
        if st.button("Ask this question"):
            text = st.session_state["voice_text"].strip()
            if len(text) < 2:
                st.warning("Please type or record a question.")
            else:
                payload = {"question": text, "language": LANGUAGES[st.session_state["voice_lang"]]}
                if farmer_id:
                    payload["farmer_id"] = farmer_id
                _ask(payload)
