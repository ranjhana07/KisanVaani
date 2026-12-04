"""KisanVaani backend - interim checkpoint (4 Dec 2026).

Endpoints:
  GET  /health   liveness + database and vector store checks (counts only)
  POST /ask      farmer question -> orchestrator -> agent (mandi prices, own order status)
  POST /search   semantic search over current knowledge documents, with citations

Not here yet: LLM answers, real login/roles. /ask returns order data only for the
farmer_id given, and only that farmer's own rows. No endpoint lists farmer records.

Run:  uvicorn backend.main:app --port 8000
"""
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

from kisanvaani.db import check_database

app = FastAPI(title="KisanVaani API", version="0.1.0-checkpoint")

SUPPORTED_LANGUAGES = {"en", "hi", "mr", "te", "ta", "hi-en"}


def _check_vector_store() -> dict:
    try:
        from kisanvaani.vector_store import index_count
        return {"status": "ok", "chunks_indexed": index_count()}
    except Exception as e:
        return {"status": "error", "error": type(e).__name__}


@app.get("/health")
def health() -> dict:
    db, vs = check_database(), _check_vector_store()
    overall = "ok" if db["status"] == "ok" and vs["status"] == "ok" else "degraded"
    return {"status": overall, "service": "kisanvaani-backend", "database": db, "vector_store": vs}


class SearchRequest(BaseModel):
    question: str = Field(min_length=2, max_length=500)
    language: str = "en"
    k: int = Field(default=3, ge=1, le=10)


class AskRequest(BaseModel):
    question: str = Field(min_length=2, max_length=500)
    language: str = "en"
    # Stand-in for login (planned for the 5 Dec checkpoint): the caller's farmer ID.
    farmer_id: str | None = Field(default=None, pattern=r"^F\d{4}$")


@app.post("/ask")
def ask_question(req: AskRequest) -> dict:
    """Single entry point for farmer questions; the orchestrator picks the agent."""
    if req.language not in SUPPORTED_LANGUAGES:
        raise HTTPException(422, f"language must be one of {sorted(SUPPORTED_LANGUAGES)}")
    from kisanvaani.orchestrator import ask
    return {"question": req.question, "language": req.language,
            **ask(req.question, req.language, req.farmer_id)}


@app.post("/search")
def search_documents(req: SearchRequest) -> dict:
    if req.language not in SUPPORTED_LANGUAGES:
        raise HTTPException(422, f"language must be one of {sorted(SUPPORTED_LANGUAGES)}")
    from kisanvaani.vector_store import search
    hits = search(req.question, k=req.k)  # current documents only
    return {
        "question": req.question,
        "language": req.language,
        "note": "Document retrieval only. Answer generation is not implemented at this checkpoint.",
        "results": hits,
    }
