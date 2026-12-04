# AI usage log

Tool: AI coding assistant in VS Code. I set the scope and constraints for each checkpoint, reviewed the output, and checked results by running tests and the live services.

## 4 Dec 2026: interim checkpoint

### AI-assisted code

| Component | AI-assisted | Verified by |
|---|---|---|
| CSV → PostgreSQL loader (`structured_ingest.py`) | Typed schema and COPY loading code | Row counts match every CSV; 23 tests |
| Document extraction and OCR (`documents.py`) | Extractors for PDF, DOCX and Markdown; OCR preprocessing | Chunks inspected by hand; 8 tests |
| Vector store (`vector_store.py`) | ChromaDB indexing and search code | Queries in 3 languages; 12 tests |
| FastAPI / Streamlit | First versions of both apps | 4 API tests; manual run |
| `/ask` orchestrator, market and order agents | Routing and SQL-backed answer templates (en/hi/mr) | Eval questions Q001–Q015 (expected facts read from `eval_questions.csv`); 16 tests |
| Feed connector (`feeds.py`) | Feed validation, TTL cache, stale-record flag | Facts stated in the data pack README; 6 tests |
| Design note, tests and README | Drafts; model and language choices reviewed and adjusted by me (Tamil added) | Checked against actual results |

### Where the AI output was wrong or needed correction

1. **OCR:** with default Tesseract settings the scanned circular came out garbled. Image preprocessing (median filter + threshold, `--psm 4`) was added, and it now reads every rate and amount correctly. Small character errors remain and are documented.
2. **Retrieval test:** the first assertion expected the exact section at rank 1. It failed on one insurance question where two sections of the right document scored almost the same. The test now checks the right document at rank 1 and the right section in the top 3, and the README records this as a known limitation.
3. **Search filter:** the first version filtered results after the query, so it could return fewer than the requested number. Removed.
4. **Wrong routing:** the keyword router sent "cooperative procurement rate for wheat" (eval Q009) to the mandi price lookup because of the word "rate". The answer was a mandi price, which is misleading. Fixed by answering procurement and MSP questions from `msp_procurement`.
5. **Advice not in the data:** one order reply told the farmer to "confirm with the depot", which no pack document says. Caught in review and removed. The remaining advice sentences are now cited to their policy sections.
6. **Frontend bug:** adding the Ask button left an indentation error, so Streamlit would not start. Fixed, then the Ask and Search flows were checked with a scripted UI test.
