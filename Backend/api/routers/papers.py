"""Paper CRUD/read endpoints. Paper is the core entity.

ID contract (2026-11-30 integration alignment, see Documentation/api.md):
the DB primary key stays an integer, but the API serialises Paper.id as a
STRING — the DOI when present, otherwise str(db id) — because the iOS
client models Paper.id as String (DOI preferred). The integer key is still
exposed as db_id. GET /{paper_id} accepts either form: a DOI (URL-encoded
if it contains slashes) or a bare integer db id.
"""
from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from api.deps import get_db
from models import Paper

router = APIRouter()


def public_id(p: Paper) -> str:
    """Public string id: DOI first, database id as fallback."""
    return p.doi if p.doi else str(p.id)


def paper_to_dict(p: Paper) -> dict:
    """Serialise one Paper. Both snake_case (DB column names) and camelCase
    (iOS client keys) are emitted so existing consumers keep working while
    the iOS client can decode directly. Authors are emitted as objects
    ({familyName, givenName}) for the iOS Paper type; author_names keeps the
    plain string list."""
    authors = [{"familyName": a.name, "givenName": None} for a in p.authors]
    published = None
    if p.published_date is not None:
        # Emit strict ISO-8601 with a timezone so Foundation's .iso8601
        # decoder on iOS parses it: naive datetimes are treated as UTC.
        published = p.published_date.isoformat()
        if p.published_date.tzinfo is None:
            published += "Z"
        else:
            published = published.replace("+00:00", "Z")
    return {
        # identity — string id is the contract; db_id is the integer PK
        "id": public_id(p), "db_id": p.id,
        "title": p.title, "doi": p.doi, "pmid": p.pmid,
        "arxiv_id": p.arxiv_id, "arxivId": p.arxiv_id,
        "journal": p.journal_name, "journal_name": p.journal_name,
        "journalName": p.journal_name,
        "published_date": published, "publishedAt": published,
        "publishedDate": published,
        "abstract": p.abstract,
        "url": p.url, "pdf_url": p.pdf_url, "pdfUrl": p.pdf_url,
        "keywords": p.keywords or [],
        "relevance_score": p.relevance_score, "relevanceScore": p.relevance_score,
        "authors": authors, "author_names": [a.name for a in p.authors],
        "versions": [{"version": i + 1, "identifier": v.identifier,
                      "version_label": v.version_label, "url": v.url}
                     for i, v in enumerate(p.versions)],
    }


def resolve_paper(db: Session, paper_id: str) -> Paper | None:
    """Resolve by DOI first (exact match), then by integer db id."""
    if paper_id:
        p = db.query(Paper).filter(Paper.doi == paper_id).first()
        if p:
            return p
    if paper_id.isdigit():
        return db.get(Paper, int(paper_id))
    return None


@router.get("/")
def list_papers(limit: int = 20, offset: int = 0, db: Session = Depends(get_db)):
    rows = db.query(Paper).order_by(Paper.published_date.desc()).limit(limit).offset(offset).all()
    return [paper_to_dict(p) for p in rows]


@router.get("/{paper_id:path}")
def get_paper(paper_id: str, db: Session = Depends(get_db)):
    p = resolve_paper(db, paper_id)
    if not p:
        return {"error": "not found"}
    return paper_to_dict(p)
