"""Feed endpoints: per-source items + OPML import/export + health."""
from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from adapters.rss.opml import export_opml, parse_opml
from api.deps import get_db
from models import SourceType, Subscription, SubscriptionSource

router = APIRouter()


def _source_to_dict(src: SubscriptionSource, sub: Subscription | None = None) -> dict:
    return {"id": src.id,
            "subscription_id": src.subscription_id,
            "subscription_name": sub.name if sub else None,
            "name": sub.name if sub else src.source_id,
            "source_type": src.source_type.value,
            "source_id": src.source_id,
            "url": src.source_id,
            "category": src.category,
            "enabled": sub.enabled if sub else True}


@router.get("/")
def list_feeds(user_id: int = 1, db: Session = Depends(get_db)):
    """Real subscriptions: every SubscriptionSource the user owns, with its
    Subscription's name/kind/enabled. Empty only when the user has none."""
    rows = (db.query(SubscriptionSource, Subscription)
            .join(Subscription, SubscriptionSource.subscription_id == Subscription.id)
            .filter(Subscription.user_id == user_id)
            .order_by(SubscriptionSource.id).all())
    return {"feeds": [_source_to_dict(src, sub) for src, sub in rows]}


@router.post("/opml/import")
def import_opml(opml_text: str, user_id: int = 1, db: Session = Depends(get_db)):
    """Parse OPML text and persist each feed as Subscription +
    SubscriptionSource (D group, 2026-11-30: import used to parse only and
    drop the result, while export already read the DB).

    Returns the real parse counts plus how many feeds were newly imported
    vs skipped as already present (deduped by feed URL for this user).
    Source type is recorded as RSS: OPML is an RSS-outline format, and the
    RSS adapter sniffs Atom / JSON Feed payloads at fetch time.
    """
    result = parse_opml(opml_text)
    existing = {row[0] for row in (
        db.query(SubscriptionSource.source_id)
        .join(Subscription, SubscriptionSource.subscription_id == Subscription.id)
        .filter(Subscription.user_id == user_id).all())}
    imported = 0
    for entry in result["entries"]:
        url = (entry.get("url") or "").strip()
        if not url or url in existing:
            continue
        sub = Subscription(user_id=user_id, name=entry.get("name") or url, kind="feed")
        db.add(sub)
        db.flush()
        db.add(SubscriptionSource(subscription_id=sub.id, source_type=SourceType.RSS,
                                  source_id=url, category=entry.get("category") or None))
        existing.add(url)
        imported += 1
    db.commit()
    result["imported"] = imported
    result["skipped_existing"] = result["unique_urls"] - imported
    return result


@router.get("/opml/export")
def export_feeds_opml(user_id: int = 1, db: Session = Depends(get_db)):
    """Export the user's real subscriptions as OPML (same export_opml logic
    as the standalone helper; round-trips through parse_opml)."""
    rows = (db.query(SubscriptionSource, Subscription)
            .join(Subscription, SubscriptionSource.subscription_id == Subscription.id)
            .filter(Subscription.user_id == user_id)
            .order_by(SubscriptionSource.id).all())
    entries = [{"name": sub.name or src.source_id, "url": src.source_id,
                "html_url": "", "category": src.category or ""}
               for src, sub in rows]
    return {"opml": export_opml(entries)}
