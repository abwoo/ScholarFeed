"""FastAPI entrypoint: Universal Feed Engine + Academic Engine."""
from fastapi import FastAPI

from api.routers import ai, citations, compare, digests, feeds, fulltext, health, papers, plugins, search, subscriptions, zotero_sync

app = FastAPI(title="ScholarFeed API", version="0.1.0",
              description="Academic Feed Reader backend: Reeder-style reading + Feedly-style subscriptions + Scholar-style tracking. Paper is the core entity.")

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
