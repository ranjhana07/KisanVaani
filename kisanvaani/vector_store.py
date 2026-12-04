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


def build_index(chunks: list[Chunk] | None = None) -> int:
    chunks = chunks if chunks is not None else process_all()
    client = _client()
    try:
        client.delete_collection(COLLECTION)
    except Exception:
        pass
    col = get_collection(client)
    # Embed title + section with the text so short sections keep their context.
    docs_for_embedding = [f"{c.metadata['title']} - {c.metadata['section']}\n{c.text}" for c in chunks]
    col.add(
        ids=[c.id for c in chunks],
        documents=[c.text for c in chunks],
        metadatas=[c.metadata for c in chunks],
        embeddings=embed(docs_for_embedding, "passage"),
    )
    return col.count()


def search(query: str, k: int = 5, include_superseded: bool = False) -> list[dict]:
    col = get_collection()
    where = None if include_superseded else {"is_current": True}
    res = col.query(query_embeddings=embed([query], "query"), n_results=k, where=where,
                    include=["documents", "metadatas", "distances"])
    hits = []
    for doc, md, dist in zip(res["documents"][0], res["metadatas"][0], res["distances"][0]):
        hits.append({
            "text": doc,
            "score": round(1 - dist, 4),
            "doc_id": md["doc_id"],
            "title": md["title"],
            "section": md["section"],
            "path": md["path"],
            "language": md["language"],
            "version": md["version"],
            "effective_from": md["effective_from"],
            "is_current": md["is_current"],
            "extraction": md["extraction"],
            "citation": f"{md['title']} (v{md['version']}, {md['path']}), section: {md['section']}",
        })
    return hits


def index_count() -> int:
    return get_collection().count()


if __name__ == "__main__":
    n = build_index()
    print(f"Indexed {n} chunks into Chroma collection '{COLLECTION}' at {get_settings().chroma_path}")
