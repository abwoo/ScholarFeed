"""Adapter live-validation regression tests (mocked network).

Provenance: fixtures are trimmed recordings of REAL responses captured
2026-11-30 (see Documentation/validation-adapters.md) — no live network is
hit here. OpenAlex / Semantic Scholar have no success fixture because both
answered HTTP 429 on this shared IP; their tests assert the rate-limit
behaviour instead (clear RateLimitedError, no crash, health_check reports
`rate_limited`).
"""
import json
import pathlib
import urllib.error
from unittest import mock

import pytest

from adapters.base import MAX_RETRIES_429, RateLimitedError, backoff_delay, fetch_json_with_backoff
from adapters.crossref.crossref_client import CrossrefAdapter
from adapters.openalex.openalex_client import OpenAlexAdapter
from adapters.osf.osf_client import OSFAdapter
from adapters.semantic_scholar.semantic_scholar_client import SemanticScholarAdapter

FIXTURES = pathlib.Path(__file__).parent / "fixtures"


def _load(name: str) -> dict:
    return json.loads((FIXTURES / name).read_text())


def _http_429(retry_after: str | None = None) -> urllib.error.HTTPError:
    headers = {"Retry-After": retry_after} if retry_after else {}
    return urllib.error.HTTPError("https://example.invalid/", 429, "Too Many Requests",
                                  headers, None)


# --- Crossref: DOI completion -------------------------------------------------

def test_crossref_fetch_by_doi_success():
    msg = _load("crossref_doi_nature12373.json")
    with mock.patch("adapters.crossref.crossref_client._get_json",
                    return_value={"message": msg}) as get:
        item = CrossrefAdapter(source_id="doi-completion").fetch_by_doi("10.1038/nature12373")
    get.assert_called_once()
    assert item is not None
    assert item.doi == "10.1038/nature12373"
    assert item.title == "Nanometre-scale thermometry in a living cell"
    assert item.journal == "Nature"
    assert item.authors[0] == "G. Kucsko"
    assert item.url == "https://doi.org/10.1038/nature12373"


def test_crossref_fetch_by_doi_returns_none_on_404_not_raise():
    err = urllib.error.HTTPError("https://example.invalid/", 404, "Not Found", {}, None)
    with mock.patch("adapters.crossref.crossref_client._get_json", side_effect=err):
        assert CrossrefAdapter(source_id="doi-completion").fetch_by_doi("10.9999/nope") is None


def test_crossref_fetch_by_doi_returns_none_when_rate_limited():
    with mock.patch("adapters.crossref.crossref_client._get_json",
                    side_effect=RateLimitedError("crossref")):
        assert CrossrefAdapter(source_id="doi-completion").fetch_by_doi("10.1038/nature12373") is None


# --- Shared backoff -----------------------------------------------------------

def test_backoff_is_exponential_and_caps_retry_after():
    assert backoff_delay(0) == 2.0
    assert backoff_delay(1) == 4.0
    assert backoff_delay(2) == 8.0
    assert backoff_delay(0, retry_after="30") == 30.0
    # Real case 2026-11-30: OpenAlex sent Retry-After: 62177 (~17 h). Honouring
    # that verbatim would stall a run; it is capped at 60 s.
    assert backoff_delay(0, retry_after="62177") == 60.0


def test_fetch_json_retries_429_then_raises_rate_limited_error():
    with mock.patch("urllib.request.urlopen", side_effect=_http_429()) as urlopen, \
         mock.patch("time.sleep") as sleep:
        with pytest.raises(RateLimitedError) as exc:
            fetch_json_with_backoff("https://example.invalid/", {"User-Agent": "t"}, source="x")
    assert exc.value.status == 429
    assert exc.value.source == "x"
    assert urlopen.call_count == MAX_RETRIES_429 + 1  # 1 try + 3 retries
    assert [c.args[0] for c in sleep.call_args_list] == [2.0, 4.0, 8.0]


def test_fetch_json_fails_fast_on_distant_retry_after():
    # Server says budget resets far outside this run: no point retrying.
    with mock.patch("urllib.request.urlopen", side_effect=_http_429("62177")) as urlopen, \
         mock.patch("time.sleep") as sleep:
        with pytest.raises(RateLimitedError) as exc:
            fetch_json_with_backoff("https://example.invalid/", {"User-Agent": "t"},
                                    source="openalex")
    assert exc.value.retry_after == "62177"
    assert urlopen.call_count == 1
    sleep.assert_not_called()


def test_fetch_json_passes_through_non_429_errors():
    err = urllib.error.HTTPError("https://example.invalid/", 404, "Not Found", {}, None)
    with mock.patch("urllib.request.urlopen", side_effect=err):
        with pytest.raises(urllib.error.HTTPError) as exc:
            fetch_json_with_backoff("https://example.invalid/", {"User-Agent": "t"}, source="x")
    assert exc.value.code == 404


# --- OpenAlex: rate limit is a clear error, not a crash ------------------------

def test_openalex_fetch_raises_rate_limited_error():
    with mock.patch("adapters.openalex.openalex_client._get_json",
                    side_effect=RateLimitedError("openalex", retry_after="62177")):
        with pytest.raises(RateLimitedError) as exc:
            OpenAlexAdapter(source_id="EEG decoding").fetch(limit=5)
    assert "openalex" in str(exc.value)
    assert exc.value.retry_after == "62177"


def test_openalex_health_check_reports_rate_limited():
    with mock.patch("adapters.openalex.openalex_client._get_json",
                    side_effect=RateLimitedError("openalex")):
        hc = OpenAlexAdapter(source_id="EEG decoding").health_check()
    assert hc.ok is False
    assert hc.http_status == 429
    assert hc.status == "rate_limited"


def test_openalex_enrich_by_doi_degrades_to_empty_on_quota_error():
    # Enrichment is best-effort: quota exhaustion must yield {} (never raise).
    with mock.patch("adapters.openalex.openalex_client._get_json",
                    side_effect=RateLimitedError("openalex")):
        assert OpenAlexAdapter(source_id="enrich").enrich_by_doi("10.1038/nature12373") == {}


# --- Semantic Scholar: same contract ------------------------------------------

def test_semantic_scholar_fetch_raises_rate_limited_error():
    with mock.patch("adapters.semantic_scholar.semantic_scholar_client._get_json",
                    side_effect=RateLimitedError("semantic_scholar")):
        with pytest.raises(RateLimitedError) as exc:
            SemanticScholarAdapter(source_id="EEG decoding").fetch(limit=5)
    assert "semantic_scholar" in str(exc.value)


def test_semantic_scholar_health_check_reports_rate_limited():
    with mock.patch("adapters.semantic_scholar.semantic_scholar_client._get_json",
                    side_effect=RateLimitedError("semantic_scholar")):
        hc = SemanticScholarAdapter(source_id="EEG decoding").health_check()
    assert hc.ok is False
    assert hc.http_status == 429
    assert hc.status == "rate_limited"


# --- OSF: parse a recorded real response --------------------------------------

def test_osf_fetch_parses_recorded_response():
    raw = _load("osf_preprints_eeg.json")
    with mock.patch("adapters.osf.osf_client._get_json", return_value=raw):
        items = OSFAdapter(source_id="EEG").fetch(limit=2)
    assert len(items) == 2
    assert items[0].title == ("Expectation-management cues attenuate oculomotor "
                              "inhibition induced by visual stimulus transitions")
    assert items[0].abstract and items[0].abstract.startswith("Visual processing depends")
    assert items[0].published is not None and items[0].published.year == 2026
    assert items[0].url and items[0].url.startswith("https://osf.io/")
    # Upstream quirk, recorded 2026-11-30: the same preprint id (4jch9_v1)
    # appears twice in one page. The adapter parses what it is given;
    # downstream dedup (by DOI/URL) must collapse such duplicates.
    assert items[0].title == items[1].title
