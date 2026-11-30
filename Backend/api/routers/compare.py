"""Cross-paper comparison endpoint (2026-11-30, second-tier, A group).

- POST /ai/compare — one comparison table for 2–5 papers.

Input: {"paper_ids": ["<doi-or-db-id>", ...]} (2–5, otherwise 400).
Each paper's text is its title + abstract + cached full text when
present (same lookup as /ai/interpret: ``ai._cached_full_text``);
a paper with no abstract and no cached full text still gets a row,
but every cell of it is "未提及" — the parser enforces that, since
no quote can verify against empty text.

The model call goes through the existing generic AI path:
``AIClient.complete(messages)`` (no new client, no new key handling)
with the prompt / parser shared from ``routers.ai``
(``COMPARE_SYSTEM_PROMPT`` / ``build_compare_prompt`` /
``parse_comparison``). Manual trigger only: nothing calls this
automatically.

Honesty rules (enforced in ``ai.parse_comparison``):
- five fixed columns: research_question / method / data / results /
  limitations; one row per paper;
- a cell is kept only when it carries a quote that appears verbatim
  in THAT paper's own text; a quote from another paper is dropped
  and the cell becomes "未提及" — cross-paper content never leaks
  into the wrong cell;
- a cell with no verified quote is "未提及", never invented.

Caching / reuse: the response is cached in memory under a stable
``comparison_id`` (SHA-256 of the sorted paper ids, 7-day TTL) and
returned with ``from_cache: true`` on a repeat request for the same
set — the same "only successes are cached" convention as the
full-text and citation caches. No new DB table: the comparison is
derived data, and the TTL cache is enough for a manual, repeatable
action. The iOS side additionally keeps the last result per paper
set in UserDefaults (see ReaderCompare.swift).
"""
from __future__ import annotations

import datetime as dt
import hashlib
from collections import OrderedDict

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from api.deps import get_db
from api.errors import PAPER_NOT_FOUND
from api.routers.ai import (
    COMPARE_COLUMNS, COMPARE_SYSTEM_PROMPT, _cached_full_text,
    build_compare_prompt, get_ai_client, parse_comparison, _STATUS_BY_KIND,
)
from api.routers.papers import public_id, resolve_paper
from intelligence.ai_client import AIClient, AIError
from models import Paper

router = APIRouter()

MIN_PAPERS = 2
MAX_PAPERS = 5
_CACHE_TTL = dt.timedelta(days=7)

# comparison_id -> (fetched_at, response dict). In-memory only; see
# module docstring for why there is no DB table. Bounded LRU (512
# entries): the least recently used comparison is evicted first.
_COMPARE_CACHE_MAXSIZE = 512
_compare_cache: OrderedDict[str, tuple[dt.datetime, dict]] = OrderedDict()


def _paper_version(paper: Paper, text: str) -> str:
    """Version stamp for one paper: updated_at + a hash of the text the
    comparison actually read (title + abstract + cached full text).
    A re-fetch or an edit changes the stamp, so a stale comparison is
    never served as fresh."""
    updated = getattr(paper, "updated_at", None)
    stamp = updated.isoformat() if updated is not None else ""
    digest = hashlib.sha256((text or "").encode("utf-8")).hexdigest()[:16]
    return f"{stamp}|{digest}"


def comparison_id_for(paper_ids: list[str], model: str = "",
                      versions: list[str] | None = None) -> str:
    """Stable id for one paper set: SHA-256 of the sorted public ids
    plus the model and each paper's version stamp. The same set in any
    order maps to the same id (and the same cache); a model change or a
    paper update maps to a different id, so the old comparison is never
    reused silently."""
    parts = sorted(paper_ids)
    if versions:
        parts = [f"{pid}|{ver}" for pid, ver in
                 sorted(zip(paper_ids, versions))]
    key = "\n".join([model or "", *parts])
    return hashlib.sha256(key.encode("utf-8")).hexdigest()[:32]


def _paper_text(db: Session, paper: Paper) -> str:
    """Title + abstract + cached full text, for the prompt and for
    quote verification. Empty parts are skipped, never invented."""
    parts = [paper.title or ""]
    if paper.abstract and paper.abstract.strip():
        parts.append(paper.abstract)
    full_text = _cached_full_text(db, paper.id)
    if full_text and full_text.strip():
        parts.append(full_text)
    return "\n".join(p for p in parts if p.strip())


class CompareRequest(BaseModel):
    paper_ids: list[str] = []


class CompareResponse(BaseModel):
    comparison_id: str
    paper_ids: list[str]
    columns: list[str] = list(COMPARE_COLUMNS)
    papers: dict  # paper_id -> {column: {"text": str, "quotes": [str]}}
    model: str
    from_cache: bool = False


@router.post("/compare", response_model=CompareResponse)
def compare_papers(req: CompareRequest, db: Session = Depends(get_db),
                   client: AIClient = Depends(get_ai_client)):
    """Compare 2–5 papers in one five-column table (manual trigger)."""
    ids = [str(p).strip() for p in (req.paper_ids or []) if str(p).strip()]
    if len(ids) < MIN_PAPERS or len(ids) > MAX_PAPERS:
        raise HTTPException(
            status_code=400,
            detail=f"对比需要 2–5 篇论文，当前给了 {len(ids)} 篇。",
        )
    papers: list[Paper] = []
    for paper_id in ids:
        paper = resolve_paper(db, paper_id)
        if paper is None:
            raise HTTPException(
                status_code=404, detail=f"{PAPER_NOT_FOUND}：{paper_id}")
        papers.append(paper)

    public_ids = [public_id(p) for p in papers]
    model_name = getattr(getattr(client, "config", None), "model", "") or ""
    paper_dicts = [{"paper_id": public_id(p), "title": p.title or "",
                    "text": _paper_text(db, p)} for p in papers]
    versions = [_paper_version(p, d["text"])
                for p, d in zip(papers, paper_dicts)]
    comparison_id = comparison_id_for(public_ids, model=model_name,
                                      versions=versions)

    cached = _compare_cache.get(comparison_id)
    if cached is not None:
        fetched_at, payload = cached
        if (dt.datetime.now(dt.timezone.utc) - fetched_at) <= _CACHE_TTL:
            _compare_cache.move_to_end(comparison_id)
            return CompareResponse(**{**payload, "from_cache": True})
        del _compare_cache[comparison_id]

    messages = [
        {"role": "system", "content": COMPARE_SYSTEM_PROMPT},
        {"role": "user", "content": build_compare_prompt(paper_dicts)},
    ]
    try:
        raw = client.complete(messages)
        parsed = parse_comparison(raw, paper_dicts)
    except AIError as exc:
        raise HTTPException(status_code=_STATUS_BY_KIND.get(exc.kind, 502),
                            detail=exc.message)
    payload = {
        "comparison_id": comparison_id,
        "paper_ids": public_ids,
        "columns": list(COMPARE_COLUMNS),
        "papers": parsed["papers"],
        "model": client.config.model,
        "from_cache": False,
    }
    _compare_cache[comparison_id] = (
        dt.datetime.now(dt.timezone.utc), payload)
    _compare_cache.move_to_end(comparison_id)
    while len(_compare_cache) > _COMPARE_CACHE_MAXSIZE:
        _compare_cache.popitem(last=False)
    return CompareResponse(**payload)
