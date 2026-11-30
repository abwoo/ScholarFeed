"""Metadata enrichment: Crossref first, OpenAlex only as a best-effort fallback
(its shared quota is unstable — never the primary source). Never invents data:
fields that cannot be fetched stay absent and are reported as such.

Wired into ingestion by :func:`enrich_paper_dict` (called from
``ingestion/writer.py`` before a paper row is stored): a paper that arrived
missing its journal, authors or abstract gets one fill attempt from its DOI.
Enrichment never overwrites a field the source already supplied, never
raises, and marks what it filled with ``enriched_from`` ("crossref" or
"openalex") on the dict — the writer persists that marker on the Paper row
so any fill can be traced back to its source.
"""
from __future__ import annotations

from adapters.crossref.crossref_client import _clean_abstract, _get_json as crossref_get
from adapters.openalex.openalex_client import OpenAlexAdapter, _reconstruct as _openalex_abstract

#: Fields enrichment is allowed to fill (only when missing, never overwrite).
ENRICHABLE_FIELDS = ("journal_name", "authors", "abstract")


def enrich_by_doi(doi: str, mailto: str = "", limiter=None) -> dict:
    """Returns Crossref work metadata for a DOI, {} when unavailable.

    ``limiter`` is the run's shared Crossref RateLimiter: enrichment
    draws from the same 6–8 query budget as fetching, instead of
    minting a second budget. When the budget is spent, {} is returned
    (the OpenAlex fallback in :func:`enrich_paper_dict` still runs)."""
    if limiter is not None and not limiter.acquire():
        return {}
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


def _crossref_fields(message: dict) -> dict:
    """Pick the enrichable fields out of a Crossref work message."""
    if not isinstance(message, dict) or not message:
        return {}
    authors = []
    for a in message.get("author") or []:
        name = f"{a.get('given', '')} {a.get('family', '')}".strip()
        if name:
            authors.append(name)
    container = message.get("container-title") or []
    return {
        "journal_name": " ".join(container).strip() or None,
        "authors": authors or None,
        "abstract": _clean_abstract(message.get("abstract")),
    }


def _openalex_fields(work: dict) -> dict:
    """Pick the enrichable fields out of an OpenAlex work object."""
    if not isinstance(work, dict) or not work:
        return {}
    authors = [a.get("author", {}).get("display_name", "")
               for a in work.get("authorships", [])]
    source = (work.get("primary_location") or {}).get("source") or {}
    return {
        "journal_name": source.get("display_name") or None,
        "authors": [a for a in authors if a] or None,
        "abstract": _openalex_abstract(work.get("abstract_inverted_index")),
    }


def enrich_paper_dict(d: dict, mailto: str = "", limiter=None) -> dict:
    """One best-effort fill attempt for a normalised paper dict, in place.

    Only runs when the dict has a DOI *and* is missing at least one of
    journal_name / authors / abstract. Crossref first; OpenAlex only if
    Crossref returned nothing usable. Fills only the missing fields and
    sets ``d["enriched_from"]`` to "crossref" / "openalex" when at least
    one field was actually filled. Any failure — no network, quota, a
    malformed response — leaves the dict untouched and never raises, so
    ingestion can proceed with the fields the source already supplied.
    """
    doi = (d.get("doi") or "").strip()
    missing = [f for f in ENRICHABLE_FIELDS if not d.get(f)]
    if not doi or not missing:
        return d
    try:
        # The shared budget is spent here, before the lookup: calling
        # enrich_by_doi with a limiter kwarg would break callers that
        # stub it with a (doi, mailto) signature.
        if limiter is not None and not limiter.acquire():
            fields = {}
        else:
            fields = _crossref_fields(enrich_by_doi(doi, mailto=mailto))
        source = "crossref"
        if not any(fields.get(f) for f in missing):
            fields = _openalex_fields(enrich_via_openalex(doi))
            source = "openalex"
        filled = False
        for key in missing:
            if fields.get(key):
                d[key] = fields[key]
                filled = True
        if filled:
            d["enriched_from"] = source
    except Exception:  # noqa: BLE001 - enrichment must never fail ingestion
        pass
    return d
