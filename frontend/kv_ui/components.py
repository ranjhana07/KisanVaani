"""Pieces shared by the screens: answer card (with sources and audio), voice input with transcript
review, language picker, read-aloud switch, navigation, service cards and quick questions."""
from __future__ import annotations

import base64
import hashlib

import streamlit as st

from kv_ui import api
from kv_ui.i18n import LABEL, LANGUAGES, VOICE_NAMES, lang, t

# ---- Sources: one line per topic under the answer; open it for the details ----------------------
TABLE_TOPICS = {
    "mandi_prices": "Mandi prices", "msp_procurement": "MSP and procurement", "orders": "Your orders",
    "depot_inventory": "Depot stock", "cold_storage": "Cold storage: space and rent", "loans": "Your loans",
    "ledger": "Your account (ledger)", "insurance_claims": "Your insurance claims",
    "farmers": "Your farmer profile", "subsidy_applications": "Your subsidy applications",
    "dose_limits": "Approved doses", "chemicals": "Chemical status (banned / restricted)",
}
FIELD_NAMES = {"document": "file", "doc_id": "document id", "feed_date": "feed date", "fetched_at": "fetched at",
               "age_days": "age (days)", "farmer_id": "farmer"}
_HIDDEN = {"title", "table", "feed", "current"}  # already in the topic line


def _file_title(path: str) -> str:
    """'knowledge/crops/onion_storage_guide_mr.pdf' -> 'Onion storage guide' (for sources without a title)."""
    stem = path.rsplit("/", 1)[-1].rsplit(".", 1)[0]
    words = [w for w in stem.split("_") if w not in {"en", "hi", "mr", "te", "ta", "scanned"}]
    return " ".join(words).capitalize() or path


def source_topic(s: dict) -> str:
    """The topic a source is about, in a few words: what is shown before the source is opened."""
    if "document" in s:
        topic = f"📄 {s.get('title') or _file_title(s['document'])}"
        topic += f" · {s['section']}" if s.get("section") else ""
        return topic + (" (older version, replaced)" if s.get("current") is False else "")
    if "table" in s:
        return f"📊 {TABLE_TOPICS.get(s['table'], s['table'].replace('_', ' ').capitalize())}"
    if "feed" in s:
        if "/weather/" in s["feed"]:
            return f"🌦️ Weather forecast · {_file_title(s['feed']).title()}"
        return "📡 Latest price feed"
    return "🔗 Source"


def source_details(s: dict) -> str:
    return " · ".join(f"{FIELD_NAMES.get(k, k.replace('_', ' '))}: {v}" for k, v in s.items() if k not in _HIDDEN)


def show_sources(sources: list[dict]) -> None:
    topics: dict[str, list[dict]] = {}
    for s in sources:  # sources about one topic (e.g. three cold stores) share one line
        topics.setdefault(source_topic(s), []).append(s)
    st.markdown(f"**{t('sources')}**")
    for topic, items in topics.items():
        with st.expander(topic):
            for s in items:
                st.markdown(f"- {source_details(s)}" if source_details(s) else f"- {s.get('table') or s.get('feed')}")
            if "feed" in items[0]:
                st.caption(f"Feed: {items[0]['feed']}")
            elif "table" in items[0]:
                st.caption(f"Table: {items[0]['table']}")


# ---- Answer card ---------------------------------------------------------------------------------
KIND = {"ok": "ok", "blocked": "safety", "escalated": "escalated", "retake": "retake", "error": "error",
        "crash": "error"}  # anything else (needs_info, refused, unsupported) -> "missing"
SPECIALIST = {"crop_health": "svc_crop", "inputs_spraying": "svc_spray", "safety": "svc_spray",
              "weather": "svc_weather", "market": "svc_market", "sell_or_store": "svc_market",
              "finance": "svc_finance", "schemes": "svc_schemes", "supply_chain": "svc_orders",
              "supply_chain.orders": "svc_orders", "orders": "svc_orders"}
ROLE_WORDS = {"expert": "role_expert", "field_officer": "role_officer"}


def kind_of(result: dict) -> str:
    return KIND.get(result.get("status") or "ok", "missing")


def answer_card(result: dict, n: int) -> None:
    """One answer: what kind it is, which specialist, the text, an escalation note, sources, audio.
    Internal reasoning (intent, prompts) is never shown."""
    kind = kind_of(result)
    with st.container(key=f"ans_{kind}_{n}"):
        badge = f'<span class="kv-badge{" bad" if kind in ("safety", "error") else " warn" if kind in ("escalated", "retake", "missing") else ""}">{t("kind_" + kind)}</span>'
        if spec := SPECIALIST.get(result.get("agent") or ""):
            badge += f'<span class="kv-badge">{t(spec)}</span>'
        st.markdown(badge, unsafe_allow_html=True)
        st.markdown((result.get("answer") or "").replace("\n", "  \n"))
        esc = result.get("escalation") or {}
        if kind == "escalated" and esc.get("ticket_id"):
            who = t(ROLE_WORDS.get(esc.get("assigned_role") or "", "role_expert"))
            st.caption(t("ticket", id=esc["ticket_id"], role=who))
        if result.get("sources"):
            show_sources(result["sources"])
        if audio := result.get("audio"):
            st.audio(base64.b64decode(audio["base64"]), format=audio["mime_type"])
            if "english_voice" in audio.get("warnings", []):
                st.caption(t("audio_en"))
            if "audio_truncated" in audio.get("warnings", []):
                st.caption(t("audio_cut"))
        elif err := result.get("audio_error"):
            st.caption(f"🔇 {err['message']}")


def remember(question: str, lang_code: str, result: dict | None) -> None:
    """Keep the question and answer in this session's conversation (also shown in My Records)."""
    if result is not None:
        st.session_state.setdefault("history", []).append({"q": question, "lang": lang_code, "result": result})


# ---- Language and read-aloud ---------------------------------------------------------------------

def _set_lang() -> None:
    st.session_state["lang"] = LANGUAGES[st.session_state["lang_label"]]


def language_picker() -> str:
    """The app language: labels, answers and voice all follow it. Kept across screens."""
    st.session_state["lang_label"] = LABEL[lang()]
    st.selectbox(t("language"), list(LANGUAGES), key="lang_label", on_change=_set_lang)
    return lang()


def read_aloud_switch() -> bool:
    label = t("read_aloud") + (t("read_aloud_ta") if api.voice_on() == ["ta"] else "")
    st.session_state["read_aloud"] = st.session_state.get("read_aloud_pref", False)
    on = st.checkbox(label, key="read_aloud",
                     on_change=lambda: st.session_state.update(read_aloud_pref=st.session_state["read_aloud"]))
    return on


# ---- Voice: the chat box's microphone (or an attached recording) -> transcript to check -> /ask ----
AUDIO_TYPES = ["wav", "mp3", "m4a", "ogg", "oga", "webm", "flac", "aac", "mp4"]
WARNING_KEYS = {"quiet_audio": "w_quiet", "distorted_audio": "w_distorted", "low_confidence": "w_low",
                "transcript_truncated": "w_long"}


def voice_ready() -> bool:
    """Voice works only in the chosen language, and only if it is switched on for it: English speech
    sent to the Tamil model comes back as Tamil words, so there is never a silent switch."""
    return api.voice_for(lang()) in api.voice_on()


def voice_note() -> None:
    voice_lang = api.voice_for(lang())
    if voice_ready():
        st.caption(t("speak_in", lang=VOICE_NAMES[voice_lang]) + (t("ta_only") if api.voice_on() == ["ta"] else ""))
    else:
        st.info(t("voice_off", lang=VOICE_NAMES[voice_lang],
                  voice=", ".join(VOICE_NAMES[v] for v in api.voice_on() if v in VOICE_NAMES)))


def transcribe_clip(clip) -> None:
    """Convert a recording (the chat box's microphone, or an attached file) to text, once; the text
    is then shown for checking. Nothing is asked here."""
    voice_lang = api.voice_for(lang())
    digest = hashlib.sha1(clip.getvalue()).hexdigest()
    if digest == st.session_state.get("clip_digest"):
        return
    st.session_state["clip_digest"] = digest
    name = getattr(clip, "name", None) or "recording.wav"
    ok, body = api.transcribe(clip.getvalue(), name, voice_lang)
    if ok:
        st.session_state["transcript"] = body
        st.session_state["voice_text"] = body["text"]
        # answer in the chosen language (Hinglish stays Hinglish)
        st.session_state["voice_lang"] = LABEL[lang()] if api.voice_for(lang()) == voice_lang else LABEL[voice_lang]
    else:
        st.session_state.pop("transcript", None)
        st.session_state["stt_error"] = body.get("message") or t("stt_failed")


def review_card(speak: bool, prefix: str = "") -> None:
    """Never sends an unconfirmed transcript: the farmer reads, corrects, then presses Ask."""
    if err := st.session_state.pop("stt_error", None):
        st.error(err)
    tr = st.session_state.get("transcript")
    if not tr:
        return
    with st.container(key="kvcard_review"):
        st.markdown(f"**🎤 {t('check_q')}**")
        st.caption(t("heard_as", lang=tr.get("language_name") or VOICE_NAMES.get(tr.get("language"), "")))
        for c in tr.get("corrections", []):
            st.caption(t("place_fixed", heard=c["heard"], fixed=c["corrected"]))
        for w in tr.get("warnings", []):
            st.warning(t(WARNING_KEYS[w]) if w in WARNING_KEYS else w)
        st.text_area(t("check_q"), key="voice_text", max_chars=500, label_visibility="collapsed")
        st.selectbox(t("answer_lang"), list(LANGUAGES), key="voice_lang")
        if st.button(t("ask_this"), type="primary"):
            text = st.session_state["voice_text"].strip()
            if len(text) < 2:
                st.warning(t("please_type"))
            else:
                code = LANGUAGES[st.session_state["voice_lang"]]
                remember(text, code, api.ask(f"{prefix}{text}" if prefix else text, code, speak))
                st.session_state.pop("transcript", None)  # asked: the card closes
                st.rerun()


def text_input(speak: bool, prefix: str = "") -> dict | None:
    """The typed question: a form, so nothing is sent until Ask is pressed. Returns the answer."""
    with st.form("ask", clear_on_submit=True):
        question = st.text_area(t("your_question"), max_chars=500, placeholder=t("type_q"))
        sent = st.form_submit_button(t("ask"), type="primary")
    if sent and len(question.strip()) < 2:
        st.warning(t("please_type"))
    elif sent:
        text = question.strip()
        result = api.ask(f"{prefix}{text}" if prefix else text, lang(), speak)
        remember(text, lang(), result)
        return result
    return None


# ---- App shell: top bar, navigation, page headers, tiles ------------------------------------------

def shell(kind: str) -> None:
    """An invisible marker the stylesheet keys on (.stApp:has(.kv-shell-farmer) ...): which shell
    to draw (farmer app, sign-in page, staff dashboard) and which Streamlit chrome to hide."""
    st.markdown(f'<div class="kv-marker kv-shell-{kind}"></div>', unsafe_allow_html=True)


def go(screen: str) -> None:
    st.session_state["screen"] = screen


def top_bar(user: dict) -> None:
    """The app bar on every farmer screen: logo, questions with an expert (bell), profile."""
    with st.container(key="kvtopbar"):
        logo, bell, me = st.columns([8, 1, 1], vertical_alignment="center")
        place = user.get("district") or ""
        logo.markdown(f'<div class="kv-brand"><span class="kv-brand-mark">🌾</span><span>KisanVaani</span>'
                      f'{f"<span class=kv-brand-place>📍 {place}</span>" if place else ""}</div>',
                      unsafe_allow_html=True)
        waiting = 0
        if user.get("role") == "farmer":
            if "ticket_count" not in st.session_state:
                st.session_state["ticket_count"] = len(api.tickets() or [])
            waiting = st.session_state["ticket_count"]
        bell.button(f"🔔{waiting or ''}", key="bell", on_click=go, args=("records",), help=t("bell", n=waiting))
        me.button("👤", key="me", on_click=go, args=("profile",), help=t("nav_profile"))


FARMER_NAV = [("home", "🏠", "nav_home"), ("assistant", "💬", "nav_assistant"), ("market", "📈", "nav_market"),
              ("records", "📋", "nav_records"), ("profile", "👤", "nav_profile")]


def bottom_nav() -> None:
    """Tab bar fixed at the bottom on phones; a side rail on wide screens (see style.css)."""
    current = st.session_state.get("screen", "home")
    with st.container(key="kvnav"):
        cols = st.columns(len(FARMER_NAV))
        for col, (screen, icon, key) in zip(cols, FARMER_NAV):
            col.button(f"{icon}\n{t(key)}", key=f"nav_{screen}", on_click=go, args=(screen,),
                       type="primary" if current == screen else "secondary", width="stretch")


def back_button() -> None:
    st.button(t("back"), key="back_home", on_click=go, args=("home",), type="tertiary")


def page_header(title: str, sub: str = "") -> None:
    st.markdown(f'<div class="kv-page"><h1>{title}</h1>{f"<p>{sub}</p>" if sub else ""}</div>',
                unsafe_allow_html=True)


TILE_COLOURS = {"svc_crop": "#E8F5E9", "svc_spray": "#FDEBD3", "svc_weather": "#E3F2FD", "svc_market": "#FFF6D9",
                "svc_finance": "#EDE7F6", "svc_schemes": "#E0F2F1", "svc_orders": "#FCE4EC"}


def service_card(n: int, icon: str, key: str, target: str) -> None:
    """A tile: icon, name and what it covers. The whole tile is the button (an invisible button
    laid over it keeps it one tap target, readable by screen readers)."""
    with st.container(key=f"kvsvc_{n}"):
        st.markdown(f'<div class="kv-tile"><span class="kv-ico" style="background:{TILE_COLOURS.get(key, "#E8F5E9")}">'
                    f'{icon}</span><div class="kv-tile-t">{t(key)}</div><div class="kv-tile-d">{t(key + "_d")}</div>'
                    f'</div>', unsafe_allow_html=True)
        st.button(f"{icon}  **{t(key)}**  \n{t(key + '_d')}", key=f"svc_{key}", on_click=go, args=(target,),
                  width="stretch")


def sky(day: dict) -> str:
    """An icon for the feed's own rain chance (no other inference)."""
    rain = day.get("rain_probability_pct") or 0
    return "🌧️" if rain >= 50 else "🌦️" if rain >= 20 else "☀️"


def quick_questions(screen: str, items: list[tuple[str, str]], speak: bool = False) -> None:
    """Ready-made questions: the label is in the farmer's language; the question sent is the
    English one, answered in the farmer's language by the same agents as a typed question."""
    for i, (label_key, question) in enumerate(items):
        if st.button(t(label_key), key=f"q_{screen}_{i}", width="stretch"):
            result = api.ask(question, lang(), speak)
            remember(t(label_key), lang(), result)
            st.session_state[f"last_{screen}"] = result
    if result := st.session_state.get(f"last_{screen}"):
        answer_card(result, 9000 + sum(map(ord, screen)))  # a fixed key per screen
