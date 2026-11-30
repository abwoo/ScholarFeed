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
