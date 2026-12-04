"""Document extraction + OCR tests (no database or vector store needed)."""
import pytest

from kisanvaani.config import get_settings
from kisanvaani.documents import load_manifest, process_all, process_document

PACK = get_settings().data_pack


@pytest.fixture(scope="module")
def chunks():
    return process_all()


def test_every_manifest_document_produces_chunks(chunks):
    manifest = load_manifest(PACK)
    assert len(manifest) == 12
    assert {c.metadata["path"] for c in chunks} == set(manifest)


def test_all_formats_handled(chunks):
    assert {c.metadata["format"] for c in chunks} == {"pdf", "scanned_pdf", "docx", "md"}


def test_only_2025_circular_is_superseded():
    m = load_manifest(PACK)
    superseded = {p for p, r in m.items() if not r["is_current"]}
    assert superseded == {"knowledge/schemes/drip_subsidy_circular_2025_scanned.pdf"}


def test_ocr_of_scanned_circular():
    rel = "knowledge/schemes/drip_subsidy_circular_2025_scanned.pdf"
    cs = process_document(rel, load_manifest(PACK)[rel], PACK)
    text = "\n".join(c.text for c in cs)
    assert all(c.metadata["extraction"] == "ocr" for c in cs)
    assert cs[0].metadata["ocr_mean_confidence"] > 70
    # Key figures from the scan must survive OCR
    for fact in ("45%", "35%", "55,000", "5 acres"):
        assert fact in text, fact
    assert all(c.metadata["is_current"] is False for c in cs)


def test_pdf_sections_have_headings(chunks):
    paddy = [c for c in chunks if c.metadata["doc_id"] == "KB-CROP-PAD-EN"]
    assert [c.metadata["section"] for c in paddy][1:] == [
        "1. Blast", "2. Brown planthopper", "3. Sheath blight", "4. Water and harvest"]


def test_hindi_pdf_text_extracted(chunks):
    soy = " ".join(c.text for c in chunks if c.metadata["doc_id"] == "KB-CROP-SOY-HI")
    assert "Tebucarb 25 EC" in soy and "छिड़काव" in soy


def test_docx_table_kept_under_its_heading(chunks):
    sec = next(c for c in chunks if c.metadata["doc_id"] == "KB-COOP-ORD-EN"
               and c.metadata["section"] == "3. Order status")
    assert "dispatched | On the way" in sec.text


def test_markdown_front_matter_not_in_text(chunks):
    kcc = [c for c in chunks if c.metadata["doc_id"] == "KB-FIN-KCC-EN"]
    assert kcc and not any("doc_id:" in c.text for c in kcc)
