"""Search: Postgres FTS (tsvector on title+abstract) + pgvector semantic retrieval.

SQL lives here so the API layer stays thin. pgvector column `embedding vector(1536)`
is created in Infrastructure/init.sql; the ORM keeps a JSON fallback for sqlite tests.
"""
from __future__ import annotations

FTS_SQL = """
SELECT id, title, journal_name, published_date,
       ts_rank(search_vector, plainto_tsquery('english', :q)) AS rank
FROM papers
WHERE search_vector @@ plainto_tsquery('english', :q)
ORDER BY rank DESC, published_date DESC
LIMIT :limit;
"""

SEMANTIC_SQL = """
SELECT id, title, journal_name, published_date,
       embedding <=> :embedding AS distance
FROM papers
WHERE embedding IS NOT NULL
ORDER BY embedding <=> :embedding
LIMIT :limit;
"""


def build_fts_query(q: str) -> str:
    """Normalised query string for plainto_tsquery; empty input -> empty string."""
    return " ".join(q.split()).strip()


def _like_terms(q: str) -> list[str]:
    """Split a query into LIKE terms, escaping %, _ and \\ so they match literally."""
    terms = []
    for raw in q.split():
        t = raw.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        if t:
            terms.append(t)
    return terms


def search_papers_like(db, q: str, limit: int = 20):
    """Keyword search that works on any dialect (SQLite included): LIKE over
    Paper title / abstract / author name. One term matching any field is a
    hit; results are newest-first. Returns Paper ORM rows."""
    from sqlalchemy import or_

    from models import Paper, PaperAuthor

    terms = _like_terms(q)
    if not terms:
        return []
    clauses = []
    for t in terms:
        pat = f"%{t}%"
        clauses.append(Paper.title.like(pat, escape="\\"))
        clauses.append(Paper.abstract.like(pat, escape="\\"))
        clauses.append(Paper.authors.any(PaperAuthor.name.like(pat, escape="\\")))
    return (db.query(Paper).filter(or_(*clauses))
            .order_by(Paper.published_date.desc().nullslast(),
                      Paper.created_at.desc())
            .limit(limit).all())


def search_papers(db, q: str, limit: int = 20, mode: str = "fts"):
    """db: SQLAlchemy session/connection. mode 'fts' or 'semantic' (needs embedding)."""
    if mode == "semantic":
        raise NotImplementedError("semantic search needs a query embedding; "
                                  "pass embedding=... via search_papers_semantic()")
    dialect = None
    get_bind = getattr(db, "get_bind", None)
    if callable(get_bind):
        try:
            dialect = get_bind().dialect.name
        except Exception:
            dialect = None
    if dialect == "postgresql":
        from sqlalchemy import text
        try:
            return db.execute(text(FTS_SQL), {"q": build_fts_query(q), "limit": limit}).mappings().all()
        except Exception:
            # FTS unavailable (e.g. trigger/column missing): LIKE fallback.
            return search_papers_like(db, q, limit=limit)
    # SQLite (and any dialect without the FTS trigger): LIKE fallback.
    return search_papers_like(db, q, limit=limit)


def search_papers_semantic(db, embedding: list[float], limit: int = 20):
    from sqlalchemy import text
    return db.execute(text(SEMANTIC_SQL), {"embedding": str(embedding), "limit": limit}).mappings().all()
