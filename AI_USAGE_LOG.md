# AI usage log

**Tool:** an AI coding assistant in VS Code. It wrote most of the code, tests and first drafts of the docs.

**My part:**
- I set the scope and the constraints for each step.
- I chose the models.
- I tested the product myself in the browser.
- I did not accept any change until tests or a live run had checked it.

This log covers only the places where AI use mattered: what the AI built, the decisions I made instead of the AI, and the errors that were caught before they reached a farmer.

## How I worked with the AI

- **Constraints first.** Every task started with rules the AI had to keep:
  - Gemini, the speech models and the TTS voices are fakes in every automated test, so there are no live calls in the suite.
  - No farmer data goes to Gemini.
  - Never modify the source CSVs or the schema.
  - API keys stay out of code, logs and the frontend.
  - Never weaken an existing test to make the suite pass.
- **Proof, not claims.** Every change had to come with tests. Live runs checked what mocks cannot: real Gemini, real audio and the browser.
- **The brief as the spec.** Each task was checked against the brief's requirements 1–11. Eval disagreements were traced back to the CSVs, not argued away.

## My design contributions

**Multi-query retrieval (my design; the AI implemented it):**
- **Start with one question.** When retrieval was failing, I had the AI make one failing question work end to end before changing anything general.
- **The design.** Farmers ask the same thing in many ways: local pest names, romanised Hindi, mixed languages. One embedding of the question as typed misses many of these. My design:
  - list in advance the questions that could be asked about each knowledge section;
  - search with several versions of the incoming question;
  - combine the results.
- **What the AI built from it:**
  - an offline builder that wrote 1,188 example questions for the 66 sections, in five languages;
  - a second query with local terms explained from the pack's glossary;
  - reciprocal rank fusion, where sections that match the example questions get an extra vote.
- **Always on.** I had the AI remove its off-switch so multi-query cannot be turned off by mistake.
- **Result:** the right document ranks first for 98% of the 40 benchmark questions, up from 62%. It is in the top 3 for 100%, up from 70%.

**Chunking speech for natural audio (I found the problem and set the rules):**
- I listened to the Tamil answers in the browser and heard gaps.
- I set the fix: split the text at natural pauses, and never split a number. For example, "29.7" must stay in one piece, or the voice pauses in the middle of a temperature.
- The AI measured the voice's own silences, which were about 0.7 s per break. It then:
  - split sentences at commas, colons and brackets;
  - trimmed each piece;
  - joined the pieces with fixed pauses;
  - added the rule that a decimal point or comma is never inside a number piece.
- Checked by measuring the silences in the new audio and by tests.

## Decisions I made where the AI's plan was wrong or weaker

| Decision | Why |
|---|---|
| **TTS:** MMS-TTS instead of the planned Indic Parler-TTS | Parler could not import with the installed transformers. Installing it would have downgraded a library that retrieval depends on, and the model is gated. This was tested in a scratch folder before touching the venv. |
| **Speech to text:** AI4Bharat IndicConformer instead of Whisper | On the same 12 clips, Whisper `small` turned Telugu into gibberish and IndicConformer did much better. I chose CTC decoding over RNN-T because RNN-T took about 1 s a clip and dropped words. Whisper is kept only for English, which IndicConformer does not cover. |
| **Gemini model:** `gemini-3.5-flash-lite` instead of the preferred model | The preferred model timed out on every live call. I added a 60 s cooldown after any failure so a broken model never makes farmers wait for the full timeout each time. |
| **Safety as a graph node, not inside one agent** | In the AI's first design, the checks ran only inside the crop-health agent. Questions Gemini sent to other agents skipped them. |
| **Paced eval runs** | The free-tier key refuses the 16th call in a minute. Unpaced, the eval measured the rate limit, not the system: 45 of 54 questions escalated. |

## What the AI built, and how it was verified

| Area | AI-written | Verified by |
|---|---|---|
| Data layer: CSV → Postgres, OCR of the scanned circular, ChromaDB index | All code | Row counts match every CSV. OCR read every rate and amount correctly after preprocessing. |
| LangGraph orchestrator, Gemini intent classification, the specialist agents, shared safety layer, weather-before-spraying rule, privacy guard, expert escalation | All code | Agent, graph and safety tests with fake Gemini. Safety tests also run on the real Postgres, Chroma and feeds. Live eval runs. |
| Speech: IndicConformer ONNX runner (written from the model's loader without running its remote code), place-name correction, MMS-TTS with number and date words for each language | All code | Fake-model tests. Live transcription of real clips. Generated audio transcribed back and the silences measured. |
| Multi-query retrieval: glossary expansion plus a question bank, merged by rank fusion | All code | A hand-written 40-question benchmark in 5 languages that does not reuse the question bank. |
| Streamlit farmer app and staff dashboard (6 languages, one chat box for typing and voice, phone and desktop layouts), backend warm-up at startup | All code | AppTest tests with a fake backend. Headless-browser screenshots at 1440 px and 390 px. A live question run end to end. |
| Docker, GitHub Actions CI, Terraform, reports | Drafts | The CI's safety-gate job runs the safety and privacy tests first, and a failure fails the build. The report figures come from the eval runs. |

## Results

- **Eval:** 53 of 54 pass. Safety 7/7, with 0 unsafe answers reaching a farmer. Privacy 5/5, with 0 leaks. Details are in [reports/EVALUATION.md](reports/EVALUATION.md).
- **The one fail, Q047:** the eval expects ₹1,720. `mandi_prices.csv` has ₹1,670 for the date the question asks about, and the report shows this.
- **Retrieval, right document ranked first:** 62% with a single query, 98% with multi-query. In the top 3: 70% vs 100%.
- **Tests:** 968 pass.
- **First answer after a backend start:** 23.6 s before the warm-up, 4.3 s after.

## Where the AI was wrong, and how it was caught

**Safety and correctness:**
1. **Safety bypass.** The first design missed the dose and banned-product checks for questions routed to other agents. Caught by graph tests with each possible Gemini intent. It is now a node that fails closed.
2. **Invented advice.** An order reply said "confirm with the depot", which no pack document says. I caught it in review. Every advice sentence must now cite a document section.
3. **Misleading routing.** "Procurement rate for wheat" (Q009) got a mandi price because of the word "rate". It now uses `msp_procurement`.
4. **Wrong units.** A live Marathi answer said "per hectare" where the guide says per acre. The number check could not catch it, so answers with hectare units are now rejected.
5. **Records instead of rules.** "What is the KCC interest rate?" showed the farmer's own loan. Record answers now require "my"-type words in the question.

**Engineering:**

6. **Short timeout.** The 8 s Gemini timeout passed every mocked test, but the live API rejected it ("Minimum allowed deadline is 10s"), so every request quietly fell back to keywords. Only a live run showed it.
7. **Library version clash.** pip pulled PyAV 19, which broke audio decoding in faster-whisper. The tests caught it, and PyAV is pinned.
8. **Silent numbers and broken words in TTS.** The voices have no digits and no Latin letters, so prices and doses would have been dropped. A regex using `\w` would also have split Indic vowel signs. Both were found by reading the voice vocabularies before the first run.
9. **Shell escaping.** Twice, a shell edit turned `\b` into a backspace character, which silently disabled the invented-product check. A failing test caught it, and all files were then checked for it.
10. **Retrieval regression.** Putting the document's Tamil state name on every chunk pushed the right section down for Tamil Q032. The suite caught it. The tag now goes only on chunks that name a place.
11. **Lost UI input.** On the staff dashboard, changing the language reset the navigation radio and dropped the user's click. AppTest found it. It is fixed with a separate widget key per language.

**Still needs a native speaker:** the Tamil, Telugu and Marathi number words and place spellings were written by the AI. They pass the tests and the transcribe-back checks, but no native speaker has reviewed them.
