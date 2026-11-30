"""Feed endpoints: per-source items + OPML import/export + health + collections."""
import uuid

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from adapters.rss.opml import export_opml, parse_opml
from api.deps import get_db
from api.errors import (COLLECTION_NOT_FOUND, NAME_EMPTY, OPML_TOO_LARGE)
from api.routers.subscriptions import (normalize_feed_url, sanitize_url,
                                       subscription_uuid_for_url)
from models import SourceType, StoredCollection, Subscription, SubscriptionSource

router = APIRouter()


def collection_uuid(name: str) -> str:
    """Stable UUID string for an OPML group name: uuid5 (namespace URL,
    ``scholarfeed:collection:<name>``) — the same derivation the iOS
    client uses for its local Collection ids, so both sides agree on a
    group's identity without a round-trip. Same namespace + uuid5 call
    shape as ``subscription_uuid``; only the name string differs."""
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"scholarfeed:collection:{name}"))


def _source_to_dict(src: SubscriptionSource, sub: Subscription | None = None) -> dict:
    return {"id": src.id,
            "subscription_id": src.subscription_id,
            "subscription_name": sub.name if sub else None,
            "name": sub.name if sub else src.source_id,
            "source_type": src.source_type.value,
            "source_id": sanitize_url(src.source_id),
            "url": sanitize_url(src.source_id),
            # Stable id for this feed URL (uuid5 of the normalised URL):
            # the same feed always maps to the same UUID, on any import,
            # on either side — this is what iOS dedups on.
            "uuid": subscription_uuid_for_url(src.source_id),
            "category": src.category,
            "enabled": sub.enabled if sub else True}


@router.get("/")
def list_feeds(user_id: int = 1, db: Session = Depends(get_db)):
    """Real subscriptions: every SubscriptionSource the user owns, with its
    Subscription's name/kind/enabled. Empty only when the user has none."""
    rows = (db.query(SubscriptionSource, Subscription)
            .join(Subscription, SubscriptionSource.subscription_id == Subscription.id)
            .filter(Subscription.user_id == user_id,
                    Subscription.deleted_at.is_(None))
            .order_by(SubscriptionSource.id).all())
    return {"feeds": [_source_to_dict(src, sub) for src, sub in rows]}


@router.get("/collections")
def list_collections(user_id: int = 1, db: Session = Depends(get_db)):
    """Persisted OPML groups (StoredCollection rows) with the feeds in each.

    A group is keyed by its category name per user, so a re-import upserts
    instead of duplicating. Categories that exist on SubscriptionSource
    rows but have no StoredCollection row yet (e.g. imported before this
    table existed) are included too, with the same uuid derivation — the
    endpoint reports what is actually stored, not only the new table.
    """
    stored = (db.query(StoredCollection)
              .filter(StoredCollection.user_id == user_id)
              .order_by(StoredCollection.sort_order, StoredCollection.id).all())
    sources = (db.query(SubscriptionSource)
               .join(Subscription, SubscriptionSource.subscription_id == Subscription.id)
               .filter(Subscription.user_id == user_id,
                       Subscription.deleted_at.is_(None)).all())
    by_category: dict[str, list[str]] = {}
    for src in sources:
        by_category.setdefault(src.category or "", []).append(
            subscription_uuid_for_url(src.source_id))
    seen: set[str] = set()
    collections = []
    for row in stored:
        seen.add(row.name)
        feed_uuids = by_category.get(row.name, [])
        collections.append({"id": row.uuid, "name": row.name,
                            "sort_order": row.sort_order,
                            "feed_uuids": feed_uuids, "feed_count": len(feed_uuids)})
    for name in sorted(by_category):
        if name and name not in seen:
            feed_uuids = by_category[name]
            collections.append({"id": collection_uuid(name), "name": name,
                                "sort_order": len(collections),
                                "feed_uuids": feed_uuids, "feed_count": len(feed_uuids)})
    return {"collections": collections}


def _upsert_collections(db: Session, user_id: int, category_names: list[str]) -> list[dict]:
    """Persist each OPML category as a StoredCollection (upsert by
    user + name); returns the groups with their stable uuids. New groups
    are appended after the existing ones in import order."""
    base = db.query(StoredCollection).filter(StoredCollection.user_id == user_id).count()
    out = []
    for i, name in enumerate(category_names):
        row = (db.query(StoredCollection)
               .filter(StoredCollection.user_id == user_id,
                       StoredCollection.name == name).first())
        if row is None:
            row = StoredCollection(user_id=user_id, uuid=collection_uuid(name),
                                   name=name, sort_order=base + i)
            db.add(row)
            db.flush()
        out.append({"id": row.uuid, "name": row.name, "sort_order": row.sort_order})
    return out


OPML_MAX_BYTES = 5 * 1024 * 1024


@router.post("/opml/import")
def import_opml(opml_text: str, user_id: int = 1, db: Session = Depends(get_db)):
    """Parse OPML text and persist each feed as Subscription +
    SubscriptionSource (D group, 2026-11-30: import used to parse only and
    drop the result, while export already read the DB).

    Returns the real parse counts plus how many feeds were newly imported
    vs skipped as already present (deduped by normalised feed URL for
    this user — the same URL with different casing/whitespace counts as
    the same feed). OPML categories are persisted as StoredCollection
    rows (upsert by name), so groups survive restarts; the response
    carries them as ``collections`` with their stable uuids.
    Source type is recorded as RSS: OPML is an RSS-outline format, and the
    RSS adapter sniffs Atom / JSON Feed payloads at fetch time.
    """
    if len((opml_text or "").encode("utf-8")) > OPML_MAX_BYTES:
        raise HTTPException(status_code=400, detail=OPML_TOO_LARGE)
    result = parse_opml(opml_text)
    existing = {normalize_feed_url(row[0]) for row in (
        db.query(SubscriptionSource.source_id)
        .join(Subscription, SubscriptionSource.subscription_id == Subscription.id)
        .filter(Subscription.user_id == user_id).all())}
    imported = 0
    for entry in result["entries"]:
        url = normalize_feed_url(entry.get("url") or "")
        if not url or url in existing:
            continue
        # The OPML htmlUrl is the subscription's website URL — persist it
        # on the Subscription instead of dropping it (it used to be
        # parsed and discarded; export then wrote htmlUrl="").
        website_url = (entry.get("html_url") or "").strip() or None
        sub = Subscription(user_id=user_id, name=entry.get("name") or url, kind="feed",
                           website_url=website_url)
        db.add(sub)
        db.flush()
        db.add(SubscriptionSource(subscription_id=sub.id, source_type=SourceType.RSS,
                                  source_id=url, category=entry.get("category") or None))
        existing.add(url)
        imported += 1
    # Groups persist even when every feed was a duplicate: the second
    # import of the same file must leave both counts unchanged. Empty
    # groups (an outline category with no feeds) persist too — the group
    # is the user's own data, not a side effect of having feeds in it —
    # so the upsert uses the parser's full category list, not just the
    # categories that happen to have entries.
    collections = _upsert_collections(db, user_id, result.get("category_names") or [])
    # Stable per-feed uuids on the entries, so the caller can match them
    # against GET /feeds/ (and iOS against its local ids) without a re-fetch.
    for entry in result["entries"]:
        entry["url"] = normalize_feed_url(entry.get("url") or "")
        entry["uuid"] = subscription_uuid_for_url(entry["url"]) if entry["url"] else None
    db.commit()
    result["imported"] = imported
    result["skipped_existing"] = result["unique_urls"] - imported
    result["collections"] = collections
    result["collections_stored"] = db.query(StoredCollection).filter(
        StoredCollection.user_id == user_id).count()
    return result


@router.post("/collections")
def create_collection(name: str, user_id: int = 1, db: Session = Depends(get_db)):
    """Create one of the user's own groups (collection), empty to start.

    Idempotent by name: creating an existing group returns it unchanged
    (``created`` False) instead of duplicating. Groups are never seeded
    by the backend — this endpoint and OPML import are the only ways one
    comes into existence.
    """
    from fastapi import HTTPException
    clean = (name or "").strip()
    if not clean:
        raise HTTPException(status_code=400, detail=NAME_EMPTY)
    row = (db.query(StoredCollection)
           .filter(StoredCollection.user_id == user_id,
                   StoredCollection.name == clean).first())
    if row is not None:
        return {"id": row.uuid, "name": row.name, "sort_order": row.sort_order,
                "created": False}
    base = db.query(StoredCollection).filter(StoredCollection.user_id == user_id).count()
    row = StoredCollection(user_id=user_id, uuid=collection_uuid(clean),
                           name=clean, sort_order=base)
    db.add(row)
    db.commit()
    db.refresh(row)
    return {"id": row.uuid, "name": row.name, "sort_order": row.sort_order,
            "created": True}


@router.delete("/collections/{collection_id}")
def delete_collection(collection_id: str, user_id: int = 1, db: Session = Depends(get_db)):
    """Delete one of the user's own groups, by its stable uuid.

    The feeds in the group are NOT deleted: their ``category`` is
    cleared, so they stay in the library ungrouped and the group truly
    disappears from GET /feeds/collections (which otherwise re-derives
    a group from any source still carrying that category). A group that
    exists only as a category on sources (no StoredCollection row) is
    deleted the same way. 404 when neither exists for this user.
    """
    from fastapi import HTTPException
    row = (db.query(StoredCollection)
           .filter(StoredCollection.user_id == user_id,
                   StoredCollection.uuid == collection_id).first())
    name = row.name if row is not None else None
    if name is None:
        # Derived-only group: find the category whose stable uuid matches.
        cats = {r[0] for r in (db.query(SubscriptionSource.category)
                               .join(Subscription,
                                     SubscriptionSource.subscription_id == Subscription.id)
                               .filter(Subscription.user_id == user_id,
                                       SubscriptionSource.category.isnot(None)).all())}
        for cat in cats:
            if cat and collection_uuid(cat) == collection_id:
                name = cat
                break
    if name is None:
        raise HTTPException(status_code=404, detail=COLLECTION_NOT_FOUND)
    # SQLAlchemy forbids update() on a joined query: collect the ids
    # first, then update by id.
    src_ids = [r[0] for r in (db.query(SubscriptionSource.id)
                              .join(Subscription,
                                    SubscriptionSource.subscription_id == Subscription.id)
                              .filter(Subscription.user_id == user_id,
                                      SubscriptionSource.category == name).all())]
    ungrouped = 0
    if src_ids:
        ungrouped = (db.query(SubscriptionSource)
                     .filter(SubscriptionSource.id.in_(src_ids))
                     .update({"category": None}, synchronize_session=False))
    if row is not None:
        db.delete(row)
    db.commit()
    return {"deleted": name, "ungrouped_feeds": ungrouped,
            "had_stored_row": row is not None}


@router.get("/opml/export")
def export_feeds_opml(user_id: int = 1, db: Session = Depends(get_db)):
    """Export the user's real subscriptions as OPML (same export_opml logic
    as the standalone helper; round-trips through parse_opml)."""
    rows = (db.query(SubscriptionSource, Subscription)
            .join(Subscription, SubscriptionSource.subscription_id == Subscription.id)
            .filter(Subscription.user_id == user_id)
            .order_by(SubscriptionSource.id).all())
    entries = [{"name": sub.name or src.source_id,
                "url": sanitize_url(src.source_id),
                "html_url": sub.website_url or "", "category": src.category or ""}
               for src, sub in rows]
    return {"opml": export_opml(entries)}
