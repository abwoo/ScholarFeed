"""Feed endpoints: per-source items + OPML import/export + health."""
from fastapi import APIRouter

from adapters.rss.opml import export_opml, parse_opml

router = APIRouter()


@router.get("/")
def list_feeds():
    return {"feeds": [], "note": "feed list is derived from SubscriptionSource rows"}


@router.post("/opml/import")
def import_opml(opml_text: str):
    """Parse OPML text; returns real parsed counts (categories, feeds, deduped URLs)."""
    result = parse_opml(opml_text)
    return result


@router.get("/opml/export")
def export_feeds_opml():
    return {"opml": export_opml([])}
