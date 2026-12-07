"""Market: latest mandi prices (GET /market/prices), searchable by crop, filtered by mandi.
Each price shows its date and whether it is today's; an old price is labelled old, never as
current. The card shows the table price only, so the live feed's age is not shown on it (7 Dec request)."""
from __future__ import annotations

import streamlit as st

from kv_ui import api
from kv_ui.components import page_header, show_sources
from kv_ui.i18n import t

ICONS = {"soybean": "🫘", "wheat": "🌾", "onion": "🧅", "cotton": "🌿", "paddy": "🌾", "chilli": "🌶️",
         "groundnut": "🥜", "turmeric": "🟡", "gram": "🫛"}


def render() -> None:
    data = api.prices()
    data = data if data and data.get("prices") is not None else None
    page_header(t("market_title"), t("prices_note", d=data["as_of"]) if data else "")
    if not data:
        st.info(t("no_prices"))
        return
    with st.container(key="kvcard_filters"):
        a, b = st.columns([2, 1])
        search = a.text_input(t("search_crop"), placeholder="soybean, onion, cotton…").strip().lower()
        mandi = b.selectbox(t("mandi"), [t("all")] + data["mandis"])
    rows = [p for p in data["prices"]
            if (not search or search in p["commodity"]) and (mandi == t("all") or p["mandi"] == mandi)]
    if not rows:
        st.info(t("no_prices"))
        return
    with st.container(key="kvpricegrid"):
        for i, p in enumerate(rows):
            with st.container(key=f"kvcard_price_{i}"):
                badge = (f'<span class="kv-badge">{t("price_today")}</span>' if p["is_current"] else
                         f'<span class="kv-badge warn">{t("price_old", days=p["age_days"])}</span>')
                st.markdown(
                    f'<div class="kv-price-head"><span class="kv-ico">{ICONS.get(p["commodity"], "🌱")}</span><div>'
                    f'<div class="kv-tile-t">{p["commodity"].title()}</div><div class="kv-muted">{p["mandi"]} · '
                    f'{p["district"]}, {p["state"]}</div></div></div>'
                    f'<div class="kv-price"><span class="kv-big">₹{p["modal_price"]:,}</span>'
                    f'<span class="kv-muted"> {t("per_qtl")} · {t("modal")}</span></div>'
                    f'<div class="kv-muted">{t("range", lo=f"{p["min_price"]:,}", hi=f"{p["max_price"]:,}")}</div>'
                    f'<div class="kv-row">{badge}<span class="kv-muted">{t("price_date", d=p["date"])}</span></div>',
                    unsafe_allow_html=True)
                show_sources([p["source"]])
