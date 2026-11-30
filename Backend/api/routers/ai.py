"""AI interpretation endpoints (2026-11-30, A group).

Generic OpenAI-compatible interface — no vendor or model is hardcoded.
The backend key comes from environment variables only
(SCHOLARFEED_AI_API_KEY / SCHOLARFEED_AI_MODEL / SCHOLARFEED_AI_BASE_URL);
see ``api.config.AIConfig`` and ``Documentation/ai.md``.

- POST /ai/interpret — structured interpretation of one paper.
  Manual trigger only: nothing in the backend calls this automatically.
  When paper_id is given, the cached full text (FullTextCache, see
  ``_cached_full_text``) is read automatically: basis is "full_text"
  when it exists, "abstract" otherwise.
- POST /ai/ask — answer one question about one paper, from that paper
  only. When the paper does not mention the answer, the answer is
  exactly "这篇论文里没提到". Manual trigger only.
- GET /ai/config — only booleans: whether base_url / model are set and
  whether a key exists. The key itself is NEVER returned.

Error mapping (all Chinese, never leaking the key):
  AI not configured -> 503; provider 401 -> 401 ("AI Key 无效");
  provider 400 -> 400; provider 429 -> 429; provider timeout -> 504;
  other provider failures -> 502.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
from collections import OrderedDict

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from api.config import AIConfig, get_ai_config
from api.deps import get_db
from api.errors import PAPER_NOT_FOUND
from intelligence.ai_client import (
    AIClient, AIError, NOT_MENTIONED, NOT_VERIFIED, _strip_code_fence,
    _verify_quote_list,
)

router = APIRouter()

# AIError kind -> HTTP status for the interpret endpoint.
_STATUS_BY_KIND = {
    "not_configured": 503,
    "unauthorized": 401,
    "rate_limited": 429,
    "timeout": 504,
    "transport": 502,
    "bad_response": 502,
    "bad_request": 400,
}


def get_ai_client(config: AIConfig = Depends(get_ai_config)) -> AIClient:
    """Build the client from the current environment config.

    Tests override this dependency with an AIClient wired to a fake
    transport, so no real network call is ever made in tests.
    """
    return AIClient(config=config)


# ---------------------------------------------------------------------------
# Full-text cache lookup (2026-11-30, first-tier AI capability).
#
# Real convention, as landed by the full-text lane in models.py /
# ingestion/fulltext.py (read 2026-11-30, after it landed mid-task):
#   table  full_text_cache
#   model  models.FullTextCache: id / paper_id INTEGER FK -> papers.id
#          (unique, NOT a DOI string) / source / text / html / figures /
#          fetched_at (+ created_at / updated_at)
#   reader get_cached_full_text(session, paper_id: int, ttl_days=None)
#          -> FullTextResult | None; FullTextResult carries .text and
#          .has_full_text; TTL is 7 days by default (env
#          SCHOLARFEED_FULLTEXT_TTL_DAYS) and a stale row reads as a miss.
#
# This module never creates or writes that table — it only reads it, and
# only by integer db id (the paper is resolved first). The lookup is
# layered so a cache problem can never break an interpretation: the
# reader first, then the ORM model, then a raw SELECT, each with the
# same freshness rule. A missing table / reader is a cache miss (basis
# falls back to "abstract"). The task's pre-landing assumption (string
# paper_id, plain-str return) is still tolerated where cheap: a reader
# returning a plain str is accepted as text.
# ---------------------------------------------------------------------------

def _full_text_result_text(result) -> str | None:
    """Extract usable text from a get_cached_full_text return value."""
    if result is None:
        return None
    if isinstance(result, str):
        return result if result.strip() else None
    has = getattr(result, "has_full_text", None)
    if has is not None and not bool(has):
        return None
    text = getattr(result, "text", None)
    if text and str(text).strip():
        return str(text)
    return None


def _cache_row_is_fresh(fetched_at) -> bool:
    """Same freshness rule as ingestion/fulltext.py: within TTL of now.

    A NULL fetched_at reads as stale, exactly like the reader treats it.
    """
    if fetched_at is None:
        return False
    try:
        from ingestion.fulltext import default_ttl_days
        ttl = default_ttl_days()
    except (ImportError, AttributeError, ValueError):
        ttl = 7
    if fetched_at.tzinfo is None:
        fetched_at = fetched_at.replace(tzinfo=dt.timezone.utc)
    return (dt.datetime.now(dt.timezone.utc) - fetched_at) <= dt.timedelta(days=ttl)


def _cached_full_text(db: Session, paper_db_id: int) -> str | None:
    """Return fresh cached full text for a paper (by integer db id), or None."""
    if not paper_db_id:
        return None

    # 1. The full-text lane's reader (applies the TTL itself).
    try:
        from ingestion.fulltext import get_cached_full_text
    except (ImportError, AttributeError):
        get_cached_full_text = None
    if get_cached_full_text is not None:
        try:
            result = get_cached_full_text(db, paper_db_id)
        except Exception:
            result = None
        text = _full_text_result_text(result)
        if text:
            return text

    # 2. ORM model, if it exists.
    try:
        from models import FullTextCache
    except ImportError:
        FullTextCache = None
    if FullTextCache is not None:
        try:
            row = (db.query(FullTextCache)
                   .filter(FullTextCache.paper_id == paper_db_id).first())
            if row is not None and _cache_row_is_fresh(getattr(row, "fetched_at", None)):
                text = getattr(row, "text", None)
                if text and str(text).strip():
                    return str(text)
        except Exception:
            pass

    # 3. Raw SELECT on the table (works even before any ORM model exists).
    try:
        from sqlalchemy import inspect as _inspect, text as _text
        bind = db.get_bind()
        if bind is None or "full_text_cache" not in _inspect(bind).get_table_names():
            return None
        row = db.execute(
            _text("SELECT text, fetched_at FROM full_text_cache "
                  "WHERE paper_id = :pid ORDER BY fetched_at DESC LIMIT 1"),
            {"pid": paper_db_id}).first()
        if row is not None and _cache_row_is_fresh(row[1]):
            if row[0] and str(row[0]).strip():
                return str(row[0])
    except Exception:
        return None
    return None


def _resolve_paper_input(db: Session, req) -> tuple:
    """Resolve title / abstract / full_text (+ public paper_id) for a request.

    ``paper_id`` resolves to a DB paper (404 if unknown); its cached
    full text is used when the caller did not supply ``full_text``
    inline (explicit inline text always wins). Without ``paper_id`` the
    request's own title / abstract / full_text are used as given.
    Returns (paper_id, title, abstract, full_text).
    """
    title = req.title
    abstract = req.abstract
    full_text = req.full_text
    paper_id = req.paper_id
    if paper_id:
        from api.routers.papers import public_id, resolve_paper
        paper = resolve_paper(db, paper_id)
        if paper is None:
            raise HTTPException(status_code=404, detail=PAPER_NOT_FOUND)
        title = title or paper.title
        abstract = abstract if abstract is not None else paper.abstract
        paper_id = public_id(paper)
        if not (full_text and full_text.strip()):
            full_text = _cached_full_text(db, paper.id)
    return paper_id, title, abstract, full_text


_INTERPRET_FIELDS = (
    "research_question", "logic_chain", "method_deep_dive",
    "validation_methods", "limitations", "reusable_points",
)
_FULL_TEXT_FIELDS = ("method_deep_dive", "validation_methods")


def _enforce_interpret_guarantees(result: dict, title: str | None,
                                  abstract: str | None,
                                  full_text: str | None) -> tuple[dict, str]:
    """Router-level second check on an interpretation result.

    The client normally enforces these in ``parse_interpretation``, but
    a dependency-overridden client bypasses that parse — so the router
    re-checks before responding:
    - every quote must be a verbatim substring of the supplied source
      text (title + abstract + full text); anything else is dropped;
    - without full text (basis != "full_text"), method_deep_dive and
      validation_methods are "未核实" with no quotes, whatever the model
      (or a stub client) returned — the model is never allowed to fill
      them from the abstract alone.
    Returns (fields, basis).
    """
    source_text = "\n".join(t for t in (title or "", abstract or "",
                                        full_text or "") if t)
    basis = result.get("basis") or (
        "full_text" if full_text and full_text.strip() else "abstract")
    if basis not in ("abstract", "full_text"):
        basis = "abstract"
    out: dict[str, dict] = {}
    for name in _INTERPRET_FIELDS:
        raw_field = result.get(name)
        if not isinstance(raw_field, dict):
            raw_field = {"text": "", "quotes": []}
        text = raw_field.get("text")
        if not isinstance(text, str):
            text = ""
        quotes = _verify_quote_list(raw_field.get("quotes"), source_text)
        if name in _FULL_TEXT_FIELDS and basis != "full_text":
            text, quotes = NOT_VERIFIED, []
        elif not text.strip():
            text = NOT_VERIFIED
        out[name] = {"text": text, "quotes": quotes}
    return out, basis


# ---------------------------------------------------------------------------
# Response cache (item 16): successful interpret/ask results only, 7-day
# TTL, bounded LRU (512 entries). Key: endpoint + paper_id + basis +
# model + full-text fetched_at (or a hash of the supplied text when the
# request carries no paper_id). Failures are never cached, so a retry
# after a provider error re-runs the model instead of serving the miss.
# ---------------------------------------------------------------------------
_AI_CACHE_TTL = dt.timedelta(days=7)
_AI_CACHE_MAXSIZE = 512
_ai_cache: OrderedDict[str, tuple[dt.datetime, dict]] = OrderedDict()


def _ai_cache_key(kind: str, paper_id: str | None, basis: str,
                  model: str, fetched_at, title: str | None,
                  abstract: str | None, full_text: str | None,
                  question: str | None = None) -> str:
    material = "\n".join([
        kind, paper_id or "", basis, model,
        fetched_at.isoformat() if fetched_at is not None else "",
        title or "", abstract or "", full_text or "", question or "",
    ])
    return hashlib.sha256(material.encode("utf-8")).hexdigest()


def _ai_cache_get(key: str) -> dict | None:
    row = _ai_cache.get(key)
    if row is None:
        return None
    fetched_at, payload = row
    if (dt.datetime.now(dt.timezone.utc) - fetched_at) > _AI_CACHE_TTL:
        del _ai_cache[key]
        return None
    _ai_cache.move_to_end(key)
    return dict(payload)


def _ai_cache_put(key: str, payload: dict) -> None:
    _ai_cache[key] = (dt.datetime.now(dt.timezone.utc), dict(payload))
    _ai_cache.move_to_end(key)
    while len(_ai_cache) > _AI_CACHE_MAXSIZE:
        _ai_cache.popitem(last=False)


def clear_ai_cache() -> None:
    """Test hook: drop every cached AI response."""
    _ai_cache.clear()


def _full_text_fetched_at(db: Session, paper_db_id: int):
    """fetched_at of the fresh full-text cache row, else None."""
    try:
        from models import FullTextCache
        row = (db.query(FullTextCache)
               .filter(FullTextCache.paper_id == paper_db_id).first())
        if row is not None and _cache_row_is_fresh(
                getattr(row, "fetched_at", None)):
            return getattr(row, "fetched_at", None)
    except Exception:
        pass
    return None


class InterpretRequest(BaseModel):
    paper_id: str | None = None  # DOI or integer db id; resolved from the DB
    title: str | None = None
    abstract: str | None = None
    full_text: str | None = None  # open-access full text only; None = abstract basis


class InterpretField(BaseModel):
    text: str
    quotes: list[str] = []


class InterpretResponse(BaseModel):
    paper_id: str | None = None
    basis: str  # "abstract" | "full_text"
    model: str
    from_cache: bool = False
    research_question: InterpretField
    logic_chain: InterpretField
    method_deep_dive: InterpretField
    validation_methods: InterpretField
    limitations: InterpretField
    reusable_points: InterpretField


class AIConfigStatus(BaseModel):
    configured: bool
    base_url_configured: bool
    model_configured: bool
    api_key_configured: bool


@router.get("/config", response_model=AIConfigStatus)
def ai_config_status(config: AIConfig = Depends(get_ai_config)):
    """Whether the AI interface is configured — booleans only.

    Deliberately returns no URL, no model name and no key: a caller only
    learns *whether* each piece is set, never *what* the key is.
    """
    return AIConfigStatus(
        configured=config.is_configured,
        base_url_configured=bool(config.base_url.strip()),
        model_configured=bool(config.model.strip()),
        api_key_configured=bool(config.api_key.strip()),
    )


@router.post("/interpret", response_model=InterpretResponse)
def interpret_paper(req: InterpretRequest, db: Session = Depends(get_db),
                    client: AIClient = Depends(get_ai_client)):
    """Structured interpretation of one paper (manual trigger only).

    Input: ``paper_id`` (resolved from the DB, cached full text read
    automatically) OR ``title`` + ``abstract`` (+ optional ``full_text``).
    Without full text the method / validation fields come back as
    “未核实” — the model is never asked to invent them.
    """
    paper_id, title, abstract, full_text = _resolve_paper_input(db, req)
    if not title or not title.strip():
        raise HTTPException(
            status_code=400,
            detail="需要 paper_id 或 title：未提供可解读的论文。",
        )
    basis_hint = "full_text" if full_text and full_text.strip() else "abstract"
    model_name = getattr(getattr(client, "config", None), "model", "") or ""
    fetched_at = None
    if req.paper_id:
        from api.routers.papers import resolve_paper as _resolve
        _paper = _resolve(db, req.paper_id)
        if _paper is not None:
            fetched_at = _full_text_fetched_at(db, _paper.id)
    cache_key = _ai_cache_key("interpret", paper_id, basis_hint, model_name,
                              fetched_at, title, abstract, full_text)
    cached = _ai_cache_get(cache_key)
    if cached is not None:
        return InterpretResponse(**{**cached, "from_cache": True})
    try:
        result = client.interpret_paper(title=title, abstract=abstract,
                                        full_text=full_text)
    except AIError as exc:
        raise HTTPException(status_code=_STATUS_BY_KIND.get(exc.kind, 502),
                            detail=exc.message)
    fields, basis = _enforce_interpret_guarantees(result, title, abstract,
                                                 full_text)
    response = InterpretResponse(
        paper_id=paper_id,
        basis=basis,
        model=result.get("model") or client.config.model,
        research_question=fields["research_question"],
        logic_chain=fields["logic_chain"],
        method_deep_dive=fields["method_deep_dive"],
        validation_methods=fields["validation_methods"],
        limitations=fields["limitations"],
        reusable_points=fields["reusable_points"],
    )
    _ai_cache_put(cache_key, response.model_dump())
    return response


class AskRequest(BaseModel):
    paper_id: str | None = None  # DOI or integer db id; resolved from the DB
    title: str | None = None
    abstract: str | None = None
    full_text: str | None = None  # open-access full text only; None = abstract basis
    question: str | None = None


class AskResponse(BaseModel):
    paper_id: str | None = None
    answer: str
    quotes: list[str] = []
    basis: str  # "abstract" | "full_text"
    model: str  # the engine/model that answered, so one call is visible as one call
    from_cache: bool = False


@router.post("/ask", response_model=AskResponse)
def ask_about_paper(req: AskRequest, db: Session = Depends(get_db),
                    client: AIClient = Depends(get_ai_client)):
    """Answer one question about one paper, from that paper only.

    Manual trigger only. Input: ``paper_id`` (resolved from the DB,
    cached full text read automatically) OR ``title`` + ``abstract``
    (+ optional ``full_text``). The answer is grounded in that paper's
    text alone: when the paper does not mention the answer, ``answer``
    is exactly "这篇论文里没提到" — never a guess, never content from
    another paper. ``model`` names the engine that answered.
    """
    if not req.question or not req.question.strip():
        raise HTTPException(
            status_code=400,
            detail="问题不能为空：请提供一个关于这篇论文的问题。",
        )
    paper_id, title, abstract, full_text = _resolve_paper_input(db, req)
    if not title or not title.strip():
        raise HTTPException(
            status_code=400,
            detail="需要 paper_id 或 title：未提供可提问的论文。",
        )
    basis_hint = "full_text" if full_text and full_text.strip() else "abstract"
    model_name = getattr(getattr(client, "config", None), "model", "") or ""
    fetched_at = None
    if req.paper_id:
        from api.routers.papers import resolve_paper as _resolve
        _paper = _resolve(db, req.paper_id)
        if _paper is not None:
            fetched_at = _full_text_fetched_at(db, _paper.id)
    cache_key = _ai_cache_key("ask", paper_id, basis_hint, model_name,
                              fetched_at, title, abstract, full_text,
                              question=req.question.strip())
    cached = _ai_cache_get(cache_key)
    if cached is not None:
        return AskResponse(**{**cached, "from_cache": True})
    try:
        result = client.ask_question(title=title,
                                     question=req.question.strip(),
                                     abstract=abstract, full_text=full_text)
    except AIError as exc:
        raise HTTPException(status_code=_STATUS_BY_KIND.get(exc.kind, 502),
                            detail=exc.message)
    source_text = "\n".join(t for t in (title or "", abstract or "",
                                        full_text or "") if t)
    answer = result.get("answer")
    if not isinstance(answer, str) or not answer.strip():
        answer, quotes = NOT_MENTIONED, []
    else:
        answer = answer.strip()
        quotes = _verify_quote_list(result.get("quotes"), source_text)
        if answer == NOT_MENTIONED:
            quotes = []
    basis = result.get("basis") or (
        "full_text" if full_text and full_text.strip() else "abstract")
    if basis not in ("abstract", "full_text"):
        basis = "abstract"
    response = AskResponse(
        paper_id=paper_id,
        answer=answer,
        quotes=quotes,
        basis=basis,
        model=result.get("model") or client.config.model,
    )
    _ai_cache_put(cache_key, response.model_dump())
    return response


# ---------------------------------------------------------------------------
# Cross-paper comparison (2026-11-30, second-tier, A group).
#
# Reused by POST /ai/compare (routers/compare.py). The prompt and the
# parser live here so the compare router and any later caller share
# exactly one set of rules; nothing in interpret/ask above is touched.
#
# Rules enforced in parse_comparison, whatever the model returned:
# - one cell per (paper, column); the five columns are fixed:
#   research_question / method / data / results / limitations;
# - a cell is only kept when it carries at least one quote that
#   appears VERBATIM in THAT paper's own text (title + abstract +
#   full text). A quote from another paper is dropped, and a cell
#   left with no verified quote becomes text "未提及", quotes [] —
#   never a paraphrase without evidence, never another paper's
#   content smuggled into this paper's cell;
# - a missing / empty cell is "未提及", never invented.
# ---------------------------------------------------------------------------

COMPARE_COLUMNS = (
    "research_question",  # 研究问题
    "method",             # 方法
    "data",               # 数据
    "results",            # 结果
    "limitations",        # 局限
)

COMPARE_COLUMN_LABELS = {
    "research_question": "研究问题",
    "method": "方法",
    "data": "数据",
    "results": "结果",
    "limitations": "局限",
}

NOT_MENTIONED_CELL = "未提及"

COMPARE_SYSTEM_PROMPT = (
    "你是一名学术论文对比助手。用户给出 2–5 篇论文，每篇都标了篇号"
    "（第 1 篇、第 2 篇……）。只根据所给的各篇文本作答，不用训练知识"
    "补充，不编造未提供的事实，绝不把别篇的内容写进本篇的格子。"
    "输出必须是严格的 JSON 对象（不要用代码块包裹），只含一个字段"
    "{\"papers\": [{\"paper_id\": \"...\", "
    "\"research_question\": {\"text\": \"...\", \"quotes\": [\"...\"]}, "
    "\"method\": {...}, \"data\": {...}, \"results\": {...}, "
    "\"limitations\": {...}}]}，数组顺序与所给篇号一致。"
    "每个 quotes 里的引用必须是该篇原文中逐字出现的句子，不得改写、"
    "不得编造，不得引用别篇的句子。该篇没提到的格子，text 只写"
    "“未提及”，quotes 为空数组。不知道就写未提及，不要猜测。"
)


def build_compare_prompt(papers: list[dict]) -> str:
    """User prompt for a comparison: each paper's text under its own
    numbered heading, so the model (and the parser) can attribute every
    quote to exactly one paper. ``papers`` is a list of
    {"paper_id", "title", "text"}; "text" is title + abstract (+ full
    text when cached) joined by the caller."""
    parts = ["请对比以下各篇论文，按五列填表：研究问题、方法、数据、"
             "结果、局限。每篇一行，每格都要带出处。"]
    for i, paper in enumerate(papers, start=1):
        text = (paper.get("text") or "").strip()
        parts.append(f"--- 第 {i} 篇（paper_id：{paper.get('paper_id')}）---")
        parts.append(f"标题：{paper.get('title') or ''}")
        parts.append(text[:20000] if text else "（无摘要与全文，未核实）")
    return "\n".join(parts)


def parse_comparison(raw_text: str, papers: list[dict]) -> dict:
    """Parse the model's comparison JSON into
    {"papers": {paper_id: {column: {"text", "quotes"}}}}.

    Guarantees, whatever the model returned:
    - every requested paper appears, with all five columns;
    - a cell keeps its text only if at least one of its quotes is a
      verbatim substring of THAT paper's own text; otherwise the cell
      is {"text": "未提及", "quotes": []}. A quote that belongs to a
      different paper is dropped even if it is verbatim somewhere
      else — cross-paper quotes never land in the wrong cell.
    Raises AIError("bad_response") when the output is not parseable JSON.
    """
    try:
        data = json.loads(_strip_code_fence(raw_text))
    except (json.JSONDecodeError, IndexError):
        raise AIError("bad_response", "模型返回的内容不是合法的 JSON，已丢弃，未编造对比表。")
    if not isinstance(data, dict):
        raise AIError("bad_response", "模型返回的内容不是合法的 JSON 对象，已丢弃，未编造对比表。")

    source_by_id: dict[str, str] = {}
    for paper in papers:
        source_by_id[paper.get("paper_id")] = (
            f"{paper.get('title') or ''}\n{paper.get('text') or ''}")

    model_rows: dict[str, dict] = {}
    raw_papers = data.get("papers")
    if isinstance(raw_papers, list):
        for row in raw_papers:
            if isinstance(row, dict) and isinstance(row.get("paper_id"), str):
                model_rows[row["paper_id"]] = row

    out: dict[str, dict] = {}
    for paper in papers:
        paper_id = paper.get("paper_id")
        row = model_rows.get(paper_id) or {}
        source_text = source_by_id.get(paper_id, "")
        cells: dict[str, dict] = {}
        for column in COMPARE_COLUMNS:
            raw_cell = row.get(column)
            if not isinstance(raw_cell, dict):
                raw_cell = {"text": "", "quotes": []}
            text = raw_cell.get("text")
            if not isinstance(text, str):
                text = ""
            text = text.strip()
            # Quotes are verified against THIS paper's text only.
            quotes = _verify_quote_list(raw_cell.get("quotes"), source_text)
            if not quotes or not text or text == NOT_MENTIONED_CELL:
                # No verified evidence for this cell: say so plainly.
                text, quotes = NOT_MENTIONED_CELL, []
            cells[column] = {"text": text, "quotes": quotes}
        out[paper_id] = cells
    return {"papers": out}
