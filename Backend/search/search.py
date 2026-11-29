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


def search_papers(db, q: str, limit: int = 20, mode: str = "fts"):
    """db: SQLAlchemy session/connection. mode 'fts' or 'semantic' (needs embedding)."""
    if mode == "semantic":
        raise NotImplementedError("semantic search needs a query embedding; "
                                  "pass embedding=... via search_papers_semantic()")
    from sqlalchemy import text
    return db.execute(text(FTS_SQL), {"q": build_fts_query(q), "limit": limit}).mappings().all()


def search_papers_semantic(db, embedding: list[float], limit: int = 20):
    from sqlalchemy import text
    return db.execute(text(SEMANTIC_SQL), {"embedding": str(embedding), "limit": limit}).mappings().all()
