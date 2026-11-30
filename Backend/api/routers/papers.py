"""Paper CRUD/read endpoints. Paper is the core entity.

ID contract (2026-11-30 integration alignment, see Documentation/api.md):
the DB primary key stays an integer, but the API serialises Paper.id as a
STRING — the DOI when present, otherwise str(db id) — because the iOS
client models Paper.id as String (DOI preferred). The integer key is still
exposed as db_id. GET /{paper_id} accepts either form: a DOI (URL-encoded
if it contains slashes) or a bare integer db id.
"""
import re as _re

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from api.deps import get_db
from api.errors import PAPER_NOT_FOUND, READ_STATUS_INVALID, SUBSCRIPTION_NOT_FOUND
from models import Paper, ReadingState

router = APIRouter()


def public_id(p: Paper) -> str:
    """Public string id: DOI first, database id as fallback."""
    return p.doi if p.doi else str(p.id)


def paper_to_dict(p: Paper, read: bool | None = None) -> dict:
    """Serialise one Paper. Both snake_case (DB column names) and camelCase
    (iOS client keys) are emitted so existing consumers keep working while
    the iOS client can decode directly. Authors are emitted as objects
    ({familyName, givenName}) for the iOS Paper type; author_names keeps the
    plain string list. ``read`` is the caller's ReadingState for this
    paper (True/False) or None when the caller did not resolve it —
    None means "unknown here", never "unread"."""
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
        "read": read,
        "source_id": p.source_id,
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
def list_papers(limit: int = Query(20, ge=1, le=100),
                offset: int = Query(0, ge=0), read_status: str = "all",
                subscription_id: str | None = None, user_id: int = 1,
                db: Session = Depends(get_db)):
    """List papers, newest first.

    ``read_status``: all (default) | read | unread. Unread means no
    ReadingState row with read=True for this user — a paper with no
    ReadingState row at all is unread, never pre-marked read.
    ``subscription_id``: the per-subscription view (chosen over a
    separate GET /feeds/{id}/items endpoint so there is exactly one
    paper-listing surface). Accepts a subscription's integer db_id, its
    stable UUID string, or a raw feed URL / source_id string, which
    filters on Paper.source_id directly; an unknown subscription id
    404s, a raw URL that matches nothing returns [].
    """
    if read_status not in ("all", "read", "unread"):
        raise HTTPException(status_code=400, detail=READ_STATUS_INVALID)
    q = db.query(Paper)
    if subscription_id:
        from api.routers.subscriptions import resolve_subscription, subscription_source_ids
        ident = subscription_id.strip()
        if ident.startswith(("http://", "https://")):
            wanted = [ident]
        else:
            sub = resolve_subscription(db, user_id, ident)
            if sub is None:
                raise HTTPException(status_code=404, detail=SUBSCRIPTION_NOT_FOUND)
            wanted = subscription_source_ids(sub)
        q = q.filter(Paper.source_id.in_(wanted))
    read_ids = {r[0] for r in db.query(ReadingState.paper_id).filter(
        ReadingState.user_id == user_id, ReadingState.read == True).all()}  # noqa: E712
    if read_status != "all":
        if read_status == "read":
            # No read rows at all: match nothing (ids are positive).
            q = q.filter(Paper.id.in_(read_ids)) if read_ids else q.filter(Paper.id == -1)
        else:
            q = q.filter(~Paper.id.in_(read_ids)) if read_ids else q
    rows = q.order_by(Paper.published_date.desc()).limit(limit).offset(offset).all()
    return [paper_to_dict(p, read=(p.id in read_ids)) for p in rows]


def _set_read(db: Session, user_id: int, paper: Paper, read: bool) -> dict:
    """Upsert the ReadingState row for one user + paper. Read state is
    keyed by the paper's integer id (the DOI is only the public API id;
    resolve_paper already mapped DOI -> row, so the state is unambiguous)."""
    row = (db.query(ReadingState)
           .filter(ReadingState.user_id == user_id,
                   ReadingState.paper_id == paper.id).first())
    if row is None:
        row = ReadingState(user_id=user_id, paper_id=paper.id, read=read)
        db.add(row)
    else:
        row.read = read
    db.commit()
    db.refresh(row)
    return {"paper_id": public_id(paper), "db_id": paper.id, "read": row.read}


@router.post("/read-all")
def mark_all_read(subscription_id: str | None = None, user_id: int = 1,
                  db: Session = Depends(get_db)):
    """Mark every paper read for this user (optionally only the papers
    of one subscription — same subscription_id forms as GET /papers/).
    Papers already marked read are left untouched; papers with no row
    get one. Returns how many papers were newly marked read."""
    q = db.query(Paper)
    if subscription_id:
        from api.routers.subscriptions import resolve_subscription, subscription_source_ids
        ident = subscription_id.strip()
        if ident.startswith(("http://", "https://")):
            wanted = [ident]
        else:
            sub = resolve_subscription(db, user_id, ident)
            if sub is None:
                raise HTTPException(status_code=404, detail=SUBSCRIPTION_NOT_FOUND)
            wanted = subscription_source_ids(sub)
        q = q.filter(Paper.source_id.in_(wanted))
    paper_ids = [r[0] for r in q.with_entities(Paper.id).all()]
    already = {r[0] for r in db.query(ReadingState.paper_id).filter(
        ReadingState.user_id == user_id, ReadingState.read == True).all()}  # noqa: E712
    # Batch upsert: one query for the existing rows, then one commit —
    # no per-paper SELECT in the loop.
    existing = {r.paper_id: r for r in db.query(ReadingState).filter(
        ReadingState.user_id == user_id,
        ReadingState.paper_id.in_(paper_ids)).all()} if paper_ids else {}
    marked = 0
    for pid in paper_ids:
        if pid in already:
            continue
        row = existing.get(pid)
        if row is None:
            db.add(ReadingState(user_id=user_id, paper_id=pid, read=True))
        else:
            row.read = True
        marked += 1
    db.commit()
    return {"marked_read": marked, "total_papers": len(paper_ids)}


@router.post("/{paper_id:path}/read")
def mark_paper_read(paper_id: str, user_id: int = 1, db: Session = Depends(get_db)):
    p = resolve_paper(db, paper_id)
    if not p:
        raise HTTPException(status_code=404, detail=PAPER_NOT_FOUND)
    return _set_read(db, user_id, p, True)


@router.post("/{paper_id:path}/unread")
def mark_paper_unread(paper_id: str, user_id: int = 1, db: Session = Depends(get_db)):
    p = resolve_paper(db, paper_id)
    if not p:
        raise HTTPException(status_code=404, detail=PAPER_NOT_FOUND)
    return _set_read(db, user_id, p, False)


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
        raise HTTPException(status_code=404, detail=PAPER_NOT_FOUND)
    return summary_for_paper(p)


@router.get("/{paper_id:path}/summary")
def get_paper_summary(paper_id: str, db: Session = Depends(get_db)):
    return _get_summary_or_404(paper_id, db)


@router.post("/{paper_id:path}/summary")
def post_paper_summary(paper_id: str, db: Session = Depends(get_db)):
    # POST is an alias for GET: summarising is a pure read, no state change.
    return _get_summary_or_404(paper_id, db)


@router.get("/{paper_id:path}")
def get_paper(paper_id: str, user_id: int = 1, db: Session = Depends(get_db)):
    p = resolve_paper(db, paper_id)
    if not p:
        raise HTTPException(status_code=404, detail=PAPER_NOT_FOUND)
    row = (db.query(ReadingState)
           .filter(ReadingState.user_id == user_id,
                   ReadingState.paper_id == p.id).first())
    return paper_to_dict(p, read=(row.read if row is not None else False))
