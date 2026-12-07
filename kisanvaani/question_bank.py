"""Multi-query retrieval: the ways one question can be asked.

A farmer's question is searched as several queries, and vector_store.search() fuses the results
(reciprocal rank fusion), so a section found by several phrasings of the question ranks first:

  1. the question as asked (with English names of the places it names, as before);
  2. the question with local terms explained from the data pack's glossary
     ("गुलाबी सुंडी" -> "pink bollworm"; romanised "gulabi sundi" too) and crops named in English;
  3. the closest questions in the question bank: questions farmers could ask, written for every
     knowledge section in several phrasings and all five languages (scripts/build_question_bank.py).
     The sections the matched bank questions were written for get a vote of their own, weighted
     twice a search list (vector_store.BANK_WEIGHT). This is what finds an English document for a
     Telugu or Hindi question: the farmer's own words pull toward documents in the same script.

No Gemini call is made at question time: the bank is built once, offline, and kept in the repo.
"""
from __future__ import annotations

import csv
import json
import logging
import re
from functools import lru_cache

from kisanvaani.config import get_settings

log = logging.getLogger(__name__)

COLLECTION = "questions"
BANK_MATCHES = 8        # bank questions looked at per farmer question
BANK_MIN_SCORE = 0.86   # cosine similarity (e5) below which a bank question is not the same question


# ---- 2. glossary and crop names ----------------------------------------------------------------

@lru_cache(maxsize=1)
def glossary() -> list[tuple[str, str]]:
    """(term as farmers say it, English meaning), native script and romanised, longest first."""
    path = get_settings().data_pack / "structured" / "glossary.csv"
    pairs: list[tuple[str, str]] = []
    try:
        with path.open(encoding="utf-8") as f:
            for row in csv.DictReader(f):
                for term in (row["term"], row.get("romanised") or ""):
                    if term.strip():
                        pairs.append((term.strip().lower(), row["english"].strip()))
    except OSError:
        log.warning("glossary not found at %s", path)
    return sorted(set(pairs), key=lambda p: -len(p[0]))


def _has(term: str, text: str) -> bool:
    if term.isascii():  # romanised: a whole word ("sundi", not inside "sundial")
        return re.search(rf"(?<![a-z]){re.escape(term)}(?![a-z])", text) is not None
    return term in text


def english_terms(question: str) -> list[str]:
    """English words for the local terms and crops the question names, in any script."""
    from kisanvaani.agents.vocab import COMMODITIES, find
    q = question.lower()
    terms: list[str] = []
    for term, english in glossary():
        if _has(term, q) and english not in terms:
            terms.append(english)
    for crop in find(question, COMMODITIES):
        if crop not in q and crop not in terms:
            terms.append(crop)
    return terms


def variants(question: str) -> list[str]:
    """The question as asked, then the question with its local terms in English (if any)."""
    out = [question]
    terms = english_terms(question)
    if terms:
        out.append(f"{question} ({', '.join(terms)})")
    return out


# ---- 3. the question bank ----------------------------------------------------------------------

def same_crops(bank_question: str, question: str) -> bool:
    """A bank question that names a crop ("onion cold storage") speaks for the farmer's question only
    if the farmer named that crop too; otherwise a crop guide outvotes the general document."""
    from kisanvaani.agents.vocab import COMMODITIES, find
    return set(find(bank_question, COMMODITIES)) <= set(find(question, COMMODITIES))


def load_bank() -> list[dict]:
    path = get_settings().question_bank_path
    if not path.exists():
        return []
    return json.loads(path.read_text(encoding="utf-8")).get("questions", [])


def build_index(client=None) -> int:
    """(Re)build the Chroma collection of bank questions. 0 when there is no bank file."""
    from kisanvaani.vector_store import _client, embed
    client = client or _client()
    try:
        client.delete_collection(COLLECTION)
    except Exception:
        pass
    bank = load_bank()
    if not bank:
        return 0
    col = client.get_or_create_collection(COLLECTION, metadata={"hnsw:space": "cosine"})
    # question-to-question similarity: both sides are embedded as e5 queries
    col.add(ids=[f"q{i:05d}" for i in range(len(bank))],
            documents=[b["question"] for b in bank],
            metadatas=[{"chunk_id": b["chunk_id"], "doc_id": b["doc_id"], "language": b["language"]} for b in bank],
            embeddings=embed([b["question"] for b in bank], "query"))
    return col.count()


_checked = False


def collection():
    """The bank collection, built on first use if the bank file exists but was never indexed."""
    global _checked
    from kisanvaani.vector_store import _client
    client = _client()
    col = client.get_or_create_collection(COLLECTION, metadata={"hnsw:space": "cosine"})
    if not _checked:
        _checked = True
        if col.count() == 0 and load_bank():
            log.info("indexing the question bank (%d questions)", build_index(client))
            col = client.get_or_create_collection(COLLECTION, metadata={"hnsw:space": "cosine"})
    return col


def similar(query_vector: list[float], n: int = BANK_MATCHES) -> list[dict]:
    """Bank questions closest to the farmer's question: [{question, chunk_id, score}], best first,
    only those similar enough to be the same question asked another way."""
    try:
        col = collection()
        if col.count() == 0:
            return []
        res = col.query(query_embeddings=[query_vector], n_results=min(n, col.count()),
                        include=["documents", "metadatas", "distances"])
    except Exception as e:  # a missing or broken bank never stops retrieval
        log.warning("question bank lookup failed: %s", type(e).__name__)
        return []
    out = []
    for q, md, dist in zip(res["documents"][0], res["metadatas"][0], res["distances"][0]):
        score = 1 - dist
        if score >= BANK_MIN_SCORE:
            out.append({"question": q, "chunk_id": md["chunk_id"], "score": round(score, 4)})
    return out
