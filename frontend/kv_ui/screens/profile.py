"""Profile: the signed-in farmer's own details (from /login), the app language, read-aloud, sign out."""
from __future__ import annotations

import streamlit as st

from kv_ui.components import language_picker, page_header, read_aloud_switch
from kv_ui.i18n import NATIVE, t


def sign_out() -> None:
    keep = {"lang": st.session_state.get("lang", "en")}  # the language stays chosen on this device
    for k in list(st.session_state):
        del st.session_state[k]
    st.session_state.update(keep)


def render() -> None:
    page_header(t("profile_title"))
    user = st.session_state.get("user") or {}
    with st.container(key="kvcard_me"):
        if user.get("role") == "farmer":
            rows = [(t("farmer_id"), user.get("id")), (t("phone_no"), user.get("phone")),
                    (t("village"), user.get("village")), (t("district"), f"{user.get('district')}, {user.get('state')}"),
                    (t("crops"), ", ".join(c.title() for c in user.get("crops") or [])),
                    (t("pref_lang"), NATIVE.get(user.get("language"), user.get("language")))]
            initial = (user.get("name") or "?")[:1].upper()
            st.markdown(f'<div class="kv-me"><span class="kv-avatar">{initial}</span><div><div class="kv-tile-t">'
                        f'{user.get("name")}</div><div class="kv-muted">{t("role_farmer")}</div></div></div>'
                        f'<dl class="kv-dl">{"".join(f"<div><dt>{k}</dt><dd>{v}</dd></div>" for k, v in rows if v)}</dl>',
                        unsafe_allow_html=True)
        elif user.get("role") == "guest":
            st.markdown(f"**{t('guest')}**")
            st.caption(t("guest_note"))
        else:
            st.markdown(f"**{user.get('name')}** · {user.get('id')}")
    with st.container(key="kvcard_settings"):
        st.markdown(f"**{t('app_lang')}**")
        language_picker()
        read_aloud_switch()
    st.button(t("sign_out"), on_click=sign_out, type="primary", width="stretch")
