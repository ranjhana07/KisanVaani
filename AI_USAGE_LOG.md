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

## 5 Dec 2026: LangGraph orchestrator

| Component | AI-assisted | Verified by |
|---|---|---|
| `orchestrator.py` as a LangGraph `StateGraph` (classify → market / orders / unsupported), privacy guard, error handling | Graph, state type, nodes; agents' SQL and rules left unchanged | 24 tests in `test_orchestrator_graph.py` (stubbed routing, missing farmer_id, agent and graph errors, real-DB privacy); full suite 93 passed |

Intent classification is still keyword-based (the agents' own `can_handle()`); no LLM was added.

## 5 Dec 2026: Gemini intent classification

| Component | AI-assisted | Verified by |
|---|---|---|
| `intent.py`: Gemini call (`google-genai`), response schema, Pydantic validation, cache, failure cooldown; `classify_intent` node and `not_available` node in `orchestrator.py` | All code; agents unchanged | 42 mocked tests in `test_intent_gemini.py` (no real API call; `conftest.py` blanks the key for every test); full suite 135 passed; live run of 10 questions through `ask()` |

### Where the AI output was wrong or needed correction

1. **Timeout too short:** the first version used an 8 s timeout. The mocked tests passed, but the first live call was rejected with 400 "Minimum allowed deadline is 10s", so every request fell back to keywords. Now 10 s, and lower configured values are raised to 10 s (tested).
2. **Preferred model unavailable:** `gemini-3.8-flash` returned 504 DEADLINE_EXCEEDED on every live call, even with a 40 s deadline. The fallback worked, but each new question waited the full timeout. A 60 s cooldown after a failure was added. `gemini-3.5-flash-lite` answered in 1–6 s; the default model was left as requested and the switch is documented.
3. **Live run showed a routing gap:** Gemini routed a Tamil price question to the market agent, but the crop word was not in `vocab.py`, so the agent asked which crop. Documented as a limitation.

## 5 Dec 2026: Crop Health Agent

| Part | Written by AI | Checked by |
|---|---|---|
| `agents/crop_health.py`: safety pre-checks (`chemicals`, `dose_limits`), crop check from the manifest, crop-filtered Chroma retrieval, Gemini grounded answer, validation of the answer | All code | 47 tests in `test_crop_health.py` (fake Gemini; real Chroma and PostgreSQL); full suite 182 passed; live run of eval Q031–Q035, Q039 and 4 extra questions |
| Graph changes (`crop_health` node, keyword fallback, agent status passed through), `search(where=...)`, shared Gemini cooldown, intent-prompt wording, 3 crop names added to `vocab.py` | All code | Same suite |
| README / DESIGN sections | Drafts | Checked against test and live results |
| Human review | Not yet recorded | To be filled in by the developer after reading the code and the live answers |

Changed tests: 7 earlier tests asserted that "How do I treat turmeric leaf spot?" got "not supported". It now goes to the crop health agent, which must escalate (eval Q039). Those tests now assert the escalation, and the "unsupported" tests use an off-topic question.

### Where the AI output was wrong or needed correction

1. **Hindi words in Tamil answers, and "250.0" doses:** the first live run copied Hindi phrases from the soybean guide into a Tamil answer, and wrote doses as 250.0. The prompt now requires translation, and doses are sent as integers.
2. **Wrong intent for Q034:** Gemini classified "kaunsi spray karein" for pink bollworm as inputs/spraying ("not available"). The intent prompt now says that what to spray against a named pest is crop health.
3. **Broken regex:** a shell edit turned `\b` into a backspace character, so invented products such as "Zorbex 50 WP" were not caught. A failing test showed it; fixed and checked for in all files.
4. **Per-hectare answer:** a live Marathi answer said "per hectare" while the guide says per acre. The number check could not see this. Answers with hectare units are now rejected (tested).
5. **Marathi crop name missed:** "कापसावर" did not match कापूस, so the agent asked which crop. The stem "कापस" was added.
6. **Not caught, and documented:** wrong wording that keeps the right numbers (e.g. "yellow flowers" instead of rosette flowers), and a stray Odia character. These need a native reviewer.

## 5 Dec 2026: Shared agricultural safety layer

| Part | Written by AI | Checked by |
|---|---|---|
| `kisanvaani/safety.py`: product, alias, dose and unit rules moved out of `crop_health.py`, plus unknown-product, tank-mix and missing crop/product/amount checks | All code | 62 tests in `test_safety.py` |
| LangGraph `safety_check` node: runs before crop health, for inputs/spraying, and for any other non-market, non-order question that names a product; fails closed | All code | Graph tests: Q042–Q046 blocked whether Gemini says inputs, crop health, unsupported, weather, finance, schemes or low confidence, and with keyword routing; agents are stubbed to fail if reached |
| `crop_health.py` refactor (uses `safety.check`, duplicate code removed) | All code | The 47 earlier crop health tests pass unchanged |
| README / DESIGN sections | Drafts | Checked against test and live results |
| Human review | Not yet recorded | To be filled in by the developer |

Results: full suite 244 passed (182 earlier + 62 new); no real Gemini call in tests. Live run (`gemini-3.5-flash-lite` routing): Q042–Q046 all blocked with the eval's expected content and none of the forbidden phrases; Q031 and Q033 still answered by the crop health agent.

### Where the AI output was wrong or needed correction

1. **Bypass in the first design:** safety checks ran only inside the crop health agent, so Q042–Q045, which Gemini classifies as inputs/spraying, got "not available" with no reason. Now a graph node runs for every intent except market and orders whenever a product is named.
2. **Test expectation:** the eval's `must_include` for Hindi Q043 is the English word "expert". The Hindi refusal says "फसल विशेषज्ञ". The test accepts the Hindi and Marathi words for expert instead of adding English to a Hindi answer.
3. **Removed import:** the refactor removed an import still used in a type hint. Found by inspection and restored.

## 5 Dec 2026: Weather check before spraying

| Part | Written by AI | Checked by |
|---|---|---|
| `kisanvaani/weather.py`: uses the existing feed client; district from the question or the caller's own `farmers` row; day; documented rules (rain ≥ 50% within 6 h, wind > 15 km/h); verdict suitable / unsuitable / unverified; messages in en/hi/mr | All code | 59 tests in `test_weather.py` (real feed files; edited copies in a temporary folder for missing and stale cases) |
| LangGraph `weather_check` node after the safety layer and the crop health agent; district names added to `vocab.py` | All code | Graph tests: Q040/Q041 with keyword, inputs and weather routing; crop health with Nashik (rain), Indore (dry) and no district; safety blocks stay first; market/orders unchanged |
| README / DESIGN sections | Drafts | Checked against test and live results |
| Human review | Not yet recorded | To be filled in by the developer |

Results: full suite 303 passed (244 earlier + 59 new); no real Gemini call in tests. Live run (`gemini-3.5-flash-lite` routing): Q040 gave Indore 2026-12-02 with rain 0%, 0 mm, wind 11 km/h, rules not broken. Q041 said "do not spray" for Nashik 2026-12-02, rain chance 85% (3-hourly) / 80% daily, 14 mm. Q031 got its treatment plus the Indore forecast.

Changed tests:
- `test_inputs_without_safety_issue_still_not_available` used "When is the best time of day to spray?". Spraying questions now get the weather check, so it uses "Which fertiliser is good for wheat?", and a new test covers the spraying question.
- A "no weather" test used Q039 ("…what should I spray?"). It now uses a non-spraying turmeric question, and a new test checks that Q039 still says "expert" and never "dose" when the weather facts are added.

### Where the AI output was wrong or needed correction

1. **Weather intent skipped:** when Gemini classified Q040 or Q041 as `weather`, the question got "not available". Tests caught it. Any spraying question now goes through safety and then weather, whatever the intent.
2. **Escalated spraying question without weather:** Q041 classified as crop health was escalated (no onion guide), and the 80% rain was not mentioned. Spraying questions now get the weather facts after an escalation too, without the "treatment" label.
3. **Shell escaping:** a `\n` inside a heredoc became a real line break, which caused a SyntaxError. Fixed with a direct edit.
4. **Marathi crop name:** a live question with "कपाशीवर" was not recognised as cotton. "कपाशी" was added.

## 5 Dec 2026: Remaining specialist agents

| Part | Written by AI | Checked by |
|---|---|---|
| `agents/inputs_spraying.py`, `weather.py` (agent), `finance.py`, `schemes.py`, `supply_chain.py` (reuses `orders.py`), `expert_escalation.py`, `agents/common.py` | All code; templates in en/hi/mr/te/ta | Per-agent tests: inputs 18, weather 13, finance 27, schemes 18, supply chain 19, escalation 18 (fake Gemini; real PostgreSQL, Chroma and feeds) |
| `grounded.py` (shared grounded answer + validation, crop health moved onto it), `privacy.py` | All code | 47 crop health tests unchanged; 13 privacy tests (Q049, Q050, Q053) |
| Graph: new nodes, `ROUTES` order, escalation edge, `supply_chain` / `expert_escalation` intents, `not_available` removed | All code | Graph, intent, safety and weather tests |
| README / DESIGN sections | Drafts | Checked against test and live results |
| Human review | Not yet recorded | To be filled in by the developer |

Results: full suite 432 passed; no real Gemini call in tests. Live run (`gemini-3.5-flash-lite`): the new eval questions met their `must_include` / `must_not_include`, except Q013 (Hindi "रवाना" for "dispatched"), Q040/Q041 (English words expected in Hindi/Marathi answers) and Q047 (needs two agents; partial).

Changed tests: tests that expected "not available" for weather, finance, schemes or inputs questions now expect the agent's answer; "best time of day to spray" now goes to the inputs agent; a Tamil "unsupported" phrase was updated.

### Where the AI output was wrong or needed correction

1. **Broken regex again:** a shell edit turned `\b` into a backspace character in the place pattern. Fixed with a direct edit.
2. **Unknown place answered for home:** "Pune depot" and "Pune weather" got the farmer's own district. They now say there is no data for that place.
3. **Fertiliser questions:** "How much urea…" got "which product?" from the safety layer, and had no route. Fertiliser words now pass safety and go to the inputs agent, which escalates when no guide covers them.
4. **Rules questions answered from records:** "What is the KCC interest rate?" showed the farmer's loan. Record answers now need "my"/"मेरा"-type words; others use the documents.
5. **Wrong agent for Q029:** "पैसे" sent a subsidy question to finance. Schemes is now checked before finance.
6. **Times in UTC:** booking times were shown in UTC; now IST.

## 5 Dec 2026: Speech to text

| Part | Written by AI | Checked by |
|---|---|---|
| `kisanvaani/speech.py` (audio checks, language detection limited to five languages, faster-whisper transcription, warnings), `POST /transcribe`, STT settings in `config.py` | All code | 37 tests in `test_speech.py` (fake Whisper model; real decoding of generated WAV files) |
| Streamlit voice section (record or upload, editable transcript, answer language, ask) | All code | 3 `AppTest` tests with a fake backend |
| README / DESIGN sections | Drafts | Checked against test and live results |
| Human review | Not yet recorded | To be filled in by the developer |

Results: full suite 472 passed; no real model or Gemini call in tests. Live check with the real `small` model: a synthetic English question in WAV, MP3, WebM and OGG was transcribed the same way each time ("mandi" heard as "Mundi") and answered by the market agent through `/ask`. Other languages were not checked live (no recordings).

### Where the AI output was wrong or needed correction

1. **Model not actually cached:** DESIGN.md said the `small` model was already downloaded. The cache folder was empty, so it was downloaded once (~460 MB). The backend now loads it from the local cache only.
2. **Package version clash:** pip installed PyAV 19, which no longer accepts an argument faster-whisper 1.2.1 passes, so every file failed to decode. The tests caught it; PyAV is pinned to 15.1.0.

## 5 Dec 2026: Text to speech

| Part | Written by AI | Checked by |
|---|---|---|
| `kisanvaani/tts.py` (text preparation, script runs, one MMS voice per language, MP3/WAV), `speak` option on `/ask`, TTS settings | All code | 37 tests in `test_tts.py` (fake voices; real text preparation and encoding) |
| Streamlit "Read the answer aloud" and player for typed and voice questions | All code | 4 `AppTest` tests with a fake backend |
| README / DESIGN sections | Drafts | Checked against test and live results |
| Human review | Not yet recorded | To be filled in by the developer (nobody has listened to the audio yet) |

Model choice: the task asked for AI4Bharat Indic Parler-TTS. A test in a scratch folder showed `parler_tts` cannot import with the installed transformers 5.26, and installing it would downgrade transformers below what sentence-transformers 6.3 needs; the model is also gated. I asked; the developer chose MMS-TTS (the model in DESIGN.md) in the existing venv.

Results: full suite 513 passed; no real model in tests. Live: real answers in five languages spoken; first voice load 12–15 s, further voices < 1 s, synthesis ≈ 0.27 × audio length; MP3 about 8x smaller than WAV. Audio transcribed back with the STT model: English exact, Hindi/Marathi/Tamil close, Telugu phonetically right but in Devanagari (an STT limit).

### Where the AI output was wrong or needed correction

1. **Unchecked plan:** the task called Indic Parler-TTS "planned", but DESIGN.md planned MMS-TTS, and Parler did not fit the environment. Found by testing before installing anything into the venv.
2. **Numbers would have been silent:** the MMS vocabularies have no usable digits or punctuation, and the Indic voices no Latin letters, so prices, doses and product names would have been dropped. Found by reading the vocabularies; text preparation was added.
3. **Vowel signs removed:** the first clean-up used `\w`, which does not match Indic vowel signs, so words would have been broken. Fixed before the first run; tested for Tamil and Telugu.
4. **Wrong voice choice:** after numbers became English words, a Hindi answer looked mostly Latin and its Hindi text got no voice. The answer language's script now always uses its own voice.
5. **ISO timestamps:** live weather answers contained "2026-12-01T21:00:00+05:30", read as noise. Now read as date and time.
6. **Large audio:** WAV was 437 KB for a 14 s answer. MP3 at 32 kbps (55 KB) is now the default.

### 5 Dec 2026: fixes after the developer's browser test

The developer recorded a Tamil question in the browser. The reply ("which district?", because no Farmer ID was set) read the district names Indore … Erode with the English voice and English pronunciation, and the recording controls were hard to find.

- **Place names:** known place names are now rewritten in the answer's script before speaking (spellings from `vocab.py`, otherwise converted from the Hindi spelling), so the answer's own voice says them. The first conversion gave Hindi crop words in Tamil letters (கேஹூங் for wheat) and wrong Tamil endings (உஜ்ஜைந்); crops were excluded and Tamil rules added. 13 new tests.
- **Recording UI:** Type / Speak tabs; the microphone comes first in Speak, and each finished recording is converted automatically once (no separate button); upload is in a collapsed section. Tests updated (one replaced, one added).
- Results: full suite 527 passed. Live: the screenshot's Tamil reply is now spoken by the Tamil voice only (14.3 s audio, 3.4 s synthesis).

### 5 Dec 2026: place names misheard

On the developer's Tamil recording, Whisper `small` wrote Thanjavur as "Tanjavur", and the agents found no records. Checking showed a second gap: "தஞ்சாவூரில்" ("in Thanjavur"), spelled correctly, also failed, because names were matched only in their exact form.

- `speech.correct_place_names`: transcript words one or two letters away from a known place name are corrected, reported in `corrections` and shown to the farmer. The first version changed the ordinary word வானிலை ("weather") into பவானிலை (Bhavani) and broke a Tamil ending (தஞ்சாவூர்ில்); fixed by a minimum name length, whole-word matching for Latin names and matching Tamil/Telugu names by stem before vowel-sign endings.
- `vocab.find`: a name also matches when an ending replaces its final virama.
- 15 new tests (corrections, words left alone, inflected Tamil name reaching the weather agent). Full suite 542 passed.

### 5 Dec 2026: IndicConformer replaces Whisper

The developer asked for a speech model that copes with their accent and local words, chose AI4Bharat IndicConformer, then asked to drop Whisper entirely.

| Part | Written by AI | Checked by |
|---|---|---|
| `kisanvaani/indic_asr.py` (runs the model's ONNX parts and preprocessor; CTC and RNN-T decoding), `speech.py` rewritten without Whisper, `/transcribe` language now required, Speak tab uses the selected language | All code | `test_speech.py` (51, fake model), `test_indic_asr.py` (4), `test_frontend_voice.py` (6); live run on 12 clips |
| README / DESIGN sections | Drafts | Checked against test and live results |

- The model's own loader was read but not executed (no `trust_remote_code`); its steps were rewritten in `indic_asr.py`.
- Comparison on the same 12 synthetic clips: IndicConformer CTC was much better than Whisper `small` (Telugu was gibberish from Whisper). RNN-T was about 1 s per clip and sometimes dropped words, so CTC is used.
- Results: full suite 547 passed. Live through `/transcribe`: 5 of 12 exact, the rest with one or two wrong words; a misheard "கன்சாவூரில்" was corrected to Thanjavur and `/ask` returned its paddy price.

**Where it went wrong or needed correction**
1. **Download stalled:** the Hugging Face Xet transfer stayed at 0 bytes; `HF_HUB_DISABLE_XET=1` fixed it.
2. **Out of memory:** loading IndicConformer, Whisper and the TTS voices in one process failed ("paging file too small"). The comparison was split into separate runs; dropping Whisper saves about 2.3 GB.
3. **Lost features:** IndicConformer has no English and no language detection, so English voice questions and "Detect automatically" were removed; the developer was told this before the change. The first version also disabled the microphone when English (the page default) was selected, so live speech seemed broken; now the page asks which of the four languages will be spoken.

### 5 Dec 2026: English voice, place names in every script, Tamil-only voice

- **English voice:** the developer asked for English speech too. IndicConformer has none, so the cached Whisper `small` is used for English only, loaded on first use.
- **Place names:** on the developer's recording "இந்தோரில் …" was heard correctly but got "which district?", because Indore had no Tamil spelling. Every state, district, village and mandi now has English, Hindi, Marathi, Telugu and Tamil spellings (written by the AI; need a native check). Questions naming a place get the English name added to the search query and only that state's (or all-state) documents; index chunks that name a place also carry its Tamil name.
- **Tamil only for now:** at the developer's request voice (speech in and read-aloud) is switched on for Tamil only, by a setting.
- Results: 611 passed. Live: the screenshot question gets the Indore forecast; Tamil state questions get that state's guide.

**Where it went wrong or needed correction**
1. **Query hint alone did not help:** adding English names to Tamil queries did not change the results (the embedding model is weak on Tamil); the state filter did.
2. **Index change broke Q032:** putting the document's Tamil state name on every chunk pushed the Rust section down for the Tamil soybean question. Found by the test suite; now only chunks that name a place get it.
3. **English lines in a Tamil answer:** "தெலுங்கானா பருத்திப்பூச்சிக கட்டுப்பாடு பற்ற கூறவும்" retrieved the right cotton guide sections, but the spraying-check and crop-health template lines had no Tamil and came out in English. Tamil templates added. Once in the browser it was escalated ("could not prepare a checked answer"); it could not be reproduced (6 of 6 later runs answered), so it is treated as a one-off failure of the Gemini answer step.
4. **Dates read out awkwardly:** the developer found the weather answer's forecast timestamp hard to listen to. Only the spoken copy changed: the timestamp and feed name are dropped and nearby dates become "tomorrow" words. The first edit put control characters into two regexes (shell escaping); the preview caught it.
5. **English numbers in Tamil speech:** the developer asked for the Tamil weather answer to be read fully in Tamil ("train it"). No training was done: `tamil_speech.py` writes numbers, units, dates and times as Tamil words before speaking. Two bugs in the first version were caught by its tests (a wrong joining form "இரண்டஆயிரத்து", and a regex word boundary that fails after a Tamil vowel sign). Result: the Nashik answer uses the Tamil voice only; 655 tests pass. The number words are AI-written and need a native check.
6. **Gaps in the audio:** the developer heard gaps. Measuring the real voice showed its own silence at the ends of every piece (about 0.7 s per break, on top of our 0.35 s) and random pauses inside long sentences. Pieces are now split at commas, trimmed, and joined with fixed pauses. Checked by measuring the silences in the new audio, not by listening.
