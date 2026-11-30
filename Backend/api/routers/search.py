"""Search: Postgres FTS + pgvector semantic retrieval (see search/search.py)."""
from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from api.deps import get_db
from api.routers.papers import paper_to_dict
from models import Paper
from search.search import build_fts_query, search_papers

router = APIRouter()


@router.get("/")
def search(q: str, mode: str = "fts", limit: int = 20, db: Session = Depends(get_db)):
    """mode=fts (Postgres full-text; LIKE over title/abstract/authors on
    SQLite) or semantic (pgvector; no embedding provider is configured, so
    it honestly reports semantic_available=false with no results)."""
    if mode == "semantic":
        return {"query": q, "mode": mode, "limit": limit,
                "semantic_available": False, "results": [],
                "note": "semantic search not configured: no embedding provider; "
                        "no results are fabricated"}
    rows = search_papers(db, q, limit=limit, mode="fts")
    results = []
    for r in rows:
        # Postgres FTS returns mappings (dict rows); SQLite LIKE returns Paper rows.
        if isinstance(r, Paper):
            results.append(paper_to_dict(r))
        else:
            p = db.get(Paper, r["id"])
            results.append(paper_to_dict(p) if p is not None else dict(r))
    return {"query": q, "mode": mode, "limit": limit,
            "fts_query": build_fts_query(q),
            "results": results}
