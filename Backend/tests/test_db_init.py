"""DB schema bootstrap (D group, 2026-11-30): `get_db()` creates tables once
on first use.

Regression: `init_db()` existed but had no caller and there is no Alembic
setup, so a fresh deploy started the API with zero tables and every
DB-backed route failed. Tests override `get_db`, so the lazy path never
runs under the rest of the suite -- these tests exercise it directly
against a throwaway SQLite file.
"""
from sqlalchemy import create_engine, inspect
from sqlalchemy.orm import sessionmaker

import api.deps as deps


def _point_deps_at(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path}/fresh.db")
    monkeypatch.setattr(deps, "engine", engine)
    monkeypatch.setattr(deps, "SessionLocal",
                        sessionmaker(bind=engine, autoflush=False, autocommit=False))
    monkeypatch.setattr(deps, "_tables_ensured", False)
    return engine


def test_get_db_creates_tables_once(tmp_path, monkeypatch):
    engine = _point_deps_at(tmp_path, monkeypatch)
    assert not inspect(engine).has_table("papers")
    gen = deps.get_db()
    db = next(gen)
    try:
        assert inspect(engine).has_table("papers")
        assert inspect(engine).has_table("subscriptions")
        assert inspect(engine).has_table("subscription_sources")
        # Plugin fix round (2026-11-30): the plugin_records table is part
        # of the same create_all, so a fresh deploy gets it too.
        assert inspect(engine).has_table("plugin_records")
        assert deps._tables_ensured is True
    finally:
        gen.close()
    # Second call is a no-op (flag set): a dropped table is NOT recreated.
    with engine.begin() as conn:
        conn.exec_driver_sql("DROP TABLE papers")
    assert not inspect(engine).has_table("papers")
    gen2 = deps.get_db()
    next(gen2)
    gen2.close()
    assert not inspect(engine).has_table("papers")


def test_init_db_creates_tables_explicitly(tmp_path, monkeypatch):
    engine = _point_deps_at(tmp_path, monkeypatch)
    assert not inspect(engine).has_table("papers")
    deps.init_db()
    assert inspect(engine).has_table("papers")
    assert deps._tables_ensured is True
    # Idempotent: a second call does not raise.
    deps.init_db()
