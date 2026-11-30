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

from sqlalchemy import create_engine, inspect
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import sessionmaker

from api.config import settings
from models import Base

logger = logging.getLogger(__name__)

try:
    engine = create_engine(settings.database_url, pool_pre_ping=True)
except Exception as exc:
    # create_engine only parses the URL — a failure here means
    # DATABASE_URL itself is malformed (bad scheme, unparseable host),
    # not that the database is down. Fail startup with a one-line
    # reason naming the variable instead of a bare SQLAlchemy traceback.
    # Only the variable name + error type are reported: the exception
    # text can echo DATABASE_URL itself (including its password).
    logger.error("DATABASE_URL 无效，无法启动：错误类型 %s",
                 type(exc).__name__)
    raise RuntimeError(
        "DATABASE_URL 无效，无法启动（请检查 DATABASE_URL 是否为合法的 "
        "数据库连接串形式）"
    ) from exc
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)

_tables_ensured = False


def _ensure_tables() -> None:
    """Create all tables once, on first DB use. Retries on the next call
    if creation failed (the flag is only set after success).
    Two processes starting at once (api + worker) can race
    `create_all`: both pass the existence check and one gets a
    "relation already exists" error. That is not a real failure — if
    every table exists afterwards, treat it as success instead of
    failing the first request with a 500."""
    global _tables_ensured
    if _tables_ensured:
        return
    try:
        Base.metadata.create_all(bind=engine)
    except SQLAlchemyError:
        existing = set(inspect(engine).get_table_names())
        missing = [t for t in Base.metadata.tables if t not in existing]
        if missing:
            raise
        logger.warning("init_db: concurrent table creation raced; "
                       "all tables exist now, continuing.")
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
