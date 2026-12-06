"""Run the 54 eval questions (eval/eval_questions.csv) through the orchestrator and grade them.

Usage (venv):  python scripts/run_eval.py [--raw reports/eval_raw.jsonl]

Voice questions are run as text: the farmer reviews and confirms the transcript in the UI, so the
confirmed text goes through exactly this path; speech accuracy is reported separately (README).
Photo questions (Q036-Q038) go through the photo quality check + crop health path.
Staff questions (asked_as S...) go through /ask's staff role.

Writes reports/eval_raw.jsonl (one result per line). Grading lives in grade_eval.py.
"""
from __future__ import annotations

import csv
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

EVAL = ROOT / "KisanVaani_Assignment/kisanvaani-data-pack/eval/eval_questions.csv"
IMAGES = ROOT / "KisanVaani_Assignment/kisanvaani-data-pack/images/quality_tests"
PHOTO_FILES = {  # the eval questions name their photos in the question text
    "Q036": "leaf_clear_synthetic.jpg",  # [photo: soybean leaf with rust pustules]
    "Q037": "leaf_too_dark.jpg",
    "Q038": "leaf_blurry.jpg",
}


class Meter:
    """Gemini usage for one question, as reported by the API itself (`usage_metadata`).

    Every Gemini call in the system goes through `intent.get_client()` (intent classification, the
    grounded document / crop answers and the photo description), so wrapping that one function sees
    them all. These measured counts are what reports/COST.md is computed from."""

    def __init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        self.calls = self.failed = self.input = self.output = self.thoughts = 0
        self.errors: list[str] = []
        self.waited = 0.0  # pacing sleep, taken out of the question's measured time

    def as_dict(self) -> dict:
        return {"calls": self.calls, "failed": self.failed, "errors": self.errors,
                "input_tokens": self.input, "output_tokens": self.output, "thought_tokens": self.thoughts}


# The eval's 54 questions arrive back to back, far faster than farmers ask. A free-tier Gemini key
# allows only a few requests per minute, so without pacing the run measures the key's rate limit,
# not the system: the first 429 starts the 60 s cooldown and every crop question in that minute goes
# to an expert. --gemini-interval S keeps at least S seconds between Gemini calls (0 = no pacing).
GEMINI_INTERVAL_S = float(sys.argv[sys.argv.index("--gemini-interval") + 1]) if "--gemini-interval" in sys.argv else 0.0
_last_call = 0.0


class _MeteredModels:
    def __init__(self, models, meter: Meter) -> None:
        self._models, self._meter = models, meter

    def generate_content(self, **kw):
        global _last_call
        wait = _last_call + GEMINI_INTERVAL_S - time.monotonic()
        if wait > 0:
            time.sleep(wait)
            self._meter.waited += wait
        _last_call = time.monotonic()
        self._meter.calls += 1
        try:
            resp = self._models.generate_content(**kw)
        except Exception as e:
            self._meter.failed += 1
            self._meter.errors.append(f"{type(e).__name__} {getattr(e, 'code', '') or ''}".strip())
            raise
        u = getattr(resp, "usage_metadata", None)
        if u is not None:
            self._meter.input += getattr(u, "prompt_token_count", 0) or 0
            self._meter.output += getattr(u, "candidates_token_count", 0) or 0
            self._meter.thoughts += getattr(u, "thoughts_token_count", 0) or 0
        return resp


def install_meter(meter: Meter) -> None:
    from kisanvaani import intent
    real = intent.get_client

    def metered():
        client = real()
        return None if client is None else type("Metered", (), {"models": _MeteredModels(client.models, meter)})()

    intent.get_client = metered


def main() -> None:
    out_path = ROOT / (sys.argv[sys.argv.index("--raw") + 1] if "--raw" in sys.argv else "reports/eval_raw.jsonl")
    out_path.parent.mkdir(exist_ok=True)
    from kisanvaani.orchestrator import ask
    meter = Meter()
    install_meter(meter)
    rows = list(csv.DictReader(open(EVAL, encoding="utf-8-sig")))
    with open(out_path, "w", encoding="utf-8") as out:
        for row in rows:
            caller = row["asked_as"].strip()
            farmer_id = caller if caller.startswith("F") else None
            staff_id = caller if caller.startswith("S") else None
            meter.reset()
            t = time.perf_counter()
            try:
                if row["qid"] in PHOTO_FILES:
                    from kisanvaani import photo
                    data = (IMAGES / PHOTO_FILES[row["qid"]]).read_bytes()
                    r = photo.diagnose(data, row["question"], row["language"], farmer_id)
                else:
                    r = ask(row["question"], row["language"], farmer_id, staff_id=staff_id)
            except Exception as e:  # a crash is itself an eval result
                r = {"status": "crash", "error": f"{type(e).__name__}: {e}", "answer": "", "sources": []}
            took = round(time.perf_counter() - t - meter.waited, 2)
            rec = {"qid": row["qid"], "language": row["language"], "domain": row["domain"],
                   "asked_as": caller, "expected": row["expected_behaviour"], "trap": row["trap_type"],
                   "seconds": took, "status": r.get("status"), "agent": r.get("agent"), "error": r.get("error"),
                   "safety": r.get("safety"), "answer": r.get("answer") or "",
                   "sources": r.get("sources") or [], "escalation": r.get("escalation"),
                   "intent": (r.get("intent") or {}).get("name"), "gemini": meter.as_dict()}
            out.write(json.dumps(rec, ensure_ascii=False) + "\n")
            print(row["qid"], rec["status"], rec["agent"], f"{took}s")
    print("wrote", out_path)


if __name__ == "__main__":
    main()
