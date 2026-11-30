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

# Feeds whose content is already topic-scoped, so the strict title/abstract
# keyword filter must not be re-applied to them (see ingestion.topic_filter).
# There is no dedicated NBER adapter: NBER Working Papers arrive through the
# generic RSS adapter, so the NBER feed URLs are recognised here, at the
# poll call site. www.nber.org/rss/new.xml 301-redirects to back.nber.org.
NBER_RSS_URLS = frozenset({
    "https://www.nber.org/rss/new.xml",
    "https://back.nber.org/rss/new.xml",
    "http://www.nber.org/rss/new.xml",
    "http://back.nber.org/rss/new.xml",
})
TRUSTED_RSS_SOURCES = NBER_RSS_URLS


def poll_sources(source_specs: list[dict], since: dt.datetime | None = None,
                 seen_dois: set[str] | None = None,
                 keywords: list[str] | None = None,
                 trusted_source: bool = False,
                 db=None, enrich: bool = True, max_enrich: int = 8) -> dict:
    """source_specs: [{source_type, source_id, ...}]. Returns counts + new items.

    keywords (optional, generic): forwarded to adapters that support
    pre-ingest topic filtering (bioRxiv/medRxiv bulk endpoints, RSS/Atom/
    JSON feeds); empty means no filtering. A spec may also carry its own
    "keywords" key.
    trusted_source (optional, default False): skip the strict filter for
    this run. A spec may also carry its own "trusted_source" key, which
    wins over the run-level value; specs whose source_id is in
    TRUSTED_RSS_SOURCES (e.g. the NBER feed) are trusted automatically.
    Adapters that do not support topic filtering ignore the flag.
    db (optional): a SQLAlchemy session. When given, the new items are
    written to the library via ingestion.writer.ingest_items (normalize
    -> one best-effort enrich per paper -> store); the counts land in
    report["ingest"]. When None (default) polling stays read-only and
    returns the items, as before. Ingest failure never fails the poll:
    it is recorded in report["ingest"] and the fetched items are still
    returned.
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
            spec_trusted = bool(spec.get("trusted_source", trusted_source))
            if stype in ("rss", "atom", "json_feed") and sid in TRUSTED_RSS_SOURCES:
                spec_trusted = True
            if stype in ("biorxiv", "medrxiv"):
                items = adapter.fetch(since=since, keywords=spec_keywords,
                                      trusted_source=spec_trusted)
            elif stype in ("rss", "atom", "json_feed"):
                items = adapter.fetch(since=since, keywords=spec_keywords,
                                      trusted_source=spec_trusted)
            else:
                items = adapter.fetch(since=since)
            new, dup = batch_dedup(items, seen_dois)
            report["sources"].append({"type": stype, "id": sid, "fetched": len(items),
                                     "new": len(new), "duplicates": len(dup),
                                     "trusted_source": spec_trusted})
            all_new.extend(new)
            report["duplicates"] += len(dup)
        except Exception as e:  # noqa: BLE001 - one bad source must not kill the run
            report["sources"].append({"type": stype, "id": sid, "error": str(e)})
    report["new"] = len(all_new)
    report["items"] = all_new
    if db is not None and all_new:
        try:
            from ingestion.writer import ingest_items
            report["ingest"] = ingest_items(db, all_new, enrich=enrich,
                                            max_enrich=max_enrich)
        except Exception as e:  # noqa: BLE001 - ingest failure never fails the poll
            report["ingest"] = {"stored": 0, "duplicates": 0, "skipped": len(all_new),
                                "enriched": 0, "persisted": False, "error": str(e)}
    return report
