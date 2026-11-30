"""Paper CRUD/read endpoints. Paper is the core entity.

ID contract (2026-11-30 integration alignment, see Documentation/api.md):
the DB primary key stays an integer, but the API serialises Paper.id as a
STRING — the DOI when present, otherwise str(db id) — because the iOS
client models Paper.id as String (DOI preferred). The integer key is still
exposed as db_id. GET /{paper_id} accepts either form: a DOI (URL-encoded
if it contains slashes) or a bare integer db id.
"""
import re as _re

from fastapi import APIRouter, Depends, HTTPException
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


# ---------------------------------------------------------------------------
# Extractive summary (2026-11-30, B group) -- small-scope, no external LLM.
# Only re-uses sentences already present in the paper's abstract; it never
# invents content. A paper with no abstract returns empty fields with
# has_abstract=False, never a fabricated summary.
# NOTE: these routes are declared BEFORE GET /{paper_id:path} below --
# the :path route would otherwise swallow "/{id}/summary" as a paper id.
# The summary routes themselves also use :path, so a DOI containing
# slashes (10.1234/...) reaches them as one paper id instead of 404ing.
# ---------------------------------------------------------------------------
_SENTENCE_SPLIT = _re.compile(r"(?<=[.!?])\s+")

# Cue words are deliberately narrow: a sentence only lands in a slot when
# it actually says that kind of thing. Anything unmatched stays out
# rather than being forced into a slot.
_QUESTION_CUES = ("?", "we investigate", "we ask", "we asked", "aim", "aims",
                  "objective", "whether", "here we", "we address", "we examine",
                  "research question", "we explore")
_METHOD_CUES = ("we use", "we used", "we developed", "we trained", "we recorded",
                "we conducted", "method", "methods", "participants", "subjects",
                "approach", "experiment", "experiments", "we applied",
                "we implemented", "we collected", "we measured", "model")
_RESULT_CUES = ("we found", "we find", "we show", "we showed", "results show",
                "results showed", "demonstrate", "demonstrates", "revealed",
                "reveals", "significantly", "increased", "decreased", "improved",
                "outperformed", "we observed", "we report")
_LIMITATION_CUES = ("limitation", "limitations", "however", "caveat",
                    "future work", "small sample", "limited to", "remains unclear",
                    "further work", "notwithstanding")


def _split_sentences(abstract: str) -> list[str]:
    return [s.strip() for s in _SENTENCE_SPLIT.split(abstract.strip()) if s.strip()]


def _first_matching(sentences: list[str], cues: tuple[str, ...], exclude: set[int]) -> str:
    for i, s in enumerate(sentences):
        if i in exclude:
            continue
        low = s.lower()
        if any(c in low for c in cues):
            return s
    return ""


def extract_summary_fields(abstract: str | None) -> dict:
    """Extract research_question / method / result / limitations from an
    abstract by sentence cues. Empty strings mean 'not stated in the
    abstract' -- never filled with invented text."""
    if not abstract or not abstract.strip():
        return {"research_question": "", "method": "", "result": "",
                "limitations": "", "has_abstract": False}
    sentences = _split_sentences(abstract)
    used: set[int] = set()

    def pick(cues: tuple[str, ...], fallback_index: int | None) -> str:
        text = _first_matching(sentences, cues, used)
        if text:
            used.add(sentences.index(text))
            return text
        if fallback_index is not None and 0 <= fallback_index < len(sentences) \
                and fallback_index not in used:
            used.add(fallback_index)
            return sentences[fallback_index]
        return ""

    # First sentence usually states the question; last sentence usually
    # states the takeaway -- only as fallbacks when no cue matches.
    question = pick(_QUESTION_CUES, 0)
    method = pick(_METHOD_CUES, 1 if len(sentences) > 1 else None)
    result = pick(_RESULT_CUES, len(sentences) - 1 if len(sentences) > 1 else None)
    limitations = pick(_LIMITATION_CUES, None)
    return {"research_question": question, "method": method, "result": result,
            "limitations": limitations, "has_abstract": True}


def summary_for_paper(p: Paper) -> dict:
    """Build the summary payload for a resolved Paper (never 404s here;
    callers resolve the paper first)."""
    fields = extract_summary_fields(p.abstract)
    text = ""
    if fields["has_abstract"]:
        try:
            from intelligence.summary_templates import render_summary
            text = render_summary(
                paper_to_dict(p), "abstract",
                confirmed=fields["research_question"] or "见摘要原文要点",
                unverified="方法细节需看全文（未核实）"
                if not fields["method"] else "方法细节以全文为准（未核实）",
            )
        except Exception:
            text = ""
    return {
        "paper_id": public_id(p), "db_id": p.id,
        "basis": "abstract",  # abstract-only: full text is never fetched here
        "has_abstract": fields["has_abstract"],
        "research_question": fields["research_question"],
        "method": fields["method"],
        "result": fields["result"],
        "limitations": fields["limitations"],
        "text": text,
    }


def _get_summary_or_404(paper_id: str, db: Session) -> dict:
    p = resolve_paper(db, paper_id)
    if not p:
        raise HTTPException(status_code=404, detail="paper not found")
    return summary_for_paper(p)


@router.get("/{paper_id:path}/summary")
def get_paper_summary(paper_id: str, db: Session = Depends(get_db)):
    return _get_summary_or_404(paper_id, db)


@router.post("/{paper_id:path}/summary")
def post_paper_summary(paper_id: str, db: Session = Depends(get_db)):
    # POST is an alias for GET: summarising is a pure read, no state change.
    return _get_summary_or_404(paper_id, db)


@router.get("/{paper_id:path}")
def get_paper(paper_id: str, db: Session = Depends(get_db)):
    p = resolve_paper(db, paper_id)
    if not p:
        raise HTTPException(status_code=404, detail="paper not found")
    return paper_to_dict(p)
