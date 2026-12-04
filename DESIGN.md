# KisanVaani: design note (4 Dec 2026)

**Goal:** a farmer asks a question by voice or text in their own language and gets a short, safe answer with sources. Every number comes from a table or feed. When the system is unsure, the question goes to a human expert.

**Status labels in this note:** ✅ built and tested today · 🔜 planned for 5–7 Dec.

## 1. Architecture

```mermaid
flowchart LR
    U[Farmer / staff<br/>phone or desktop browser] --> FE[Frontend<br/>Streamlit]
    FE --> GW[API gateway<br/>FastAPI: auth, roles, /ask]
    GW --> SP[Speech service<br/>STT + TTS]
    GW --> OR[Orchestrator agent<br/>LangGraph]
    OR --> MK[Market agent]
    OR --> SC[Supply chain agent]
    OR --> WE[Weather agent]
    OR --> FI[Finance & schemes agent]
    OR --> CH[Crop health agent]
    OR --> IN[Inputs & spraying agent]
    MK & SC & FI & IN --> PG[(PostgreSQL<br/>17 tables, row-level security)]
    CH & IN & FI & SC --> KB[(ChromaDB<br/>knowledge chunks)]
    WE & MK --> FD[Feed connector<br/>weather + prices, TTL cache]
    OR --> SF[Safety check]
    SF -->|safe| GW
    SF -->|unsafe or unsure| EX[Expert hand-off<br/>ticket to expert / field officer]
```

**Request flow:**
1. **Speech to text:** voice input becomes text. Typed text skips this step.
2. **Gateway:** checks the user's role.
3. **Orchestrator:** works out the language and intent, then calls one or more agents.
4. **Agents:** call typed tools (SQL queries, document search, feed reads) and return facts with their sources.
5. **Orchestrator:** writes a short answer in the farmer's language, using only those facts.
6. **Safety check:** approves, blocks or escalates the answer.
7. **Text to speech:** voice replies are read out.

**Services, each in its own Docker container 🔜:**
- frontend
- gateway / orchestrator
- speech
- knowledge (Chroma)
- PostgreSQL
- cache for the feeds

One `docker compose up` starts everything and loads the data pack. ✅ Today PostgreSQL runs in Docker; the Python services run locally.

## 2. Agents

| Agent | Answers | Reads | Status |
|---|---|---|---|
| **Orchestrator** | Works out language and intent, routes to agents, combines their facts into one short answer, decides when to escalate | All agents | ✅ keyword router behind `/ask`; 🔜 LLM (LangGraph) |
| **Market** | Mandi prices and trend, MSP and cooperative procurement rate. Never predicts prices | `mandi_prices`, `msp_procurement`, price feed | ✅ table version; 🔜 feed with stale flag |
| **Supply chain** | Own order status, depot stock and restock dates, cold-storage space and rates. Cannot confirm a booking | `orders`, `depot_inventory`, `depots`, `cold_storage`, `storage_bookings`, ordering and cold-storage policies | ✅ orders; 🔜 the rest |
| **Weather** | Forecast; whether spraying is OK (rain ≥ 50% within 6 h or wind > 15 km/h means no) | weather feeds | 🔜 |
| **Finance & schemes** | Own loan due date and amount, ledger, insurance claim status, subsidy application; scheme rules from the **current** circular. No loan or investment advice | `loans`, `ledger`, `insurance_claims`, `subsidy_applications`, `schemes`, KCC, insurance and drip documents | 🔜 |
| **Crop health** | Pest and disease identification from text or photo, using the crop guides; escalates when unsure. There is no turmeric guide, so turmeric questions are always escalated | soybean, cotton, paddy and onion guides, photo model | 🔜 |
| **Inputs & spraying** | Product and dose only when the chemical + crop + target row exists in `dose_limits`, at or below its maximum; always states water volume and pre-harvest interval | `chemicals`, `dose_limits`, safety policy | 🔜 |
| **Safety check** | Runs on every answer before the farmer sees it: blocks banned or restricted chemicals (including local aliases such as "lal dawa"), doses above the limit, spraying before rain, loan or investment advice, other people's data, and numbers that do not appear in the tool results | `chemicals`, `dose_limits`, weather, the agents' tool results | 🔜 |

**How agents ask each other for information:** the orchestrator keeps a shared state, the LangGraph graph state. An agent that needs another agent's fact asks for it through the orchestrator. Example: inputs & spraying asks weather whether rain is expected before giving any spray advice.

**Expert hand-off:**
- Unsafe or uncertain questions create a ticket for the expert whose `domains` match (from `staff.csv`), or for the farmer's field officer.
- The farmer is told what happens next.

## 3. Models

| Need | Choice | Why | Status |
|---|---|---|---|
| LLM (orchestrator, answer writing, intent) | **Google Gemini** via `google-genai`, inside **LangGraph** | Handles all five languages and code-mixed text; supports tool calling; the same API also reads images | 🔜 (SDK installed) |
| Speech to text | **faster-whisper `small`**, run locally | Multilingual including Hindi, Marathi, Telugu and Tamil; runs on CPU; already downloaded. If accuracy is too low on Marathi, Telugu or Tamil, the eval will show it, and we'll move to a larger model | 🔜 (model cached) |
| Text to speech | **Meta MMS-TTS**, one model per language (`mms-tts-eng/hin/mar/tel/tam`) | Small, open, runs locally, covers all five languages. Only the English voice is downloaded so far | 🔜 |
| Embeddings | **intfloat/multilingual-e5-small** | Matches questions to documents across languages (an English question found the Hindi guide in tests); runs locally on CPU; 384 dimensions | ✅ |
| OCR | **Tesseract 5 (`eng`)** with denoising | Reads the one scanned document (English). Mean confidence 90.7%; all rates read correctly | ✅ |
| Photo | **Quality check** (brightness and blur, rule-based) before anything else, then **Gemini vision** for the leaf photo; unclear → expert | Asks for a retake on dark or blurry photos (the pack has test images); avoids training a disease model on too little data | 🔜 |

No models are trained or fine-tuned. Facts come from the tables, feeds and documents at answer time, so a model can't repeat stale or invented numbers.

## 4. Languages

The six language categories used in `eval/eval_questions.csv`:

| Code | Language | Text in/out | Voice in/out |
|---|---|---|---|
| `en` | English | ✅ / ✅ | 🔜 |
| `hi` | Hindi | ✅ / ✅ | 🔜 |
| `mr` | Marathi | ✅ / ✅ | 🔜 |
| `te` | Telugu | ✅ in / 🔜 out (English for now) | 🔜 |
| `ta` | Tamil | ✅ in / 🔜 out (English for now) | 🔜 |
| `hi-en` | Hinglish (code-mixed, romanised) | ✅ in / Hindi out | 🔜 |

- The answer language follows the farmer's question, then their `preferred_language` in `farmers.csv`.
- Local words (pest, chemical and crop names) are mapped through `glossary.csv` and the chemical aliases before tools are called.
- **Telugu and Tamil text needs a native-speaker check.** The pack says its Telugu and Tamil questions were machine-drafted. Any fixes will be logged.

## 5. Data rules

- **Numbers:** prices, doses, amounts, dates and stock come only from tool results (tables and feeds), never from the LLM. The safety check rejects any answer containing a number that is not in the tool results.
- **Sources:** every answer cites a table with its date, or a document with its section.
- **Current documents only:** search returns only documents marked current. The 2025 drip circular is stored but excluded, because the 2026 circular replaces it.
- **Stale data:** feed records past their time limit, or flagged stale, are answered with a caveat.
- **Privacy:**
  - Farmers see only their own records.
  - Field officers see only their district.
  - Experts see only escalated tickets in their domains.
  - The admin manages documents and users but does not see farmer records.
  - Names and phone numbers are masked in logs.
- **Data problems found so far:** README → "Data issues noticed so far".

## 6. Still to decide or measure
- Cost per question: measured once the LLM calls are in place (number of tokens per question × price per token), and reported in the final README.
- Which Gemini model tier and which STT model size: set by eval results on Marathi, Telugu and Tamil voice questions.
- Terraform target and CI pipeline: 6–7 Dec.
