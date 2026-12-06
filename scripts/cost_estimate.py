"""Cost per question, from measured usage and stated unit prices.

Usage (venv):  python scripts/cost_estimate.py     (after scripts/run_eval.py) -> reports/COST.md

MEASURED (from reports/eval_raw.jsonl, written by run_eval.py):
  - Gemini input / output / thinking tokens per question, as reported by the API (`usage_metadata`)
  - seconds of API-service work per question (pacing waits excluded)
MEASURED EARLIER on the development laptop's CPU (README, "Speech to text" / "Text to speech"):
  - speech to text: 0.8-1.1 s per clip after loading
  - text to speech: about 0.25-0.3 s of compute per second of audio; answers were 14-43 s of audio
ASSUMED (edit PRICES / VOLUME below; check them against the provider's current price list):
  - every unit price, and the monthly question volume used to share out the fixed costs
"""
from __future__ import annotations

import json
import statistics
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RAW = ROOT / "reports/eval_raw.jsonl"
REPORT = ROOT / "reports/COST.md"

# ---- ASSUMPTIONS: unit prices in US$ (not verified against a live price list) -----------------
PRICES = {
    # Gemini, per million tokens. Flash-class list prices; thinking tokens are billed as output.
    "gemini_input_per_m": 0.30,
    "gemini_output_per_m": 2.50,
    # Cloud Run, request-based billing (CPU only while a request is handled).
    "run_vcpu_second": 0.000024,
    "run_gib_second": 0.0000025,
    "run_request": 0.40 / 1_000_000,
    # Fixed monthly costs (Terraform defaults)
    "cloud_sql_month": 55.0,          # db-custom-1-3840, zonal, 10 GB SSD, backups
    "storage_and_registry_month": 5.0,  # buckets (~5 GB of models, data pack, index) + images
}
USD_TO_INR = 84.0          # assumption, for the farmer-facing reader
VOLUME_PER_MONTH = 60_000  # assumption: e.g. 5,000 members asking 3 questions a week
VOICE_SHARE = 0.5          # assumption: half of the questions are spoken and answered aloud

# Container sizes from terraform/main.tf
API = {"vcpu": 2, "gib": 4}
SPEECH = {"vcpu": 4, "gib": 8}
FRONTEND = {"vcpu": 1, "gib": 1}

# Measured on the laptop (README); cloud vCPUs may be slower or faster
STT_SECONDS = 1.1                  # upper end of 0.8-1.1 s
TTS_SECONDS_PER_AUDIO_SECOND = 0.3  # upper end of 0.25-0.3
AUDIO_SECONDS = 30                 # a typical answer read aloud (measured range 14-43 s)
FRONTEND_SECONDS = 0.2             # assumption: Streamlit's share per question


def run_cost(seconds: float, size: dict) -> float:
    """Cloud Run cost of one request holding a whole instance (an upper bound: with concurrency,
    several requests share an instance's CPU and memory)."""
    return seconds * (size["vcpu"] * PRICES["run_vcpu_second"] + size["gib"] * PRICES["run_gib_second"]) \
        + PRICES["run_request"]


def gemini_cost(g: dict) -> float:
    return (g.get("input_tokens", 0) * PRICES["gemini_input_per_m"]
            + (g.get("output_tokens", 0) + g.get("thought_tokens", 0)) * PRICES["gemini_output_per_m"]) / 1e6


def main() -> None:
    rows = [json.loads(line) for line in open(RAW, encoding="utf-8")]
    per_q = []
    for r in rows:
        g = r.get("gemini") or {}
        per_q.append({"qid": r["qid"], "domain": r["domain"], "agent": r.get("agent") or "-",
                      "calls": g.get("calls", 0), "in": g.get("input_tokens", 0),
                      "out": g.get("output_tokens", 0) + g.get("thought_tokens", 0),
                      "seconds": r["seconds"], "gemini": gemini_cost(g),
                      "api": run_cost(r["seconds"], API) + run_cost(FRONTEND_SECONDS, FRONTEND)})
    typed = [q["gemini"] + q["api"] for q in per_q]
    speech_extra = run_cost(STT_SECONDS, SPEECH) + run_cost(TTS_SECONDS_PER_AUDIO_SECOND * AUDIO_SECONDS, SPEECH)
    mean_typed = statistics.mean(typed)
    mean_mixed = mean_typed + VOICE_SHARE * speech_extra
    fixed = PRICES["cloud_sql_month"] + PRICES["storage_and_registry_month"]
    fixed_per_q = fixed / VOLUME_PER_MONTH
    total = mean_mixed + fixed_per_q

    def usd(x: float) -> str:
        return f"${x:.6f}" if x < 0.01 else f"${x:.4f}"

    def inr(x: float) -> str:
        return f"₹{x * USD_TO_INR:.4f}"

    by_domain = defaultdict(list)
    for q in per_q:
        by_domain[q["domain"]].append(q)

    lines = [
        "# Cost per question", "",
        "Computed by `python scripts/cost_estimate.py` from the eval run in `reports/eval_raw.jsonl` "
        "(54 questions). **Token counts and seconds are measured; every price is an assumption** (listed at "
        "the end) and should be checked against the current price lists before any budget is set.", "",
        "## Result", "",
        "| | Per question | Per 1,000 questions |", "|---|---|---|",
        f"| Typed question (Gemini + API + frontend), mean | {usd(mean_typed)} ({inr(mean_typed)}) | "
        f"{usd(mean_typed * 1000)} |",
        f"| Extra for a spoken question answered aloud | {usd(speech_extra)} ({inr(speech_extra)}) | "
        f"{usd(speech_extra * 1000)} |",
        f"| Mix with {VOICE_SHARE:.0%} spoken | {usd(mean_mixed)} ({inr(mean_mixed)}) | {usd(mean_mixed * 1000)} |",
        f"| Fixed costs shared over {VOLUME_PER_MONTH:,} questions a month | {usd(fixed_per_q)} | "
        f"{usd(fixed_per_q * 1000)} |",
        f"| **All-in, per question** | **{usd(total)} ({inr(total)})** | **{usd(total * 1000)}** |", "",
        f"Fixed costs are about ${fixed:.0f} a month whatever the volume (Cloud SQL, storage, images); with "
        "scale-to-zero, the services cost nothing while no one is asking. At low volume the database "
        f"dominates: at {VOLUME_PER_MONTH // 10:,} questions a month the all-in cost is "
        f"{usd(mean_mixed + fixed / (VOLUME_PER_MONTH / 10))} per question.", "",
        "## What a question uses (measured)", "",
        f"- Gemini calls per question: mean {statistics.mean(q['calls'] for q in per_q):.2f}, "
        f"max {max(q['calls'] for q in per_q)}. Record answers (prices, orders, loans, stock, weather) use "
        "one call, the intent classification; document and crop answers use a second call to write the "
        "answer; privacy refusals and safety blocks are decided before any call.",
        f"- Tokens per question: input mean {statistics.mean(q['in'] for q in per_q):,.0f} "
        f"(max {max(q['in'] for q in per_q):,}); output incl. thinking mean "
        f"{statistics.mean(q['out'] for q in per_q):,.0f} (max {max(q['out'] for q in per_q):,}).",
        f"- API-service time per question: median {statistics.median(q['seconds'] for q in per_q):.2f} s, "
        f"max {max(q['seconds'] for q in per_q):.1f} s (on the laptop, Gemini time included).",
        f"- Gemini is {sum(q['gemini'] for q in per_q) / sum(t for t in typed):.0%} of the typed-question "
        "variable cost.", "",
        "## By domain (typed, mean per question)", "",
        "| Domain | Questions | Gemini calls | Input tokens | Output tokens | Cost |", "|---|---|---|---|---|---|"]
    for dom in sorted(by_domain):
        qs = by_domain[dom]
        lines.append(f"| {dom} | {len(qs)} | {statistics.mean(q['calls'] for q in qs):.1f} | "
                     f"{statistics.mean(q['in'] for q in qs):,.0f} | {statistics.mean(q['out'] for q in qs):,.0f} | "
                     f"{usd(statistics.mean(q['gemini'] + q['api'] for q in qs))} |")
    lines += [
        "", "## Assumptions", "",
        f"- Gemini: ${PRICES['gemini_input_per_m']:.2f} per million input tokens, "
        f"${PRICES['gemini_output_per_m']:.2f} per million output tokens (thinking billed as output); "
        "flash-class list prices, not confirmed for the configured model.",
        f"- Cloud Run, request-based: ${PRICES['run_vcpu_second']} per vCPU-second, "
        f"${PRICES['run_gib_second']} per GiB-second, ${PRICES['run_request'] * 1e6:.2f} per million requests. "
        "Each request is charged as if it held a whole instance; with concurrency (20 per API instance) "
        "the real compute cost is lower, so these figures are an upper bound.",
        f"- Instance sizes from `terraform/main.tf`: API {API['vcpu']} vCPU / {API['gib']} GiB, speech "
        f"{SPEECH['vcpu']} vCPU / {SPEECH['gib']} GiB, frontend {FRONTEND['vcpu']} vCPU / {FRONTEND['gib']} GiB.",
        f"- Speech, measured on the laptop CPU: {STT_SECONDS} s to transcribe a question; "
        f"{TTS_SECONDS_PER_AUDIO_SECOND} s of compute per second of audio, for a {AUDIO_SECONDS} s answer.",
        f"- Fixed: Cloud SQL ${PRICES['cloud_sql_month']:.0f}/month, storage and images "
        f"${PRICES['storage_and_registry_month']:.0f}/month; speech kept at 0 warm instances "
        "(`speech_min_instances`), so the first spoken question after a quiet spell waits for a cold start. "
        "Keeping one warm would add a fixed monthly cost that is not included here.",
        f"- Volume {VOLUME_PER_MONTH:,} questions a month, {VOICE_SHARE:.0%} spoken; ₹{USD_TO_INR:.0f} per US$.",
        "- Not included: egress (answers are a few KB of text; spoken answers about 4 KB per second of audio), "
        "Gemini free-tier quota (the eval ran on it, at most 15 requests a minute), staff time for escalations.",
    ]
    REPORT.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"typed {usd(mean_typed)}, spoken extra {usd(speech_extra)}, all-in {usd(total)} per question")
    print("wrote", REPORT)


if __name__ == "__main__":
    main()
