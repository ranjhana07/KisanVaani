"""Who may see which escalated questions (kisanvaani/accounts.py) and the /login, /tickets and
/officer/farmers endpoints. No database: profiles, farmers and the ticket file are fakes."""
import pytest
from fastapi.testclient import TestClient

from backend.main import app
from kisanvaani import accounts

PEOPLE = {
    ("farmer", "F0001"): {"role": "farmer", "id": "F0001", "district": "Indore"},
    ("farmer", "F0020"): {"role": "farmer", "id": "F0020", "district": "Nashik"},
    ("field_officer", "S001"): {"role": "field_officer", "id": "S001", "district": "Indore"},
    ("expert", "S101"): {"role": "expert", "id": "S101", "district": None},
    ("expert", "S103"): {"role": "expert", "id": "S103", "district": None},
}
TICKETS = [
    {"ticket_id": "ESC-A", "created_at": "2026-12-01", "farmer_id": "F0001", "assigned_to": "S101"},
    {"ticket_id": "ESC-B", "created_at": "2026-12-03", "farmer_id": "F0020", "assigned_to": "S101"},
    {"ticket_id": "ESC-C", "created_at": "2026-12-02", "farmer_id": "F0001", "assigned_to": "S001"},
    {"ticket_id": "ESC-D", "created_at": "2026-12-04", "farmer_id": "F0020", "assigned_to": "S103"},
]


@pytest.fixture
def fake(monkeypatch):
    def profile(role, user_id):
        if (role, user_id.upper()) not in PEOPLE:
            raise accounts.NotFound
        return PEOPLE[(role, user_id.upper())]
    monkeypatch.setattr(accounts, "profile", profile)
    monkeypatch.setattr(accounts, "_all_tickets", lambda: [dict(t) for t in TICKETS])
    monkeypatch.setattr(accounts, "district_farmers",
                        lambda sid: [{"farmer_id": "F0001"}] if sid == "S001" else (_ for _ in ()).throw(accounts.NotFound))


def _ids(role, uid):
    return [t["ticket_id"] for t in accounts.tickets(role, uid)]


def test_a_farmer_sees_only_their_own_questions(fake):
    assert _ids("farmer", "F0001") == ["ESC-C", "ESC-A"]  # newest first
    assert _ids("farmer", "F0020") == ["ESC-D", "ESC-B"]


def test_an_expert_sees_only_questions_assigned_to_them(fake):
    assert _ids("expert", "S101") == ["ESC-B", "ESC-A"]
    assert _ids("expert", "S103") == ["ESC-D"]


def test_a_field_officer_sees_their_district_and_their_own(fake):
    assert _ids("field_officer", "S001") == ["ESC-C", "ESC-A"]  # F0001 is in Indore; F0020 (Nashik) is not


def test_login_endpoint(fake):
    c = TestClient(app)
    assert c.post("/login", json={"role": "farmer", "user_id": "f0001"}).json()["id"] == "F0001"
    assert c.post("/login", json={"role": "expert", "user_id": "S001"}).status_code == 404  # wrong role
    assert c.post("/login", json={"role": "admin", "user_id": "S900"}).status_code == 422
    assert c.post("/login", json={"role": "farmer", "user_id": "S001"}).status_code == 422  # not a farmer ID


def test_tickets_and_officer_endpoints(fake):
    c = TestClient(app)
    got = c.get("/tickets", params={"role": "expert", "user_id": "S103"}).json()["tickets"]
    assert [t["ticket_id"] for t in got] == ["ESC-D"]
    assert c.get("/officer/farmers", params={"staff_id": "S001"}).json() == {"farmers": [{"farmer_id": "F0001"}]}
    assert c.get("/officer/farmers", params={"staff_id": "S101"}).status_code == 403  # an expert cannot list farmers
