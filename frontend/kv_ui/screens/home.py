"""Farmer home (dashboard): welcome banner with location and crops, tomorrow's weather, the Ask
card, the services, prices for the farmer's crops and their questions with an expert.

Everything shown comes from the backend (/login profile, /weather feed, /market/prices table,
/tickets); an old forecast or price is labelled old, never shown as current."""
from __future__ import annotations

import streamlit as st

from kv_ui import api
from kv_ui.components import go, service_card, sky
from kv_ui.i18n import NATIVE, VOICE_NAMES, t
from kv_ui.screens.market import ICONS

SERVICES = [("🌱", "svc_crop", "crop_health"), ("🧪", "svc_spray", "spraying"), ("🌦️", "svc_weather", "weather"),
            ("📈", "svc_market", "market"), ("💰", "svc_finance", "finance"), ("🏛️", "svc_schemes", "schemes"),
            ("🚚", "svc_orders", "supply_chain")]


def _welcome(user: dict) -> None:
    name = user.get("name")
    chips = []
    place = ", ".join(x for x in [user.get("village"), user.get("district"), user.get("state")] if x)
    if place:
        chips.append(f'<span class="kv-chip">📍 {place}</span>')
    for crop in user.get("crops") or []:
        chips.append(f'<span class="kv-chip">{ICONS.get(crop, "🌱")} {crop.title()}</span>')
    st.markdown(f'<div class="kv-welcome"><div class="kv-hello">{t("hello", name=name) if name else t("hello_guest")} 👋'
                f'</div><div class="kv-welcome-sub">{t("hero_sub")}</div>'
                f'<div class="kv-chips">{"".join(chips)}</div></div>', unsafe_allow_html=True)


def _spray_badge(day: dict) -> str:
    if day["spray"] == "suitable":
        return f'<span class="kv-badge">{t("spray_ok")}</span>'
    if day["spray"] == "unsuitable":
        return f'<span class="kv-badge bad">{t("spray_no", why=t("why_" + day["spray_reason"]))}</span>'
    return f'<span class="kv-badge warn">{t("spray_unknown")}</span>'


def _weather_card(district: str | None) -> None:
    with st.container(key="kvcard_weather"):
        st.markdown(f'<div class="kv-card-title">🌦️ {t("weather_card")}</div>', unsafe_allow_html=True)
        w = api.weather(district) if district else None
        if not w:
            st.caption(t("no_forecast"))
            st.button(t("forecast_7") + " →", key="to_weather", on_click=go, args=("weather",), type="tertiary")
            return
        day = w["days"][0]
        when = w["fetched_at"][:16].replace("T", " ")
        if not w["is_fresh"]:  # never shown as current
            st.warning(t("stale_forecast", time=when))
            return
        wind = day["wind_kmph"] if day["wind_kmph"] is not None else "—"
        st.markdown(
            f'<div class="kv-wx"><div class="kv-wx-icon">{sky(day)}</div><div><div class="kv-big">'
            f'{day["temp_min_c"]}–{day["temp_max_c"]} °C</div><div class="kv-muted">{w["district"]} · {day["date"]}'
            f'</div></div></div><div class="kv-stats">'
            f'<div><span>🌧️ {t("rain_chance")}</span><b>{day["rain_probability_pct"]}%</b></div>'
            f'<div><span>💧 {t("humidity")}</span><b>{day["humidity_pct"]}%</b></div>'
            f'<div><span>💨 {t("wind")}</span><b>{wind} km/h</b></div></div>'
            f'<div class="kv-row">{_spray_badge(day)}<span class="kv-muted">{t("updated", time=when)}</span></div>',
            unsafe_allow_html=True)
        st.button(t("forecast_7") + " →", key="to_weather", on_click=go, args=("weather",), type="tertiary")


def _send_typed() -> None:
    text = st.session_state.get("home_q", "").strip()
    if len(text) >= 2:
        st.session_state["pending_q"] = text  # asked as soon as the Assistant opens
        st.session_state["home_q"] = ""
        go("assistant")


def _ask_card() -> None:
    with st.container(key="kvhero_ask"):
        st.markdown(f'<div class="kv-ask-title">{t("ask_title")}</div>', unsafe_allow_html=True)
        st.button(t("tap_to_speak"), key="tap_speak", on_click=go, args=("assistant",), width="stretch")
        with st.container(key="kvaskrow"):
            box, send = st.columns([5, 1.4], vertical_alignment="bottom")
            box.text_input(t("type_q"), key="home_q", label_visibility="collapsed", placeholder=t("type_q"))
            send.button(t("send"), key="home_send", on_click=_send_typed, width="stretch")
        voice = ", ".join(NATIVE[v] for v in api.voice_on() if v in VOICE_NAMES) or "—"
        st.caption(t("langs_info", voice=voice))


def _prices_card(user: dict) -> None:
    data = api.prices()
    if not data or not data.get("prices"):  # no card rather than a broken page
        return
    mine = [p for p in data["prices"] if p["commodity"] in (user.get("crops") or [])]
    near = [p for p in data["prices"] if p["district"] == user.get("district")]
    rows = sorted(mine or near or data["prices"], key=lambda p: (not p["is_current"], p["mandi"]))[:4]
    with st.container(key="kvcard_myprices"):
        st.markdown(f'<div class="kv-card-title">📈 {t("my_prices")}</div>', unsafe_allow_html=True)
        lines = []
        for p in rows:
            badge = (f'<span class="kv-badge">{t("price_today")}</span>' if p["is_current"] else
                     f'<span class="kv-badge warn">{t("price_old", days=p["age_days"])}</span>')
            lines.append(f'<div class="kv-li"><span class="kv-ico sm">{ICONS.get(p["commodity"], "🌱")}</span>'
                         f'<div class="kv-li-main"><b>{p["commodity"].title()}</b><span class="kv-muted">{p["mandi"]}'
                         f'</span></div><div class="kv-li-end"><div><b>₹{p["modal_price"]:,}</b> '
                         f'<span class="kv-muted">{t("per_qtl")}</span></div>{badge}</div></div>')
        st.markdown(f'<div class="kv-list">{"".join(lines)}</div>', unsafe_allow_html=True)
        st.button(t("see_all") + " →", key="to_market", on_click=go, args=("market",), type="tertiary")


def _expert_card() -> None:
    n = st.session_state.get("ticket_count", 0)
    with st.container(key="kvcard_expert"):
        st.markdown(f'<div class="kv-card-title">🧑‍⚕️ {t("my_escalations")}</div>'
                    f'<div class="kv-big">{n}</div><div class="kv-muted">{t("bell", n=n)}</div>',
                    unsafe_allow_html=True)
        st.button(t("nav_records") + " →", key="to_records", on_click=go, args=("records",), type="tertiary")


def render() -> None:
    user = st.session_state.get("user") or {}
    _welcome(user)
    with st.container(key="kvrow_top"):
        left, right = st.columns([1, 1.25], gap="medium")
        with left:
            _weather_card(user.get("district"))
        with right:
            _ask_card()

    st.markdown(f'<div class="kv-section">{t("services")}</div>', unsafe_allow_html=True)
    with st.container(key="kvsvcgrid"):
        for n, (icon, key, target) in enumerate(SERVICES):
            service_card(n, icon, key, target)

    with st.container(key="kvrow_bottom"):
        if user.get("role") == "farmer":
            left, right = st.columns([1.6, 1], gap="medium")
            with left:
                _prices_card(user)
            with right:
                _expert_card()
        else:
            _prices_card(user)
