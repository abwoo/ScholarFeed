"""Citation-chain endpoints (2026-11-30, second-tier, A group).

- GET /papers/{id}/references — who this paper cited.
- GET /papers/{id}/cited_by — who cited this paper.

Both return 200 with a status field, the same honesty shape as the
full-text endpoint: ``status`` is ``"ok"`` | ``"source_unavailable"``
| ``"not_verified"``. A failed upstream (Crossref / OpenAlex 429 or
network error) is ``source_unavailable`` with a Chinese reason —
never an empty list pretending "no citations", never invented rows.
A paper with no DOI and no OpenAlex id is ``not_verified``.

Unknown paper -> 404. ``{id}`` accepts a DOI (with slashes, via
:path) or an integer db id, same as the papers / full-text routers.

ROUTING NOTE (same trap as fulltext.py): this router must be mounted
BEFORE the papers router, because papers has GET /{paper_id:path},
whose :path converter would swallow "/{id}/references" and
"/{id}/cited_by" as a paper id. See the registration snippet in the
A-group handover (main.py, citations before papers, both mounts).
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from api.deps import get_db
from api.errors import PAPER_NOT_FOUND
from api.routers.papers import public_id, resolve_paper
from ingestion import citations
from models import Paper

router = APIRouter()


def _paper_or_404(db: Session, paper_id: str) -> Paper:
    p = resolve_paper(db, paper_id)
    if p is None:
        raise HTTPException(status_code=404, detail=PAPER_NOT_FOUND)
    return p


def _openalex_id(paper: Paper) -> str | None:
    """OpenAlex id from the paper's identifiers, if one was stored."""
    try:
        for ident in (paper.identifiers or []):
            if getattr(ident, "scheme", None) == "openalex" and ident.value:
                return ident.value
    except Exception:  # detached instance / lazy load unavailable
        pass
    return None


def _payload(paper: Paper, result: citations.CitationResult) -> dict:
    return {
        "paper_id": public_id(paper), "db_id": paper.id,
        "status": result.status,  # ok | source_unavailable | not_verified
        "source": result.source,  # crossref | openalex | ""
        "items": [c.to_dict() for c in result.items],
        "count": len(result.items),
        "reason": result.reason or "",
        "from_cache": result.from_cache,
    }


@router.get("/{paper_id:path}/references")
def get_references(paper_id: str, db: Session = Depends(get_db)):
    """Who this paper cited (Crossref references, OpenAlex fallback)."""
    paper = _paper_or_404(db, paper_id)
    result = citations.fetch_references(doi=paper.doi,
                                        openalex_id=_openalex_id(paper))
    return _payload(paper, result)


@router.get("/{paper_id:path}/cited_by")
def get_cited_by(paper_id: str, db: Session = Depends(get_db)):
    """Who cited this paper (OpenAlex cited_by_api_url)."""
    paper = _paper_or_404(db, paper_id)
    result = citations.fetch_cited_by(doi=paper.doi,
                                      openalex_id=_openalex_id(paper))
    return _payload(paper, result)
