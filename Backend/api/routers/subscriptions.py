"""Subscriptions: feeds, journals, keywords, authors (OPML import lives in adapters/rss/opml.py).

iOS contract (2026-11-30, B group):
  GET /subscriptions/ returns the shape the iOS ``Subscription`` type can
  decode directly -- ``id`` is a UUID *string*, plus ``feedURL``,
  ``title``, ``sourceType`` and ``category``. The integer database key is
  kept as ``db_id`` and the old ``name``/``sources`` fields are kept, so
  existing consumers keep working.

  BREAKING CHANGE (from the pre-2026-11-30 shape): ``id`` used to be the
  raw integer database key. It is now a stable UUID string derived from
  that key with uuid5 (namespace URL, ``scholarfeed:subscription:<db id>``)
  -- the same subscription always maps to the same UUID, and the UUID
  never changes between calls. Consumers that treated ``id`` as an int
  must switch to ``db_id`` for the integer key or parse ``id`` as a UUID.
"""
import uuid
from urllib.parse import urlsplit, urlunsplit

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from api.deps import get_db
from models import Paper, ReadingState, Subscription, SubscriptionSource

router = APIRouter()

# Fixed namespace so uuid5 is deterministic across processes/restarts.
_SUBSCRIPTION_NAMESPACE = uuid.NAMESPACE_URL

# Stored lowercase slugs. The iOS UpdateFrequency raw values are
# capitalised ("Daily", "Alternate days"); the backend stores the
# lowercase slug and returns it verbatim — the iOS side maps it when
# decoding (follow-up for the iOS group; this router must not invent a
# second spelling).
VALID_FREQUENCIES = {"hourly", "daily", "alternate_days", "weekly", "manual"}


def normalize_frequency(value: str | None) -> str | None:
    """Normalise a frequency string to a stored slug, or None when the
    input is empty. Raises ValueError on an unknown value."""
    if value is None:
        return None
    slug = value.strip().lower().replace(" ", "_")
    if not slug:
        return None
    if slug not in VALID_FREQUENCIES:
        raise ValueError(f"unknown updateFrequency: {value!r} "
                         f"(expected one of {sorted(VALID_FREQUENCIES)})")
    return slug


def subscription_uuid(db_id: int) -> str:
    """Stable UUID string for a subscription's integer database id."""
    return str(uuid.uuid5(_SUBSCRIPTION_NAMESPACE, f"scholarfeed:subscription:{db_id}"))


def normalize_feed_url(url: str) -> str:
    """Canonical form of a feed URL for dedup and stable ids: strip
    surrounding whitespace, lowercase scheme and host, keep path / query /
    fragment (including case) verbatim. The iOS client mirrors this exact
    rule (see iOS/Core/UUIDv5.swift); unparseable input is returned
    stripped, never raised on."""
    url = (url or "").strip()
    if not url:
        return ""
    try:
        parts = urlsplit(url)
    except ValueError:
        return url
    if not parts.scheme and not parts.netloc:
        return url
    host = (parts.hostname or "").lower()
    if ":" in host:  # IPv6 literal: re-add the brackets urlsplit stripped
        host = f"[{host}]"
    netloc = ""
    if parts.username:
        netloc += parts.username
        if parts.password:
            netloc += f":{parts.password}"
        netloc += "@"
    netloc += host
    if parts.port:
        netloc += f":{parts.port}"
    return urlunsplit((parts.scheme.lower(), netloc, parts.path, parts.query, parts.fragment))


def subscription_uuid_for_url(url: str) -> str:
    """Stable UUID string for a feed URL: the same namespace + uuid5 call
    shape as :func:`subscription_uuid`, keyed on the normalised URL
    instead of the integer db id. The same URL always maps to the same
    UUID on any machine and before any row exists, so OPML re-imports
    (backend + iOS) can dedup on the id itself instead of minting a new
    one per import. ``""`` maps to the uuid5 of the empty name; callers
    should skip empty URLs before calling this."""
    return str(uuid.uuid5(_SUBSCRIPTION_NAMESPACE,
                          f"scholarfeed:subscription:url:{normalize_feed_url(url)}"))


def resolve_subscription(db: Session, user_id: int, subscription_id: str) -> Subscription | None:
    """Resolve a subscription by integer db_id or by its stable UUID string
    (the ``id`` the API returns). None when it belongs to nobody or to
    another user."""
    ident = (subscription_id or "").strip()
    if ident.isdigit():
        target = (db.query(Subscription)
                  .filter(Subscription.user_id == user_id,
                          Subscription.id == int(ident)).first())
        if target is not None:
            return target
    for s in db.query(Subscription).filter(Subscription.user_id == user_id).all():
        if subscription_uuid(s.id) == ident:
            return s
    return None


def subscription_source_ids(s: Subscription) -> list[str]:
    """The SubscriptionSource.source_id strings owned by this subscription
    (feed URLs, ISSNs, query keys) — the keys Paper.source_id is stamped
    with at ingest, so these are what per-subscription paper queries
    filter on."""
    return [x.source_id for x in s.sources]


def unread_counts_for_user(db: Session, user_id: int) -> dict[int, int]:
    """Unread paper count per subscription db_id for one user.

    A paper is unread when there is no ReadingState row with read=True
    for this user + paper (absence of a row means unread — nothing is
    ever pre-marked read). A paper counts for a subscription when its
    Paper.source_id is one of that subscription's source strings.
    Papers with no source_id belong to no subscription and appear only
    in the total, never in a per-subscription count.
    """
    read_ids = {r[0] for r in db.query(ReadingState.paper_id).filter(
        ReadingState.user_id == user_id, ReadingState.read == True).all()}  # noqa: E712
    subs = db.query(Subscription).filter(Subscription.user_id == user_id).all()
    counts: dict[int, int] = {}
    for s in subs:
        wanted = set(subscription_source_ids(s))
        if not wanted:
            counts[s.id] = 0
            continue
        q = db.query(Paper.id).filter(Paper.source_id.in_(wanted))
        if read_ids:
            q = q.filter(~Paper.id.in_(read_ids))
        counts[s.id] = q.count()
    return counts


def total_unread_for_user(db: Session, user_id: int) -> int:
    """Unread papers for the user across the whole library, including
    papers with no source_id (unassigned to any subscription)."""
    read_ids = {r[0] for r in db.query(ReadingState.paper_id).filter(
        ReadingState.user_id == user_id, ReadingState.read == True).all()}  # noqa: E712
    q = db.query(Paper.id)
    if read_ids:
        q = q.filter(~Paper.id.in_(read_ids))
    return q.count()


def _iso(value) -> str | None:
    if value is None:
        return None
    text = value.isoformat()
    if getattr(value, "tzinfo", None) is None:
        return text + "Z"
    return text.replace("+00:00", "Z")


def subscription_to_dict(s: Subscription, unread_count: int | None = None) -> dict:
    """Serialise one Subscription in the iOS-decodable shape.

    ``feedURL`` is the first feed-like source (RSS/Atom/JSON Feed whose
    source_id is an http(s) URL); keyword/journal/author subscriptions
    have no feed URL and get ``None`` rather than an invented URL.
    ``sourceType`` is the first source's backend type string (e.g. "rss",
    "pubmed", "arxiv"); with no sources it falls back to the ``kind``.
    ``category`` is the first source's OPML category, if any.
    ``websiteURL`` / ``updateFrequency`` / ``lastCheckedAt`` are the
    persisted Subscription columns (websiteURL comes from the OPML
    htmlUrl on import); ``unreadCount`` is computed from ReadingState
    when the caller passes it, and None when the caller did not ask
    (single-subscription writes pass it; keep None honest rather than
    inventing 0 for a subscription whose papers were never counted).
    """
    feed_url = None
    source_type = None
    category = None
    for x in s.sources:
        if source_type is None:
            source_type = x.source_type.value
        if category is None:
            category = x.category
        if feed_url is None and x.source_type.value in ("rss", "atom", "json_feed"):
            if isinstance(x.source_id, str) and x.source_id.startswith(("http://", "https://")):
                feed_url = x.source_id
    return {
        # identity -- UUID string is the contract; db_id is the integer PK
        "id": subscription_uuid(s.id), "db_id": s.id,
        "title": s.name, "name": s.name,
        "kind": s.kind, "enabled": s.enabled,
        "feedURL": feed_url, "feedUrl": feed_url,
        "sourceType": source_type if source_type is not None else s.kind,
        "category": category,
        "websiteURL": s.website_url, "websiteUrl": s.website_url,
        "website_url": s.website_url,
        "updateFrequency": s.update_frequency or "daily",
        "update_frequency": s.update_frequency or "daily",
        "lastCheckedAt": _iso(s.last_checked_at),
        "last_checked_at": _iso(s.last_checked_at),
        "unreadCount": unread_count, "unread_count": unread_count,
        "sources": [{"type": x.source_type.value, "id": x.source_id} for x in s.sources],
    }


@router.get("/unread-counts")
def get_unread_counts(user_id: int = 1, db: Session = Depends(get_db)):
    """Unread counts per subscription plus the library total.

    ``counts`` is one entry per subscription the user owns (even with 0
    sources / 0 unread); ``total_unread`` counts every unread paper in
    the library, including papers with no source_id that belong to no
    subscription — so the per-subscription numbers may sum to less than
    the total, never more.
    """
    subs = db.query(Subscription).filter(Subscription.user_id == user_id).all()
    counts = unread_counts_for_user(db, user_id)
    return {"total_unread": total_unread_for_user(db, user_id),
            "counts": [{"subscription_id": s.id, "id": subscription_uuid(s.id),
                        "title": s.name, "unread": counts.get(s.id, 0)}
                       for s in subs]}


@router.get("/")
def list_subscriptions(user_id: int = 1, db: Session = Depends(get_db)):
    rows = db.query(Subscription).filter(Subscription.user_id == user_id).all()
    counts = unread_counts_for_user(db, user_id)
    return [subscription_to_dict(s, unread_count=counts.get(s.id, 0)) for s in rows]


@router.post("/")
def create_subscription(name: str, kind: str = "feed", user_id: int = 1,
                        feedURL: str | None = None, websiteURL: str | None = None,
                        updateFrequency: str | None = None,
                        db: Session = Depends(get_db)):
    """Create a subscription. ``feedURL`` (when given) also creates the
    SubscriptionSource row, so the subscription is immediately pollable
    — previously only the Subscription row was created and the feed URL
    had nowhere to live. ``websiteURL`` is stored as-is; ``updateFrequency``
    defaults to "daily" and must be one of hourly / daily /
    alternate_days / weekly / manual (400 otherwise)."""
    from models import SourceType
    try:
        frequency = normalize_frequency(updateFrequency) or "daily"
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    s = Subscription(user_id=user_id, name=name, kind=kind,
                     website_url=(websiteURL or "").strip() or None,
                     update_frequency=frequency)
    db.add(s)
    db.flush()
    if (feedURL or "").strip():
        url = normalize_feed_url(feedURL)
        db.add(SubscriptionSource(subscription_id=s.id, source_type=SourceType.RSS,
                                  source_id=url))
    db.commit()
    db.refresh(s)
    return subscription_to_dict(s, unread_count=0)


class SubscriptionPatch(BaseModel):
    """PATCH /subscriptions/{id} body. Every field is optional; only
    fields present in the JSON are changed. ``name`` and ``title`` are
    aliases for the same rename. ``category`` is stored on the
    subscription's SubscriptionSource rows (there is no category column
    on Subscription itself), so patching it re-categorises all of the
    subscription's sources at once."""
    name: str | None = None
    title: str | None = None
    category: str | None = None
    websiteURL: str | None = None
    updateFrequency: str | None = None
    enabled: bool | None = None


@router.patch("/{subscription_id}")
def patch_subscription(subscription_id: str, patch: SubscriptionPatch,
                       user_id: int = 1, db: Session = Depends(get_db)):
    """Rename, re-categorise, re-point the website URL, change the update
    frequency, or enable/pause a subscription. 404 when the id belongs
    to nobody or to another user; 400 on an unknown updateFrequency."""
    target = resolve_subscription(db, user_id, subscription_id)
    if target is None:
        raise HTTPException(status_code=404, detail="subscription not found")
    if patch.name is not None or patch.title is not None:
        new_name = (patch.name if patch.name is not None else patch.title or "").strip()
        if not new_name:
            raise HTTPException(status_code=400, detail="name must not be empty")
        target.name = new_name
    if patch.category is not None:
        category = patch.category.strip() or None
        for src in target.sources:
            src.category = category
    if patch.websiteURL is not None:
        target.website_url = patch.websiteURL.strip() or None
    if patch.updateFrequency is not None:
        try:
            target.update_frequency = normalize_frequency(patch.updateFrequency) or "daily"
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
    if patch.enabled is not None:
        target.enabled = patch.enabled
    db.commit()
    db.refresh(target)
    counts = unread_counts_for_user(db, user_id)
    return subscription_to_dict(target, unread_count=counts.get(target.id, 0))


@router.delete("/{subscription_id}")
def delete_subscription(subscription_id: str, user_id: int = 1, db: Session = Depends(get_db)):
    """Delete one of the user's subscriptions, by integer ``db_id`` or by
    its stable UUID string (the ``id`` the API returns; the iOS client
    only holds the UUID). Its sources go with it (the
    Subscription.sources relationship cascades delete-orphan); papers
    already in the library are untouched, and the user's collections
    are untouched — a group that loses its last feed simply reports
    ``feed_count`` 0. 404 when the id belongs to nobody or to another
    user. After a successful delete the subscription no longer appears
    in GET /subscriptions/ or GET /feeds/.
    """
    from fastapi import HTTPException
    target = resolve_subscription(db, user_id, subscription_id)
    if target is None:
        raise HTTPException(status_code=404, detail="subscription not found")
    # Read the return values first: after delete + commit the row is gone
    # and its attributes can no longer be refreshed.
    deleted_uuid = subscription_uuid(target.id)
    deleted_db_id = target.id
    deleted_title = target.name
    db.delete(target)
    db.commit()
    return {"deleted": deleted_uuid, "db_id": deleted_db_id,
            "title": deleted_title}
