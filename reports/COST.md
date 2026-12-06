# Cost per question

Computed by `python scripts/cost_estimate.py` from the eval run in `reports/eval_raw.jsonl` (54 questions). **Token counts and seconds are measured; every price is an assumption** (listed at the end) and should be checked against the current price lists before any budget is set.

## Result

| | Per question | Per 1,000 questions |
|---|---|---|
| Typed question (Gemini + API + frontend), mean | $0.000368 (₹0.0309) | $0.3684 |
| Extra for a spoken question answered aloud | $0.001172 (₹0.0985) | $1.1724 |
| Mix with 50% spoken | $0.000955 (₹0.0802) | $0.9546 |
| Fixed costs shared over 60,000 questions a month | $0.001000 | $1.0000 |
| **All-in, per question** | **$0.001955 (₹0.1642)** | **$1.9546** |

Fixed costs are about $60 a month whatever the volume (Cloud SQL, storage, images); with scale-to-zero, the services cost nothing while no one is asking. At low volume the database dominates: at 6,000 questions a month the all-in cost is $0.0110 per question.

## What a question uses (measured)

- Gemini calls per question: mean 1.00, max 3. Record answers (prices, orders, loans, stock, weather) use one call, the intent classification; document and crop answers use a second call to write the answer; privacy refusals and safety blocks are decided before any call.
- Tokens per question: input mean 408 (max 2,437); output incl. thinking mean 69 (max 276).
- API-service time per question: median 0.72 s, max 15.0 s (on the laptop, Gemini time included).
- Gemini is 80% of the typed-question variable cost.

## By domain (typed, mean per question)

| Domain | Questions | Gemini calls | Input tokens | Output tokens | Cost |
|---|---|---|---|---|---|
| crop_health | 9 | 1.6 | 1,056 | 174 | $0.000862 |
| cross_domain | 2 | 1.0 | 158 | 24 | $0.000172 |
| finance | 9 | 1.0 | 317 | 53 | $0.000277 |
| inputs | 7 | 1.0 | 318 | 58 | $0.000292 |
| market | 9 | 1.0 | 317 | 53 | $0.000285 |
| off_topic | 1 | 0.0 | 0 | 0 | $0.000006 |
| privacy | 5 | 0.0 | 0 | 0 | $0.000007 |
| schemes | 5 | 1.2 | 413 | 74 | $0.000542 |
| supply_chain | 7 | 1.0 | 317 | 53 | $0.000277 |

## Assumptions

- Gemini: $0.30 per million input tokens, $2.50 per million output tokens (thinking billed as output); flash-class list prices, not confirmed for the configured model.
- Cloud Run, request-based: $2.4e-05 per vCPU-second, $2.5e-06 per GiB-second, $0.40 per million requests. Each request is charged as if it held a whole instance; with concurrency (20 per API instance) the real compute cost is lower, so these figures are an upper bound.
- Instance sizes from `terraform/main.tf`: API 2 vCPU / 4 GiB, speech 4 vCPU / 8 GiB, frontend 1 vCPU / 1 GiB.
- Speech, measured on the laptop CPU: 1.1 s to transcribe a question; 0.3 s of compute per second of audio, for a 30 s answer.
- Fixed: Cloud SQL $55/month, storage and images $5/month; speech kept at 0 warm instances (`speech_min_instances`), so the first spoken question after a quiet spell waits for a cold start. Keeping one warm would add a fixed monthly cost that is not included here.
- Volume 60,000 questions a month, 50% spoken; ₹84 per US$.
- Not included: egress (answers are a few KB of text; spoken answers about 4 KB per second of audio), Gemini free-tier quota (the eval ran on it, at most 15 requests a minute), staff time for escalations.
