"""KisanVaani frontend - interim checkpoint (4 Dec 2026).

Language selection + farmer question input. Submitting shows the backend's
document retrieval results with sources. No answers are generated yet.

Run:  streamlit run frontend/app.py
"""
import os

import requests
import streamlit as st
from dotenv import load_dotenv

load_dotenv()
BACKEND_URL = os.getenv("BACKEND_URL", "http://localhost:8000")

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


if (ask_clicked or search_clicked) and len(question.strip()) < 2:
    st.warning("Please type a question.")
elif ask_clicked:
    payload = {"question": question.strip(), "language": LANGUAGES[language_label]}
    if farmer_id:
        payload["farmer_id"] = farmer_id
    r = _post("/ask", payload)
    if r.ok:
        data = r.json()
        st.success(data["answer"].replace("\n", "  \n"))
        if data["sources"]:
            st.caption("Sources: " + "; ".join(
                ", ".join(f"{k}={v}" for k, v in s.items()) for s in data["sources"]))
    else:
        st.error(f"Ask failed ({r.status_code}): {r.text[:200]}")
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
