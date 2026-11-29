"""Search: Postgres FTS + pgvector semantic retrieval (see search/search.py)."""
from fastapi import APIRouter

from search.search import build_fts_query

router = APIRouter()


@router.get("/")
def search(q: str, mode: str = "fts", limit: int = 20):
    """mode=fts (Postgres full-text) or semantic (pgvector; falls back to fts when no embedding)."""
    return {"query": q, "mode": mode, "limit": limit,
            "fts_query": build_fts_query(q),
            "results": [],
            "note": "wire to DB in production; see search/search.py for SQL"}
