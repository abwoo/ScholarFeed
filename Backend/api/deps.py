"""Shared FastAPI dependencies: DB session.

Tables are created lazily on first DB use (D group, 2026-11-30): there is
no Alembic setup in this repo, so `init_db()` below was the only
schema-creation path and nothing ever called it -- a fresh deploy would
start the API with zero tables and every DB-backed route would fail.
`get_db()` now ensures tables once (flag-guarded, idempotent `create_all`)
before handing out a session. Tests override `get_db` entirely, so this
never runs under pytest.
"""
import logging

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from api.config import settings
from models import Base

logger = logging.getLogger(__name__)

engine = create_engine(settings.database_url, pool_pre_ping=True)
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)

_tables_ensured = False


def _ensure_tables() -> None:
    """Create all tables once, on first DB use. Retries on the next call
    if creation failed (the flag is only set after success)."""
    global _tables_ensured
    if _tables_ensured:
        return
    Base.metadata.create_all(bind=engine)
    _tables_ensured = True


def get_db():
    _ensure_tables()
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def init_db() -> None:
    """Explicit schema creation (e.g. for a deploy script). Same one-shot
    path `get_db()` uses lazily; safe to call more than once."""
    _ensure_tables()
