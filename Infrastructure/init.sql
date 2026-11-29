-- ScholarFeed Postgres init: extensions + FTS/pgvector support.
-- Runs automatically on first `docker compose up` (mounted to /docker-entrypoint-initdb.d).
-- Tables themselves are created by SQLAlchemy (models.Base.metadata.create_all / Alembic).
CREATE EXTENSION IF NOT EXISTS vector;
CREATE EXTENSION IF NOT EXISTS pg_trgm;

-- pgvector embedding column: added idempotently once the papers table exists.
-- (If SQLAlchemy created the table first, run this manually:)
-- ALTER TABLE papers ADD COLUMN IF NOT EXISTS embedding vector(1536);
-- CREATE INDEX IF NOT EXISTS papers_embedding_idx ON papers
--   USING hnsw (embedding vector_cosine_ops);

-- FTS: search_vector is maintained by this trigger once the table exists.
-- CREATE OR REPLACE FUNCTION papers_search_vector_update() RETURNS trigger AS $$
-- BEGIN
--   NEW.search_vector := to_tsvector('english', coalesce(NEW.title,'') || ' ' || coalesce(NEW.abstract,''));
--   RETURN NEW;
-- END $$ LANGUAGE plpgsql;
-- DROP TRIGGER IF EXISTS papers_search_vector_trigger ON papers;
-- CREATE TRIGGER papers_search_vector_trigger
--   BEFORE INSERT OR UPDATE ON papers
--   FOR EACH ROW EXECUTE FUNCTION papers_search_vector_update();
-- CREATE INDEX IF NOT EXISTS papers_search_idx ON papers USING gin (search_vector);
