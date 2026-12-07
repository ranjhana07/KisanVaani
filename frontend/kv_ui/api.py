"""Every call the app makes to the backend. The app holds no secrets and reads no database: the
backend decides what each person may see (farmer_id / staff_id are sent with each question).

Each function returns the parsed JSON, or None after showing a friendly error.
Public data (weather, prices) is kept for the session, so moving between screens does not
call the backend again."""
from __future__ import annotations

import os

import requests
import streamlit as st

from kv_ui.i18n import t

BACKEND_URL = os.getenv("BACKEND_URL", "http://localhost:8000")


def voice_on() -> list[str]:
    """Languages with voice (speech input and read-aloud answers), same setting as the backend.
    Read on every page run, as the setting can change without restarting the app."""
    return [x.strip() for x in os.getenv("VOICE_LANGUAGES", "ta").split(",") if x.strip()]


def _down() -> None:
    st.error(t("backend_down"))


def health() -> dict | None:
    try:
        return requests.get(f"{BACKEND_URL}/health", timeout=30).json()  # first call loads ChromaDB
    except requests.RequestException:
        return None


def post(path: str, payload: dict, timeout: int = 120):
    """The raw response (callers read status codes), or None if the backend is unreachable."""
    try:
        return requests.post(f"{BACKEND_URL}{path}", json=payload, timeout=timeout)
    except requests.RequestException:
        _down()
        return None


def get(path: str, params: dict | None = None, timeout: int = 30):
    try:
        return requests.get(f"{BACKEND_URL}{path}", params=params, timeout=timeout)
    except requests.RequestException:
        _down()
        return None


def caller() -> dict:
    """Who is asking. The backend uses it to read only the records this person may see."""
    user = st.session_state.get("user") or {}
    if user.get("role") == "farmer":
        return {"farmer_id": user["id"]}
    if user.get("role") in ("field_officer", "expert"):
        return {"staff_id": user["id"]}
    return {}


def voice_for(lang_code: str) -> str:
    """The speech language for an app language (Hinglish is heard and read as Hindi)."""
    return {"hi-en": "hi"}.get(lang_code, lang_code)


def ask(question: str, lang_code: str, speak: bool = False) -> dict | None:
    """POST /ask. Text and sources always; audio only if asked for and voice is on for the language."""
    payload = {"question": question, "language": lang_code, **caller()}
    if speak and voice_for(lang_code) in voice_on():
        payload["speak"] = True
    with st.spinner(t("thinking")):
        r = post("/ask", payload)
    if r is None:
        return None
    if not r.ok:
        return {"status": "error", "answer": f"{t('kind_error')} ({r.status_code})", "sources": []}
    return r.json()


def photo(data: bytes, name: str, mime: str | None, question: str, lang_code: str) -> dict | None:
    """POST /photo: quality check first; a dark or blurry photo comes back as status "retake"."""
    form = {"question": question, "language": lang_code}
    if (st.session_state.get("user") or {}).get("role") == "farmer":
        form["farmer_id"] = st.session_state["user"]["id"]
    try:
        with st.spinner(t("thinking")):
            r = requests.post(f"{BACKEND_URL}/photo", data=form, timeout=120,
                              files={"photo": (name, data, mime or "image/jpeg")})
    except requests.RequestException:
        _down()
        return None
    if not r.ok:
        return {"status": "error", "answer": f"{t('kind_error')} ({r.status_code})", "sources": []}
    return r.json()


def transcribe(clip_bytes: bytes, name: str, lang_code: str):
    """POST /transcribe -> (ok, body). The first call loads the speech model, so allow time."""
    try:
        with st.spinner(t("converting")):
            r = requests.post(f"{BACKEND_URL}/transcribe", files={"audio": (name, clip_bytes)},
                              data={"language": lang_code}, timeout=300)
    except requests.RequestException:
        _down()
        return False, {}
    body = r.json() if r.headers.get("content-type", "").startswith("application/json") else {}
    return r.ok, body


def login(role: str, user_id: str):
    r = post("/login", {"role": role, "user_id": user_id.strip() or "-"})
    if r is None:
        return None, None
    return (r.json(), None) if r.ok else (None, r.status_code)


def tickets() -> list[dict] | None:
    user = st.session_state.get("user") or {}
    r = get("/tickets", {"role": user.get("role"), "user_id": user.get("id")})
    if r is None or not r.ok:
        return None
    return r.json().get("tickets", [])


def district_farmers() -> list[dict]:
    if "district_farmers" not in st.session_state:
        r = get("/officer/farmers", {"staff_id": st.session_state["user"]["id"]})
        st.session_state["district_farmers"] = r.json().get("farmers", []) if (r is not None and r.ok) else []
    return st.session_state["district_farmers"]


def weather(district: str) -> dict | None:
    """Kept per district for the session (the feed itself is valid for an hour)."""
    cache = st.session_state.setdefault("weather_cache", {})
    if district not in cache:
        r = get("/weather", {"district": district})
        if r is None:
            return None
        cache[district] = r.json() if r.ok else {"error": r.status_code}
    got = cache[district]
    return None if "error" in got else got


def prices() -> dict | None:
    if "prices_cache" not in st.session_state:
        r = get("/market/prices")
        if r is None or not r.ok:
            return None
        st.session_state["prices_cache"] = r.json()
    return st.session_state["prices_cache"]
