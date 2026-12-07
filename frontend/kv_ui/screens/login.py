"""Sign in: language first (cards, native scripts), then role and ID.

Phone number + OTP is shown as not available: it needs an SMS service this prototype does not have,
and the data pack has no passwords. Sign-in checks the ID and role against the cooperative's
records (/login); it does not prove who the person is, and the screen says so."""
from __future__ import annotations

import streamlit as st

from kv_ui import api
from kv_ui.i18n import NATIVE, lang, t

ROLE_KEYS = {"role_farmer": "farmer", "role_officer": "field_officer", "role_expert": "expert"}


def _pick(code: str) -> None:
    st.session_state["lang"] = code


BADGE = {"en": "EN", "hi": "हि", "hi-en": "Hi", "ta": "த", "te": "తె", "mr": "म"}
ENGLISH = {"en": "English", "hi": "Hindi", "hi-en": "Hindi + English", "ta": "Tamil", "te": "Telugu", "mr": "Marathi"}
FEATURES = [("🌱", "svc_crop"), ("📈", "svc_market"), ("🌦️", "svc_weather"), ("💰", "svc_finance"),
            ("🏛️", "svc_schemes")]


def _brand() -> None:
    items = "".join(f'<li><span class="kv-ico sm">{icon}</span><div><b>{t(key)}</b><span>{t(key + "_d")}</span>'
                    f'</div></li>' for icon, key in FEATURES)
    st.markdown(f'<div class="kv-brand-panel"><div class="kv-brand big"><span class="kv-brand-mark">🌾</span>'
                f'<span>KisanVaani</span></div><div class="kv-brand-tag">{t("tagline")}</div>'
                f'<h1>{t("login_head")}</h1><ul class="kv-feats">{items}</ul></div>', unsafe_allow_html=True)


def render() -> None:
    with st.container(key="kvlogin"):
        brand, form = st.columns([1.05, 1], gap="large")
        with brand:
            _brand()
        with form:
            _form()


def _form() -> None:
    with st.container(key="kvcard_lang"):
        st.markdown(f"**{t('choose_language')}**")
        with st.container(key="kvlanggrid"):  # list rows on phones, a grid on wide screens (style.css)
            for code in NATIVE:
                chosen = lang() == code
                with st.container(key=f"kvlang_{code.replace('-', '_')}{'_on' if chosen else ''}"):
                    st.markdown(f'<div class="kv-lang"><span class="kv-lang-code">{BADGE[code]}</span>'
                                f'<span class="kv-lang-name">{NATIVE[code]}</span>'
                                f'<span class="kv-muted">{ENGLISH[code]}</span>'
                                f'<span class="kv-lang-check">{"✓" if chosen else ""}</span></div>',
                                unsafe_allow_html=True)
                    st.button(NATIVE[code], key=f"lang_{code}", on_click=_pick, args=(code,), width="stretch",
                              type="primary" if chosen else "secondary")

    with st.container(key="kvcard_signin"):
        st.markdown(f"### {t('sign_in')}")
        labels = [t(k) for k in ROLE_KEYS]
        role_label = st.radio(t("i_am"), labels, horizontal=True)
        role = list(ROLE_KEYS.values())[labels.index(role_label)]
        with st.form("login"):
            user_id = st.text_input(t("your_id"), max_chars=5, placeholder=t("id_ph"))
            signed = st.form_submit_button(t("sign_in"), type="primary", width="stretch")
        st.caption(t("demo_ids"))
        st.caption(t("id_note"))
        if signed:
            who, status = api.login(role, user_id)
            if who:
                st.session_state["user"] = who
                # the dashboard opens in the language selected on this page (English unless changed),
                # never switched to the language on the person's record
                st.session_state["lang"] = lang()
                st.session_state["read_aloud_pref"] = role == "farmer" and api.voice_for(
                    st.session_state.get("lang", "en")) in api.voice_on()
                st.session_state["screen"] = "home"
                st.rerun()
            elif status is not None:
                st.error(t("bad_id"))

    with st.expander(t("otp_title")):
        st.caption(t("otp_note"))
        st.text_input(t("phone"), disabled=True, placeholder="+91 ")
        st.button(t("send_otp"), disabled=True)

    if st.button(t("guest"), width="stretch"):
        st.session_state["user"] = {"role": "guest"}
        st.session_state["screen"] = "home"
        st.rerun()
    st.caption(t("guest_note"))
