"""KisanVaani frontend (Streamlit): a farmer app and a staff dashboard on the existing FastAPI backend.

  Sign in       language cards, then role + ID (/login). Phone + OTP is shown as not available yet.
  Farmer app    top bar; Home · Assistant · Market · My Records · Profile (a tab bar on phones, a
                side rail on wide screens), plus the
                service screens: Crop Health, Spraying, Weather, Finance, Schemes, Orders & Supply.
  Staff         field officers and experts get a sidebar dashboard: overview, case queue, case
                details, farmer records (officers), ask, profile.

Screens live in frontend/kv_ui/screens/, shared pieces in kv_ui/components.py, every backend call
in kv_ui/api.py, interface text in kv_ui/i18n.py (six languages), the look in kv_ui/style.css.
The backend decides what each person may see; the app holds no secrets.

Run:  streamlit run frontend/app.py
"""
import sys
from pathlib import Path

import streamlit as st

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))  # so `kv_ui` imports under `streamlit run` and in tests

try:  # local runs read BACKEND_URL / VOICE_LANGUAGES from .env; the container gets them as env vars
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

from kv_ui import api  # noqa: E402
from kv_ui.components import bottom_nav, shell, top_bar  # noqa: E402
from kv_ui.screens import (assistant, crop_health, home, login, market, profile, records, services,  # noqa: E402
                           staff, weather)

st.set_page_config(page_title="KisanVaani", page_icon="🌾", layout="wide", initial_sidebar_state="auto")
st.markdown(f"<style>{(HERE / 'kv_ui' / 'style.css').read_text(encoding='utf-8')}</style>", unsafe_allow_html=True)

if "backend_status" not in st.session_state:
    h = api.health()
    st.session_state["backend_status"] = h.get("status") if isinstance(h, dict) else None
user = st.session_state.get("user")
staff_user = bool(user) and user["role"] in ("field_officer", "expert")
if st.session_state["backend_status"] is None:  # staff see it in their sidebar; others at the top
    (st.sidebar if staff_user else st).error(f"Backend not reachable at {api.BACKEND_URL}. "
                                             "Start it, then refresh this page.")
elif staff_user:
    st.sidebar.caption(f"Backend: {st.session_state['backend_status']}")

if not user:
    shell("login")
    login.render()
    st.stop()

if staff_user:
    shell("staff")
    staff.render()
    st.stop()

FARMER_SCREENS = {
    "home": home.render, "assistant": assistant.render, "market": market.render, "records": records.render,
    "profile": profile.render, "crop_health": crop_health.render, "weather": weather.render,
    "finance": services.finance, "schemes": services.schemes, "supply_chain": services.supply_chain,
    "spraying": services.spraying,
}
shell("farmer")
top_bar(user)
FARMER_SCREENS.get(st.session_state.get("screen", "home"), home.render)()
bottom_nav()
