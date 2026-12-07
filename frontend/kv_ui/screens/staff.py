"""Staff and expert dashboard (sidebar navigation). Read-only, as the backend is:

- Overview: case counts and recent activity from the cases this person may see;
- Escalation queue: an expert sees only cases assigned to them; a field officer sees their
  district's farmers' cases and those assigned to them (GET /tickets enforces this);
- Case details: question, agent, reason, evidence, assignment, status;
- Farmer records: a field officer's own district's farmers (GET /officer/farmers; no phones);
- Ask: the assistant, with a field officer able to ask about one farmer of their district;
- Profile.
Resolving or reassigning cases is not offered: the backend has no endpoint for it.
All text follows the language chosen in the sidebar (kv_ui/i18n.py); pages are stable keys, so
changing the language keeps the page that is open."""
from __future__ import annotations

import streamlit as st

from kv_ui import api
from kv_ui.components import language_picker, page_header
from kv_ui.i18n import lang, t
from kv_ui.screens import assistant
from kv_ui.screens.profile import sign_out
from kv_ui.screens.records import ticket_list

PAGES_OFFICER = ["overview", "queue", "farmers", "history", "ask", "profile"]
PAGES_EXPERT = ["overview", "assigned", "history", "ask", "profile"]
DOMAINS = {"crop_health": "svc_crop", "inputs": "svc_spray", "inputs_spraying": "svc_spray", "safety": "svc_spray",
           "weather": "svc_weather", "market": "svc_market", "sell_or_store": "svc_market", "finance": "svc_finance",
           "schemes": "svc_schemes", "supply_chain": "svc_orders", "orders": "svc_orders"}


def domain_name(domain: str | None) -> str:
    """A case's domain in the chosen language (the service it belongs to)."""
    return t(DOMAINS[domain]) if domain in DOMAINS else (domain or "").replace("_", " ")


def status_name(status: str | None) -> str:
    return t("pending") if status == "pending_review" else (status or "").replace("_", " ")


def _cases() -> list[dict]:
    if "staff_cases" not in st.session_state:
        st.session_state["staff_cases"] = api.tickets() or []
    return st.session_state["staff_cases"]


def _overview(user: dict, cases: list[dict]) -> None:
    pending = [c for c in cases if c.get("status") == "pending_review"]
    mine = [c for c in cases if c.get("assigned_to") == user["id"]]
    resolved = [c for c in cases if c.get("status") in ("resolved", "closed", "answered")]
    a, b, c = st.columns(3)
    a.metric(t("st_pending"), len(pending))
    b.metric(t("st_mine"), len(mine))
    c.metric(t("st_resolved"), len(resolved))
    st.caption(t("st_no_resolve"))
    st.markdown(f"#### {t('st_recent')}")
    for case in cases[:5]:
        st.markdown(f"- `{case['ticket_id']}` · {(case.get('created_at') or '')[:16].replace('T', ' ')} · "
                    f"{domain_name(case.get('domain'))} · {case.get('question', '')[:70]}")
    if not cases:
        st.info(t("st_no_cases"))


def _queue(cases: list[dict], user: dict) -> None:
    if not cases:
        st.info(t("st_none_for_you"))
        return
    domains = sorted({c.get("domain") or "" for c in cases})
    labels = [t("all")] + [domain_name(d) for d in domains]
    pick = labels.index(st.selectbox(t("st_domain"), labels))
    shown = [c for c in cases if pick == 0 or c.get("domain") == domains[pick - 1]]
    st.dataframe([{t("col_case"): c["ticket_id"], t("col_farmer"): c.get("farmer_id"),
                   t("col_question"): c.get("question"), t("col_lang"): c.get("language"),
                   t("col_reason"): (c.get("reason") or "").replace("_", " "), t("col_assigned"): c.get("assigned_to"),
                   t("col_status"): status_name(c.get("status")),
                   t("col_created"): (c.get("created_at") or "")[:16].replace("T", " ")} for c in shown],
                 hide_index=True, width="stretch")
    st.markdown(f"#### {t('st_details')}")
    ticket_list(shown[:30], show_farmer=True)


def _officer_prefix() -> str:
    farmers = api.district_farmers()
    options = [t("st_no_one")] + [f"{f['farmer_id']} · {f['name']} · {f['village']}" for f in farmers]
    about = st.selectbox(t("st_about"), options)
    st.caption(t("st_about_note"))
    return "" if about == options[0] else about.split(" · ")[0]


def render() -> None:
    user = st.session_state["user"]
    officer = user["role"] == "field_officer"
    role = t("st_officer") if officer else t("st_expert")
    with st.sidebar:
        st.markdown(f'<div class="kv-brand"><span class="kv-brand-mark">🌾</span><span>KisanVaani</span></div>'
                    f'<div class="kv-staff-tag">{t("st_dashboard")}</div>', unsafe_allow_html=True)
        st.markdown(f"**{user.get('name')}**  \n{role} · {user['id']}"
                    + (f"  \n{user['district']}" if user.get("district") else ""))
        language_picker()  # the whole dashboard follows it
        pages = PAGES_OFFICER if officer else PAGES_EXPERT
        labels = [t(f"pg_{k}") for k in pages]  # in the chosen language; the open page is kept by key
        current = st.session_state.get("staff_page")
        choice = st.radio("Dashboard", labels, index=pages.index(current) if current in pages else 0,
                          key=f"staff_nav_{lang()}", label_visibility="collapsed")  # one widget per language
        page = st.session_state["staff_page"] = pages[labels.index(choice)]
        st.button(t("sign_out"), on_click=sign_out, key="staff_signout")
    page_header(t(f"pg_{page}"), f"{user.get('name')} · {role}" + (f" · {user['district']}" if user.get("district") else ""))
    cases = _cases()
    if page == "overview":
        _overview(user, cases)
    elif page in ("queue", "assigned"):
        if not officer:
            st.caption(t("st_only_mine"))
        _queue(cases, user)
    elif page == "farmers":
        farmers = api.district_farmers()
        if farmers:
            st.dataframe(farmers, hide_index=True, width="stretch",
                         column_config={"farmer_id": "ID", "name": t("name"), "village": t("village"),
                                        "language": t("col_lang"), "land_acres": t("col_land"), "crops": t("crops")})
        else:
            st.info(t("st_no_farmers"))
    elif page == "history":
        ticket_list(cases, show_farmer=True)
    elif page == "ask":
        assistant.render(prefix_picker=_officer_prefix if officer else None, show_language=False)
    else:
        st.markdown(f"**{user.get('name')}** · {user['id']}  \n{t('district')}: {user.get('district') or t('st_all')}  \n"
                    f"{t('st_domains')}: {', '.join(domain_name(d) for d in user.get('domains') or []) or '—'}  \n"
                    f"{t('st_languages')}: {', '.join(user.get('languages') or [])}")
        if st.button(t("st_refresh")):
            st.session_state.pop("staff_cases", None)
            st.rerun()
