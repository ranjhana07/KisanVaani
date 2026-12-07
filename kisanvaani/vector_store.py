"""ChromaDB storage and semantic search over the knowledge chunks.

Embeddings: intfloat/multilingual-e5-small (384-dim, local, covers en/hi/mr/te/ta),
computed here with sentence-transformers. e5 expects "query: " / "passage: " prefixes.

By default search only returns chunks from current documents (is_current=True), so
the superseded 2025 drip circular is never returned unless include_superseded=True.

Run:  python -m kisanvaani.vector_store            (rebuild the collection)
"""
from __future__ import annotations

from functools import lru_cache

import chromadb

from kisanvaani.config import get_settings
from kisanvaani.documents import Chunk, process_all

COLLECTION = "knowledge"


@lru_cache
def _model():
    from sentence_transformers import SentenceTransformer
    return SentenceTransformer(get_settings().embedding_model)


def embed(texts: list[str], kind: str) -> list[list[float]]:
    prefix = "query: " if kind == "query" else "passage: "
    vecs = _model().encode([prefix + t for t in texts], normalize_embeddings=True)
    return vecs.tolist()


def _client() -> chromadb.ClientAPI:
    path = get_settings().chroma_path
    path.mkdir(parents=True, exist_ok=True)
    return chromadb.PersistentClient(path=str(path))


def get_collection(client=None):
    client = client or _client()
    return client.get_or_create_collection(COLLECTION, metadata={"hnsw:space": "cosine"})


def tamil_places(chunk: Chunk) -> str:
    """"\nஇடங்கள்: <Tamil names>" for the places and states the chunk's own text names, in any script;
    "" when there are none. (Not added from the document's state tag: the same line on every chunk of a
    document made its sections look alike and pushed the right section down, e.g. eval Q032.)"""
    from kisanvaani.agents.vocab import places_in, tamil_name
    tamil = [t for t in (tamil_name(n) for n in places_in(chunk.text)) if t]
    return f"\nஇடங்கள்: {', '.join(tamil)}" if tamil else ""


def build_index(chunks: list[Chunk] | None = None) -> int:
    chunks = chunks if chunks is not None else process_all()
    client = _client()
    try:
        client.delete_collection(COLLECTION)
    except Exception:
        pass
    col = get_collection(client)
    # Embed title + section with the text so short sections keep their context, plus the Tamil names
    # of the chunk's states and places so Tamil questions find it. Stored text and citations are unchanged.
    docs_for_embedding = [f"{c.metadata['title']} - {c.metadata['section']}\n{c.text}{tamil_places(c)}"
                          for c in chunks]
    col.add(
        ids=[c.id for c in chunks],
        documents=[c.text for c in chunks],
        metadatas=[c.metadata for c in chunks],
        embeddings=embed(docs_for_embedding, "passage"),
    )
    count = col.count()
    from kisanvaani import question_bank
    question_bank.build_index(client)  # questions farmers could ask, linked to these chunks (if built)
    return count


def with_place_names(query: str) -> str:
    """Add the English names of places and states the question names in any script, so documents
    written in English or another script are still found ("இந்தோரில் ..." -> "... (Indore, Madhya Pradesh)")."""
    from kisanvaani.agents.vocab import places_in
    extra = [n for n in places_in(query) if n.lower() not in query.lower()]
    return f"{query} ({', '.join(extra)})" if extra else query


def named_states(query: str) -> set[str]:
    """States the question names, directly or through a district, in any script."""
    from kisanvaani.agents.vocab import STATES, places_in
    return {n for n in places_in(query) if n in STATES}


def _hit(doc: str, md: dict, score: float | None) -> dict:
    return {
        "text": doc,
        "score": None if score is None else round(score, 4),
        "doc_id": md["doc_id"],
        "title": md["title"],
        "section": md["section"],
        "path": md["path"],
        "language": md["language"],
        "version": md["version"],
        "effective_from": md["effective_from"],
        "is_current": md["is_current"],
        "extraction": md["extraction"],
        "crop": md.get("crop", ""),
        "domain": md.get("domain", ""),
        "state": md.get("state", ""),
        "citation": f"{md['title']} (v{md['version']}, {md['path']}), section: {md['section']}",
    }


RRF_K = 60  # reciprocal rank fusion: score = sum over result lists of 1 / (RRF_K + rank)
# The bank's vote counts twice a search list. Tuned on scripts/retrieval_benchmark.py (hit@1 of 40):
# weight 1 -> 36, 2 -> 39, 3 -> 38, 5 -> 37. Also searching with the matched bank questions' text made it
# worse (39 -> 30 at weight 2): that text pulls toward documents in its own script, as the farmer's does.
BANK_WEIGHT = 2.0


def search(query: str, k: int = 5, include_superseded: bool = False,
           where: dict | None = None, multi: bool = True) -> list[dict]:
    """Semantic search. `where` is an extra Chroma metadata filter (e.g. {"crop": "cotton"}),
    combined with the current-documents filter unless include_superseded=True.

    Multi-query (always on in the app): the question is searched in several phrasings
    (kisanvaani/question_bank.py: as asked, and with local terms in English), the closest questions
    in the question bank vote for the sections they were written for, and the lists are fused, so the section that the different ways
    of asking agree on ranks first. multi=False (only for scripts/retrieval_benchmark.py's comparison):
    one search with the question as asked."""
    col = get_collection()
    states = named_states(query)
    query = with_place_names(query)
    filters = ([] if include_superseded else [{"is_current": True}]) + ([where] if where else [])
    where = None if not filters else filters[0] if len(filters) == 1 else {"$and": filters}
    n = k * 10 if states else k  # extra candidates, since other states' documents are dropped below

    if not multi:
        res = col.query(query_embeddings=embed([query], "query"), n_results=n, where=where,
                        include=["documents", "metadatas", "distances"])
        hits = [_hit(d, m, 1 - s) for d, m, s in zip(res["documents"][0], res["metadatas"][0], res["distances"][0])]
        return _in_states(hits, states)[:k]

    from kisanvaani import question_bank
    queries = question_bank.variants(query)
    vectors = embed(queries, "query")
    bank = [b for b in question_bank.similar(vectors[0]) if question_bank.same_crops(b["question"], query)]
    n = max(n, k * 3)
    res = col.query(query_embeddings=vectors, n_results=n, where=where,
                    include=["documents", "metadatas", "distances"])
    records: dict[str, tuple[str, dict]] = {}
    best: dict[str, float] = {}
    fused: dict[str, float] = {}
    for ids, docs, mds, dists in zip(res["ids"], res["documents"], res["metadatas"], res["distances"]):
        for rank, (cid, doc, md, dist) in enumerate(zip(ids, docs, mds, dists)):
            records[cid] = (doc, md)
            best[cid] = max(best.get(cid, -1.0), 1 - dist)
            fused[cid] = fused.get(cid, 0.0) + 1 / (RRF_K + rank)
    # the sections the matched bank questions were written for: one more ranked list
    voted = list(dict.fromkeys(b["chunk_id"] for b in bank))
    if voted:
        got = col.get(ids=voted, where=where, include=["documents", "metadatas"])  # same filters apply
        allowed = set(got["ids"])
        for cid, doc, md in zip(got["ids"], got["documents"], got["metadatas"]):
            records.setdefault(cid, (doc, md))
        for rank, cid in enumerate(c for c in voted if c in allowed):
            fused[cid] = fused.get(cid, 0.0) + BANK_WEIGHT / (RRF_K + rank)
    order = sorted(fused, key=lambda c: (-fused[c], -best.get(c, 0.0)))
    hits = [_hit(*records[c], best.get(c)) for c in order]
    return _in_states(hits, states)[:k]


def _in_states(hits: list[dict], states: set[str]) -> list[dict]:
    """The question names a place: keep documents for its state or for all states."""
    if not states:
        return hits
    return [h for h in hits if not h["state"] or h["state"] == "ALL" or states & set(h["state"].split("|"))]


def index_count() -> int:
    return get_collection().count()


if __name__ == "__main__":
    n = build_index()
    print(f"Indexed {n} chunks into Chroma collection '{COLLECTION}' at {get_settings().chroma_path}")
