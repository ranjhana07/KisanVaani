"""My Records: a list of the farmer's records (this session's questions, questions with an expert,
orders, loans, scheme applications), then the details. Questions with an expert come from
GET /tickets (their own only); orders, loans and applications open the screens that ask the agents
with the farmer's own ID. Past sessions are not stored by the backend, so only this session's
conversation is listed."""
from __future__ import annotations

import streamlit as st

from kv_ui import api
from kv_ui.components import answer_card, go, page_header, source_topic
from kv_ui.i18n import t


def ticket_list(tickets: list[dict], show_farmer: bool) -> None:
    for tk in tickets:
        from kv_ui.screens.staff import domain_name, status_name  # one place for these names
        with st.expander(f"🎫 {tk['ticket_id']} · {domain_name(tk.get('domain'))} · {status_name(tk.get('status'))} · "
                         f"{(tk.get('created_at') or '')[:10]}"):
            st.markdown(f"**{tk.get('question', '')}**")
            st.caption(" · ".join(x for x in [
                f"{t('tk_language')}: {tk.get('language')}",
                f"{t('tk_farmer')}: {tk.get('farmer_id')}" if show_farmer and tk.get("farmer_id") else "",
                f"{t('tk_reason')}: {(tk.get('reason') or '').replace('_', ' ')}",
                f"{t('tk_sent')}: {(tk.get('assigned_role') or '').replace('_', ' ')} {tk.get('assigned_to') or ''}"] if x))
            if tk.get("evidence"):
                st.markdown("  \n".join(f"- {source_topic(e)}" for e in tk["evidence"]))
            if not show_farmer:
                st.caption(t("no_guess"))


def _row(key: str, icon: str, title: str, sub: str, target: str | None = None, section: str | None = None) -> None:
    """A list row; the whole row is one button (an invisible button laid over it)."""
    with st.container(key=f"kvrec_{key}"):
        st.markdown(f'<div class="kv-rec"><span class="kv-ico sm">{icon}</span><div class="kv-li-main"><b>{title}'
                    f'</b><span class="kv-muted">{sub}</span></div><span class="kv-chev">›</span></div>',
                    unsafe_allow_html=True)
        if target:
            st.button(title, key=f"rec_{target}", on_click=go, args=(target,), width="stretch")
        else:
            st.button(title, key=f"rec_{key}", on_click=lambda s=section: st.session_state.update(rec_section=s),
                      width="stretch")


def render() -> None:
    page_header(t("records_title"))
    user = st.session_state.get("user") or {}
    farmer = user.get("role") == "farmer"
    history = st.session_state.get("history", [])
    tickets = api.tickets() if farmer else []
    if tickets is not None:
        st.session_state["ticket_count"] = len(tickets)

    with st.container(key="kvcard_reclist"):
        _row("session", "💬", t("this_session"), str(len(history)), section="session")
        if farmer:
            _row("expert", "🧑‍⚕️", t("my_escalations"), t("bell", n=len(tickets or [])), section="expert")
            _row("orders", "🚚", t("go_orders"), t("svc_orders_d"), target="supply_chain")
            _row("finance", "💰", t("go_finance"), t("svc_finance_d"), target="finance")
            _row("schemes", "🏛️", t("go_schemes"), t("svc_schemes_d"), target="schemes")
    if not farmer:
        st.info(t("need_login"))

    section = st.session_state.get("rec_section", "session")
    if section == "expert" and farmer:
        st.markdown(f'<div class="kv-section">{t("my_escalations")}</div>', unsafe_allow_html=True)
        if tickets is None:
            st.error(t("backend_down"))
        elif not tickets:
            st.info(t("none_escalated"))
        else:
            ticket_list(tickets, show_farmer=False)
    else:
        st.markdown(f'<div class="kv-section">{t("this_session")}</div>', unsafe_allow_html=True)
        if not history:
            st.caption(t("no_conversation"))
        for i, turn in enumerate(reversed(history)):
            with st.expander(f"❓ {turn['q'][:80]}"):
                answer_card(turn["result"], 5000 + i)
