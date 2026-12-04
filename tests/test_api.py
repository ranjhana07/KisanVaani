"""FastAPI tests (in-process). Assume ingestion has run (see the other test modules / README)."""
from fastapi.testclient import TestClient

from backend.main import app

client = TestClient(app)


def test_health_ok():
    r = client.get("/health")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "ok"
    assert body["database"]["tables_loaded"] == 17
    assert body["vector_store"]["chunks_indexed"] > 0


def test_search_returns_cited_current_results():
    r = client.post("/search", json={"question": "drip subsidy for marginal farmer", "language": "en"})
    assert r.status_code == 200
    results = r.json()["results"]
    assert results and all(h["is_current"] for h in results)
    assert results[0]["doc_id"] == "KB-SCH-DRIP-2026"


def test_search_rejects_unknown_language():
    assert client.post("/search", json={"question": "hello", "language": "fr"}).status_code == 422


def test_no_private_record_endpoints():
    for path in ("/farmers", "/farmers/F0001", "/loans", "/ledger", "/orders"):
        assert client.get(path).status_code == 404
