"""Subscriptions: feeds, journals, keywords, authors (OPML import lives in adapters/rss/opml.py)."""
from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from api.deps import get_db
from models import Subscription

router = APIRouter()


@router.get("/")
def list_subscriptions(user_id: int = 1, db: Session = Depends(get_db)):
    rows = db.query(Subscription).filter(Subscription.user_id == user_id).all()
    return [{"id": s.id, "name": s.name, "kind": s.kind, "enabled": s.enabled,
             "sources": [{"type": x.source_type.value, "id": x.source_id} for x in s.sources]} for s in rows]


@router.post("/")
def create_subscription(name: str, kind: str = "feed", user_id: int = 1, db: Session = Depends(get_db)):
    s = Subscription(user_id=user_id, name=name, kind=kind)
    db.add(s)
    db.commit()
    db.refresh(s)
    return {"id": s.id, "name": s.name, "kind": s.kind}
