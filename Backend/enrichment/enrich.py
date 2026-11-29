"""Metadata enrichment: Crossref first, OpenAlex only as a best-effort fallback
(its shared quota is unstable — never the primary source). Never invents data:
fields that cannot be fetched stay absent and are reported as such."""
from __future__ import annotations

from adapters.crossref.crossref_client import _get_json as crossref_get
from adapters.openalex.openalex_client import OpenAlexAdapter


def enrich_by_doi(doi: str, mailto: str = "") -> dict:
    """Returns Crossref work metadata for a DOI, {} when unavailable."""
    try:
        import urllib.parse
        data = crossref_get(f"https://api.crossref.org/works/{urllib.parse.quote(doi)}",
                            mailto=mailto)
        return data.get("message", {})
    except Exception:  # noqa: BLE001 - enrichment is best-effort
        return {}


def enrich_via_openalex(doi: str) -> dict:
    """OpenAlex fallback; returns {} on quota exhaustion (expected, not an error)."""
    return OpenAlexAdapter(source_id="enrich").enrich_by_doi(doi)
