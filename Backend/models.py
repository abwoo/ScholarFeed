"""SQLAlchemy models. Paper is the core entity; RSS / email / APIs are only discovery paths.

Covers: User, Subscription, SubscriptionSource, StoredCollection, Collection,
Paper, PaperVersion, PaperAuthor, Journal, PaperIdentifier, PaperSource,
Citation, EmailMessage, IngestionEvent, SyncState, FeedHealth,
ReadingState, Bookmark, Annotation, PDFAsset, FullTextCache, ResearchInterest, FilterRule,
NotificationRule, Digest, PluginRecord.
"""
from __future__ import annotations

import datetime as dt
import enum

from sqlalchemy import (
    JSON, Boolean, DateTime, Enum, Float, ForeignKey, Integer, String, Text,
    UniqueConstraint, func,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    pass


class TimestampMixin:
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class SourceType(str, enum.Enum):
    RSS = "rss"
    ATOM = "atom"
    JSON_FEED = "json_feed"
    PUBMED = "pubmed"
    ARXIV = "arxiv"
    BIORXIV = "biorxiv"
    MEDRXIV = "medrxiv"
    CROSSREF = "crossref"
    OPENALEX = "openalex"
    EUROPE_PMC = "europe_pmc"
    SEMANTIC_SCHOLAR = "semantic_scholar"
    OSF = "osf"
    IEEE = "ieee"
    SCIENCE_DIRECT = "sciencedirect"
    RESEARCH_SQUARE = "research_square"
    SSRN = "ssrn"
    EMAIL = "email"
    OPML = "opml"


class PaperStatus(str, enum.Enum):
    PREPRINT = "preprint"
    PUBLISHED = "published"
    UNKNOWN = "unknown"


class User(Base, TimestampMixin):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    email: Mapped[str] = mapped_column(String(320), unique=True, nullable=False)
    display_name: Mapped[str | None] = mapped_column(String(200))
    timezone: Mapped[str] = mapped_column(String(64), default="Asia/Shanghai")
    subscriptions: Mapped[list["Subscription"]] = relationship(back_populates="user")
    interests: Mapped[list["ResearchInterest"]] = relationship(back_populates="user")


class Journal(Base, TimestampMixin):
    __tablename__ = "journals"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(500), unique=True, nullable=False)
    issn: Mapped[str | None] = mapped_column(String(32))
    publisher: Mapped[str | None] = mapped_column(String(200))
    tier: Mapped[int | None] = mapped_column(Integer)  # 1 daily / 2 every-other-day / 3 keyword-only


class Paper(Base, TimestampMixin):
    __tablename__ = "papers"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    abstract: Mapped[str | None] = mapped_column(Text)
    journal_id: Mapped[int | None] = mapped_column(ForeignKey("journals.id"))
    journal_name: Mapped[str | None] = mapped_column(String(500))  # denormalised, Crossref container-title wins
    published_date: Mapped[dt.date | None] = mapped_column(DateTime(timezone=True))
    doi: Mapped[str | None] = mapped_column(String(200), unique=True)
    pmid: Mapped[str | None] = mapped_column(String(32), unique=True)
    arxiv_id: Mapped[str | None] = mapped_column(String(64), unique=True)
    status: Mapped[PaperStatus] = mapped_column(Enum(PaperStatus), default=PaperStatus.UNKNOWN)
    url: Mapped[str | None] = mapped_column(String(1000))
    pdf_url: Mapped[str | None] = mapped_column(String(1000))
    # Discovery source that found this paper: the SubscriptionSource.source_id
    # string (feed URL, journal ISSN/name, query key) — NOT a foreign key.
    # The poll path only ever knows the string id (poll_sources gets specs
    # of {source_type, source_id} with no user context), so a string column
    # is what can actually be filled at ingest time. GET
    # /papers?subscription_id=... resolves a subscription to its source
    # strings and filters on this column.
    source_id: Mapped[str | None] = mapped_column(String(500))
    keywords: Mapped[list | None] = mapped_column(JSON)  # matched keyword hits
    relevance_score: Mapped[float | None] = mapped_column(Float)
    enriched_from: Mapped[str | None] = mapped_column(String(32))  # crossref | openalex | None: which source filled missing fields at ingest (see enrichment/enrich.py); None means never enriched
    embedding: Mapped[list | None] = mapped_column(JSON)  # pgvector column in prod (VECTOR type via init.sql); JSON fallback for sqlite tests
    search_vector: Mapped[str | None] = mapped_column(Text)  # Postgres FTS tsvector maintained by trigger in init.sql
    journal: Mapped["Journal | None"] = relationship()
    authors: Mapped[list["PaperAuthor"]] = relationship(back_populates="paper", cascade="all, delete-orphan")
    identifiers: Mapped[list["PaperIdentifier"]] = relationship(back_populates="paper", cascade="all, delete-orphan")
    sources: Mapped[list["PaperSource"]] = relationship(back_populates="paper", cascade="all, delete-orphan")
    versions: Mapped[list["PaperVersion"]] = relationship(back_populates="paper", cascade="all, delete-orphan")
    citations: Mapped[list["Citation"]] = relationship(back_populates="paper", cascade="all, delete-orphan")


class PaperVersion(Base, TimestampMixin):
    """Preprint vs published version of the same work: linked, never merged/deleted."""
    __tablename__ = "paper_versions"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    paper_id: Mapped[int] = mapped_column(ForeignKey("papers.id"), nullable=False)
    version_kind: Mapped[str] = mapped_column(String(32), nullable=False)  # preprint | published | revised
    identifier: Mapped[str | None] = mapped_column(String(200))  # DOI or arXiv id of this version
    version_label: Mapped[str | None] = mapped_column(String(64))  # e.g. arXiv v2
    published_date: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    url: Mapped[str | None] = mapped_column(String(1000))
    paper: Mapped["Paper"] = relationship(back_populates="versions")
    __table_args__ = (UniqueConstraint("paper_id", "version_kind", "identifier"),)


class PaperAuthor(Base):
    __tablename__ = "paper_authors"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    paper_id: Mapped[int] = mapped_column(ForeignKey("papers.id"), nullable=False)
    name: Mapped[str] = mapped_column(String(300), nullable=False)
    position: Mapped[int] = mapped_column(Integer, default=0)
    affiliation: Mapped[str | None] = mapped_column(String(500))
    orcid: Mapped[str | None] = mapped_column(String(64))
    paper: Mapped["Paper"] = relationship(back_populates="authors")


class PaperIdentifier(Base):
    __tablename__ = "paper_identifiers"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    paper_id: Mapped[int] = mapped_column(ForeignKey("papers.id"), nullable=False)
    scheme: Mapped[str] = mapped_column(String(32), nullable=False)  # doi | pmid | pmcid | arxiv | openalex | mag
    value: Mapped[str] = mapped_column(String(300), nullable=False)
    paper: Mapped["Paper"] = relationship(back_populates="identifiers")
    __table_args__ = (UniqueConstraint("scheme", "value"),)


class PaperSource(Base, TimestampMixin):
    """One discovery path that found this paper (RSS feed, API, email)."""
    __tablename__ = "paper_sources"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    paper_id: Mapped[int] = mapped_column(ForeignKey("papers.id"), nullable=False)
    source_type: Mapped[SourceType] = mapped_column(Enum(SourceType), nullable=False)
    source_id: Mapped[str] = mapped_column(String(200), nullable=False)
    raw_ref: Mapped[str | None] = mapped_column(String(1000))
    paper: Mapped["Paper"] = relationship(back_populates="sources")


class Citation(Base):
    __tablename__ = "citations"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    paper_id: Mapped[int] = mapped_column(ForeignKey("papers.id"), nullable=False)
    cited_doi: Mapped[str | None] = mapped_column(String(200))
    cited_title: Mapped[str | None] = mapped_column(Text)
    paper: Mapped["Paper"] = relationship(back_populates="citations")


class Subscription(Base, TimestampMixin):
    __tablename__ = "subscriptions"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    name: Mapped[str] = mapped_column(String(300), nullable=False)
    kind: Mapped[str] = mapped_column(String(32), default="feed")  # feed | journal | keyword | author
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    # Persisted subscription fields (2026-11-30 wiring gaps): previously
    # these only lived in the iOS client's in-memory StoredSubscription.
    website_url: Mapped[str | None] = mapped_column(String(1000))  # OPML htmlUrl
    update_frequency: Mapped[str] = mapped_column(String(32), default="daily")
    last_checked_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    # Sync (2026-11-30, C group): the iOS client's UUID for this
    # subscription, stored verbatim. The backend's own stable id stays
    # uuid5(db id) (see subscription_uuid); client_uuid is the extra key
    # that lets a sync change find its row even though the iOS id was
    # minted on the device (a random UUID, not derivable from the db id).
    # NULL for rows created before sync existed (OPML import, POST /);
    # those resolve by the uuid5(db id) fallback instead.
    client_uuid: Mapped[str | None] = mapped_column(String(36))
    # Sync tombstone (2026-11-30, C group): soft delete. A deleted
    # subscription keeps its row with deleted_at set (and enabled=False)
    # so other devices learn the deletion on their next sync; its sources
    # are removed at delete time. GET /subscriptions/ and GET /feeds/
    # never list tombstoned rows. NULL means "not deleted".
    deleted_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    __table_args__ = (UniqueConstraint("user_id", "client_uuid"),)
    user: Mapped["User"] = relationship(back_populates="subscriptions")
    sources: Mapped[list["SubscriptionSource"]] = relationship(back_populates="subscription", cascade="all, delete-orphan")


class SubscriptionSource(Base, TimestampMixin):
    __tablename__ = "subscription_sources"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    subscription_id: Mapped[int] = mapped_column(ForeignKey("subscriptions.id"), nullable=False)
    source_type: Mapped[SourceType] = mapped_column(Enum(SourceType), nullable=False)
    source_id: Mapped[str] = mapped_column(String(500), nullable=False)  # feed URL, journal ISSN/name, keyword, author id
    category: Mapped[str | None] = mapped_column(String(200))  # OPML category
    subscription: Mapped["Subscription"] = relationship(back_populates="sources")
    __table_args__ = (UniqueConstraint("subscription_id", "source_type", "source_id"),)


class Collection(Base, TimestampMixin):
    __tablename__ = "collections"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    parent_id: Mapped[int | None] = mapped_column(ForeignKey("collections.id"))


class StoredCollection(Base, TimestampMixin):
    """A persisted OPML grouping (one outline category), so groups survive
    restarts instead of living only in memory.

    Identity is the category name per user (UniqueConstraint below): a
    re-import upserts instead of duplicating. ``uuid`` is the stable
    handle exposed by the API — uuid5 (namespace URL,
    ``scholarfeed:collection:<name>``), the same derivation the iOS
    client uses for its local Collection ids, so both sides agree without
    a round-trip. Feeds link to a group by the ``category`` string on
    SubscriptionSource, not by a foreign key, so groups created before
    this table existed still resolve (see GET /feeds/collections).
    """
    __tablename__ = "stored_collections"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    uuid: Mapped[str] = mapped_column(String(36), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    __table_args__ = (UniqueConstraint("user_id", "name"),)


class EmailMessage(Base, TimestampMixin):
    """Metadata only. Body parsing lives in EmailWorker/ (see adapters/email/)."""
    __tablename__ = "email_messages"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    message_id: Mapped[str] = mapped_column(String(500), unique=True, nullable=False)
    sender: Mapped[str | None] = mapped_column(String(320))
    subject: Mapped[str | None] = mapped_column(Text)
    received_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    paper_id: Mapped[int | None] = mapped_column(ForeignKey("papers.id"))  # set by EmailWorker after parsing


class IngestionEvent(Base, TimestampMixin):
    __tablename__ = "ingestion_events"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    source_type: Mapped[SourceType] = mapped_column(Enum(SourceType), nullable=False)
    source_id: Mapped[str] = mapped_column(String(500), nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="ok")  # ok | error | rate_limited
    items_fetched: Mapped[int] = mapped_column(Integer, default=0)
    items_new: Mapped[int] = mapped_column(Integer, default=0)
    detail: Mapped[str | None] = mapped_column(Text)


class SyncState(Base, TimestampMixin):
    __tablename__ = "sync_states"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    key: Mapped[str] = mapped_column(String(200), unique=True, nullable=False)  # e.g. crossref:last_cursor
    value: Mapped[dict | None] = mapped_column(JSON)


class FeedHealth(Base, TimestampMixin):
    __tablename__ = "feed_health"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    source_id: Mapped[str] = mapped_column(String(500), nullable=False)
    http_status: Mapped[int | None] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(32), default="unknown")  # ok | stale | empty | error | rate_limited | not_xml
    items: Mapped[int] = mapped_column(Integer, default=0)
    latest_date: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    detail: Mapped[str | None] = mapped_column(Text)
    checked_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ReadingState(Base, TimestampMixin):
    __tablename__ = "reading_states"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    paper_id: Mapped[int] = mapped_column(ForeignKey("papers.id"), nullable=False)
    read: Mapped[bool] = mapped_column(Boolean, default=False)
    starred: Mapped[bool] = mapped_column(Boolean, default=False)
    progress: Mapped[float] = mapped_column(Float, default=0.0)
    __table_args__ = (UniqueConstraint("user_id", "paper_id"),)


class Bookmark(Base, TimestampMixin):
    __tablename__ = "bookmarks"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    paper_id: Mapped[int] = mapped_column(ForeignKey("papers.id"), nullable=False)
    note: Mapped[str | None] = mapped_column(Text)
    __table_args__ = (UniqueConstraint("user_id", "paper_id"),)


class Annotation(Base, TimestampMixin):
    __tablename__ = "annotations"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    paper_id: Mapped[int] = mapped_column(ForeignKey("papers.id"), nullable=False)
    text: Mapped[str] = mapped_column(Text, nullable=False)
    quote: Mapped[str | None] = mapped_column(Text)
    page: Mapped[int | None] = mapped_column(Integer)


class PDFAsset(Base, TimestampMixin):
    __tablename__ = "pdf_assets"
    __table_args__ = (UniqueConstraint("paper_id", "storage_key",
                                       name="uq_pdf_asset_paper_storage"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    paper_id: Mapped[int] = mapped_column(ForeignKey("papers.id"), nullable=False)
    storage_key: Mapped[str] = mapped_column(String(500), nullable=False)
    source: Mapped[str | None] = mapped_column(String(64))  # open-access only; never from paywall circumvention
    size_bytes: Mapped[int | None] = mapped_column(Integer)


class FullTextCache(Base, TimestampMixin):
    """One cached full-text fetch per paper (see ingestion/fulltext.py).

    Only successful open-access fetches are cached — a "只有摘要"
    outcome is never stored, so a paper that later gains an open
    version is picked up on the next request instead of serving a
    stale negative. ``html`` keeps the source HTML when the fetch
    came from one (arXiv HTML, RSS content:encoded), so
    GET /papers/{id}/figures can extract figures without re-fetching.
    ``fetched_at`` + the TTL in ingestion/fulltext.py decide freshness
    (default 7 days, env SCHOLARFEED_FULLTEXT_TTL_DAYS); a stale row
    is ignored and overwritten by the next successful fetch.
    """
    __tablename__ = "full_text_cache"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    paper_id: Mapped[int] = mapped_column(ForeignKey("papers.id"), nullable=False, unique=True)
    source: Mapped[str] = mapped_column(String(64), nullable=False)  # rss_content | arxiv_html | europe_pmc | pdf | exa
    text: Mapped[str] = mapped_column(Text, nullable=False)
    html: Mapped[str | None] = mapped_column(Text)  # source HTML when the fetch had one
    figures: Mapped[list | None] = mapped_column(JSON)  # [{type, caption, url}] from extract_figures
    fetched_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ResearchInterest(Base, TimestampMixin):
    __tablename__ = "research_interests"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    keyword: Mapped[str] = mapped_column(String(300), nullable=False)
    cluster: Mapped[str | None] = mapped_column(String(100))  # user-defined cluster name; no built-in list (see intelligence/classification.py)
    weight: Mapped[float] = mapped_column(Float, default=1.0)
    user: Mapped["User"] = relationship(back_populates="interests")
    __table_args__ = (UniqueConstraint("user_id", "keyword"),)


class FilterRule(Base, TimestampMixin):
    __tablename__ = "filter_rules"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    rule: Mapped[dict] = mapped_column(JSON, nullable=False)  # {field, op, value} list
    action: Mapped[str] = mapped_column(String(32), default="hide")  # hide | star | tag


class NotificationRule(Base, TimestampMixin):
    __tablename__ = "notification_rules"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    trigger: Mapped[str] = mapped_column(String(64), nullable=False)  # daily_digest | high_relevance | journal
    min_relevance: Mapped[float | None] = mapped_column(Float)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)


class Digest(Base, TimestampMixin):
    __tablename__ = "digests"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    date: Mapped[dt.date] = mapped_column(DateTime(timezone=True), nullable=False)
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    body_markdown: Mapped[str] = mapped_column(Text, nullable=False)
    paper_ids: Mapped[list | None] = mapped_column(JSON)
    top_n: Mapped[int] = mapped_column(Integer, default=3)  # top N get full deep-dive


class PluginRecord(Base, TimestampMixin):
    """One installed plugin (2026-11-30 plugin fix round): install /
    enabled / non-secret config survive backend restarts — this table is
    the durable store, read back on startup (see plugins/store.py).

    Keys are NEVER stored here: a pasted key lives only in process
    memory (``_KEY_STORE``) or as a deployer-set environment variable.
    There is deliberately no key column on this table.
    """
    __tablename__ = "plugin_records"
    id: Mapped[str] = mapped_column(String(128), primary_key=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str] = mapped_column(Text, default="")
    plugin_type: Mapped[str] = mapped_column("type", String(64), nullable=False)
    capabilities: Mapped[list | None] = mapped_column(JSON)
    auth: Mapped[str] = mapped_column(String(32), default="api_key")
    entry_url: Mapped[str] = mapped_column(String(1000), default="")
    requires_key: Mapped[bool] = mapped_column(Boolean, default=False)
    key_env_var: Mapped[str | None] = mapped_column(String(128))
    config_keys: Mapped[list | None] = mapped_column(JSON)
    config: Mapped[dict | None] = mapped_column(JSON)  # non-secret only (e.g. Obsidian vault)
    enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    is_builtin: Mapped[bool] = mapped_column(Boolean, default=False)
