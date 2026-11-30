"""FastAPI entrypoint: Universal Feed Engine + Academic Engine."""
import logging

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from api.errors import INTERNAL_ERROR

logger = logging.getLogger(__name__)

from api.routers import ai, citations, compare, digests, feeds, fulltext, health, papers, plugins, search, subscriptions, zotero_sync

app = FastAPI(title="ScholarFeed API", version="0.1.0",
              description="Academic Feed Reader backend: Reeder-style reading + Feedly-style subscriptions + Scholar-style tracking. Paper is the core entity.")


@app.exception_handler(Exception)
async def _unhandled_exception_handler(request: Request, exc: Exception):
    """Last resort: every unhandled error is a 500 with one fixed
    Chinese reason. The original exception (type + traceback) goes to
    the server log only — never into the response body, never a stack
    trace to the client."""
    logger.exception("未处理的异常 %s %s：%s",
                     request.method, request.url.path, type(exc).__name__)
    return JSONResponse(status_code=500, content={"detail": INTERNAL_ERROR})


@app.exception_handler(RequestValidationError)
async def _validation_error_handler(request: Request,
                                    exc: RequestValidationError):
    """Pydantic validation failures are 400 with a Chinese reason, not
    FastAPI's default 422 + English detail array. Only the first error
    is reported: the client fixes one thing at a time."""
    errors = exc.errors()
    first = errors[0] if errors else {}
    loc = first.get("loc") or ()
    field = str(loc[-1]) if loc else ""
    err_type = first.get("type") or ""
    if err_type == "missing":
        if field == "q":
            detail = "缺少查询关键词 q"
        elif field:
            detail = f"缺少必填字段 {field}"
        else:
            detail = "缺少必填参数"
    elif err_type in ("string_too_short", "string_too_long",
                      "greater_than_equal", "less_than_equal",
                      "greater_than", "less_than", "int_parsing",
                      "string_type", "int_type"):
        detail = f"参数 {field} 格式不正确" if field else "请求参数格式不正确"
    else:
        detail = f"参数 {field} 格式不正确" if field else "请求参数格式不正确"
    return JSONResponse(status_code=400, content={"detail": detail})

# Contract alignment (2026-11-30, integration pass D): the iOS client was
# written against /api/v1, the backend originally mounted bare routes only.
# Both are now served: bare routes stay for backward compatibility, and the
# same routers are mounted a second time under /api/v1. See
# Documentation/api.md for the canonical contract.
app.include_router(health.router)
# fulltext BEFORE papers: papers has GET /{paper_id:path}, whose :path
# converter would swallow "/{id}/full-text" and "/{id}/figures" as a
# paper id. The more specific full-text routes must match first.
app.include_router(fulltext.router, prefix="/papers", tags=["papers"])
# citations BEFORE papers for the same reason: "/{id}/references" and
# "/{id}/cited_by" would otherwise be swallowed as a paper id.
app.include_router(citations.router, prefix="/papers", tags=["papers"])
app.include_router(papers.router, prefix="/papers", tags=["papers"])
app.include_router(subscriptions.router, prefix="/subscriptions", tags=["subscriptions"])
app.include_router(feeds.router, prefix="/feeds", tags=["feeds"])
app.include_router(search.router, prefix="/search", tags=["search"])
app.include_router(digests.router, prefix="/digests", tags=["digests"])
app.include_router(plugins.router, prefix="/plugins", tags=["plugins"])
app.include_router(zotero_sync.router, prefix="/plugins", tags=["plugins"])
app.include_router(ai.router, prefix="/ai", tags=["ai"])
app.include_router(compare.router, prefix="/ai", tags=["ai"])

app.include_router(health.router, prefix="/api/v1")
app.include_router(fulltext.router, prefix="/api/v1/papers", tags=["papers"])
app.include_router(citations.router, prefix="/api/v1/papers", tags=["papers"])
app.include_router(papers.router, prefix="/api/v1/papers", tags=["papers"])
app.include_router(subscriptions.router, prefix="/api/v1/subscriptions", tags=["subscriptions"])
app.include_router(feeds.router, prefix="/api/v1/feeds", tags=["feeds"])
app.include_router(search.router, prefix="/api/v1/search", tags=["search"])
app.include_router(digests.router, prefix="/api/v1/digests", tags=["digests"])
app.include_router(plugins.router, prefix="/api/v1/plugins", tags=["plugins"])
app.include_router(zotero_sync.router, prefix="/api/v1/plugins", tags=["plugins"])
app.include_router(ai.router, prefix="/api/v1/ai", tags=["ai"])
app.include_router(compare.router, prefix="/api/v1/ai", tags=["ai"])


@app.get("/")
def root():
    return {"service": "scholarfeed-api", "version": "0.1.0", "docs": "/docs"}
