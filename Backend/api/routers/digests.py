"""Daily digest endpoints (08:30 Asia/Shanghai; generation in scheduler/tasks.py).

Digest response contract (2026-11-30 integration alignment):
GET /{digest_id} returns BOTH the stored body_markdown AND a structured
"papers" list resolved from Digest.paper_ids, plus "deep_dive_paper_ids"
(the first top_n papers' public string ids). The iOS client decodes the
papers list; body_markdown stays for the reader view. GET /today returns
the latest digest in the same shape (404 when no digest has been generated
yet — digests are generated and persisted by the scheduler task
generate_daily_digest, scheduler/tasks.py, daily 08:30 Asia/Shanghai beat;
an empty library or an empty window persists an explicitly empty digest,
never old papers passed off as today's).
"""
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from api.deps import get_db
from api.routers.papers import paper_to_dict, public_id
from models import Digest, Paper

import datetime as dt

router = APIRouter()


def _date_str(d: Digest) -> str:
    # Digest.date is a DateTime column; emit date-only ISO ("YYYY-MM-DD")
    # so the iOS DTO's yyyy-MM-dd formatter parses it.
    v = d.date
    if isinstance(v, dt.datetime):
        return v.date().isoformat()
    return str(v)


def digest_to_dict(d: Digest, db: Session) -> dict:
    papers = []
    if d.paper_ids:
        for pid in d.paper_ids:
            p = db.get(Paper, pid) if isinstance(pid, int) else None
            if p is not None:
                papers.append(paper_to_dict(p))
    deep_dive = [public_id(p) for p in
                 [db.get(Paper, pid) for pid in (d.paper_ids or [])[: d.top_n]]
                 if p is not None]
    return {"id": d.id, "date": _date_str(d), "title": d.title,
            "body_markdown": d.body_markdown,
            "papers": papers, "deep_dive_paper_ids": deep_dive,
            "top_n": d.top_n}


@router.get("/")
def list_digests(user_id: int = 1, limit: int = 7, db: Session = Depends(get_db)):
    rows = (db.query(Digest).filter(Digest.user_id == user_id)
            .order_by(Digest.date.desc()).limit(limit).all())
    return [{"id": d.id, "date": _date_str(d), "title": d.title, "top_n": d.top_n} for d in rows]


@router.get("/today")
def get_today_digest(user_id: int = 1, db: Session = Depends(get_db)):
    d = (db.query(Digest).filter(Digest.user_id == user_id)
         .order_by(Digest.date.desc()).first())
    if not d:
        raise HTTPException(status_code=404, detail="no digest generated yet")
    return digest_to_dict(d, db)


@router.get("/{digest_id}")
def get_digest(digest_id: int, db: Session = Depends(get_db)):
    d = db.get(Digest, digest_id)
    if not d:
        return {"error": "not found"}
    return digest_to_dict(d, db)
