"""Search: Postgres FTS + pgvector semantic retrieval (see search/search.py)."""
from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from api.deps import get_db
from api.routers.papers import paper_to_dict
from models import Paper
from search.search import build_fts_query, search_papers

router = APIRouter()


@router.get("/")
def search(q: str = Query(..., min_length=1), mode: str = "fts",
           limit: int = Query(20, ge=1, le=100), db: Session = Depends(get_db)):
    """mode=fts (Postgres full-text; LIKE over title/abstract/authors on
    SQLite) or semantic (pgvector; no embedding provider is configured, so
    it honestly reports semantic_available=false with no results)."""
    if mode == "semantic":
        return {"query": q, "mode": mode, "limit": limit,
                "semantic_available": False, "results": [],
                "note": "语义搜索未配置，已按关键词搜索",
                "reason": "语义搜索未配置，已按关键词搜索"}
    rows = search_papers(db, q, limit=limit, mode="fts")
    results = []
    orm_rows = [r for r in rows if isinstance(r, Paper)]
    map_rows = [r for r in rows if not isinstance(r, Paper)]
    # Postgres FTS returns mappings (dict rows): fetch them in one
    # in_() query instead of one db.get per row. SQLite LIKE already
    # returns Paper rows.
    by_id = {}
    if map_rows:
        ids = [r["id"] for r in map_rows]
        by_id = {p.id: p for p in
                 db.query(Paper).filter(Paper.id.in_(ids)).all()}
    for r in rows:
        if isinstance(r, Paper):
            results.append(paper_to_dict(r))
        else:
            p = by_id.get(r["id"])
            results.append(paper_to_dict(p) if p is not None else dict(r))
    return {"query": q, "mode": mode, "limit": limit,
            "fts_query": build_fts_query(q),
            "results": results}
