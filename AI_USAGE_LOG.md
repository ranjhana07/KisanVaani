# AI usage log

Tool: Claude Code (Claude Opus 5.5) in VS Code. I set the scope and constraints for each checkpoint, reviewed the output, and checked results by running tests and the live services.

## 4 Dec 2026: interim checkpoint

### AI-assisted code

| Component | AI-assisted | Verified by |
|---|---|---|
| CSV → PostgreSQL loader (`structured_ingest.py`) | Typed schema and COPY loading code | Row counts match every CSV; 23 tests |
| Document extraction and OCR (`documents.py`) | Extractors for PDF, DOCX and Markdown; OCR preprocessing | Chunks inspected by hand; 8 tests |
| Vector store (`vector_store.py`) | ChromaDB indexing and search code | Queries in 3 languages; 12 tests |
| FastAPI / Streamlit | First versions of both apps | 4 API tests; manual run |
| Tests and README | Drafts | Checked against actual results |

### Where the AI output was wrong or needed correction

1. **OCR:** with default Tesseract settings the scanned circular came out garbled. Image preprocessing (median filter + threshold, `--psm 4`) was added, and it now reads every rate and amount correctly. Small character errors remain and are documented.
2. **Retrieval test:** the first assertion expected the exact section at rank 1. It failed on one insurance question where two sections of the right document scored almost the same. The test now checks the right document at rank 1 and the right section in the top 3, and the README records this as a known limitation.
3. **Search filter:** the first version filtered results after the query, so it could return fewer than the requested number. Removed.
