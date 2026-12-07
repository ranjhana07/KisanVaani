"""Weather: the district's 7-day forecast from the weather feed (GET /weather), how fresh it is,
and each day's spraying check by the agents' own rule. A stale forecast is labelled old and its
days are not shown as current; a district with no feed says so. Nothing is estimated here."""
from __future__ import annotations

import streamlit as st

from kv_ui import api
from kv_ui.components import back_button, page_header, sky
from kv_ui.i18n import t

DISTRICTS = ["Indore", "Ujjain", "Nashik", "Jalgaon", "Warangal", "Nalgonda", "Thanjavur", "Erode"]


def _spray(day: dict) -> tuple[str, str]:
    if day["spray"] == "suitable":
        return t("spray_ok"), ""
    if day["spray"] == "unsuitable":
        return t("spray_no", why=t("why_" + day["spray_reason"])), " bad"
    return t("spray_unknown"), " warn"


def _wind(day: dict) -> str:
    return f"{day['wind_kmph']} km/h" if day["wind_kmph"] is not None else "—"


def render() -> None:
    back_button()
    page_header(t("weather_title"), t("svc_weather_d"))
    user = st.session_state.get("user") or {}
    mine = user.get("district")
    with st.container(key="kvcard_district"):
        district = st.selectbox(t("district"), DISTRICTS, index=DISTRICTS.index(mine) if mine in DISTRICTS else 0)
    w = api.weather(district)
    if not w:
        st.info(t("no_forecast"))
        return
    when = w["fetched_at"][:16].replace("T", " ")
    if not w["is_fresh"]:
        st.warning(t("stale_forecast", time=when))
    tomorrow = w["days"][0]
    text, cls = _spray(tomorrow)
    with st.container(key="kvcard_tomorrow"):
        st.markdown(
            f'<div class="kv-wx-hero"><div class="kv-wx-main"><div class="kv-wx-icon xl">{sky(tomorrow)}</div><div>'
            f'<div class="kv-muted">{t("tomorrow")} · {tomorrow["date"]} · {w["district"]}</div>'
            f'<div class="kv-huge">{tomorrow["temp_min_c"]}–{tomorrow["temp_max_c"]} °C</div>'
            f'<span class="kv-badge{cls}">{text}</span></div></div><div class="kv-stats">'
            f'<div><span>🌧️ {t("rain_chance")}</span><b>{tomorrow["rain_probability_pct"]}%</b></div>'
            f'<div><span>☔ {t("rain")}</span><b>{tomorrow["rain_mm"]} mm</b></div>'
            f'<div><span>💧 {t("humidity")}</span><b>{tomorrow["humidity_pct"]}%</b></div>'
            f'<div><span>💨 {t("wind")}</span><b>{_wind(tomorrow)}</b></div></div></div>',
            unsafe_allow_html=True)
    if w["is_fresh"]:  # spraying advice only from a current forecast
        text, cls = _spray(tomorrow)
        st.markdown(f'<div class="kv-advice{cls}"><div class="kv-advice-icon">{"⚠️" if cls else "✅"}</div><div>'
                    f'<b>{t("svc_spray")} · {t("tomorrow")}</b><div>{text}</div>'
                    f'<div class="kv-muted">{t("spray_rule")}</div></div></div>', unsafe_allow_html=True)
    st.markdown(f'<div class="kv-section">{t("forecast_7")}</div>', unsafe_allow_html=True)
    tiles = []
    for d in w["days"]:
        text, cls = _spray(d)
        dd, mm = d["date"][8:10], d["date"][5:7]
        tiles.append(f'<div class="kv-day"><div class="kv-day-date">{dd}/{mm}</div><div class="kv-day-icon">{sky(d)}'
                     f'</div><div class="kv-day-temp"><b>{d["temp_max_c"]}°</b> <span>{d["temp_min_c"]}°</span></div>'
                     f'<div class="kv-day-row">🌧️ {d["rain_probability_pct"]}% · {d["rain_mm"]} mm</div>'
                     f'<div class="kv-day-row">💧 {d["humidity_pct"]}% · 💨 {_wind(d)}</div>'
                     f'<span class="kv-badge{cls}">{text}</span></div>')
    st.markdown(f'<div class="kv-days">{"".join(tiles)}</div>', unsafe_allow_html=True)
    st.caption(t("spray_rule"))
    st.caption(t("feed_line", feed=w["feed"], fetched=when, expires=(w.get("expires_at") or "")[:16].replace("T", " ")))
