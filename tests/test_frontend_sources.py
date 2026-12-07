"""One chat box (no separate search); under the answer its sources are listed by topic, and each opens to show the
details (7 Dec request). Fake backend, no model."""
from types import SimpleNamespace

import pytest
import requests

from tests.frontend_helpers import app, chat, source_labels

SOURCES = [
    {"table": "cold_storage", "facility_id": "C01"}, {"table": "cold_storage", "facility_id": "C02"},
    {"document": "knowledge/cooperative/cold_storage_booking_policy.md", "section": "Introduction", "rule": 7},
    {"document": "knowledge/crops/soybean_guide_hi.pdf", "title": "सोयाबीन फसल मार्गदर्शिका", "section": "3. Rust",
     "doc_id": "KB-CROP-SOY-HI", "version": 3, "language": "hi"},
    {"document": "knowledge/schemes/drip_subsidy_circular_2025_scanned.pdf", "title": "Circular 2025/DRIP/07",
     "section": "1. Subsidy rates", "current": False},
    {"feed": "feeds/weather/indore.json", "fetched_at": "2026-12-01T21:00:00+05:30", "date": "2026-12-02"},
    {"feed": "feeds/prices_latest.json", "mandi": "Erode", "commodity": "groundnut", "feed_date": "2026-11-24"},
]


@pytest.fixture
def backend(monkeypatch):
    calls = []

    def post(url, json=None, **kw):
        calls.append(url.rsplit("/", 1)[-1])
        body = {"answer": "Lasalgaon Onion Cold Store: 820 quintals free.", "sources": SOURCES, "status": "ok"}
        return SimpleNamespace(ok=True, status_code=200, json=lambda: body, text="")
    monkeypatch.setattr(requests, "get", lambda url, **kw: SimpleNamespace(ok=True, json=lambda: {"status": "ok"}))
    monkeypatch.setattr(requests, "post", post)
    return calls


def _ask(at):
    chat(at, "minimum cold storage booking quantity and rent in nasik")


def test_one_chat_box_no_separate_document_search(backend):
    at = app().run()
    assert len(at.chat_input) == 1 and not any("Search" in b.label for b in at.button)
    _ask(at)
    assert backend == ["ask"]


def test_sources_are_topics_that_open_to_details(backend):
    at = app().run()
    _ask(at)
    src = [e for e in at.expander if e.label in source_labels(at)]
    assert [e.label for e in src] == [
        "📊 Cold storage: space and rent",                      # two rows, one topic
        "📄 Cold storage booking policy · Introduction",        # no title sent: from the file name
        "📄 सोयाबीन फसल मार्गदर्शिका · 3. Rust",
        "📄 Circular 2025/DRIP/07 · 1. Subsidy rates (older version, replaced)",
        "🌦️ Weather forecast · Indore",
        "📡 Latest price feed",
    ]
    cold = src[0]
    assert [m.value for m in cold.markdown] == ["- facility id: C01", "- facility id: C02"]
    assert cold.caption[0].value == "Table: cold_storage"
    policy = src[1].markdown[0].value
    assert "file: knowledge/cooperative/cold_storage_booking_policy.md" in policy and "rule: 7" in policy
    assert "document id: KB-CROP-SOY-HI" in src[2].markdown[0].value
