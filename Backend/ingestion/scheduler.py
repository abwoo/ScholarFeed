"""Polling scheduler: Tier 1 daily, Tier 2 every other day, Tier 3 keyword-only.

Crossref budget (max 6-8 queries/run, 2-3 s gap) is shared via one RateLimiter; when it
is exhausted the run falls back to PubMed / Europe PMC instead of hard retrying.
"""
from __future__ import annotations

import datetime as dt

from adapters.base import RawItem
from adapters.crossref.crossref_client import RateLimiter
from adapters.registry import get_adapter
from ingestion.dedup_preprocess import batch_dedup

TIER1_JOURNALS = ["Nature", "Science", "Cell", "Neuron", "Nature Neuroscience",
                  "Nature Biomedical Engineering", "Nature Machine Intelligence",
                  "Nature Communications", "Science Advances", "Science Robotics",
                  "PNAS", "eLife", "Current Biology", "Brain", "Nature Medicine",
                  "Nature Methods", "Nature Reviews Neuroscience",
                  "Trends in Cognitive Sciences", "Nature Reviews Psychology", "Cell Reports"]


def poll_sources(source_specs: list[dict], since: dt.datetime | None = None,
                 seen_dois: set[str] | None = None,
                 keywords: list[str] | None = None) -> dict:
    """source_specs: [{source_type, source_id, ...}]. Returns counts + new items.

    keywords (optional, generic): forwarded to adapters that support
    pre-ingest topic filtering (bioRxiv/medRxiv bulk endpoints); empty means
    no filtering. A spec may also carry its own "keywords" key.
    """
    since = since or (dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=1))
    limiter = RateLimiter()
    all_new: list[RawItem] = []
    report: dict = {"sources": [], "new": 0, "duplicates": 0}
    for spec in source_specs:
        stype, sid = spec["source_type"], spec["source_id"]
        try:
            adapter = get_adapter(stype, sid, limiter=limiter) if stype == "crossref" \
                else get_adapter(stype, sid)
            spec_keywords = spec.get("keywords", keywords)
            if stype in ("biorxiv", "medrxiv"):
                items = adapter.fetch(since=since, keywords=spec_keywords)
            else:
                items = adapter.fetch(since=since)
            new, dup = batch_dedup(items, seen_dois)
            report["sources"].append({"type": stype, "id": sid, "fetched": len(items),
                                     "new": len(new), "duplicates": len(dup)})
            all_new.extend(new)
            report["duplicates"] += len(dup)
        except Exception as e:  # noqa: BLE001 - one bad source must not kill the run
            report["sources"].append({"type": stype, "id": sid, "error": str(e)})
    report["new"] = len(all_new)
    report["items"] = all_new
    return report
