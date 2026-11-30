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

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from api.deps import get_db
from models import Subscription

router = APIRouter()

# Fixed namespace so uuid5 is deterministic across processes/restarts.
_SUBSCRIPTION_NAMESPACE = uuid.NAMESPACE_URL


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


def subscription_to_dict(s: Subscription) -> dict:
    """Serialise one Subscription in the iOS-decodable shape.

    ``feedURL`` is the first feed-like source (RSS/Atom/JSON Feed whose
    source_id is an http(s) URL); keyword/journal/author subscriptions
    have no feed URL and get ``None`` rather than an invented URL.
    ``sourceType`` is the first source's backend type string (e.g. "rss",
    "pubmed", "arxiv"); with no sources it falls back to the ``kind``.
    ``category`` is the first source's OPML category, if any.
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
        "sources": [{"type": x.source_type.value, "id": x.source_id} for x in s.sources],
    }


@router.get("/")
def list_subscriptions(user_id: int = 1, db: Session = Depends(get_db)):
    rows = db.query(Subscription).filter(Subscription.user_id == user_id).all()
    return [subscription_to_dict(s) for s in rows]


@router.post("/")
def create_subscription(name: str, kind: str = "feed", user_id: int = 1, db: Session = Depends(get_db)):
    s = Subscription(user_id=user_id, name=name, kind=kind)
    db.add(s)
    db.commit()
    db.refresh(s)
    return subscription_to_dict(s)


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
    target = None
    ident = (subscription_id or "").strip()
    if ident.isdigit():
        target = (db.query(Subscription)
                  .filter(Subscription.user_id == user_id,
                          Subscription.id == int(ident)).first())
    if target is None:
        for s in db.query(Subscription).filter(Subscription.user_id == user_id).all():
            if subscription_uuid(s.id) == ident:
                target = s
                break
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
