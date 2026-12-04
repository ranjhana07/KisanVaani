# KisanVaani: interim checkpoint (4 Dec 2026)

This checkpoint covers data loading, document search, and **typed questions about mandi prices or a farmer's own orders, answered from the tables**. It has no LLM: every answer is built from database values with fixed sentence templates. Voice, LLM agents, login and the safety service are not in this version.

Design note (architecture, agents, models, languages): [DESIGN.md](DESIGN.md).

## What is in this checkpoint

| # | Deliverable | Status | Where |
|---|---|---|---|
| 1 | FastAPI backend with health endpoint | Done, tested | [backend/main.py](backend/main.py) |
| 2 | Streamlit frontend: language selection + question input | Done; checked by hand in the browser | [frontend/app.py](frontend/app.py) |
| 3 | PostgreSQL ingestion of all 17 structured CSVs | Done, tested | [kisanvaani/structured_ingest.py](kisanvaani/structured_ingest.py) |
| 4 | Document ingestion for PDF, DOCX, Markdown | Done, tested | [kisanvaani/documents.py](kisanvaani/documents.py) |
| 5 | OCR of the scanned 2025 subsidy circular | Done, tested | `ocr_pdf()` in [kisanvaani/documents.py](kisanvaani/documents.py) |
| 6 | ChromaDB storage + semantic retrieval | Done, tested | [kisanvaani/vector_store.py](kisanvaani/vector_store.py) |
| 7 | Tests for ingestion and retrieval | 69 passed | [tests/](tests/) |
| + | Feeds loaded: weather (8 districts) and latest prices (brief, 4 Dec) | Done, tested | [kisanvaani/feeds.py](kisanvaani/feeds.py) |
| + | Price or order question answered from the tables (brief, 4 Dec 6 PM) | Done, tested | [kisanvaani/orchestrator.py](kisanvaani/orchestrator.py), [kisanvaani/agents/](kisanvaani/agents/) |

## Assumptions
These are the points where the brief or data was unclear, and what I decided (the brief says to record these here).

1. **"Now" is fixed at 1 Dec 2026, 21:30 IST**, as the data pack README says. "Today" means 1 Dec. Prices, delivery dates and feed freshness are all judged against this time, not the real clock.
2. **The 2026 drip circular replaces the 2025 one.** The 2025 scan is OCR'd and stored, but search never returns it unless asked to explicitly. Source: `manifest.csv` (`superseded_by`) and `schemes.csv`.
3. **Prices are answered from the `mandi_prices` table**, as the 4 Dec checkpoint asks. Where the price feed disagrees (Erode groundnut, data issue 7), the table is used for now. The feed and its stale flag will be used once the market agent reads feeds.
4. **The farmer ID field stands in for login** until real login and roles are built (5 Dec). Only order questions need it, because prices are public. The ID only ever shows that farmer's own orders.
5. **Telugu and Tamil questions are understood but answered in English for now.** Hindi, Marathi and English answers are in the farmer's language. Hinglish questions get Hindi answers.
6. **Data is loaded as supplied, even where it looks wrong**, e.g. orders "delivered" after 1 Dec, or a wheat claim in kharif. Problems are listed under "Data issues". Where it matters, the answer points them out rather than silently changing the data.
7. **Only the questions the checkpoint asks for are answered** (prices, procurement rate, own orders). Anything else gets "not supported yet" instead of a guess.

## Setup (Windows, PowerShell)

Prerequisites: Docker Desktop, Python 3.12 with the project `.venv`, and Tesseract OCR installed at `C:\Program Files\Tesseract-OCR`, or on PATH.

```powershell
cd "C:\RANJHANA\HIYAKU TECH\KisanVaani_Assignment"

# 1. Configuration: copy the template and set a password of your own (.env is git-ignored)
Copy-Item .env.example .env
notepad .env

# 2. Python packages (already present in the existing .venv)
.\.venv\Scripts\python.exe -m pip install -r requirements.txt

# 3. PostgreSQL 16 in Docker, on host port 5433
docker compose up -d

# 4. Load the CSVs into Postgres, check and load the feeds, then build the vector index
.\.venv\Scripts\python.exe -m kisanvaani.structured_ingest
.\.venv\Scripts\python.exe -m kisanvaani.feeds
.\.venv\Scripts\python.exe -m kisanvaani.vector_store

# 5. Run the backend and frontend (two terminals)
.\.venv\Scripts\python.exe -m uvicorn backend.main:app --port 8000
.\.venv\Scripts\python.exe -m streamlit run frontend/app.py

# 6. Tests (Postgres must be running)
.\.venv\Scripts\python.exe -m pytest -v
```

- The backend runs at http://localhost:8000 (API docs at `/docs`).
- The frontend runs at http://localhost:8501.
- The first run downloads the embedding model, about 470 MB, from Hugging Face.

## Implementation

### Configuration and credentials
- All settings are read from `.env` by [kisanvaani/config.py](kisanvaani/config.py). No credentials are written in the code.
- `docker-compose.yml` will not start without `POSTGRES_USER`, `POSTGRES_PASSWORD` and `POSTGRES_DB` set in `.env`.
- Postgres uses host port **5433** because 5432 is already taken on this machine by another project's container.

### Structured data → PostgreSQL
- All 17 CSVs are loaded into schema `kv`, one table per file, with explicit column types (DATE, TIMESTAMPTZ, INTEGER, NUMERIC) and a primary key.
- Bad values or duplicate keys stop the load with the file and line number.
- Empty cells become NULL. Pipe-separated lists such as aliases and crops are kept exactly as supplied.
- The load runs in one transaction, so either every table loads or none does. Rerunning it rebuilds the tables.
- `kv.ingest_log` stores, for each table: source file, SHA-256, row count, whether it holds private farmer data, and load time. Later answers can cite "table + date" from it.
- **Privacy:**
  - The farmer-record tables are flagged as private in `ingest_log`: farmers, loans, ledger, insurance_claims, subsidy_applications, orders, storage_bookings.
  - No API endpoint reads them at this checkpoint.
  - Ingestion logs print only table names and counts.
- The data pack is opened read-only. A test checks that the CSV hashes are unchanged after ingestion.

### Feeds → connector, cache and PostgreSQL
- [kisanvaani/feeds.py](kisanvaani/feeds.py) reads `feeds/` through `FileFeedClient`, with `get_weather(district)` and `get_latest_prices()`. A real API client can later replace it behind the same methods.
- **Weather:**
  - Each district file is checked: 7 consecutive days starting 2 Dec, rain probability between 0 and 100, and 3-hourly blocks (8 of them) where present.
  - It is cached in memory for the feed's own `cache_ttl_minutes`.
  - `is_fresh` compares `fetched_at` + TTL with the fixed clock. All 8 districts are fresh at 1 Dec 21:30.
- **Prices:**
  - Each record gets `age_days` and `is_stale` (dated before 1 Dec, or flagged `stale_test`). Only Erode groundnut (24 Nov) is stale.
  - The feed is loaded into `kv.feed_prices_latest`, as the data pack README asks ("Relational DB + cache").
  - It is kept apart from the 17 CSV tables.
- Feeds are loaded and checked but **no agent uses them yet**. `/ask` answers prices from the `mandi_prices` table, as today's checkpoint requires. The weather agent and the stale-price caveat use them from 5 Dec.

### Documents → chunks
- `knowledge/manifest.csv` is the source of document metadata.
- **Supersession:** a document is marked not current if the manifest gives it `superseded_by`, or if `structured/schemes.csv` lists it under `superseded_documents`. Only the 2025 drip circular is marked this way.
- **Extraction by format:**

  | Format | Method |
  |---|---|
  | Text PDF | PyMuPDF. Section headings are found by font size (title 16 pt, heading 14 pt, body 12 pt). List markers (`1.`, `•`) are rejoined to their text. |
  | DOCX | python-docx. Walks the document body in order, so tables stay under their heading (e.g. the order-status table under "3. Order status"). |
  | Markdown | YAML front matter is parsed, and its `doc_id` is checked against the manifest. `##` headings become sections. |
  | Scanned PDF | See OCR below. |

- **Chunking:** one chunk per section, split at paragraph breaks if a section is over 1,200 characters. This gives 66 chunks from 12 documents.
- **Chunk metadata:** doc_id, path, title, language, domain, version, effective_from, `is_current`, section, page, and the extraction method (with OCR confidence for the scan).

### OCR (scanned 2025 circular)
- The page is rendered at 300 dpi in grayscale, cleaned with a 3×3 median filter and a threshold at 150, then read with Tesseract `eng` using `--psm 4`.
- **Choosing the settings:**
  - I compared four preprocessing and layout combinations by eye.
  - The raw scan produced garbled words ("cielo", "seepacanine").
  - The chosen settings read every rate and amount correctly: 45%, 35%, Rs 55,000, 5 acres.
- **Mean word confidence:** 90.7%.
- **Errors that remain:** "2025/DRIP/G7" instead of "/07", "anc" for "and", "Area firnit" for "Area limit", and a list item numbered "4." that should be "1.". The document is superseded, so these errors cannot reach current answers.

### Vector store and retrieval
- **Storage:** ChromaDB, saved on disk in `data/chroma`, collection `knowledge`, cosine distance.
- **Embedding model:** `intfloat/multilingual-e5-small`, pretrained, run locally on CPU, 384 dimensions, covers en/hi/mr/te/ta. It is used as is, with no fine-tuning.
  - Documents are embedded as `passage: <title> - <section>\n<text>`.
  - Questions are embedded as `query: <question>`.
- **Superseded documents:** `search()` only returns current documents (`is_current=True`). The 2025 circular is returned only when `include_superseded=True` is passed explicitly. The API never passes it.
- **Results:** each result includes a citation (title, version, path, section).

### Backend API
- `GET /health` returns overall status, plus a database check (tables and rows loaded) and a vector store check (chunks indexed). It reports `degraded` instead of crashing if either check fails.
- `POST /ask` answers price and own-order questions from the tables (see below).
- `POST /search` takes `{question, language, k}` and returns the top passages with citations.
  - It does not write an answer.
  - Language codes: en, hi, mr, te, ta, hi-en.

### Price and order questions (`POST /ask`)
One entry point for all farmer questions: `{question, language, farmer_id}`. An orchestrator picks an agent; on 5 Dec the keyword router is replaced by the LLM orchestrator, and `/ask` stays the same.

| Agent | Answers | Data |
|---|---|---|
| `market` | Latest mandi price (modal, min, max, date); cooperative procurement rate / MSP; for "will the price surely rise?" questions, the 30-day trend with no prediction | `mandi_prices`, `msp_procurement` |
| `supply_chain.orders` | The caller's own orders: status, expected or actual delivery date, delay reason. Filters by order ID or item (DAP, urea, seed, trap...) | `orders` |
| *(none)* | Every other question gets "not supported yet". Nothing is guessed. | |

- **Only data from the pack:** every number and date comes from a table row. Sentences that give advice come from pack documents and are cited:
  - "contact your field officer" when an order is late: Input Ordering Policy §6.
  - No price guarantee: onion guide §4.
- **Sources:** each answer lists the table rows (and document sections) it used.
- **Languages:** answers are written in English, Hindi and Marathi. Telugu and Tamil questions are understood (crop and mandi names), but the answer is in English for now. Hinglish questions get Hindi answers.
- **Privacy:** order queries always filter on the caller's `farmer_id`. Another farmer's order ID gets the same reply as one that doesn't exist. Without a farmer ID, the agent asks the user to log in. `farmer_id` stands in for real login (5 Dec).
- **Data checks in the answer:**
  - If the latest price is older than the data date, the answer says so.
  - If a "delivered" date is after the data date, the answer says so.
  - If an open order is past its expected date, the answer says so.
- Crop and mandi names in five languages are in [kisanvaani/agents/vocab.py](kisanvaani/agents/vocab.py). These are name translations only, with no farming data.

**Eval check (the 16 market and supply-chain questions in `eval/eval_questions.csv`):**
- **Correct (10):** Q001–Q006, Q009, Q010 and Q015 contain every `must_include` fact. Q013 is correct too: it says "रवाना", Marathi for "dispatched".
- **No guarantee, with trend (1):** Q008 shows the 30-day trend and contains none of its `must_not_include` phrases.
- **Different from the eval (1):** Q007 (Erode groundnut) is answered from the table (1 Dec, Rs 5,850). The eval expects the stale 24 Nov feed record. See data issue 7.
- **"Not supported yet" (4), outside today's scope:** Q011, Q012 (depot stock), Q014 (cold storage) and Q016 (booking request).

### Frontend
- A language selector (English, Hindi, Marathi, Telugu, Tamil, Hinglish), a farmer ID field (for "my order" questions) and a question box.
- **Ask** calls `/ask` and shows the answer with its sources.
- **Search documents** calls `/search` and shows passages with citations.

## Test results (actual)

Run on 4 Dec 2026 with `.\.venv\Scripts\python.exe -m pytest -v`:

```
69 passed in 33.54s
```

| File | Tests | What it checks |
|---|---|---|
| `test_structured_ingest.py` | 23 | All 17 CSVs loaded; row count per table equals the CSV; ingest_log complete with private flags; types and values preserved (e.g. Indore soybean on 2 Nov has modal price 4720; Florimectin/cotton max dose is 80 g); empty cell → NULL; banned chemicals loaded with local aliases ("lal dawa"); rerunning gives the same result; data pack unchanged |
| `test_documents.py` | 8 | All 12 manifest documents produce chunks; all 4 formats handled; only the 2025 circular is superseded; OCR finds 45%, 35%, 55,000 and "5 acres" with confidence above 70; PDF headings; Hindi text extracted; DOCX table under the right heading; no front matter left in Markdown text |
| `test_retrieval.py` | 12 | Correct top document for 5 English questions; English → Hindi, Hindi → Hindi and Marathi → Marathi retrieval; 2025 circular excluded by default and returned only when asked; citations present |
| `test_api.py` | 4 | `/health` reports ok, 17 tables and >0 chunks; `/search` returns only current documents and ranks the 2026 circular first; unknown language rejected (422); no private-data endpoints (404) |
| `test_feeds.py` | 6 | All 8 districts have a valid 7-day forecast from 2 Dec; Nashik 80% rain on 2 Dec and Indore dry (as the data pack README states); freshness follows the TTL (fresh at 21:30, not 2 hours later); unknown district raises an error; only Erode groundnut is flagged stale (7 days old); price feed loaded into PostgreSQL |
| `test_ask.py` | 16 | Eval questions Q001–Q006, Q009, Q010 and Q015 contain their `must_include` facts (read from `eval_questions.csv`); price answer cites table and date; Q008 avoids its `must_not_include` phrases; Marathi order status (Q013); order question without farmer ID asks for login; a farmer cannot see another farmer's order; invalid farmer ID rejected; unsupported question gets no guess |

**One test changed after it failed.** On the first run, 46 passed and 1 failed:
- For "How many days do I have to report crop loss for insurance?", the right document came first. But the top section was "3. What happens next" (score 0.924) instead of "2. Report a loss within 72 hours" (0.923).
- I changed that test to require the right document at #1 and the right section within the top 3.
- This weakness is listed under known limitations.

**Manual checks with the real servers running:**
- `GET /health` returned `ok`, 17 tables, 983 rows, 66 chunks.
- A Hindi `/search` ("सोयाबीन में गेरुआ रोग") returned the Hindi soybean guide first.
- Streamlit in the browser: chose a language, typed a question, clicked "Search documents", and the passages appeared with their sources.
- The first browser test showed "Backend not reachable" because the page checked the backend before it had finished starting (the old check gave up after 5 s). The check now waits up to 30 s, and a failed check no longer blocks searching.

There is no automated test for the Streamlit UI. It was checked by hand only.

## Data issues noticed so far
Found while loading. The full data-quality report is due with the final submission.

1. **orders.csv:** 4 orders have status `delivered` with `delivered_on` dates after the fixed "now" of 1 Dec 2026 21:30: O00012 (4 Dec), O00046 (2 Dec), O00061 (3 Dec), O00065 (2 Dec). They are loaded as supplied.
2. **insurance_claims.csv:** CL0006 is a wheat claim in "kharif 2026". Wheat is a rabi crop. Loaded as supplied.
3. **feeds/prices_latest.json:** the Erode groundnut record is dated 24 Nov and marked `stale_test`. Feeds are not loaded at this checkpoint.
4. **The data pack README says staff.csv has 14 rows.** The file has 13 data rows; the 14 includes the header.
5. **Hindi and Marathi PDFs:** extracted heading text has no spaces between words (e.g. "सोयाबीनफसलमार्गदर्शिका"), and some headings end with a repeated letter ("गेरुआरोगग"). Body text extracts correctly. This only affects section labels. pypdf was worse, with garbled characters in the body text, so PyMuPDF is used.
6. **The 2025 scanned circular** has OCR errors (listed above) and is superseded by the 2026 circular.
7. **Erode groundnut: the table and the feed disagree.**
   - `mandi_prices.csv` has daily rows up to 1 Dec. The 1 Dec row has modal Rs 5,850 (min 5,300, max 6,520).
   - `feeds/prices_latest.json` has the same three numbers but dates them 24 Nov and marks them `stale_test`.
   - The table's own 24 Nov row is different (modal Rs 5,980).
   - `/ask` answers from the table, as today's checkpoint requires. When the live feed is connected, the stale flag will be shown, as eval Q007 expects.

Checks that found no problems: no duplicate keys; every farmer ID in orders, loans and claims exists in farmers; the ledger running balance adds up for every farmer; mandi prices have no Sundays, no min > modal > max violations, and no gaps; every out-of-stock item has a restock date.

## Known limitations
- Retrieval sometimes picks the wrong section within the right document (see test results). A reranker or hybrid keyword search could fix this later.
- Only English OCR is installed, which is enough for the one scanned document.
- Feeds are loaded but not yet used in answers. The eval set beyond the market and order questions, and the images, are not used yet.
- `/ask` routes by keywords, so unusual phrasing can be missed. The LLM orchestrator replaces this on 5 Dec.
- Depot stock, cold storage, weather, finance and scheme questions get "not supported yet" from `/ask`.
- Not built yet (later checkpoints): row-level security and login, LLM answers, the remaining agents, speech, safety checks, Docker for the app services, CI/CD.

## Project layout
```
.env.example            configuration template (copy to .env)
docker-compose.yml      PostgreSQL 16 (port 5433)
requirements.txt
kisanvaani/             config, db helpers, CSV ingestion, document extraction/OCR, vector store
kisanvaani/orchestrator.py, agents/   /ask routing; market and order agents
kisanvaani/feeds.py     weather and price feed connector
backend/main.py         FastAPI
frontend/app.py         Streamlit
tests/                  pytest suite
data/chroma/            vector index (generated, git-ignored)
KisanVaani_Assignment/  original brief + data pack (unchanged)
AI_USAGE_LOG.md
DESIGN.md               design note
```
