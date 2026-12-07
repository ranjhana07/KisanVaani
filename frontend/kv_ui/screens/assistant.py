"""The assistant: one chat. The conversation, then a single chat box: type and send, or press its
microphone to speak (or attach a recording). A recording is converted to text and shown for
checking and correcting before it is asked; typed text is asked at once. Every answer is a card
with its kind, specialist, sources and audio."""
from __future__ import annotations

import streamlit as st

from kv_ui import api
from kv_ui.components import (AUDIO_TYPES, answer_card, language_picker, page_header, read_aloud_switch, remember,
                              review_card, transcribe_clip, voice_note, voice_ready)
from kv_ui.i18n import lang, t


def render(prefix_picker=None, show_language: bool = True) -> None:
    """prefix_picker: for a field officer, a function that shows the "about which farmer" choice
    and returns the farmer ID to put in front of the question ("F0003: ...").
    show_language: False on the staff dashboard, whose sidebar already has the language picker."""
    page_header(f"💬 {t('nav_assistant')}", t("hero_sub"))
    with st.container(key="kvcard_prefs"):
        a, b = st.columns([1, 1], vertical_alignment="bottom")
        with a:
            lang_code = language_picker() if show_language else lang()
        with b:
            speak = read_aloud_switch()
        who = prefix_picker() if prefix_picker else ""
    prefix = f"{who}: " if who else ""

    conversation = st.container(key="kvchat")  # filled last, so a new answer shows at once
    review = st.container()

    if text := st.session_state.pop("pending_q", None):  # typed on the home screen
        remember(text, lang_code, api.ask(text, lang_code, speak))

    voice = voice_ready()
    with st.container(key="kvcomposer"):
        sent = st.chat_input(t("chat_ph") if voice else t("type_q"), key="chat", max_chars=500,
                             accept_audio=voice, accept_file=voice, file_type=AUDIO_TYPES)
        voice_note()
    if sent:
        clip = getattr(sent, "audio", None) or (sent.files[0] if getattr(sent, "files", None) else None)
        typed = (sent if isinstance(sent, str) else sent.text or "").strip()
        if clip is not None and voice:
            transcribe_clip(clip)  # shown below for checking; not asked yet
        elif len(typed) >= 2:
            remember(typed, lang_code, api.ask(f"{prefix}{typed}" if prefix else typed, lang_code, speak))
        elif typed:
            st.warning(t("please_type"))

    with review:
        review_card(speak, prefix)

    with conversation:
        history = st.session_state.get("history", [])
        if not history:
            st.caption(t("no_conversation"))
        for i, turn in enumerate(history):
            with st.chat_message("user", avatar="👨‍🌾"):
                st.markdown(turn["q"])
            with st.chat_message("assistant", avatar="🌾"):
                answer_card(turn["result"], i)
        if history and st.button(t("clear"), key="clear_chat", type="tertiary"):
            st.session_state["history"] = []
            st.rerun()
