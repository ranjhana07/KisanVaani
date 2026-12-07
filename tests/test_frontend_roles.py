"""The app opens on sign-in; each role gets its own experience (brief, Product 3): a farmer gets the
farmer app and asks with their own ID; a field officer gets the staff dashboard with their
district's farmers and can ask about one of them; an expert sees only the cases sent to them.
Fake backend."""
from types import SimpleNamespace

import pytest
import requests
from streamlit.testing.v1 import AppTest

from tests.frontend_helpers import APP, T, button, chat

PEOPLE = {
    ("farmer", "F0001"): {"role": "farmer", "id": "F0001", "name": "Ramesh Patel", "state": "Madhya Pradesh",
                          "district": "Indore", "village": "Sanwer", "language": "hi", "crops": ["soybean"],
                          "phone": "+91 7000000001"},
    ("field_officer", "S001"): {"role": "field_officer", "id": "S001", "name": "Field Officer Indore",
                                "district": "Indore", "language": "hi", "domains": [], "languages": ["hi", "en"]},
    ("expert", "S101"): {"role": "expert", "id": "S101", "name": "Dr. Anjali Mishra", "district": None,
                         "language": "en", "domains": ["crop_health"], "languages": ["en", "hi"]},
}
TICKET = {"ticket_id": "ESC-1234ABCD", "created_at": "2026-12-07T08:00:00+00:00", "status": "pending_review",
          "farmer_id": "F0001", "language": "hi", "question": "सोयाबीन में गेरुआ", "agent": "crop_health",
          "reason": "missing_evidence", "domain": "crop_health", "assigned_role": "expert", "assigned_to": "S101",
          "evidence": [{"document": "knowledge/crops/soybean_guide_hi.pdf", "section": "3. Rust"}]}
FARMERS = [{"farmer_id": "F0001", "name": "Ramesh Patel", "village": "Sanwer", "language": "hi", "land_acres": 1.2,
            "crops": "soybean, wheat"},
           {"farmer_id": "F0003", "name": "Mohan Lal Verma", "village": "Depalpur", "language": "hi",
            "land_acres": 8.0, "crops": "soybean, wheat"}]


def _resp(body, status=200):
    return SimpleNamespace(ok=status < 400, status_code=status, json=lambda: body, text="",
                           headers={"content-type": "application/json"})


@pytest.fixture
def backend(monkeypatch):
    calls = []

    def get(url, params=None, **kw):
        path = url.split("8000", 1)[-1]
        calls.append(("GET", path, params))
        if path == "/tickets":
            return _resp({"tickets": [TICKET]})
        if path == "/officer/farmers":
            return _resp({"farmers": FARMERS})
        if path == "/weather":
            return _resp({"detail": "none"}, 404)
        return _resp({"status": "ok"})

    def post(url, json=None, data=None, files=None, **kw):
        path = url.split("8000", 1)[-1]
        calls.append(("POST", path, json if json is not None else data))
        if path == "/login":
            who = PEOPLE.get((json["role"], json["user_id"].upper()))
            return _resp(who) if who else _resp({"detail": "No one"}, 404)
        return _resp({"answer": "ठीक है", "sources": [{"table": "mandi_prices", "date": "2026-12-01"}], "status": "ok"})
    monkeypatch.setattr(requests, "get", get)
    monkeypatch.setattr(requests, "post", post)
    return calls


def _asked(calls):
    return [c for c in calls if c[1] == "/ask"][-1]


def _sign_in(role_key: str, user_id: str, language_card: str | None = None) -> AppTest:
    at = AppTest.from_file(APP, default_timeout=30).run()
    if language_card:  # a language card on the first page
        button(at, language_card).click().run()
    code = at.session_state["lang"] if "lang" in at.session_state else "en"
    at.radio[0].set_value(T[code][role_key]).run()
    at.text_input[0].input(user_id)
    button(at, T[code]["sign_in"]).click().run()
    return at


def test_opens_on_sign_in_with_languages_three_roles_otp_and_guest(backend):
    at = AppTest.from_file(APP, default_timeout=30).run()
    assert at.radio[0].options == ["👨‍🌾 Farmer", "🧑‍💼 Field officer", "🎓 Expert"]
    assert {"English", "हिन्दी", "Hinglish", "தமிழ்", "తెలుగు", "मराठी"} <= {b.label for b in at.button}
    assert not at.text_area and not at.chat_input  # nothing to ask before signing in
    assert button(at, T["en"]["send_otp"]).disabled  # phone + OTP shown, not pretended
    assert any(b.label == T["en"]["guest"] for b in at.button)


def test_language_card_changes_the_sign_in_screen(backend):
    at = AppTest.from_file(APP, default_timeout=30).run()
    button(at, "தமிழ்").click().run()
    assert at.radio[0].options[0] == T["ta"]["role_farmer"]


def test_unknown_id_is_refused(backend):
    at = _sign_in("role_farmer", "F9999")
    assert T["en"]["bad_id"] in at.error[0].value


def test_farmer_gets_the_farmer_app_in_their_language_and_asks_with_their_own_id(backend):
    at = _sign_in("role_farmer", "F0001", "हिन्दी")
    assert at.session_state["screen"] == "home" and at.session_state["lang"] == "hi"  # the language picked first
    assert {T["hi"]["nav_home"], T["hi"]["nav_market"]} <= {b.label.split("\n")[-1] for b in at.button}
    button(at, f"💬\n{T['hi']['nav_assistant']}").click().run()
    chat(at, "मेरा ऑर्डर कहाँ है")
    assert _asked(backend) == ("POST", "/ask", {"question": "मेरा ऑर्डर कहाँ है", "language": "hi", "farmer_id": "F0001",
                                               "speak": True})  # Hindi voice on (conftest): read aloud by default


def test_the_dashboard_opens_in_the_language_left_selected_not_the_one_on_record(backend):
    at = _sign_in("role_farmer", "F0001")  # English left selected; F0001's record says Hindi
    assert at.session_state["lang"] == "en" and T["en"]["nav_home"] in {b.label.split("\n")[-1] for b in at.button}


def test_a_language_picked_on_the_first_page_opens_the_staff_dashboard_in_it(backend):
    at = _sign_in("role_officer", "S001", "தமிழ்")  # S001's record says Hindi
    assert at.session_state["lang"] == "ta"
    assert at.sidebar.radio[0].options[0] == T["ta"]["pg_overview"]
    assert any(b.label == T["ta"]["sign_out"] for b in at.sidebar.button)


def test_field_officer_dashboard_lists_district_farmers_and_asks_about_one(backend):
    at = _sign_in("role_officer", "S001", "हिन्दी")  # picked on the first page: the dashboard opens in Hindi
    assert at.sidebar.radio[0].options[2] == T["hi"]["pg_farmers"]
    at.sidebar.radio[0].set_value(T["hi"]["pg_farmers"]).run()
    assert ("GET", "/officer/farmers", {"staff_id": "S001"}) in backend
    assert list(at.dataframe[0].value["farmer_id"]) == ["F0001", "F0003"]
    at.sidebar.radio[0].set_value(T["hi"]["pg_ask"]).run()
    next(s for s in at.selectbox if s.label == T["hi"]["st_about"]).select("F0003 · Mohan Lal Verma · Depalpur").run()
    chat(at, "loan due date?")
    assert _asked(backend) == ("POST", "/ask", {"question": "F0003: loan due date?", "language": "hi", "staff_id": "S001"})


def test_expert_sees_only_their_cases(backend):
    at = _sign_in("role_expert", "S101")
    assert T["en"]["pg_assigned"] in at.sidebar.radio[0].options and T["en"]["pg_farmers"] not in at.sidebar.radio[0].options
    assert ("GET", "/tickets", {"role": "expert", "user_id": "S101"}) in backend
    at.sidebar.radio[0].set_value(T["en"]["pg_assigned"]).run()
    assert list(at.dataframe[0].value["Case ID"]) == ["ESC-1234ABCD"]
    case = next(e for e in at.expander if e.label.startswith("🎫 ESC-1234ABCD"))
    assert "सोयाबीन में गेरुआ" in case.markdown[0].value and "farmer: F0001" in case.caption[0].value
    assert not any("Resolve" in b.label for b in at.button)  # no fake resolution


def test_sign_out_returns_to_sign_in(backend):
    at = _sign_in("role_expert", "S101")
    button(at, "Sign out").click().run()
    assert "user" not in at.session_state and at.radio[0].options[0] == "👨‍🌾 Farmer"


def test_the_language_chosen_on_the_dashboard_translates_the_whole_dashboard(backend):
    at = _sign_in("role_expert", "S101")
    at.sidebar.radio[0].set_value(T["en"]["pg_assigned"]).run()
    at.sidebar.selectbox[0].select("தமிழ் (Tamil)").run()
    assert at.session_state["lang"] == "ta" and at.session_state["staff_page"] == "assigned"  # same page
    assert at.sidebar.radio[0].options == [T["ta"][f"pg_{k}"] for k in ("overview", "assigned", "history", "ask", "profile")]
    assert at.markdown[0].value.startswith("<") and T["ta"]["pg_assigned"] in " ".join(m.value for m in at.markdown)
    assert list(at.dataframe[0].value.columns)[:2] == [T["ta"]["col_case"], T["ta"]["col_farmer"]]
    assert any(b.label == T["ta"]["sign_out"] for b in at.sidebar.button)
    case = next(e for e in at.expander if e.label.startswith("🎫 ESC-1234ABCD"))
    assert T["ta"]["svc_crop"] in case.label and f'{T["ta"]["tk_farmer"]}: F0001' in case.caption[0].value
