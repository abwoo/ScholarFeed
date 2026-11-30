"""Full-text endpoints: GET/POST full text + figures for one paper.

- GET /papers/{id}/full-text — cached full text when fresh, otherwise
  one fetch through the ingestion/fulltext.py priority pipeline
  (RSS content:encoded → arXiv HTML → Europe PMC → open PDF → Exa).
- POST /papers/{id}/fetch-full-text — forced refetch (ignores the
  cache); body {"allow_exa": true} (default true). When the pipeline
  reaches Exa and no key is configured, this returns HTTP 502 with a
  Chinese reason pointing at 设置 → 插件 → Exa.
- GET /papers/{id}/figures — figures/tables extracted from the full
  text HTML (shared extract_figures). Only HTML full text yields
  figures: a PDF's images cannot be listed, and an Exa text result
  carries no HTML — those return [] with a Chinese note saying so.

Every failure carries a Chinese reason: unknown paper → 404,
Exa not connected → 502, "only abstract available" → 200 with
status "abstract_only" and a reason (never invented full text).
``{id}`` accepts a DOI (with slashes, via :path) or an integer db id,
same as the papers router.
"""
from __future__ import annotations

import logging

import httpx
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from api.deps import get_db
from api.errors import PAPER_NOT_FOUND
from api.routers.papers import public_id, resolve_paper
from ingestion import fulltext
from models import Paper
from plugins.errors import PluginNotConnectedError

router = APIRouter()

logger = logging.getLogger(__name__)

_NO_HTML_NOTE = ("仅 HTML 全文可提取图表：PDF 的图片无法从正文中列出，"
                 "Exa 返回的纯文本也没有图表；当前论文没有可用的 HTML 全文。")


class FetchFullTextBody(BaseModel):
    allow_exa: bool = True


def _paper_or_404(db: Session, paper_id: str) -> Paper:
    p = resolve_paper(db, paper_id)
    if p is None:
        raise HTTPException(status_code=404, detail=PAPER_NOT_FOUND)
    return p


def _fetch_or_502(paper: Paper, db: Session, *, allow_exa: bool,
                  force: bool) -> fulltext.FullTextResult:
    """Run the pipeline, mapping Exa-not-connected to HTTP 502 with the
    Chinese setup hint. Every other miss comes back as an
    ``abstract_only`` result (HTTP 200), not an error."""
    try:
        return fulltext.fetch_full_text(paper, session=db,
                                        allow_exa=allow_exa, force=force)
    except PluginNotConnectedError as e:
        raise HTTPException(status_code=502, detail=str(e)) from e
    except httpx.HTTPError as e:
        # Non-Exa network failure inside the pipeline: 502 + a fixed
        # Chinese reason; the raw exception stays in the server log.
        logger.warning("全文获取网络失败：%s", type(e).__name__)
        raise HTTPException(
            status_code=502,
            detail="全文获取失败：网络错误，请稍后重试。") from e
    except Exception as e:  # noqa: BLE001 - pipeline must not leak a 500
        logger.warning("全文获取失败：%s", type(e).__name__)
        raise HTTPException(
            status_code=502,
            detail="全文获取失败，请稍后重试。") from e


def _full_text_payload(paper: Paper, result: fulltext.FullTextResult) -> dict:
    return {
        "paper_id": public_id(paper), "db_id": paper.id,
        "status": result.status,  # full_text | abstract_only
        "source": result.source,  # rss_content | arxiv_html | europe_pmc | pdf | exa | None
        "text": result.text,  # None when abstract_only — never the abstract relabelled
        "text_chars": len(result.text) if result.text else 0,
        "has_html": result.html is not None,
        "figures_count": len(result.figures or []),
        "reason": result.reason or "",
        "from_cache": result.from_cache,
        "fetched_at": (result.fetched_at.isoformat() if result.fetched_at else None),
    }


@router.get("/{paper_id:path}/full-text")
def get_full_text(paper_id: str, db: Session = Depends(get_db)):
    """Cached full text when fresh, else one pipeline fetch."""
    paper = _paper_or_404(db, paper_id)
    return _full_text_payload(paper, _fetch_or_502(paper, db, allow_exa=True, force=False))


@router.post("/{paper_id:path}/fetch-full-text")
def fetch_full_text_endpoint(paper_id: str, body: FetchFullTextBody | None = None,
                             db: Session = Depends(get_db)):
    """Forced refetch, ignoring (and overwriting) the cache."""
    paper = _paper_or_404(db, paper_id)
    allow_exa = True if body is None else body.allow_exa
    return _full_text_payload(paper, _fetch_or_502(paper, db, allow_exa=allow_exa, force=True))


@router.get("/{paper_id:path}/figures")
def get_figures(paper_id: str, db: Session = Depends(get_db)):
    """Figures/tables from the full-text HTML (shared extract_figures).

    Uses the cached HTML when fresh, otherwise fetches once through
    the same pipeline (which caches the HTML for next time). The fetch
    here runs with allow_exa=False on purpose: Exa returns plain text,
    never HTML, so it can never produce a figure — routing it through
    Exa would only turn a "no figures" answer into a 502 when no key
    is configured. No HTML full text → empty list + a Chinese note,
    never invented figures."""
    paper = _paper_or_404(db, paper_id)
    result = _fetch_or_502(paper, db, allow_exa=False, force=False)
    # Figures were already extracted at fetch time (with the HTML source
    # URL as base, so relative img srcs resolve correctly) and stored in
    # the cache; only re-extract when a row predates that.
    figures = list(result.figures or [])
    if not figures and result.html:
        figures = fulltext.extract_figures(
            result.html, base_url=result.html_url or paper.url or "")
    note = ""
    if not figures:
        note = _NO_HTML_NOTE
    return {
        "paper_id": public_id(paper), "db_id": paper.id,
        "source": result.source, "status": result.status,
        "figures": figures,
        "note": note,
    }
