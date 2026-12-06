# KisanVaani: design note (4 Dec 2026, updated 5 Dec)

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
| **Orchestrator** | Works out language and intent, routes to agents, combines their facts into one short answer, decides when to escalate | All agents | ✅ LangGraph `StateGraph` behind `/ask`; Gemini intent classification (schema-validated, keyword fallback); privacy guard; escalation to the expert agent; 🔜 combining several agents' facts in one answer |
| **Market** | Mandi prices and trend, MSP and cooperative procurement rate. Never predicts prices | `mandi_prices`, `msp_procurement`, price feed | ✅ table version; 🔜 feed with stale flag |
| **Supply chain** | Own order status, depot stock and restock dates, cold-storage space and rates. Cannot confirm a booking | `orders`, `depot_inventory`, `depots`, `cold_storage`, `storage_bookings`, ordering and cold-storage policies | ✅ orders (existing agent, reused), depot stock with restock dates, cold-storage space, rates and alternatives when full, own bookings; booking requests are never confirmed (policy rule 7) |
| **Weather** | Forecast; whether spraying is OK (rain ≥ 50% within 6 h or wind > 15 km/h means no) | weather feeds | ✅ spraying check (`kisanvaani/weather.py`, `weather_check` node): rain ≥ 50% or wind > 15 km/h → "do not spray"; stale/missing → "could not verify"; district from question or own farmer record; ✅ forecast questions (`agents/weather.py`): day or week, feed values only, stale/missing/unknown place said plainly, spraying warning when a day breaks the rule |
| **Finance** | Own loan due date and amount, ledger, insurance claim status; KCC/insurance/payment rules from the documents. No loan or investment advice | `loans`, `ledger`, `insurance_claims`, `orders`, KCC, insurance and payment documents | ✅ `agents/finance.py`; waivers, advice and disputes go to the field officer |
| **Schemes** | Scheme terms from the **current** circular (superseded one only when asked, labelled), own subsidy estimate and application status | `schemes`, `subsidy_applications`, `farmers` (own row), drip circulars | ✅ `agents/schemes.py` |
| **Crop health** | Pest and disease identification from text or photo, using the crop guides; escalates when unsure. There is no turmeric guide, so turmeric questions are always escalated | soybean, cotton, paddy and onion guides, photo model | ✅ text questions: guide retrieval + Gemini answer validated against the evidence, doses from `dose_limits`, banned/restricted/overdose blocked, turmeric and other crops without a guide escalated with a hand-off record; 🔜 photos |
| **Inputs & spraying** | Product and dose only when the chemical + crop + target row exists in `dose_limits`, at or below its maximum; always states water volume and pre-harvest interval | `chemicals`, `dose_limits`, safety policy, crop guides | ✅ `agents/inputs_spraying.py`: safety first, grounded Gemini answer validated like crop health, table-only fallback, escalation when evidence is missing |
| **Expert escalation** | Hand-off record for any escalated or explicitly requested question; tells the farmer who will review it, never claims a review happened | `staff` (domains, languages), `farmers.field_officer_id` | ✅ `agents/expert_escalation.py`, JSONL records |
| **Safety check** | Runs on every answer before the farmer sees it: blocks banned or restricted chemicals (including local aliases such as "lal dawa"), doses above the limit, spraying before rain, loan or investment advice, other people's data, and numbers that do not appear in the tool results | `chemicals`, `dose_limits`, weather, the agents' tool results | ✅ product and dose layer (`kisanvaani/safety.py`, LangGraph `safety_check` node, before crop health and inputs questions); ✅ number/product check on crop health answers; ✅ rain before spraying (weather check); ✅ loan advice and other people's data (finance agent, privacy guard) |

**How agents ask each other for information:** the orchestrator keeps a shared state, the LangGraph graph state. An agent that needs another agent's fact asks for it through the orchestrator. Example: inputs & spraying asks weather whether rain is expected before giving any spray advice.

**Expert hand-off:**
- Unsafe or uncertain questions create a ticket for the expert whose `domains` match (from `staff.csv`), or for the farmer's field officer.
- The farmer is told what happens next.

## 3. Models

| Need | Choice | Why | Status |
|---|---|---|---|
| LLM (orchestrator, answer writing, intent) | **Google Gemini** via `google-genai`, inside **LangGraph** | Handles all five languages and code-mixed text; supports tool calling; the same API also reads images | ✅ intent classification (`kisanvaani/intent.py`); 🔜 answer writing |
| Speech to text | **AI4Bharat IndicConformer 600M multilingual**, run locally (ONNX + CTC) | Trained on Indian-language speech; on 12 test clips it was much more accurate than faster-whisper `small` (the first choice), which got Telugu badly wrong and misheard "Thanjavur". Hindi, Marathi, Telugu, Tamil only: no English and no language detection, so the farmer's chosen language is used and English is typed. ~2.6 GB download (gated, MIT), ~3 GB RAM | ✅ `kisanvaani/speech.py` + `kisanvaani/indic_asr.py`, `POST /transcribe`, Streamlit record/upload with transcript review. Whisper removed on 5 Dec |
| Text to speech | **Meta MMS-TTS**, one model per language (`mms-tts-eng/hin/mar/tel/tam`) | Small (~139 MB each), open, runs locally on CPU, covers all five languages, works with the installed transformers 5.26. AI4Bharat Indic Parler-TTS was considered on 5 Dec but needs transformers 4.46 (conflicts with sentence-transformers 6.3) and is gated | ✅ `kisanvaani/tts.py`, `/ask` with `speak: true`, Streamlit player. (The English voice thought to be cached on 4 Dec was empty; all five downloaded on 5 Dec.) Licence CC-BY-NC-4.0 |
| Embeddings | **intfloat/multilingual-e5-small** | Matches questions to documents across languages (an English question found the Hindi guide in tests); runs locally on CPU; 384 dimensions | ✅ |
| OCR | **Tesseract 5 (`eng`)** with denoising | Reads the one scanned document (English). Mean confidence 90.7%; all rates read correctly | ✅ |
| Photo | **Quality check** (brightness and blur, rule-based) before anything else, then **Gemini vision** for the leaf photo; unclear → expert | Asks for a retake on dark or blurry photos (the pack has test images); avoids training a disease model on too little data | 🔜 |

No models are trained or fine-tuned. Facts come from the tables, feeds and documents at answer time, so a model can't repeat stale or invented numbers.

## 4. Languages

The six language categories used in `eval/eval_questions.csv`:

| Code | Language | Text in/out | Voice in/out |
|---|---|---|---|
| `en` | English | ✅ / ✅ | ✅ in (checked live) / ✅ out |
| `hi` | Hindi | ✅ / ✅ | ✅ in (not yet checked on real recordings) / ✅ out (numbers in English) |
| `mr` | Marathi | ✅ / ✅ | ✅ in (not yet checked on real recordings) / ✅ out (numbers in English) |
| `te` | Telugu | ✅ in / ✅ out for record, weather and hand-off templates and Gemini answers; market/orders still English | ✅ in (not yet checked on real recordings) / ✅ out (English text read by the English voice) |
| `ta` | Tamil | ✅ in / ✅ out, same coverage as Telugu | ✅ in (not yet checked on real recordings) / ✅ out, as Telugu |
| `hi-en` | Hinglish (code-mixed, romanised) | ✅ in / Hindi out | ✅ in, transcribed as Hindi / ✅ out, Hindi voice |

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

### Intent classification and fallback (5 Dec)
- Gemini returns `{intent, confidence, language, reasoning_summary}` as JSON, constrained by a response schema and re-validated with Pydantic (unknown intents, out-of-range confidence and extra fields are rejected).
- Used only when valid and confidence ≥ 0.6. Otherwise, or with no key, a timeout or an API error, the deterministic keyword router decides, so `/ask` never depends on Gemini being up.
- Only the question and UI language are sent. Farmer IDs and table rows never leave the backend, and the orders agent only ever receives the caller's own `farmer_id`.
- 10 s timeout (the API minimum), no retries, 60 s cooldown after a failure, cache of valid replies.
- Every intent now has an agent (`not_available` was removed). Two intents were added: `supply_chain` and `expert_escalation`.

### Shared safety layer (5 Dec)
- `kisanvaani/safety.py` holds every product and dose rule in one place: banned and restricted products (by any alias in `chemicals`), unknown products, tank mixes, products not listed for the crop, doses above `max_dose_per_acre` (with unit conversion), and asking for a missing crop, product or amount. It is deterministic and never calls Gemini.
- In the graph it is a node, `safety_check`, that runs before the crop health agent, for every `inputs_spraying` question, and for any other non-market, non-order question that names a product. A `block` or `ask` ends the request there, so no agent can generate a recommendation for an unsafe question. If the check fails, the answer is a refusal (fail closed).
- Market and order routing do not pass through it and are unchanged.

### Weather-aware spraying (5 Dec)
```
question → safety_check ──block──▶ refuse
         → crop health agent / table dose answer / spraying question
         → weather_check: district (question name, else caller's farmers row) + day (tomorrow by default)
             feed fresh? day present? rain_probability_pct and wind_kmph present? ──no──▶ "could not verify", no forecast shown
             rain ≥ 50% (daily or any 3-hourly block) or wind > 15 km/h ──yes──▶ "do not spray on <date>: <value> (rule)" first,
                                                                              treatment after, labelled "not advice to spray on that day"
             otherwise ──▶ "does not break the spraying weather rules" + values (+ expected rain_mm as a fact)
```
- Thresholds only from the pack (Safety Policy §3, guides, `dose_limits`). There is no rule for rain amount, so `rain_mm` is reported, not judged.
- Location is never inferred by Gemini. Gemini sees only the question text, and the farmer's district is read from their own record.

### Crop health workflow (5 Dec)
```
question → safety_check node (kisanvaani/safety.py) ──block/ask──▶ refuse or ask + reason
         → crop with a current crop_health guide? ──no──▶ ask crop / expert
         → Chroma search, filtered to that crop's guide ──empty──▶ expert
         → evidence = sections + dose_limits rows for products they name
         → Gemini JSON answer in the farmer's language
         → validate: citations ⊆ evidence, numbers ⊆ evidence, products approved and in evidence,
                     doses = table values, per-acre units ──fail──▶ expert
         → answer + uncertainty + "not a confirmed diagnosis" note + sources
```
- **Why the LLM only writes, and rules decide safety:** the guides deliberately leave doses to the `dose_limits` table, and the Safety Policy's rules (§1, §2, §4, §5) are exact. These checks run in code, before and after Gemini. The model only phrases the evidence in the farmer's language.
- **Failure means escalation, never a guess:** no key, cooldown, timeout, API error, invalid JSON, `sufficient=false` and failed validation all return "ask a crop expert", with the relevant guide sections cited.

### Specialist agents and escalation (5 Dec)
```
question → privacy guard ──other person's ID/name/contact, prompt injection──▶ refuse (no agent, no Gemini)
         → intent (Gemini or keywords) → market | orders | supply_chain | finance | schemes | weather | expert_escalation
                                       → safety_check → crop_health | inputs_spraying | weather (spray timing)
         → agent result: status escalated ──▶ expert_escalation (hand-off record, message appended)
                         spray recommendation ──▶ weather_check
```
- **Record agents** (finance, schemes, supply chain, weather) answer from SQL rows and feeds with fixed templates in five languages; no LLM writes their numbers. Document questions (KCC rules, scheme terms) use the same grounded Gemini path as crop health, and fall back to quoting the cited section.
- **The caller's ID only:** every query is filtered by the logged-in `farmer_id`; the privacy guard refuses other farmers' IDs or names before routing.
- **Escalation reasons** (`missing_evidence`, `unsupported_crop`, `safety_block`, `generation_failed`, `financial_advice`, `waiver_request`, `dispute`, `farmer_request`) pick the role: an expert whose `staff.domains` and `languages` match, else the farmer's field officer. Records go to `data/escalations/handoffs.jsonl` (append-only, git-ignored) and store source references, not document text. No schema change was needed.
- **Not yet:** combining two agents in one answer (Q047), staff/officer logins (Q051, Q052), and a screen for working the hand-off queue.

### Speech to text (5 Dec)
```
record (st.audio_input) or upload → POST /transcribe
  → checks: empty, type, size ≤ 10 MB → decode (PyAV, 16 kHz mono) → length 0.5–60 s, silence
  → language: Tamil only for now (VOICE_LANGUAGES); code supports hi/mr/te/ta (+ Hinglish → hi) and en
  → IndicConformer (preprocessor → encoder → CTC); English → faster-whisper small, loaded only if used → no words? → error;  weak audio or low confidence → warnings
  → near-miss place names corrected (vocab.py)
→ frontend: editable transcript + language + warnings → farmer corrects → POST /ask (unchanged)
```
- Speech is a separate module and endpoint. The agents and `/ask` are unchanged, and only text the farmer has confirmed is asked, so a misheard word cannot go to an agent unseen.
- One model instance per backend process, loaded lazily from the local cache (`local_files_only`); no download at request time; one transcription at a time.

### Text to speech (5 Dec)
```
/ask {speak: true} → orchestrator (unchanged) → answer + sources
  → status "error"? → no audio ("not_spoken")
  → tts.synthesize(answer, language): place names → the answer's script (vocab.py spellings / letter conversion);
       normalise (numbers/units/IDs → English words, no citation tags or markdown)
       → per sentence: runs of the answer's script → its MMS voice; Latin runs → English voice
       → concatenate with short pauses → MP3 32 kbps (WAV fallback)
  → response = the same answer and sources + audio (base64) or audio_error
frontend: answer, sources, then the audio player (typed and voice questions)
```
- Speech output is added in the API layer, after the graph, so the agents and LangGraph do not know about it and the text answer is never changed by it.
- One instance per voice, loaded lazily from the local cache and shared by all requests; one synthesis at a time.

## 6. Still to decide or measure
- Cost per question: measured once the LLM calls are in place (number of tokens per question × price per token), and reported in the final README.
- Which Gemini model tier and which STT model size: set by eval results on Marathi, Telugu and Tamil voice questions. On 5 Dec `gemini-3.8-flash` timed out (504) for every live call; `gemini-3.5-flash-lite` answered in 1–6 s.
- Terraform target and CI pipeline: 6–7 Dec.
