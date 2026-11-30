"""AI interpretation endpoints (2026-11-30, A group).

Generic OpenAI-compatible interface — no vendor or model is hardcoded.
The backend key comes from environment variables only
(SCHOLARFEED_AI_API_KEY / SCHOLARFEED_AI_MODEL / SCHOLARFEED_AI_BASE_URL);
see ``api.config.AIConfig`` and ``Documentation/ai.md``.

- POST /ai/interpret — structured interpretation of one paper.
  Manual trigger only: nothing in the backend calls this automatically.
- GET /ai/config — only booleans: whether base_url / model are set and
  whether a key exists. The key itself is NEVER returned.

Error mapping (all Chinese, never leaking the key):
  AI not configured -> 503; provider 401 -> 502; provider 429 -> 429;
  provider timeout -> 504; other provider failures -> 502.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from api.config import AIConfig, get_ai_config
from api.deps import get_db
from intelligence.ai_client import AIClient, AIError

router = APIRouter()

# AIError kind -> HTTP status for the interpret endpoint.
_STATUS_BY_KIND = {
    "not_configured": 503,
    "unauthorized": 502,
    "rate_limited": 429,
    "timeout": 504,
    "transport": 502,
    "bad_response": 502,
    "bad_request": 502,
}


def get_ai_client(config: AIConfig = Depends(get_ai_config)) -> AIClient:
    """Build the client from the current environment config.

    Tests override this dependency with an AIClient wired to a fake
    transport, so no real network call is ever made in tests.
    """
    return AIClient(config=config)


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

    Input: ``paper_id`` (resolved from the DB) OR ``title`` + ``abstract``
    (+ optional ``full_text``). Without full text the method / validation
    fields come back as “未核实” — the model is never asked to invent them.
    """
    title = req.title
    abstract = req.abstract
    paper_id = req.paper_id
    if paper_id:
        from api.routers.papers import public_id, resolve_paper
        paper = resolve_paper(db, paper_id)
        if paper is None:
            raise HTTPException(status_code=404, detail="paper not found")
        title = title or paper.title
        abstract = abstract if abstract is not None else paper.abstract
        paper_id = public_id(paper)
    if not title or not title.strip():
        raise HTTPException(
            status_code=400,
            detail="需要 paper_id 或 title：未提供可解读的论文。",
        )
    try:
        result = client.interpret_paper(title=title, abstract=abstract,
                                        full_text=req.full_text)
    except AIError as exc:
        raise HTTPException(status_code=_STATUS_BY_KIND.get(exc.kind, 502),
                            detail=exc.message)
    return InterpretResponse(
        paper_id=paper_id,
        basis=result["basis"],
        model=result["model"],
        research_question=result["research_question"],
        logic_chain=result["logic_chain"],
        method_deep_dive=result["method_deep_dive"],
        validation_methods=result["validation_methods"],
        limitations=result["limitations"],
        reusable_points=result["reusable_points"],
    )
