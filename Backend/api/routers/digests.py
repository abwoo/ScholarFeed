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
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from api.deps import get_db
from api.errors import DIGEST_NOT_FOUND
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
    # One query for every paper in the digest, reused for the papers
    # list and the deep-dive ids — never one db.get per id.
    ids = [pid for pid in (d.paper_ids or []) if isinstance(pid, int)]
    by_id = {p.id: p for p in
             db.query(Paper).filter(Paper.id.in_(ids)).all()} if ids else {}
    papers = [paper_to_dict(by_id[pid]) for pid in ids if pid in by_id]
    deep_dive = [public_id(by_id[pid]) for pid in ids[: d.top_n]
                 if pid in by_id]
    return {"id": d.id, "date": _date_str(d), "title": d.title,
            "body_markdown": d.body_markdown,
            "papers": papers, "deep_dive_paper_ids": deep_dive,
            "top_n": d.top_n}


@router.get("/")
def list_digests(user_id: int = 1, limit: int = Query(7, ge=1, le=100),
                 db: Session = Depends(get_db)):
    rows = (db.query(Digest).filter(Digest.user_id == user_id)
            .order_by(Digest.date.desc()).limit(limit).all())
    return [{"id": d.id, "date": _date_str(d), "title": d.title, "top_n": d.top_n} for d in rows]


@router.get("/today")
def get_today_digest(user_id: int = 1, db: Session = Depends(get_db)):
    d = (db.query(Digest).filter(Digest.user_id == user_id)
         .order_by(Digest.date.desc()).first())
    if not d:
        raise HTTPException(status_code=404, detail=DIGEST_NOT_FOUND)
    return digest_to_dict(d, db)


@router.get("/{digest_id}")
def get_digest(digest_id: int, db: Session = Depends(get_db)):
    d = db.get(Digest, digest_id)
    if not d:
        raise HTTPException(status_code=404, detail=DIGEST_NOT_FOUND)
    return digest_to_dict(d, db)
