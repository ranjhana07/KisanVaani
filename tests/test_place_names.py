"""Place and state names in every app language (vocab.py): questions in any script find the place,
the agents answer for it, and document search gets the English name too. No model or network."""
import re

import pytest

from kisanvaani import vector_store
from kisanvaani.agents import vocab

SCRIPTS = {"latin": r"[a-z]", "devanagari": r"[ऀ-ॿ]", "telugu": r"[ఀ-౿]",
           "tamil": r"[஀-௿]"}


@pytest.mark.parametrize("table", vocab.PLACE_TABLES, ids=["districts", "places", "mandis", "states"])
def test_every_place_is_spelled_in_every_script(table):
    for name, entry in table.items():
        for script, pattern in SCRIPTS.items():
            assert any(re.match(pattern, a) for a in entry["aliases"]), f"{name}: no {script} spelling"


@pytest.mark.parametrize("text,expected", [
    ("இந்தோரில் எப்போது மழை பெய்யும் வாய்ப்பு உள்ளது", "Indore"),   # 5 Dec browser test
    ("இந்தூரில் நாளை மழை வருமா", "Indore"), ("ఇండోర్‌లో వర్షం", "Indore"), ("इंदौर में बारिश", "Indore"),
    ("நாசிக்கில் வெங்காய விலை", "Nashik"), ("జల్గావ్ లో", "Jalgaon"), ("வாரங்கல் பருத்தி", "Warangal"),
    ("తంజావూరులో వరి", "Thanjavur"), ("தஞ்சையில் மழை", "Thanjavur"), ("ईरोड में हल्दी", "Erode")])
def test_district_found_in_any_script(text, expected):
    assert vocab.find(text, vocab.DISTRICTS) == [expected]


@pytest.mark.parametrize("text,state", [
    ("तमिलनाडु की योजना", "Tamil Nadu"), ("தமிழ்நாடு அரசு திட்டம்", "Tamil Nadu"), ("తమిళనాడు పథకం", "Tamil Nadu"),
    ("తెలంగాణ రైతు బంధు", "Telangana"), ("தெலங்கானா திட்டம்", "Telangana"), ("तेलंगणा योजना", "Telangana"),
    ("महाराष्ट्र में", "Maharashtra"), ("மகாராஷ்டிரா", "Maharashtra"), ("మహారాష్ట్ర", "Maharashtra"),
    ("मध्य प्रदेश", "Madhya Pradesh"), ("மத்தியப் பிரதேசம்", "Madhya Pradesh"), ("మధ్యప్రదేశ్", "Madhya Pradesh"),
    ("Tamil Nadu scheme", "Tamil Nadu")])
def test_state_found_in_any_script(text, state):
    assert vocab.find(text, vocab.STATES) == [state]


@pytest.mark.parametrize("text", ["What is the weather?", "தமிழில் பதில் சொல்லுங்கள்", "temperature and compost"])
def test_no_place_in_ordinary_text(text):
    assert vocab.places_in(text) == []


def test_places_in_adds_the_district_state():
    assert vocab.places_in("இந்தோரில் மழை") == ["Indore", "Madhya Pradesh"]


def test_search_query_gets_english_place_names():
    assert vector_store.with_place_names("தெலங்கானா உர மானியம்") == "தெலங்கானா உர மானியம் (Telangana)"
    assert vector_store.with_place_names("Indore soybean, Madhya Pradesh") == "Indore soybean, Madhya Pradesh"
    assert vector_store.with_place_names("drip subsidy rules") == "drip subsidy rules"


def test_screenshot_question_gets_the_indore_forecast():
    from kisanvaani.orchestrator import ask
    r = ask("இந்தோரில் எப்போது மழை பெய்யும் வாய்ப்பு உள்ளது", "ta", None)
    assert r["agent"] == "weather" and r["status"] == "ok" and r["weather"]["district"] == "Indore"


def test_search_keeps_documents_for_the_named_state(monkeypatch):
    rows = [("onion", "Maharashtra"), ("soy", "Madhya Pradesh"), ("paddy", "Tamil Nadu|Telangana"), ("kcc", "ALL")]
    md = lambda title, state: {"doc_id": title, "title": title, "section": "s", "path": "p", "language": "en",
                               "version": 1, "effective_from": "", "is_current": True, "extraction": "text",
                               "state": state}
    seen = {}

    class Col:
        def query(self, query_embeddings, n_results, where, include):
            seen["n"] = n_results
            return {"ids": [[t for t, _ in rows]], "documents": [[t for t, _ in rows]], "metadatas": [[md(t, s) for t, s in rows]],
                    "distances": [[0.1] * len(rows)]}
    monkeypatch.setattr(vector_store, "get_collection", lambda: Col())
    monkeypatch.setattr(vector_store, "embed", lambda texts, kind: seen.update(q=texts[0]) or [[0.0]])
    from kisanvaani import question_bank
    monkeypatch.setattr(question_bank, "similar", lambda vector: [])  # no bank votes: the search lists alone
    hits = vector_store.search("தெலங்கானா நெல் பூச்சி", k=3)
    assert [h["title"] for h in hits] == ["paddy", "kcc"] and seen["n"] == 30 and "(Telangana)" in seen["q"]
    assert [h["title"] for h in vector_store.search("pest control", k=3)] == ["onion", "soy", "paddy"]


@pytest.mark.parametrize("name,tamil", [("Madhya Pradesh", "மத்தியப் பிரதேசம்"), ("Maharashtra", "மகாராஷ்டிரா"),
                                        ("Telangana", "தெலங்கானா"), ("Tamil Nadu", "தமிழ்நாடு"),
                                        ("Indore", "இந்தூர்"), ("Kumbakonam", "கும்பகோணம்")])
def test_tamil_name_for_every_state_and_place(name, tamil):
    assert vocab.tamil_name(name) == tamil


def test_every_state_and_place_has_a_tamil_name():
    assert all(vocab.tamil_name(n) for table in vocab.PLACE_TABLES for n in table)


def test_index_text_gets_tamil_place_names():
    from types import SimpleNamespace
    chunk = SimpleNamespace(text="Telangana: spray at Warangal.", metadata={"state": "Tamil Nadu|Telangana"})
    assert vector_store.tamil_places(chunk) == "\nஇடங்கள்: வாரங்கல், தெலங்கானா"  # from the text, not the tag
    assert vector_store.tamil_places(SimpleNamespace(text="KCC rules", metadata={"state": "ALL"})) == ""


def test_tamil_spraying_and_crop_health_templates_are_complete():
    """Tamil answers to spraying/crop-health questions have no English framing lines (5 Dec browser test)."""
    from kisanvaani import weather
    from kisanvaani.agents import crop_health
    assert weather.TEXT["ta"].keys() == weather.TEXT["en"].keys()
    assert crop_health.TEXT["ta"].keys() == crop_health.TEXT["en"].keys()
    for key, text in weather.TEXT["en"].items():  # same placeholders in Tamil
        assert sorted(re.findall(r"{\w+}", weather.TEXT["ta"][key])) == sorted(re.findall(r"{\w+}", text)), key
