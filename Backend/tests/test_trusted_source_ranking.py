"""Trusted-source flag through the fetch chain + undated-paper ranking.

Item 2: a source already topic-scoped (NBER working papers, fetched via
the generic RSS adapter) must not be re-run through the strict
title/abstract keyword filter; trusted_source=False keeps the strict
behaviour. Item 3: a paper with no published_date must not be demoted
for it — ranking falls back to ingest/fetch time, then to now.
"""
import datetime as dt

import adapters.biorxiv_medrxiv.biorxiv_adapter as bx
import adapters.rss.rss_adapter as rss_mod
import ingestion.scheduler as sched
from adapters.base import RawItem
from ingestion.scheduler import NBER_RSS_URLS, poll_sources
from intelligence.digest import build_digest
from intelligence.relevance import effective_date, rank_papers

NOW = dt.datetime(2026, 11, 30, 12, 0, tzinfo=dt.timezone.utc)
OLD = dt.datetime(2026, 10, 31, 12, 0, tzinfo=dt.timezone.utc)

NBER_PAPER = RawItem(
    title="The Effect of Fiscal Rules on Public Debt",
    abstract="We estimate the response of debt to rule adoption.",
    journal="NBER Working Papers", published=None, doi=None)
EEG_PAPER = RawItem(title="EEG decoding with deep nets", abstract="EEG study.")

COLLECTION = {
    "collection": [
        {"title": "EEG decoding with deep nets", "abstract": "EEG study.",
         "authors": "A", "doi": "10.1101/1", "date": "2026-11-22",
         "category": "neuroscience", "version": "1"},
        {"title": "The Effect of Fiscal Rules on Public Debt",
         "abstract": "We estimate the response of debt to rule adoption.",
         "authors": "B", "doi": "10.1101/2", "date": "2026-11-22",
         "category": "economics", "version": "1"},
    ]
}


# --- trusted_source through the adapters ---------------------------------

def test_biorxiv_fetch_trusted_source_passes_everything(monkeypatch):
    monkeypatch.setattr(bx, "_get_json", lambda url: COLLECTION)
    strict = bx.BioRxivAdapter("biorxiv").fetch(limit=10, keywords=["EEG"])
    assert [i.title for i in strict] == ["EEG decoding with deep nets"]
    trusted = bx.BioRxivAdapter("biorxiv").fetch(
        limit=10, keywords=["EEG"], trusted_source=True)
    assert len(trusted) == 2


class _Resp:
    def __init__(self, data: bytes = b""):
        self._data = data

    def read(self, *args):
        return self._data

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


def test_rss_fetch_trusted_source_passes_everything(monkeypatch):
    monkeypatch.setattr(rss_mod.urllib.request, "urlopen",
                        lambda req, timeout=20: _Resp())
    monkeypatch.setattr(rss_mod, "parse_feed_bytes",
                        lambda data: ("rss", [EEG_PAPER, NBER_PAPER]))
    adapter = rss_mod.RSSAdapter("https://example.org/feed.xml")
    strict = adapter.fetch(keywords=["EEG"])
    assert strict == [EEG_PAPER]
    trusted = adapter.fetch(keywords=["EEG"], trusted_source=True)
    assert trusted == [EEG_PAPER, NBER_PAPER]
    # No keywords: no filtering either way (unchanged behaviour).
    assert adapter.fetch() == [EEG_PAPER, NBER_PAPER]


# --- trusted_source through poll_sources ----------------------------------

class _StubAdapter:
    """Records the kwargs poll_sources passed to fetch; returns one item
    whose title contains no keyword, so any filtering would drop it."""

    def __init__(self):
        self.calls: list[dict] = []

    def fetch(self, since=None, keywords=None, trusted_source=False, **kwargs):
        self.calls.append({"keywords": keywords, "trusted_source": trusted_source})
        return [NBER_PAPER]


def _run_poll(monkeypatch, specs, **kwargs):
    stub = _StubAdapter()
    monkeypatch.setattr(sched, "get_adapter", lambda *a, **k: stub)
    report = poll_sources(specs, **kwargs)
    return stub, report


def test_poll_sources_nber_url_is_trusted_automatically(monkeypatch):
    url = sorted(NBER_RSS_URLS)[0]
    stub, report = _run_poll(
        monkeypatch,
        [{"source_type": "rss", "source_id": url}],
        keywords=["EEG"])
    assert stub.calls == [{"keywords": ["EEG"], "trusted_source": True}]
    assert report["sources"][0]["trusted_source"] is True
    assert report["new"] == 1


def test_poll_sources_explicit_trusted_flag(monkeypatch):
    stub, report = _run_poll(
        monkeypatch,
        [{"source_type": "biorxiv", "source_id": "biorxiv",
          "trusted_source": True}],
        keywords=["EEG"])
    assert stub.calls[0]["trusted_source"] is True
    assert report["new"] == 1


def test_poll_sources_default_stays_strict(monkeypatch):
    stub, report = _run_poll(
        monkeypatch,
        [{"source_type": "rss", "source_id": "https://example.org/feed.xml"}],
        keywords=["EEG"])
    assert stub.calls == [{"keywords": ["EEG"], "trusted_source": False}]
    assert report["sources"][0]["trusted_source"] is False


# --- ranking: missing date costs nothing -----------------------------------

def test_effective_date_fallback_chain():
    assert effective_date({"published_date": OLD}, NOW) == OLD
    assert effective_date({"published_date": None, "fetched_at": OLD}, NOW) == OLD
    assert effective_date({"published_date": None, "ingested_at": OLD}, NOW) == OLD
    assert effective_date({"published_date": None}, NOW) == NOW
    assert effective_date({}, NOW) == NOW


def test_undated_paper_is_not_demoted():
    # Same relevance: an undated paper fetched now ranks ahead of a
    # paper dated 30 days ago — the gap is a freshness tie-break, not a
    # cliff that sends undated papers to the bottom.
    dated = {"title": "old dated", "relevance_score": 0.5,
             "published_date": OLD}
    undated = {"title": "undated nber", "relevance_score": 0.5,
               "published_date": None, "fetched_at": NOW}
    assert [p["title"] for p in rank_papers([dated, undated], now=NOW)] == [
        "undated nber", "old dated"]
    # Even with no fetch timestamp at all, the undated paper is treated
    # as freshly fetched, not as infinitely old.
    undated_no_stamp = {"title": "undated bare", "relevance_score": 0.5,
                        "published_date": None}
    assert [p["title"] for p in rank_papers([dated, undated_no_stamp], now=NOW)] == [
        "undated bare", "old dated"]


def test_relevance_still_dominates_recency():
    fresh_weak = {"title": "fresh weak", "relevance_score": 0.1,
                  "published_date": None, "fetched_at": NOW}
    old_strong = {"title": "old strong", "relevance_score": 0.9,
                  "published_date": OLD}
    assert [p["title"] for p in rank_papers([fresh_weak, old_strong], now=NOW)] == [
        "old strong", "fresh weak"]


def test_build_digest_ranks_undated_with_the_fresh():
    papers = [
        {"id": 1, "title": "old dated", "relevance_score": 0.5,
         "published_date": OLD, "journal_name": "J", "doi": "10.1/a"},
        {"id": 2, "title": "undated nber", "relevance_score": 0.5,
         "published_date": None, "fetched_at": NOW,
         "journal_name": "NBER", "doi": None},
    ]
    digest = build_digest(papers, dt.date(2026, 11, 30), now=NOW)
    assert digest["paper_ids"] == [2, 1]
