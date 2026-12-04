"""ChromaDB index + semantic retrieval tests. Rebuilds the index once per run."""
import pytest

from kisanvaani.vector_store import build_index, search


@pytest.fixture(scope="module", autouse=True)
def index():
    return build_index()


def test_index_contains_all_chunks(index):
    assert index >= 60


@pytest.mark.parametrize("query, doc_id, section_contains", [
    ("How many days do I have to report crop loss for insurance?", "KB-FIN-INS-EN", "72 hours"),
    ("pink bollworm pheromone trap action level", "KB-CROP-COT-EN", "Pink bollworm"),
    ("KCC interest rate if I repay on time", "KB-FIN-KCC-EN", "Interest"),
    ("minimum cold storage booking quantity and rent", "KB-COOP-CS-EN", ""),
    ("paddy blast disease symptoms", "KB-CROP-PAD-EN", "Blast"),
])
def test_top_hit_is_correct_document(query, doc_id, section_contains):
    hits = search(query, k=3)
    assert hits[0]["doc_id"] == doc_id
    # Section ranking within a document is close (see README, known limitations),
    # so the right section must be in the top 3, not necessarily first.
    assert any(h["doc_id"] == doc_id and section_contains in h["section"] for h in hits)


def test_cross_language_english_query_finds_hindi_doc():
    top = search("soybean rust disease treatment", k=1)[0]
    assert top["doc_id"] == "KB-CROP-SOY-HI" and "Rust" in top["section"]


def test_marathi_query_finds_marathi_doc():
    top = search("कांदा शीतगृह साठवण भाडे", k=1)[0]
    assert top["doc_id"] == "KB-CROP-ONI-MR"


def test_hindi_query_finds_hindi_doc():
    top = search("सोयाबीन में गेरुआ रोग का उपाय", k=1)[0]
    assert top["doc_id"] == "KB-CROP-SOY-HI"


def test_superseded_circular_excluded_by_default():
    hits = search("drip irrigation subsidy percentage for small and marginal farmers", k=10)
    ids = {h["doc_id"] for h in hits}
    assert "KB-SCH-DRIP-2026" in ids
    assert "KB-SCH-DRIP-2025" not in ids
    assert hits[0]["doc_id"] == "KB-SCH-DRIP-2026"


def test_superseded_circular_retrievable_only_when_asked():
    hits = search("drip subsidy circular 2025 rates", k=10, include_superseded=True)
    old = [h for h in hits if h["doc_id"] == "KB-SCH-DRIP-2025"]
    assert old and all(h["is_current"] is False and h["extraction"] == "ocr" for h in old)


def test_results_carry_citations():
    h = search("drip subsidy documents required", k=1)[0]
    assert h["path"].startswith("knowledge/") and h["section"] and h["citation"]
