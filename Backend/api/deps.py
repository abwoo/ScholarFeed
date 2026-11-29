"""Shared FastAPI dependencies (DB session placeholder; wire to real engine in main)."""
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from api.config import settings
from models import Base

engine = create_engine(settings.database_url, pool_pre_ping=True)
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def init_db() -> None:
    Base.metadata.create_all(bind=engine)
