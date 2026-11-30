"""Dedup scan-pool tests (2026-11-30, D group).

The title-similarity scan in `ingestion/writer.py` only looks at the
`dedup_scan_pool()` most recently stored papers (default 2000, set via
the DEDUP_SCAN_POOL environment variable — see
`deduplication/dedup.py`). Exact-ID dedup (DOI / PMID / arXiv ID) is a
separate unbounded lookup in `store_paper` and is NOT pool-limited.

Covered here, with a deliberately small pool (DEDUP_SCAN_POOL=3) so the
boundary is reachable in a test:
  1. default pool is 2000; the env var configures it; invalid values
     fall back to the default instead of crashing ingest;
  2. a same-DOI paper older than the pool is still caught (DOI fallback);
  3. a reworded duplicate inside the pool still collapses;
  4. a reworded duplicate with NO identifier older than the pool slips
     through as a second row — this pins the documented limitation, it
     is not a bug being fixed here (see Documentation/known-limitations.md).

SQLite only; no network (`enrich=False` on every ingest).
"""
import datetime as dt

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from adapters.base import RawItem
from deduplication.dedup import DEFAULT_DEDUP_SCAN_POOL, dedup_scan_pool
from ingestion.writer import ingest_items
from models import Base, Paper, User

WHEN = dt.datetime(2026, 5, 1, tzinfo=dt.timezone.utc)
AUTHORS = ["Jane Doe", "John Smith"]
TITLE_A = "EEG decoding with deep neural networks for motor imagery"
TITLE_A_REWORDED = "Deep neural networks for EEG decoding in motor imagery"


@pytest.fixture()
def db():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False},
                           poolclass=StaticPool)
    Base.metadata.create_all(bind=engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    session = TestingSession()
    session.add(User(id=1, email="test@example.com"))
    session.commit()
    try:
        yield session
    finally:
        session.close()
        Base.metadata.drop_all(bind=engine)


@pytest.fixture(autouse=True)
def _no_pool_env(monkeypatch):
    monkeypatch.delenv("DEDUP_SCAN_POOL", raising=False)


def _ingest(db, title, doi=None, authors=None, when=WHEN):
    return ingest_items(db, [RawItem(title=title, doi=doi, authors=authors or [],
                                     published=when)], enrich=False)


def _fillers(db, n, start=1):
    """n papers that match nothing else: distinct titles, authors, DOIs."""
    for i in range(start, start + n):
        counts = _ingest(db, f"Sleep staging from wearable sensor study {i}",
                         doi=f"10.1000/filler-{i}", authors=[f"Filler Author {i}"],
                         when=dt.datetime(2026, 6, i, tzinfo=dt.timezone.utc))
        assert counts["stored"] == 1


# --- 1. Default + configuration -------------------------------------------

def test_default_pool_is_2000():
    assert DEFAULT_DEDUP_SCAN_POOL == 2000
    assert dedup_scan_pool() == 2000


def test_env_var_configures_pool(monkeypatch):
    monkeypatch.setenv("DEDUP_SCAN_POOL", "3")
    assert dedup_scan_pool() == 3
    monkeypatch.setenv("DEDUP_SCAN_POOL", "5000")
    assert dedup_scan_pool() == 5000
    monkeypatch.setenv("DEDUP_SCAN_POOL", " 42 ")
    assert dedup_scan_pool() == 42


def test_invalid_env_value_falls_back_to_default(monkeypatch):
    for bad in ("abc", "", "0", "-5", "2.5"):
        monkeypatch.setenv("DEDUP_SCAN_POOL", bad)
        assert dedup_scan_pool() == DEFAULT_DEDUP_SCAN_POOL


# --- 2. DOI fallback is NOT pool-limited -----------------------------------

def test_doi_duplicate_beyond_pool_still_caught(db, monkeypatch):
    monkeypatch.setenv("DEDUP_SCAN_POOL", "3")
    assert _ingest(db, "Old paper with a DOI", doi="10.1000/old")["stored"] == 1
    _fillers(db, 3)
    assert db.query(Paper).count() == 4
    # Same DOI, different title, and the original row is now outside the
    # 3-paper scan pool: the unbounded DOI lookup must still catch it.
    counts = _ingest(db, "A completely different title", doi="10.1000/old")
    assert counts["stored"] == 0 and counts["duplicates"] == 1
    assert db.query(Paper).count() == 4


# --- 3. Reworded duplicate inside the pool still collapses -----------------

def test_reworded_duplicate_inside_pool_collapses(db, monkeypatch):
    monkeypatch.setenv("DEDUP_SCAN_POOL", "3")
    assert _ingest(db, TITLE_A, authors=AUTHORS)["stored"] == 1
    counts = _ingest(db, TITLE_A_REWORDED, authors=AUTHORS)
    assert counts["stored"] == 0 and counts["duplicates"] == 1
    assert db.query(Paper).count() == 1


# --- 4. Documented limitation: identifier-less rewording beyond pool -------

def test_reworded_duplicate_beyond_pool_slips_through(db, monkeypatch):
    """Pins the known limitation, not a regression: with no DOI/PMID/
    arXiv ID to match on, a reworded duplicate older than the scan pool
    is stored as a second row. Raising DEDUP_SCAN_POOL only moves the
    boundary; only exact-ID dedup is unbounded."""
    monkeypatch.setenv("DEDUP_SCAN_POOL", "3")
    assert _ingest(db, TITLE_A, authors=AUTHORS)["stored"] == 1
    _fillers(db, 3)
    assert db.query(Paper).count() == 4
    counts = _ingest(db, TITLE_A_REWORDED, authors=AUTHORS)
    assert counts["stored"] == 1 and counts["duplicates"] == 0
    assert db.query(Paper).count() == 5
