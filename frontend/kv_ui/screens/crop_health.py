"""Crop health: crop, symptoms, optional leaf photo (file or camera).

With a photo it goes to POST /photo: a quality check first (a dark or blurry photo gets "retake"),
then the same crop health agent as a typed question. Without a photo it goes to POST /ask. The
diagnosis, its sources, safety warnings and any expert hand-off come from the backend; nothing
is diagnosed here."""
from __future__ import annotations

import streamlit as st

from kv_ui import api
from kv_ui.components import answer_card, back_button, language_picker, page_header, read_aloud_switch, remember
from kv_ui.i18n import lang, t

CROPS = {"cotton": "🌿 Cotton / कपास", "paddy": "🌾 Paddy / धान", "soybean": "🫘 Soybean / सोयाबीन",
         "onion": "🧅 Onion / प्याज़"}
PHOTO_TYPES = ["jpg", "jpeg", "png", "webp"]


def render() -> None:
    back_button()
    page_header(t("crop_title"), t("svc_crop_d"))
    with st.container(key="kvcard_prefs"):
        a, b = st.columns([1, 1], vertical_alignment="bottom")
        with a:
            language_picker()
        with b:
            speak = read_aloud_switch()
    with st.container(key="kvcard_crop"):
        options = list(CROPS) + ["other"]
        crop = st.selectbox(t("crop"), options, format_func=lambda c: CROPS.get(c, t("crop_other")))
        st.caption(t("crop_note"))
        symptoms = st.text_area(t("symptoms"), max_chars=400, placeholder=t("symptoms_ph"), key="crop_symptoms")
        uploaded = st.file_uploader(t("photo"), type=PHOTO_TYPES)
        shot = st.camera_input(t("camera")) if st.toggle(t("use_camera")) else None
        st.caption(t("photo_tip"))
        sent = st.button(t("check_crop"), type="primary", width="stretch")
    if sent:
        picture = shot or uploaded
        if not symptoms.strip() and picture is None:
            st.warning(t("need_symptom"))
        else:
            question = f"{'' if crop == 'other' else crop}: {symptoms.strip()}".strip(": ").strip()
            if picture is not None:
                result = api.photo(picture.getvalue(), getattr(picture, "name", "leaf.jpg"),
                                   getattr(picture, "type", None), question, lang())
            else:
                result = api.ask(question, lang(), speak)
            remember(question or "📷", lang(), result)
            st.session_state["last_crop"] = result
    if result := st.session_state.get("last_crop"):
        answer_card(result, 8001)
