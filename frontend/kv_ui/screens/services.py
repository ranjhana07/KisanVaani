"""Finance, schemes, orders & supply, and spraying: ready-made questions answered by the same
agents as a typed question (POST /ask with the farmer's own ID), so every number comes from the
farmer's own records or the documents, with sources. No record is read or shown here directly."""
from __future__ import annotations

import streamlit as st

from kv_ui.components import back_button, go, language_picker, page_header, quick_questions, text_input
from kv_ui.i18n import t

FINANCE = [("q_loans", "What is the status of my loans?"),
           ("q_due", "When is my next loan repayment due?"),
           ("q_claims", "What is the status of my insurance claim?"),
           ("q_ledger", "What is my account balance with the cooperative and my recent transactions?")]
SCHEMES_GENERAL = [("q_drip", "How much drip irrigation subsidy can a farmer get and who is eligible?"),
                   ("q_drip_docs", "Which documents are needed to apply for the drip irrigation subsidy?"),
                   ("q_insurance", "How do I claim crop insurance after crop damage?"),
                   ("q_kcc", "What is the interest rate on a KCC loan if I repay on time?")]
SCHEMES_MINE = [("q_my_app", "What is the status of my subsidy application?")]
ORDERS = [("q_my_orders", "Where is my order and what is its status?"),
          ("q_stock", "Is urea in stock at my depot?"),
          ("q_restock", "When will DAP be restocked at my depot?"),
          ("q_cold", "How much cold storage space is free near me and what is the rent?")]
SPRAYING = [("q_spray_tomorrow", "Can I spray pesticide tomorrow in my district?"),
            ("q_banned", "Which pesticides are banned?"),
            ("q_mix", "Can I mix two pesticides and spray them together?")]


def _farmer() -> bool:
    return (st.session_state.get("user") or {}).get("role") == "farmer"


def finance() -> None:
    back_button()
    page_header(t("finance_title"), t("svc_finance_d"))
    language_picker()
    if not _farmer():
        st.info(t("need_login"))
        quick_questions("finance_public", [("q_kcc", "What is the interest rate on a KCC loan?")])
        return
    st.caption(t("own_only"))
    quick_questions("finance", FINANCE)


def schemes() -> None:
    back_button()
    page_header(t("schemes_title"), t("svc_schemes_d"))
    language_picker()
    with st.container(key="kvcard_general"):
        st.markdown(f"**{t('general_info')}**")
        quick_questions("schemes", SCHEMES_GENERAL)
    with st.container(key="kvcard_mine"):
        st.markdown(f"**{t('my_status')}**")
        if _farmer():
            quick_questions("schemes_mine", SCHEMES_MINE)
        else:
            st.info(t("need_login"))


def supply_chain() -> None:
    back_button()
    page_header(t("orders_title"), t("svc_orders_d"))
    language_picker()
    if _farmer():
        quick_questions("orders", ORDERS)
    else:
        st.info(t("need_login"))
        quick_questions("orders_public", ORDERS[3:])
    st.caption(t("bookings_note"))


def spraying() -> None:
    back_button()
    page_header(f"🧪 {t('svc_spray')}", t("svc_spray_d"))
    language_picker()
    quick_questions("spraying", SPRAYING)
    st.button(t("svc_weather") + " →", on_click=go, args=("weather",))
    with st.container(key="kvcard_spray_type"):
        st.markdown(f"**{t('type_title')}**")
        if (result := text_input(False)) is not None:
            st.session_state["last_spraying"] = result  # shown with the quick answers above on the next run
            st.rerun()
