"""Build the question bank for multi-query retrieval: data/question_bank.json.

For every knowledge section (the chunks in the vector store), Gemini writes the questions a farmer
might ask that the section answers, in several phrasings and in all five app languages (plus
romanised Hinglish). Only document text is sent: no farmer data, no tables.

Each question is stored with the id of the section it came from. kisanvaani/question_bank.py indexes
them, and at question time the bank questions closest to the farmer's question become extra search
queries (multi-query retrieval), so the same question asked in a different way, word or language
still finds the right section.

The file is written once and kept in the repo, so it can be reviewed and the app never needs Gemini
to build it. Re-run after the knowledge documents change:

    python scripts/build_question_bank.py [--interval 4.5] [--only DOC_ID]
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from kisanvaani.config import get_settings  # noqa: E402

OUT = ROOT / "data" / "question_bank.json"
LANGS = {"en": "English", "hi": "Hindi", "mr": "Marathi", "te": "Telugu", "ta": "Tamil",
         "hi-en": "romanised Hindi mixed with English words (Hinglish, Latin letters)"}
PER_LANG = 3

PROMPT = """You help build a search index for a farmers' voice assistant in India.
You get one section of a cooperative's document. Write the questions a farmer could ask that THIS
section answers, the way farmers really ask: short, spoken, everyday words, local crop and pest names,
sometimes without the technical term. For each language give {n} different phrasings of different
questions the section answers (not word-for-word translations of each other).
Rules: only questions this section's text answers; no numbers, doses or facts that are not in the text;
no farmer names, IDs or personal details. Return JSON only."""


def schema() -> dict:
    return {
        "type": "object",
        "properties": {lang: {"type": "array", "items": {"type": "string", "maxLength": 200},
                              "minItems": 1, "maxItems": PER_LANG + 1} for lang in LANGS},
        "required": list(LANGS),
        "additionalProperties": False,
    }


def sections() -> list[dict]:
    from kisanvaani.vector_store import get_collection
    got = get_collection().get(include=["documents", "metadatas"])
    return [{"chunk_id": i, "doc_id": m["doc_id"], "title": m["title"], "section": m["section"], "text": d}
            for i, d, m in zip(got["ids"], got["documents"], got["metadatas"])]


def ask_gemini(client, section: dict) -> dict[str, list[str]]:
    from google.genai import types
    payload = {"document": section["title"], "section": section["section"], "text": section["text"],
               "languages": LANGS}
    resp = client.models.generate_content(
        model=get_settings().gemini_model,
        contents=json.dumps(payload, ensure_ascii=False),
        config=types.GenerateContentConfig(system_instruction=PROMPT.format(n=PER_LANG), temperature=0.4,
                                           response_mime_type="application/json",
                                           response_json_schema=schema()),
    )
    data = json.loads(resp.text)
    return {lang: [q.strip() for q in data.get(lang, []) if q and q.strip()][:PER_LANG + 1] for lang in LANGS}


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--interval", type=float, default=4.5, help="seconds between Gemini calls (free tier: 15/min)")
    p.add_argument("--only", help="rebuild one document's sections (doc_id), keep the rest")
    args = p.parse_args()

    from kisanvaani import intent
    client = intent.get_client()
    if client is None:
        print("No Gemini client (GEMINI_API_KEY not set).")
        return 1
    bank = json.loads(OUT.read_text(encoding="utf-8")) if OUT.exists() else {"questions": []}
    todo = [s for s in sections() if not args.only or s["doc_id"] == args.only]
    done_ids = {s["chunk_id"] for s in todo}
    bank["questions"] = [q for q in bank["questions"] if q["chunk_id"] not in done_ids]
    failed = []
    for n, s in enumerate(todo, 1):
        for attempt in (1, 2, 3):
            try:
                qs = ask_gemini(client, s)
                break
            except Exception as e:  # rate limit, server error, bad JSON: wait and retry
                print(f"  {s['chunk_id']}: {type(e).__name__} {getattr(e, 'code', '')}; attempt {attempt}")
                time.sleep(args.interval * 4 * attempt)
        else:
            failed.append(s["chunk_id"])
            continue
        for lang, items in qs.items():
            bank["questions"] += [{"question": q, "language": lang, "chunk_id": s["chunk_id"],
                                   "doc_id": s["doc_id"], "section": s["section"]} for q in items]
        print(f"[{n}/{len(todo)}] {s['doc_id']} / {s['section']}: {sum(map(len, qs.values()))} questions")
        OUT.parent.mkdir(parents=True, exist_ok=True)
        OUT.write_text(json.dumps(bank, ensure_ascii=False, indent=1), encoding="utf-8")  # keep progress
        time.sleep(args.interval)
    bank["model"] = get_settings().gemini_model
    bank["sections"] = len({q["chunk_id"] for q in bank["questions"]})
    OUT.write_text(json.dumps(bank, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"{len(bank['questions'])} questions for {bank['sections']} sections -> {OUT}"
          + (f"; failed: {failed}" if failed else ""))
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
